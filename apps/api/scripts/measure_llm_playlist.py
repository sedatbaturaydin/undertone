"""Faz 0/1 ölçüm turu: V2 spec §23'ün yedi promptunu LLM yolundan geçirir.

Endpoint'in LLM dalıyla AYNI kabloları kurar (`generations.py`): aynı snapshot
sırası, aynı profil kurucusu, aynı üretici/çözümleyici/katalog. HTTP katmanı
atlanıyor çünkü Supabase JWKS ile token üretilemez; ölçülen şey hattın kendisi.

Sonuçlar üretim geçmişine YAZILIR (endpoint gibi), böylece listeler uygulamadan
dinlenebilir. Silmek için uygulamadaki geçmişten sil ya da
`DELETE /api/v1/generations/{id}`.

Çalıştırma:
    PYTHONPATH=. .venv/Scripts/python.exe scripts/measure_llm_playlist.py <user_id>

`--dry-run` verilirse LLM'e çıkılmaz, yalnızca profil boyutu yazdırılır.
`--engine llm_v2` V2 hattını koşar (sanatçı seçimi + katalog havuzu + kürasyon
+ duruş denetimi) -- endpoint'in kurduğu üç geçişin hepsi.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import time
import uuid
from datetime import UTC, datetime

from app.api.dependencies import DEFAULT_LLM_MODEL
from app.api.v1.generations import _PROFILE_SNAPSHOTS, _loggable_metadata
from app.core.config import get_settings
from app.core.crypto import build_token_cipher
from app.db.session import get_sessionmaker
from app.repositories.sql import (
    SqlCatalogMatchRepository,
    SqlGenerationRepository,
    SqlListeningSnapshotRepository,
    SqlStreamingConnectionRepository,
)
from app.schemas.generation import Generation, GenerationStatus, Playlist
from app.services.catalog.resolver import TrackResolver
from app.services.generation.catalog_pool import ArtistTrackCache
from app.services.generation.llm_pipeline import run_llm_pipeline
from app.services.generation.llm_pipeline_v2 import run_llm_pipeline_v2
from app.services.generation.steering import for_familiarity
from app.services.generation.taste_profile import build_taste_profile
from app.services.llm.openai import (
    OpenAIArtistPicker,
    OpenAIAuditor,
    OpenAICurator,
    OpenAIFamiliarityReader,
    OpenAIPlaylistGenerator,
)
from app.services.spotify.catalog import SpotifyCatalogProvider
from app.services.spotify.oauth import SpotifyOAuthClient
from app.services.spotify.tokens import SpotifyTokenManager

PROVIDER = "spotify"

# V2 spec §23. Turlar arası birebir aynı kalmalı, yoksa karşılaştırma geçersiz.
PROMPTS = [
    "Clairo sis temali bir playlist.",
    "BCNR gibi ama daha sakin ve sicak.",
    "Son zamanlarda dinlediklerime yakin ama cogu yeni olsun.",
    "Gece yururken dinlenecek, basta hafif sonlara dogru yogunlasan.",
    "Melankolik ama dramatik olmayan bir sey.",
    "Hic bilmedigim seyler kesfetmek istiyorum.",
    "Genel muzik zevkime gore 25 sarki sec.",
]

# Log satırındaki sayılar ölçümün yarısı (token, model, süre); INFO olmadan görünmez.
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("measure")


async def main() -> None:
    argv = sys.argv[1:]
    args = [a for a in argv if not a.startswith("--")]
    dry_run = "--dry-run" in argv
    engine = "llm_v2" if "llm_v2" in argv or "--engine=llm_v2" in argv else "llm"
    if "--engine" in argv:
        engine = argv[argv.index("--engine") + 1]
        args = [a for a in args if a != engine]
    if not args:
        print("kullanim: measure_llm_playlist.py <user_id> [--dry-run] [--engine llm|llm_v2]")
        raise SystemExit(2)
    user_id = args[0]

    settings = get_settings()
    if not settings.openai_api_key:
        print("OPENAI_API_KEY yok: LLM yolu kosulamaz")
        raise SystemExit(1)

    maker = get_sessionmaker()
    assert maker is not None, "DATABASE_URL gerekli"

    cipher = build_token_cipher(settings)
    assert cipher is not None, "TOKEN_ENCRYPTION_KEY gerekli"
    assert settings.spotify_client_id and settings.spotify_client_secret

    rows: list[dict[str, object]] = []

    async with maker() as session:
        connections = SqlStreamingConnectionRepository(session)
        snapshots_repo = SqlListeningSnapshotRepository(session)
        matches = SqlCatalogMatchRepository(session)
        generations = SqlGenerationRepository(session)

        oauth = SpotifyOAuthClient(
            settings.spotify_client_id,
            settings.spotify_client_secret,
            prefer_ipv4=settings.prefer_ipv4_egress,
        )
        tokens = SpotifyTokenManager(connections, cipher, oauth)
        access_token = await tokens.get_access_token(user_id)

        stored = [
            snapshot
            for snapshot in [
                await snapshots_repo.get(user_id, PROVIDER, snapshot_type, time_range)
                for snapshot_type, time_range in _PROFILE_SNAPSHOTS
            ]
            if snapshot is not None
        ]
        if not stored:
            print("dinleme verisi yok")
            raise SystemExit(1)

        profile = build_taste_profile(stored)
        print(
            f"profil: cekirdek {len(profile.core_artists)} sanatci / "
            f"{len(profile.core_tracks)} parca, guncel {len(profile.current_artists)} "
            f"sanatci / {len(profile.recent_tracks)} parca; bilinen "
            f"{len(profile.known.track_ids)} parca kimligi / "
            f"{len(profile.known.isrcs)} ISRC / {len(profile.known.artist_ids)} sanatci"
        )
        print(f"istem blogu: {len(profile.as_prompt_block())} karakter")
        if dry_run:
            return

        catalog = SpotifyCatalogProvider(access_token, prefer_ipv4=settings.prefer_ipv4_egress)
        model = settings.llm_model or DEFAULT_LLM_MODEL
        generator = OpenAIPlaylistGenerator(
            settings.openai_api_key, model, prefer_ipv4=settings.prefer_ipv4_egress
        )
        picker = OpenAIArtistPicker(
            settings.openai_api_key, model, prefer_ipv4=settings.prefer_ipv4_egress
        )
        curator = OpenAICurator(
            settings.openai_api_key, model, prefer_ipv4=settings.prefer_ipv4_egress
        )
        # Pass 3, endpoint'teki gibi (`generations.py`). Bu satır 2026-08-29'a
        # kadar YOKTU: script `auditor` geçmediği için duruş denetimi ölçüm
        # turlarında hiç koşmuyordu ve bu dosyanın "endpoint'in LLM dalıyla AYNI
        # kabloları kurar" iddiası sessizce yanlıştı. Denetimin ölçülmediği bir
        # tur, denetimi değerlendiremez.
        auditor = OpenAIAuditor(
            settings.openai_api_key, model, prefer_ipv4=settings.prefer_ipv4_egress
        )
        reader = OpenAIFamiliarityReader(
            settings.openai_api_key, model, prefer_ipv4=settings.prefer_ipv4_egress
        )
        print(f"motor: {engine}")
        # Endpoint'te süreç ömürlü (dependencies.py); burada tur ömürlü. Turlar
        # arası tekrar eden sanatçılar ikinci kez aranmıyor.
        artist_cache = ArtistTrackCache()

        for index, prompt in enumerate(PROMPTS, start=1):
            print(f"\n=== {index}/{len(PROMPTS)}  {prompt}")
            started = time.monotonic()
            if engine == "llm_v2":
                # Pass 0 (spec 2026-08-30) burada da koşuyor: uçta koşup ölçümde
                # koşmasaydı, tur canlı yolu DEĞİL onun bir kolu eksik hâlini
                # ölçerdi -- ve ölçülmek istenen şey tam olarak o kol.
                familiarity = await reader.read(prompt)
                steering = for_familiarity(familiarity.read)
                result = await run_llm_pipeline_v2(
                    picker,
                    catalog,
                    curator,
                    prompt=prompt,
                    profile=profile,
                    cache=artist_cache,
                    auditor=auditor,
                    steering=steering,
                    familiarity=familiarity,
                )
            else:
                result = await run_llm_pipeline(
                    generator,
                    TrackResolver(catalog, matches),
                    catalog,
                    prompt=prompt,
                    profile=profile,
                )
            total_ms = int((time.monotonic() - started) * 1000)

            generation_id = str(uuid.uuid4())
            now = datetime.now(UTC)
            await generations.create(
                user_id,
                Generation(
                    id=generation_id,
                    status=GenerationStatus.completed,
                    prompt=prompt,
                    created_at=now,
                    completed_at=now,
                    playlist=Playlist(
                        id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"playlist:{generation_id}")),
                        title=prompt[:60],
                        description=f'"{prompt[:80]}" isteginden uretildi.',
                        items=result.playlist_items,
                    ),
                    parsed_intent=None,
                    is_stub=False,
                ),
                # Ucun yaptiginin aynisi (2026-09-03): teshis sozlugu satira da
                # yaziliyor, yoksa bu turlarin listeleri `measure_feedback.py`nin
                # capraz tablosuna hic girmez.
                _loggable_metadata(result.metadata),
            )

            row = {"prompt": prompt, "generation_id": generation_id, "toplam_ms": total_ms}
            row.update(result.metadata)
            rows.append(row)
            print(f"    toplam_ms={total_ms}  {json.dumps(result.metadata, ensure_ascii=False)}")
            for item in result.playlist_items:
                tanidik = "*" if item.provider_track_id in profile.known.track_ids else " "
                print(f"    {item.position:>2}{tanidik} {item.track_name} — {item.artist_name}")

    print("\n=== ozet")
    keys = (
        # Pass 0 (2026-08-30): istegin tanidiklik okumasi. Bu sutun olmadan
        # "kesif istegi kesif listesi verdi mi" sorusu tabloda cevaplanamaz --
        # `tanidik_sanatci_orani` sonucu gosteriyor, sebebini degil.
        "tanidiklik",
        "havuz",
        "cozulen",
        "kisa_kaldi",
        "tanidik_orani",
        "tanidik_sanatci_orani",
        "tekil_sanatci",
        "tekil_album",
        # Kademe kirilimi (2026-08-29): capa/kesif kaci istendi, kaci katalogda
        # bulundu. Toplam `sanatci_dondu` hangi kademenin kayboldugunu
        # soylemiyordu.
        "capa_sayisi",
        "capa_katalog_basarili",
        "kesif_sayisi",
        "kesif_katalog_basarili",
        # Uclu yargi (2026-08-29): `denetim_kirik` yuksekse denetim yeniden
        # kurasyona donmus demektir; `denetim_kabul` orta basamagin ne siklikta
        # kullanildigini gosteriyor.
        "denetim_saglam",
        "denetim_kabul",
        "denetim_kirik",
        "denetim_dusen",
        "uretim_ms",
        "cozumleme_ms",
        "dolgu",
        "pass1_ms",
        "arama_ms",
        "sanatci_cache",
        # Eslestirme kademeleri (2026-09-03): kac sanatci YALNIZCA baskin kimlik
        # ya da ad varyanti sayesinde havuza girdi. Ikisi de 0 ise duzeltme o
        # turda hic devreye girmemis; `cozulen` tek basina bunu soylemiyor.
        "sanatci_baskin",
        "sanatci_varyant",
        "pass2_ms",
        "denetim_ms",
        "toplam_ms",
    )
    print("prompt".ljust(8) + "".join(k.rjust(23) for k in keys))
    for index, row in enumerate(rows, start=1):
        print(str(index).ljust(8) + "".join(str(row.get(k)).rjust(23) for k in keys))

    def _median(values: list[float]) -> float:
        ordered = sorted(values)
        mid = len(ordered) // 2
        if not ordered:
            return 0.0
        if len(ordered) % 2:
            return ordered[mid]
        return (ordered[mid - 1] + ordered[mid]) / 2

    def _column(key: str) -> str:
        values = [float(r[key]) for r in rows if isinstance(r.get(key), int | float)]
        # Sayisal olmayan sutun (`tanidiklik` bir enum) medyan satirinda "-".
        # Onceden 0.000 yazardi ve bu okunabilir bir sayi gibi duruyordu --
        # olculmemis bir seyi sifir gibi gostermek bu dosyanin reddettigi sey.
        if not values:
            return "-".rjust(23)
        return f"{_median(values):.3f}".rjust(23)

    print("medyan".ljust(8) + "".join(_column(k) for k in keys))
    print("\n" + json.dumps(rows, ensure_ascii=False, indent=2))


asyncio.run(main())
