"""LLM'e giden istemlerin BİREBİR dökümünü üretir.

    PYTHONPATH=apps/api apps/api/.venv/Scripts/python apps/api/scripts/dump_prompts.py

Dosyayı script'in KENDİSİ yazıyor (`OUT.write_text`), stdout'a değil. Buraya
önceden bir `> docs/ISTEMLER.md` yönlendirmesi yazılıydı ve o yönlendirme
dosyayı script çalışmadan önce boşaltıyordu — script `app` paketini bulamayıp
düşerse geriye boş bir belge kalıyordu.

**Neden bir script.** İstemler `docs/ONERI_MOTORU_LLM_V2.md`'ye ilk kez ELLE
kopyalandı ve satır sarmaları değişti (2026-08-29). Kelimeler aynıydı ama satır
sonları da modele giden metnin parçası, yani "birebir" iddiası yanlıştı ve
kimse fark etmezdi. Döküm artık koddan üretiliyor: istem değişince bu dosya
yeniden koşulur, elle senkron tutulacak ikinci bir kopya kalmaz.

Sistem istemi ve kullanıcı mesajı AYRI gösteriliyor, çünkü modele iki ayrı rol
olarak gidiyorlar. Kullanıcı mesajı gerçekçi ama sahte bir profille render
ediliyor — gerçek kullanıcı verisi belgeye girmemeli.
"""

from __future__ import annotations

from pathlib import Path

from app.services.generation.familiarity import KnownSet
from app.services.generation.llm_artists import (
    TARGET_ARTISTS,
    ArtistGuidance,
    build_artist_messages,
)
from app.services.generation.llm_audit import build_audit_messages
from app.services.generation.llm_curator import CandidateRow, build_curator_messages
from app.services.generation.llm_familiarity import (
    FamiliarityRead,
    build_familiarity_messages,
)
from app.services.generation.llm_playlist import TARGET_LENGTH
from app.services.generation.steering import (
    DEFAULT,
    RetryVariant,
    for_familiarity,
    for_variant,
)
from app.services.generation.taste_profile import TasteProfile

# Sahte ama gerçekçi profil: bölüm başlıkları ve kesme davranışı görünsün diye
# her bölümde birkaç satır var. Gerçek kullanıcı verisi KULLANILMIYOR.
PROFILE = TasteProfile(
    core_artists=["Black Country, New Road", "Slow Pulp", "Phoebe Bridgers"],
    current_artists=["Geese", "Wet Leg"],
    core_tracks=[("Concorde", "Black Country, New Road"), ("Falling Apart", "Slow Pulp")],
    recent_tracks=[("Cobra", "Geese")],
    known=KnownSet(),
    avoided_artists=["Bir Kaçınılan Sanatçı"],
)

PROMPT = "Güneş gözlüklerimle yenilmezim, hiçbir şey bana dokunamaz. Öyle bir playlist."

ROWS = [
    CandidateRow(
        id="c01", title="Modern Girl", artist="Sleater-Kinney", album="The Woods",
        known_track=False, known_artist=True, year="2005",
    ),
    CandidateRow(
        id="c02", title="Night Shift", artist="Lucy Dacus", album="Historian",
        known_track=True, known_artist=True, year="2018",
    ),
    CandidateRow(
        id="c03", title="Night Shift - Live", artist="Lucy Dacus", album="Live Session",
        known_track=True, known_artist=True, alt_version=True, year="2019",
    ),
]

GUIDANCE = {
    "Sleater-Kinney": ArtistGuidance(
        seek=["hard guitars", "detached vocal"],
        avoid=["tender", "acoustic"],
    ),
    "Lucy Dacus": ArtistGuidance(
        seek=["cool narration"],
        avoid=["confessional", "slow-burning"],
    ),
}


OUT = Path(__file__).resolve().parents[3] / "docs" / "ISTEMLER.md"

_lines: list[str] = []


def w(text: str = "") -> None:
    """Satırı biriktirir. `print` DEĞİL: Windows konsolu cp1252 ve kabuk
    yönlendirmesinde Türkçe karakterler düşüyordu."""
    _lines.append(text)


def block(title: str, note: str, text: str) -> None:
    w(f"\n### {title}\n")
    if note:
        w(f"{note}\n")
    w("```text")
    w(text)
    w("```")


def main() -> None:
    w("# LLM İstemleri — birebir döküm")
    w()
    w("> **Bu dosya elle düzenlenmez.** `apps/api/scripts/dump_prompts.py`")
    w("> tarafından koddan üretilir. İstem değişince yeniden koşun:")
    w("> ")
    w("> ```")
    w("> cd apps/api && PYTHONPATH=. uv run python scripts/dump_prompts.py \\")
    w(">     > ../../docs/ISTEMLER.md")
    w("> ```")
    w(">")
    w("> Anlatı ve gerekçeler için: [`ONERI_MOTORU_LLM_V2.md`](./ONERI_MOTORU_LLM_V2.md)")
    w()
    w("Kullanıcı mesajları sahte bir zevk profiliyle render edildi; gerçek")
    w("kullanıcı verisi içermiyor. Örnek istek:")
    w()
    w(f"> {PROMPT}")

    familiarity_msgs = build_familiarity_messages(PROMPT)
    w("\n---\n\n## Pass 0 — tanıdıklık okuması")
    w()
    w("İsteğin tanıdıklık talebini okur ve motor kolunu seçer. Profil bu isteme")
    w("GİRMİYOR: cevaplanan soru \"bu cümle keşif mi istiyor\".")
    block("Sistem", "", str(familiarity_msgs[0]["content"]))
    block("Kullanıcı", "İstemin tek içeriği isteğin kendisi.",
          str(familiarity_msgs[1]["content"]))

    artist_msgs = build_artist_messages(PROMPT, PROFILE, count=TARGET_ARTISTS)
    w("\n---\n\n## Pass 1 — sanatçı seçimi")
    block("Sistem", "`{familiar_rule}` ve `{count}` yerine konmuş hâliyle.",
          str(artist_msgs[0]["content"]))
    block("Kullanıcı", "İstek profilin hem önünde hem ardında.",
          str(artist_msgs[1]["content"]))

    curator_msgs = build_curator_messages(
        PROMPT, "soğuk ve sert bir akış", ROWS,
        count=TARGET_LENGTH, artist_guidance=GUIDANCE,
    )
    w("\n---\n\n## Pass 2 — kürasyon")
    block("Sistem", "", str(curator_msgs[0]["content"]))
    block("Kullanıcı",
          "Aday havuzu üç örnek satırla; gerçekte ~136 satır olur.",
          str(curator_msgs[1]["content"]))

    audit_msgs = build_audit_messages(PROMPT, "soğuk ve sert bir akış", ROWS[:1], ROWS[1:])
    w("\n---\n\n## Pass 3 — duruş denetimi")
    block("Sistem", "", str(audit_msgs[0]["content"]))
    block("Kullanıcı", "Seçilenler ve yedekler ayrı bölümlerde.",
          str(audit_msgs[1]["content"]))

    w("\n---\n\n## Yeniden üretme yönlendirmeleri")
    w()
    w("Varyant seçilince pass 1, 2 ve 3'ün kullanıcı mesajına `REGENERATION")
    w("STEER` başlığıyla ekleniyor. Varsayılan üretimde bu blok hiç yok.")
    for variant in RetryVariant:
        steering = for_variant(variant)
        anchor = steering.familiar_artists
        anchor_txt = "sınırsız" if anchor is None else str(anchor)
        w(f"\n### `{variant.value}`\n")
        w(f"Çapa: {anchor_txt} · tanıdık tavanı: %{int(steering.max_known_ratio * 100)}\n")
        w("```text")
        w(steering.directive)
        w("```")

    w("\n---\n\n## İlk üretimin tanıdıklık kolları")
    w()
    w("Pass 0'ın okuması `default` DEĞİLSE aynı `REGENERATION STEER` başlığıyla")
    w("pass 1, 2 ve 3'e giriyor. Sayılar varyantlarınkiyle aynı, cümle farklı:")
    w("ilk üretimde ortada \"az önce aldığın liste\" yok.")
    for read in FamiliarityRead:
        steering = for_familiarity(read)
        anchor = steering.familiar_artists
        anchor_txt = "sınırsız" if anchor is None else str(anchor)
        w(f"\n### `{read.value}`\n")
        w(f"Çapa: {anchor_txt} · tanıdık tavanı: %{int(steering.max_known_ratio * 100)}\n")
        w("```text")
        w(steering.directive or "(yönlendirme yok — motorun varsayılanı)")
        w("```")

    w("\n---\n\n## Varsayılan yönlendirme")
    w()
    w(f"Çapa sınırı: {DEFAULT.familiar_artists} (yok) · "
          f"tanıdık tavanı: %{int(DEFAULT.max_known_ratio * 100)} · "
          "yönlendirme cümlesi yok.")


if __name__ == "__main__":
    main()
    OUT.write_text("\n".join(_lines) + "\n", encoding="utf-8")
    print(f"yazildi: {OUT}  ({len(_lines)} satir)")
