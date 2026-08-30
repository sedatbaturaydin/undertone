"""V2 hattı: sanatçı seç -> katalogtan havuz kur -> kürasyon -> kotalar (spec §7-§9).

Sahte seçici/katalog/kürator — ağa çıkılmıyor. Bu hatta parça çözümleyicisi hiç
girmiyor: havuzdaki her parça sağlayıcıdan geldi.
"""

from __future__ import annotations

import logging
from dataclasses import replace

import pytest

from app.services.catalog.matching import name_key
from app.services.catalog.models import CatalogQuery
from app.services.generation.familiarity import KnownSet
from app.services.generation.llm_artists import ArtistPick, ArtistTier, PickedArtist
from app.services.generation.llm_curator import CandidateRow, CurationResult
from app.services.generation.llm_familiarity import FamiliarityRead, FamiliarityResult
from app.services.generation.llm_pipeline_v2 import MAX_PER_ARTIST, run_llm_pipeline_v2
from app.services.generation.steering import DEFAULT, RetryVariant, for_variant
from app.services.generation.taste_profile import TasteProfile
from app.services.llm.errors import PlaylistGenerationFailed
from app.services.llm.usage import LlmUsage
from app.services.music.models import ProviderTrack


def _profile(
    known: KnownSet | None = None, *, avoided: list[str] | None = None
) -> TasteProfile:
    return TasteProfile(
        core_artists=["Ethel Cain"],
        current_artists=[],
        core_tracks=[("Tempest", "Ethel Cain")],
        recent_tracks=[],
        known=known or KnownSet(),
        avoided_artists=avoided or [],
    )


def _track(
    pid: str,
    name: str,
    artist: str,
    *,
    album: str = "Bir Album",
    release_date: str | None = None,
) -> ProviderTrack:
    return ProviderTrack(
        provider_id=pid,
        name=name,
        artist_names=[artist],
        artist_provider_ids=[f"a-{artist}"],
        album_name=album,
        album_type="album",
        duration_ms=200_000,
        album_image_url=f"https://i/{pid}",
        release_date=release_date,
    )


class FakePicker:
    def __init__(self, artists: list[str], plan: str = "yol") -> None:
        self._pick = ArtistPick(
            artists=[PickedArtist(name=n) for n in artists],
            plan=plan,
            usage=LlmUsage(prompt_tokens=1000, completion_tokens=150),
        )
        self.requested_count: int | None = None
        self.steering = None

    async def pick(self, prompt, profile, *, count, steering=DEFAULT):
        self.requested_count = count
        self.steering = steering
        return self._pick


class FakeCatalog:
    def __init__(self, by_artist: dict[str, list[ProviderTrack]]) -> None:
        self._by_artist = by_artist

    async def search_tracks(self, query: CatalogQuery, limit: int, *, offset: int = 0):
        return list(self._by_artist.get(query.artist_name or "", []))[:limit]


class FakeCurator:
    """`selection` = döndürülecek aday kimlikleri. `None` = kürator düştü."""

    def __init__(self, selection: list[str] | None) -> None:
        self._selection = selection
        self.rows: list[CandidateRow] = []
        self.plan: str | None = None
        self.steering = None

    async def curate(self, prompt, plan, rows, *, count, steering=DEFAULT, artist_guidance=None):
        self.rows = rows
        self.plan = plan
        self.steering = steering
        if self._selection is None:
            return CurationResult()
        return CurationResult(
            selected=[cid for cid in self._selection if cid in {r.id for r in rows}],
            usage=LlmUsage(prompt_tokens=300, completion_tokens=40),
        )


def _catalog_for(artists: dict[str, int], *, album_per_track: bool = True) -> FakeCatalog:
    """Sanatçı -> kaç parça. Her parça ayrı albümde (kota testleri sanatçı kotasını
    albüm kotasıyla maskelemesin)."""
    by_artist: dict[str, list[ProviderTrack]] = {}
    for artist, count in artists.items():
        by_artist[artist] = [
            _track(
                f"{artist[:2]}{i}",
                f"{artist} {i}",
                artist,
                album=f"{artist} albüm {i}" if album_per_track else f"{artist} tek albüm",
            )
            for i in range(count)
        ]
    return FakeCatalog(by_artist)


async def test_happy_path_follows_curator_order() -> None:
    picker = FakePicker(["A", "B"])
    catalog = _catalog_for({"A": 2, "B": 2})
    curator = FakeCurator(["c03", "c01"])

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=2
    )

    assert [i.track_name for i in result.playlist_items] == ["B 0", "A 0"]
    assert [i.position for i in result.playlist_items] == [1, 2]
    assert result.metadata["kurator_dustu"] is False


async def test_items_carry_provider_truth_including_cover() -> None:
    picker = FakePicker(["A"])
    catalog = _catalog_for({"A": 1})
    curator = FakeCurator(["c01"])

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=1
    )

    item = result.playlist_items[0]
    assert item.provider_track_id == "A0"
    assert item.album_image_url == "https://i/A0"
    assert item.duration_ms == 200_000
    # Bu yolda skor ve gerekçe yok; uydurma değer yazılmıyor.
    assert item.relevance_score is None
    assert item.explanation is None


async def test_curator_receives_pool_rows_with_flags_and_plan() -> None:
    picker = FakePicker(["Ethel Cain"], plan="hazy")
    catalog = FakeCatalog({"Ethel Cain": [_track("t1", "Tempest", "Ethel Cain")]})
    curator = FakeCurator([])
    known = KnownSet(track_ids=frozenset({"t1"}), artist_ids=frozenset({"a-Ethel Cain"}))

    await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(known), target=1
    )

    assert curator.plan == "hazy"
    assert curator.rows[0].known_track is True
    assert curator.rows[0].known_artist is True
    assert curator.rows[0].title == "Tempest"


async def test_falls_back_to_pool_order_when_curator_fails() -> None:
    """Kürator bir kalite katmanı, bağımlılık değil (spec §9): düştüğünde hat
    pass 1'in sanatçı sırasıyla devam eder, 502 olmaz."""
    picker = FakePicker(["A", "B"])
    catalog = _catalog_for({"A": 1, "B": 1})
    curator = FakeCurator(None)

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=2
    )

    assert [i.track_name for i in result.playlist_items] == ["A 0", "B 0"]
    assert result.metadata["kurator_dustu"] is True


async def test_no_artists_from_pass_one_raises() -> None:
    """Havuz kurulamazsa boş playlist döndürmek sessiz başarısızlık olurdu."""
    from app.services.llm.errors import PlaylistGenerationFailed

    picker = FakePicker([])
    curator = FakeCurator([])

    try:
        await run_llm_pipeline_v2(
            picker, FakeCatalog({}), curator, prompt="p", profile=_profile(), target=2
        )
    except PlaylistGenerationFailed:
        return
    raise AssertionError("PlaylistGenerationFailed beklendi")


async def test_empty_pool_raises() -> None:
    from app.services.llm.errors import PlaylistGenerationFailed

    picker = FakePicker(["Yok"])
    curator = FakeCurator([])

    try:
        await run_llm_pipeline_v2(
            picker, FakeCatalog({}), curator, prompt="p", profile=_profile(), target=2
        )
    except PlaylistGenerationFailed:
        return
    raise AssertionError("PlaylistGenerationFailed beklendi")


async def test_artist_quota_caps_at_two() -> None:
    picker = FakePicker(["A", "B"])
    catalog = _catalog_for({"A": 5, "B": 5})
    # Kürator A'dan dört parça istiyor; kota ikisini eliyor ve yerine B geliyor.
    curator = FakeCurator(["c01", "c02", "c03", "c04"])

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=4
    )

    artists = [i.artist_name for i in result.playlist_items]
    assert artists.count("A") == 2
    assert result.metadata["sanatci_kotasi_gevsedi"] is False


async def test_album_quota_caps_at_one() -> None:
    picker = FakePicker(["A", "B"])
    catalog = FakeCatalog(
        {
            "A": [
                _track("a1", "A 1", "A", album="Ayni Album"),
                _track("a2", "A 2", "A", album="Ayni Album"),
            ],
            "B": [_track("b1", "B 1", "B", album="B Album")],
        }
    )
    curator = FakeCurator(["c01", "c02", "c03"])

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=2
    )

    ids = [i.provider_track_id for i in result.playlist_items]
    assert ids == ["a1", "b1"]


async def test_fill_takes_the_rejected_slot_not_the_end() -> None:
    """Dolgu pozisyonlanır (spec §8): sona eklemek küratörün kurduğu akışı bozar.

    Kurulum albüm kotasını tetikliyor, sanatçı kotasını değil — böylece komşuluk
    kuralı sonucu karıştırmıyor (üç parça, üç ayrı sanatçı).
    """
    picker = FakePicker(["A", "B", "C"])
    catalog = FakeCatalog(
        {
            "A": [
                _track("a1", "A 1", "A", album="Ayni Album"),
                _track("a2", "A 2", "A", album="Ayni Album"),
            ],
            "B": [_track("b1", "B 1", "B", album="B Album")],
            "C": [_track("c1", "C 1", "C", album="C Album")],
        }
    )
    # Kürator: A1, A2, B1 -> A2 albüm kotasını aşar, yerine sıradaki yedek (C1)
    # AYNI yuvaya girer, listenin sonuna değil.
    curator = FakeCurator(["c01", "c02", "c03"])

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=3
    )

    assert [i.track_name for i in result.playlist_items] == ["A 1", "C 1", "B 1"]
    assert result.metadata["dolgu"] == 1


async def test_artist_quota_relaxes_when_pool_is_too_narrow() -> None:
    """Havuz yetmiyorsa kota gevşer AMA loglanır: sessiz gevşeme eski motorun
    `source_cap_relaxed` hatasıydı."""
    picker = FakePicker(["A"])
    catalog = _catalog_for({"A": 5})
    curator = FakeCurator(["c01", "c02", "c03"])

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=3
    )

    assert len(result.playlist_items) == 3
    assert result.metadata["sanatci_kotasi_gevsedi"] is True


async def test_short_list_is_reported_not_raised() -> None:
    """Havuz hedeften küçükse liste kısa çıkar ve loglanır (V1'in kabul edilmiş
    davranışı; sert doğrulama çözülmezliği 502'ye çevirirdi)."""
    picker = FakePicker(["A"])
    catalog = _catalog_for({"A": 2})
    curator = FakeCurator(["c01", "c02"])

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=25
    )

    assert len(result.playlist_items) == 2
    assert result.metadata["kisa_kaldi"] == 23


async def test_known_ratio_ceiling_prefers_new_tracks() -> None:
    """Tanıdık parçalar çapa, çoğunluk değil: tavan aşılırsa yeni parça öne geçer."""
    picker = FakePicker(["A", "B"])
    catalog = _catalog_for({"A": 4, "B": 4})
    known = KnownSet(track_ids=frozenset({"A0", "A1", "A2", "A3"}))
    # Kürator dört tanıdık parça istiyor; tavan (%35 * 4 = 1) birini geçirir.
    curator = FakeCurator(["c01", "c02", "c03", "c04"])

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(known), target=4
    )

    tanidik = int(result.metadata["tanidik"])  # type: ignore[call-overload]
    assert tanidik <= 2
    assert result.metadata["tanidik_tavani_gevsedi"] is False


async def test_metadata_breaks_down_which_rule_rejected_candidates() -> None:
    """Girdi dokümanı §22: tek bir `dolgu` sayacı "kürasyon mu kota mı bozdu"
    sorusunu cevaplamıyor. Her kural kendi sayacını taşımalı, yoksa kalan
    kalibrasyon (familiarity hedefi, sanatçı tavanı) yine tahmine dayanır."""
    picker = FakePicker(["A", "B", "C"])
    catalog = FakeCatalog(
        {
            # A: aynı albümden iki parça -> ikincisi ALBÜM kotasına takılır.
            "A": [
                _track("a1", "A 1", "A", album="Ayni Album"),
                _track("a2", "A 2", "A", album="Ayni Album"),
            ],
            # B: üç ayrı albüm -> üçüncüsü SANATÇI kotasına takılır.
            "B": [
                _track("b1", "B 1", "B", album="B1"),
                _track("b2", "B 2", "B", album="B2"),
                _track("b3", "B 3", "B", album="B3"),
            ],
            "C": [_track("c1", "C 1", "C", album="C1")],
        }
    )
    curator = FakeCurator(["c01", "c02", "c03", "c04", "c05", "c06"])

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=4
    )

    assert result.metadata["atilan_album_kotasi"] == 1
    assert result.metadata["atilan_sanatci_kotasi"] == 1
    assert result.metadata["atilan_tekrar"] == 0
    assert result.metadata["atilan_tanidik_tavani"] == 0


async def test_rejection_counters_name_the_familiarity_ceiling() -> None:
    picker = FakePicker(["A", "B"])
    catalog = _catalog_for({"A": 4, "B": 4})
    known = KnownSet(track_ids=frozenset({"A0", "A1"}))
    curator = FakeCurator(["c01", "c02", "c05", "c06"])

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(known), target=4
    )

    # Tavan floor(4 * 0.35) = 1; ikinci tanıdık parça tavana takılır.
    assert result.metadata["atilan_tanidik_tavani"] == 1


async def test_duplicate_song_rejection_is_counted_separately() -> None:
    picker = FakePicker(["Lucy Dacus", "B"])
    catalog = FakeCatalog(
        {
            "Lucy Dacus": [
                _track("ld1", "Night Shift", "Lucy Dacus", album="Historian"),
                _track("ld2", "Night Shift - Live", "Lucy Dacus", album="Live"),
            ],
            "B": [_track("b1", "B 1", "B", album="B Album")],
        }
    )
    curator = FakeCurator(["c01", "c02", "c03"])

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=3
    )

    assert result.metadata["atilan_tekrar"] == 1
    assert result.metadata["atilan_album_kotasi"] == 0


async def test_metadata_sums_token_usage_across_both_passes() -> None:
    """Girdi dokümanı §21: üretim başına token. İki pass ayrı çağrı, metadata tek
    sayı taşıyor — kredi sistemi maliyeti bundan hesaplayacak."""
    picker = FakePicker(["A"])
    catalog = _catalog_for({"A": 2})
    curator = FakeCurator(["c01"])

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=1
    )

    assert result.metadata["llm_girdi_token"] == 1300  # 1000 + 300
    assert result.metadata["llm_cikti_token"] == 190  # 150 + 40


async def test_token_usage_survives_a_failed_curator() -> None:
    """Kürator düşse bile pass 1'in tokenı ödendi ve sayılmalı."""
    picker = FakePicker(["A"])
    catalog = _catalog_for({"A": 2})
    curator = FakeCurator(None)

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=1
    )

    assert result.metadata["llm_girdi_token"] == 1000
    assert result.metadata["llm_cikti_token"] == 150


async def test_metadata_reports_pool_and_timing() -> None:
    picker = FakePicker(["A"])
    catalog = _catalog_for({"A": 2})
    curator = FakeCurator(["c01"])

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=1
    )

    for key in ("pass1_ms", "arama_ms", "pass2_ms", "havuz", "sanatci_istenen"):
        assert key in result.metadata
    assert result.metadata["kurator_secti"] == 1
    assert result.metadata["tekil_sanatci"] == 1
    assert result.metadata["tekil_album"] == 1


async def test_same_song_cannot_appear_twice_as_a_live_version() -> None:
    """Faz 2 turu bulgusu: prompt 1'de "Night Shift" ile "Night Shift - Live" aynı
    listede yan yana çıktı. `catalog/dedup.py` canlı sürümü bilinçli olarak ayrı
    aday tutuyor (farklı dinleme deneyimi), ama tek bir 25'likte aynı şarkıdır.
    Bu kural asla gevşemez."""
    picker = FakePicker(["Lucy Dacus", "B"])
    catalog = FakeCatalog(
        {
            "Lucy Dacus": [
                _track("ld1", "Night Shift", "Lucy Dacus", album="Historian"),
                _track("ld2", "Night Shift - Live", "Lucy Dacus", album="Live Session"),
            ],
            "B": [_track("b1", "B 1", "B", album="B Album")],
        }
    )
    curator = FakeCurator(["c01", "c02", "c03"])

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=3
    )

    ids = [i.provider_track_id for i in result.playlist_items]
    assert "ld1" in ids
    assert "ld2" not in ids
    assert "b1" in ids


async def test_adjacent_same_artist_is_separated() -> None:
    """Aynı sanatçının iki parçası yan yana gelmemeli; sıralama kotası en son
    gevşeyen kural."""
    picker = FakePicker(["A", "B"])
    catalog = _catalog_for({"A": 2, "B": 2})
    # Kürator A, A, B, B sıralıyor -> komşuluk düzeltilmeli.
    curator = FakeCurator(["c01", "c02", "c03", "c04"])

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=4
    )

    artists = [i.artist_name for i in result.playlist_items]
    assert all(a != b for a, b in zip(artists, artists[1:], strict=False))


# --- Kaçınılan sanatçılar (geri bildirim spec §5.2) --------------------------------


async def test_avoided_artist_is_dropped_from_pass_one(caplog) -> None:
    """Kural istemde VAR ama süzgeç de var: modelin itaatine güvenilmiyor.

    Dosyanın kendi ilkesi — deterministik kurallar öneri algoritması değil, kalite
    kontrolü. Kaçınılan ad farklı yazımla veriliyor: süzgeç `normalize()` üzerinden
    çalışmazsa test kırmızı olur.
    """
    picker = FakePicker(["Boards of Canada", "A"])
    catalog = _catalog_for({"Boards of Canada": 2, "A": 2})
    curator = FakeCurator(["c01", "c02"])

    with caplog.at_level(logging.INFO):
        result = await run_llm_pipeline_v2(
            picker,
            catalog,
            curator,
            prompt="p",
            profile=_profile(avoided=["boards of CANADA"]),
            target=2,
        )

    assert {i.artist_name for i in result.playlist_items} == {"A"}
    # Sessiz süzme, eski motorun `source_cap_relaxed` hatasıydı: kısıt devreye
    # giriyor, kalite iddiası değişiyor, kimse görmüyor.
    assert any("kaçınılan" in message for message in caplog.messages)


async def test_no_avoided_artists_leaves_the_pick_untouched() -> None:
    picker = FakePicker(["Boards of Canada", "A"])
    catalog = _catalog_for({"Boards of Canada": 2, "A": 2})
    curator = FakeCurator(["c01", "c03"])

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=2
    )

    assert {i.artist_name for i in result.playlist_items} == {"Boards of Canada", "A"}


async def test_all_artists_avoided_fails_loudly() -> None:
    """Boş playlist döndürmek sessiz başarısızlık olurdu; hata görünür olmalı."""
    picker = FakePicker(["Boards of Canada"])
    catalog = _catalog_for({"Boards of Canada": 2})
    curator = FakeCurator(["c01"])

    with pytest.raises(PlaylistGenerationFailed):
        await run_llm_pipeline_v2(
            picker,
            catalog,
            curator,
            prompt="p",
            profile=_profile(avoided=["Boards of Canada"]),
            target=1,
        )


async def test_thin_pick_after_filtering_warns_but_runs(caplog) -> None:
    """Tur DÜŞMÜYOR: kullanıcı krediyi harcadı ve "çok fazla sanatçıyı reddettin"
    ona anlamlı bir hata değil. Ama kalite iddiası zayıfladı, uyarı düşüyor."""
    picker = FakePicker(["Boards of Canada", "A"])
    catalog = _catalog_for({"Boards of Canada": 2, "A": 2})
    curator = FakeCurator(["c01"])

    with caplog.at_level(logging.WARNING):
        result = await run_llm_pipeline_v2(
            picker,
            catalog,
            curator,
            prompt="p",
            profile=_profile(avoided=["Boards of Canada"]),
            target=1,
        )

    assert len(result.playlist_items) == 1
    assert any("alt sınır" in message for message in caplog.messages)


async def test_thin_pick_without_filtering_stays_quiet(caplog) -> None:
    """Modelin az sanatçı döndürmesi kaçınmadan bağımsız bir durum: uyarı ona ait
    değil. Aksi hâlde her küçük tur alakasız bir "alt sınır" uyarısı basardı."""
    picker = FakePicker(["A", "B"])
    catalog = _catalog_for({"A": 2, "B": 2})
    curator = FakeCurator(["c01"])

    with caplog.at_level(logging.WARNING):
        await run_llm_pipeline_v2(
            picker, catalog, curator, prompt="p", profile=_profile(), target=1
        )

    assert not any("alt sınır" in message for message in caplog.messages)


# --- Yeniden üretme yönlendirmesi (spec 2026-08-29 §3) -----------------------
#
# Bu blok varyantların hatta GERÇEKTEN bir şey değiştirdiğini gösteriyor. İstem
# metnini sınamıyor: ölçüm, farklı promptların örtüşen sanatçılar ürettiğini
# söylüyor (prompt ağırlığı bulgusu), yani istem tek başına bir garanti değil.


async def test_dislanan_sarkilar_havuzdan_dusuyor() -> None:
    """Yeniden üretimin tek SERT garantisi: kaynak listenin şarkıları geri gelmez."""
    picker = FakePicker(["A", "B"])
    catalog = _catalog_for({"A": 4, "B": 4})
    curator = FakeCurator(None)  # kürator düştü: havuz sırası listenin kendisi

    steering = DEFAULT.with_excluded(frozenset({name_key("A", "A 0"), name_key("A", "A 1")}))
    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=4, steering=steering
    )

    assert "A 0" not in {i.track_name for i in result.playlist_items}
    assert "A 1" not in {i.track_name for i in result.playlist_items}
    assert result.metadata["tekrar_suzgeci_gevsedi"] is False
    assert result.metadata["dislanan_tekrar"] == 2


async def test_dislama_surum_ekini_yok_sayiyor() -> None:
    """"Night Shift" düşürüldüyse "Night Shift - Live" de düşmeli.

    `provider_id` üzerinden süzmek bunu kaçırırdı: `catalog/dedup.py` canlı sürümü
    bilinçli olarak AYRI bir aday tutuyor.
    """
    picker = FakePicker(["A"])
    catalog = FakeCatalog(
        {
            "A": [
                _track("A0", "Night Shift", "A", album="alb 1"),
                _track("A1", "Night Shift - Live", "A", album="alb 2"),
                _track("A2", "Baska", "A", album="alb 3"),
            ]
        }
    )
    curator = FakeCurator(None)

    steering = DEFAULT.with_excluded(frozenset({name_key("A", "Night Shift")}))
    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=1, steering=steering
    )

    assert [i.track_name for i in result.playlist_items] == ["Baska"]


async def test_dislama_havuzu_acliga_dusurecekse_gevsiyor(caplog) -> None:
    """Kota merdiveniyle aynı ilke: kısıt gevşeyebilir ama SESSİZCE gevşeyemez.

    Kullanıcı krediyi harcadı; "hepsini dışladım, liste kuramadım" ona anlamlı bir
    hata değil. Kısa liste vermek yerine tekrar süzgeci kalkıyor ve bu görünür.
    """
    picker = FakePicker(["A"])
    catalog = _catalog_for({"A": 3})
    curator = FakeCurator(None)

    # Havuzdaki üç parçanın hepsi dışlanıyor: süzgeç uygulanırsa havuz boşalır.
    steering = DEFAULT.with_excluded(
        frozenset({name_key("A", f"A {i}") for i in range(3)})
    )
    with caplog.at_level(logging.WARNING):
        result = await run_llm_pipeline_v2(
            picker, catalog, curator, prompt="p", profile=_profile(), target=3, steering=steering
        )

    assert len(result.playlist_items) == 3
    assert result.metadata["tekrar_suzgeci_gevsedi"] is True
    assert any("tekrar süzgeci" in message for message in caplog.messages)


async def test_dislama_hedefi_karsilayabiliyorsa_gevsemiyor() -> None:
    """Gevşeme eşiği hedef uzunluk: tam yetecek kadar taze parça varsa süzgeç kalır."""
    picker = FakePicker(["A"])
    catalog = _catalog_for({"A": 4})
    curator = FakeCurator(None)

    steering = DEFAULT.with_excluded(frozenset({name_key("A", "A 0")}))
    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=3, steering=steering
    )

    assert result.metadata["tekrar_suzgeci_gevsedi"] is False
    assert "A 0" not in {i.track_name for i in result.playlist_items}


async def test_kesif_varyanti_tanidik_tavanini_gercekten_sikistiriyor() -> None:
    """`max_known_ratio` deterministik kol: LLM'e sorulmuyor, merdivende uygulanıyor.

    Varsayılan tavan (%35 * 4 = 1) ile keşif tavanı (%10 * 4 = 0) farklı listeler
    üretmeli — aksi hâlde "daha keşif odaklı" düğmesi bir iddia, bir davranış değil.
    """
    # Tanıdık olmayan sanatçı sayısı BİLEREK bol: `MAX_PER_ARTIST=2` altında iki
    # sanatçı 4 parçalık hedefi dolduramaz ve merdiven tanıdık tavanına hiç
    # gelmeden gevşerdi — test o zaman kolu değil kotayı ölçerdi.
    picker = FakePicker(["A", "B", "C", "D"])
    catalog = _catalog_for({"A": 4, "B": 2, "C": 2, "D": 2})
    known = KnownSet(track_ids=frozenset({"A0", "A1", "A2", "A3"}))
    # Kürator dört tanıdık parçanın hepsini istiyor.
    curator = FakeCurator(["c01", "c02", "c03", "c04"])

    kesif = await run_llm_pipeline_v2(
        picker,
        catalog,
        curator,
        prompt="p",
        profile=_profile(known),
        target=4,
        steering=for_variant(RetryVariant.discovery),
    )

    assert kesif.metadata["tanidik"] == 0
    assert kesif.metadata["tanidik_tavani_gevsedi"] is False

    # Aynı kurgu varsayılan tavanla tanıdık parça GEÇİRİYOR: fark kolun kendisinden
    # geliyor, kurgunun bir yan etkisinden değil.
    varsayilan = await run_llm_pipeline_v2(
        FakePicker(["A", "B", "C", "D"]),
        catalog,
        FakeCurator(["c01", "c02", "c03", "c04"]),
        prompt="p",
        profile=_profile(known),
        target=4,
    )
    assert int(varsayilan.metadata["tanidik"]) > 0  # type: ignore[call-overload]


async def test_tanidik_varyanti_tavani_gevsetiyor() -> None:
    picker = FakePicker(["A", "B"])
    catalog = _catalog_for({"A": 4, "B": 4})
    known = KnownSet(track_ids=frozenset({"A0", "A1", "A2", "A3"}))
    curator = FakeCurator(["c01", "c02", "c03", "c04"])

    tanidik = await run_llm_pipeline_v2(
        picker,
        catalog,
        curator,
        prompt="p",
        profile=_profile(known),
        target=4,
        steering=for_variant(RetryVariant.familiar),
    )

    # %70 * 4 = 2; varsayılan %35 tavanı 1'de kesiyordu.
    assert int(tanidik.metadata["tanidik"]) >= 2  # type: ignore[call-overload]


async def test_yonlendirme_iki_llm_passine_de_ulasiyor() -> None:
    """Ruh hâli ekseninin TEK yolu bu: kol yok, istem var (spec §3.2).

    Yalnızca pass 1'e vermek yetmez — pass 2 havuzdan hangi parçanın seçileceğine
    karar veriyor ve enerji/karanlık asıl orada görünür hâle geliyor.
    """
    picker = FakePicker(["A"])
    catalog = _catalog_for({"A": 2})
    curator = FakeCurator(["c01"])

    steering = for_variant(RetryVariant.darker)
    await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=1, steering=steering
    )

    assert picker.steering is steering
    assert curator.steering is steering


async def test_yonlendirmesiz_cagri_varsayilani_gonderiyor() -> None:
    """Normal üretim yolu değişmedi: `steering` verilmezse DEFAULT gidiyor."""
    picker = FakePicker(["A"])
    catalog = _catalog_for({"A": 2})
    curator = FakeCurator(["c01"])

    await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=1
    )

    assert picker.steering == DEFAULT
    assert curator.steering == DEFAULT


# --- Çapa sınırı (spec 2026-08-29) -------------------------------------------
#
# Kural istemde ZATEN vardı ama yalnızca bir cümle olarak ve ölçüm modelin onu
# tamamen yok saydığını gösterdi (25 parçanın 25'i profilden). Bu blok kuralın
# artık deterministik olarak uygulandığını sınıyor.


def _profile_with_known(names: list[str], **kw) -> TasteProfile:
    from app.services.catalog.matching import normalize

    return replace(
        _profile(**kw), known_artist_names=frozenset(normalize(n) for n in names)
    )


async def test_capa_siniri_fazla_tanidik_sanatciyi_dusuruyor(caplog) -> None:
    """Bütçe 3; pass 1 beş tanıdık döndürürse ikisi havuza hiç girmemeli.

    Bütçe AÇIKÇA veriliyor: varsayılanda çapa sınırı YOK (2026-08-29 akşamı geri
    alındı), süzgeç yalnızca `discovery` gibi bütçe veren yönlendirmelerde çalışıyor.

    Yabancı sanatçı sayısı BİLEREK bol (15): süzgeçten sonra `MIN_VIABLE_ARTISTS`
    altına düşülürse kısıt gevşiyor ve test kolu değil gevşemeyi ölçerdi.
    """
    butce = replace(DEFAULT, familiar_artists=3)
    tanidik_adlar = [f"T{i}" for i in range(1, 6)]
    yabanci = [f"Y{i}" for i in range(1, 16)]
    picker = FakePicker(tanidik_adlar + yabanci)
    catalog = _catalog_for(dict.fromkeys(tanidik_adlar + yabanci, 2))
    curator = FakeCurator(None)

    with caplog.at_level(logging.INFO):
        result = await run_llm_pipeline_v2(
            picker,
            catalog,
            curator,
            prompt="p",
            profile=_profile_with_known(tanidik_adlar),
            target=6,
            steering=butce,
        )

    sanatcilar = {i.artist_name for i in result.playlist_items}
    tanidik = {a for a in sanatcilar if a.startswith("T")}
    assert len(tanidik) <= 3
    assert result.metadata["dusen_tanidik_sanatci"] == 2
    assert result.metadata["capa_siniri_gevsedi"] is False
    assert any("çapa sınırı" in m for m in caplog.messages)


async def test_capa_siniri_yabanci_sanatcilara_dokunmuyor() -> None:
    """Profilde olmayan adlar hiç süzülmemeli: kural bir bütçe, bir yasak değil."""
    picker = FakePicker(["Y1", "Y2", "Y3", "Y4"])
    catalog = _catalog_for({f"Y{i}": 2 for i in range(1, 5)})
    curator = FakeCurator(None)

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile_with_known(["Baska"]), target=4
    )

    assert result.metadata["dusen_tanidik_sanatci"] == 0
    # Sayı değil KÜME iddiası: `MAX_PER_ARTIST=2` yüzünden 4 parça 2 sanatçıdan
    # dolabiliyor, yani "4 tekil sanatçı" beklemek kotayı ölçmek olurdu.
    assert {i.artist_name for i in result.playlist_items} <= {"Y1", "Y2", "Y3", "Y4"}


async def test_capa_siniri_havuzu_acliga_dusurecekse_gevsiyor(caplog) -> None:
    """Kota merdiveniyle aynı sözleşme: gevşeyebilir ama SESSİZCE gevşeyemez."""
    # Hepsi tanıdık: bütçe 3'e uyulursa 3 sanatçı kalır, MIN_VIABLE_ARTISTS=12'nin
    # çok altı.
    names = [f"T{i}" for i in range(1, 15)]
    picker = FakePicker(names)
    catalog = _catalog_for(dict.fromkeys(names, 2))
    curator = FakeCurator(None)

    with caplog.at_level(logging.WARNING):
        result = await run_llm_pipeline_v2(
            picker,
            catalog,
            curator,
            prompt="p",
            profile=_profile_with_known(names),
            target=10,
            steering=replace(DEFAULT, familiar_artists=3),
        )

    assert result.metadata["capa_siniri_gevsedi"] is True
    assert len(result.playlist_items) == 10
    assert any("çapa sınırı gevşedi" in m for m in caplog.messages)


async def test_kesif_varyantinda_hicbir_tanidik_sanatci_gecmiyor() -> None:
    """`discovery` bütçeyi 0 yapıyor; süzgeç de onu uygulamalı."""
    yabanci = [f"Y{i}" for i in range(1, 14)]
    picker = FakePicker(["T1", "T2", *yabanci])
    catalog = _catalog_for(dict.fromkeys(["T1", "T2", *yabanci], 2))
    curator = FakeCurator(None)

    result = await run_llm_pipeline_v2(
        picker,
        catalog,
        curator,
        prompt="p",
        profile=_profile_with_known(["T1", "T2"]),
        target=4,
        steering=for_variant(RetryVariant.discovery),
    )

    assert not {i.artist_name for i in result.playlist_items} & {"T1", "T2"}
    assert result.metadata["dusen_tanidik_sanatci"] == 2


async def test_capa_siniri_farkli_yazimi_da_yakaliyor() -> None:
    """Eşleşme `normalize` üzerinden: model adı farklı yazarsa süzgeç kaçırmamalı."""
    yabanci = [f"Y{i}" for i in range(1, 14)]
    picker = FakePicker(["BOARDS of Canada", *yabanci])
    catalog = _catalog_for(dict.fromkeys(["BOARDS of Canada", *yabanci], 2))
    curator = FakeCurator(None)

    result = await run_llm_pipeline_v2(
        picker,
        catalog,
        curator,
        prompt="p",
        profile=_profile_with_known(["Boards of Canada"]),
        target=3,
        steering=for_variant(RetryVariant.discovery),
    )

    assert "BOARDS of Canada" not in {i.artist_name for i in result.playlist_items}


# --- Alternatif sürüm işareti (spec 2026-08-29 akşamı) ------------------------
#
# Ölçüm: "Outdoor Acoustic Session", "Mahogany Session", "(Live) | Presented By
# Spotify" ard arda üç turda da listeye sızdı. Bir "yenilmezim" listesinde
# akustik oturum olmaz; küratörün bunu GÖREBİLMESİ gerekiyor.


async def test_alternatif_surum_kuratore_isaretli_gidiyor() -> None:
    picker = FakePicker(["A"])
    catalog = FakeCatalog(
        {
            "A": [
                _track("A0", "Sarki", "A", album="alb 1"),
                _track("A1", "Sarki - Outdoor Acoustic Session", "A", album="alb 2"),
                _track("A2", "Baska (Live)", "A", album="alb 3"),
            ]
        }
    )
    curator = FakeCurator([])

    await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=1
    )

    isaret = {r.title: r.alt_version for r in curator.rows}
    assert isaret["Sarki"] is False
    assert isaret["Sarki - Outdoor Acoustic Session"] is True
    assert isaret["Baska (Live)"] is True


async def test_alternatif_surum_isaret_satirinda_gorunuyor() -> None:
    """Model satırı okuyor; işaret veri modelinde kalırsa hiçbir şeye yaramaz."""
    row = CandidateRow(
        id="c01", title="Sarki - Live", artist="A", album=None,
        known_track=False, known_artist=False, alt_version=True,
    )
    assert "[alt version]" in row.as_line()


async def test_dolgu_alternatif_surumu_en_sona_itiyor() -> None:
    """Dolgu deterministik ve ruh hâlinden habersiz: stüdyo kaydı dururken
    canlı kaydı seçmemeli."""
    picker = FakePicker(["A", "B"])
    catalog = FakeCatalog(
        {
            "A": [_track("A0", "A Live Kayit (Live)", "A", album="alb 1")],
            "B": [_track("B0", "B Studyo", "B", album="alb 2")],
        }
    )
    # Kürator düştü: sıra tamamen yedeklerden geliyor.
    curator = FakeCurator(None)

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=1
    )

    assert [i.track_name for i in result.playlist_items] == ["B Studyo"]


# --- Pass 3: duruş denetimi (spec 2026-08-29 akşamı) --------------------------


class FakeAuditor:
    """`drops` = (düşen, yedek) çiftleri. `None` = denetim düştü."""

    def __init__(self, drops: list[tuple[str, str]] | None) -> None:
        self._drops = drops
        self.selected_ids: list[str] = []
        self.alternative_ids: list[str] = []
        self.called = False

    async def audit(self, prompt, plan, selected, alternatives, *, steering=DEFAULT):
        from app.services.generation.llm_audit import AuditResult, Replacement

        self.called = True
        self.selected_ids = [r.id for r in selected]
        self.alternative_ids = [r.id for r in alternatives]
        if self._drops is None:
            return AuditResult()
        return AuditResult(drops=[Replacement(drop=d, replacement=r) for d, r in self._drops])


async def test_denetim_dusen_parcayi_yedekle_degistiriyor() -> None:
    picker = FakePicker(["A", "B", "C"])
    catalog = _catalog_for({"A": 2, "B": 2, "C": 2})
    curator = FakeCurator(["c01", "c03"])
    auditor = FakeAuditor([("c01", "c05")])

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=2,
        auditor=auditor,
    )

    adlar = [i.track_name for i in result.playlist_items]
    assert "A 0" not in adlar          # düşen
    assert "C 0" in adlar              # yerine gelen
    assert result.metadata["denetim_dusen"] == 1


async def test_denetim_yedegi_ayni_yuvaya_koyuyor() -> None:
    """Küratörün kurduğu akış denetimden sağ çıkmalı: yedek listenin SONUNA
    değil, düşenin yerine giriyor (`_select`in dolgu ilkesiyle aynı)."""
    picker = FakePicker(["A", "B", "C"])
    catalog = _catalog_for({"A": 2, "B": 2, "C": 2})
    curator = FakeCurator(["c01", "c03"])
    auditor = FakeAuditor([("c01", "c05")])

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=2,
        auditor=auditor,
    )

    assert [i.track_name for i in result.playlist_items] == ["C 0", "B 0"]


async def test_denetim_secilenleri_ve_yedekleri_ayri_aliyor() -> None:
    picker = FakePicker(["A", "B"])
    catalog = _catalog_for({"A": 2, "B": 2})
    curator = FakeCurator(["c01"])
    auditor = FakeAuditor([])

    await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=1,
        auditor=auditor,
    )

    assert auditor.selected_ids == ["c01"]
    assert "c01" not in auditor.alternative_ids
    assert auditor.alternative_ids  # yedekler boş kalmamalı


async def test_denetim_dustugunde_kuratorun_secimi_korunuyor() -> None:
    """Kalite katmanı, bağımlılık değil: üçüncü çağrı düşse de üretim düşmez."""
    picker = FakePicker(["A", "B"])
    catalog = _catalog_for({"A": 2, "B": 2})
    curator = FakeCurator(["c01", "c03"])
    auditor = FakeAuditor(None)

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=2,
        auditor=auditor,
    )

    assert [i.track_name for i in result.playlist_items] == ["A 0", "B 0"]
    assert result.metadata["denetim_dusen"] == 0


async def test_kurator_dustuyse_denetim_hic_cagrilmiyor() -> None:
    """Denetlenecek bir yargı yokken üçüncü bir LLM çağrısı yapmak boşa para:
    o durumda "seçim" havuz sırasının kendisi."""
    picker = FakePicker(["A", "B"])
    catalog = _catalog_for({"A": 2, "B": 2})
    curator = FakeCurator(None)
    auditor = FakeAuditor([("c01", "c03")])

    await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=2,
        auditor=auditor,
    )

    assert auditor.called is False


async def test_denetimsiz_hat_aynen_calisiyor() -> None:
    """`auditor=None` yolu değişmedi: denetim opsiyonel bir katman."""
    picker = FakePicker(["A", "B"])
    catalog = _catalog_for({"A": 2, "B": 2})
    curator = FakeCurator(["c01", "c03"])

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=2
    )

    assert [i.track_name for i in result.playlist_items] == ["A 0", "B 0"]
    assert result.metadata["denetim_dusen"] == 0


async def test_denetimin_koydugu_parca_kotalardan_geciyor() -> None:
    """Denetim merdivenden ÖNCE koşuyor: koyduğu parça sanatçı kotasını delemez.

    Kürator A'dan bir parça seçti; denetim onu A'nın İKİNCİ parçasıyla değil,
    kotayı aşacak bir üçüncüyle değiştirmeye çalışsa bile merdiven düzeltir.
    """
    picker = FakePicker(["A", "B"])
    catalog = _catalog_for({"A": 4, "B": 4})
    curator = FakeCurator(["c01", "c02", "c03"])
    # Üç A parçası: c01,c02,c03 -> denetim c01'i c04 (yine A) ile değiştiriyor.
    auditor = FakeAuditor([("c01", "c04")])

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=3,
        auditor=auditor,
    )

    a_sayisi = sum(1 for i in result.playlist_items if i.artist_name == "A")
    assert a_sayisi <= MAX_PER_ARTIST


async def test_release_year_reaches_the_curator() -> None:
    """Yıl havuzdan küratöre taşınmalı: `release_date` Spotify aramasında zaten
    vardı, eksik olan onu aday satırına koymaktı."""
    curator = FakeCurator(["c01"])

    await run_llm_pipeline_v2(
        FakePicker(["A"]),
        FakeCatalog({"A": [_track("a1", "At Home", "A", release_date="2019-06-07")]}),
        curator,
        prompt="p",
        profile=_profile(),
        target=1,
    )

    assert curator.rows[0].year == "2019"


async def test_missing_release_date_leaves_year_empty() -> None:
    """`albums/{id}/tracks` yolundan gelen parçalarda `release_date` boş kalıyor
    (bilinen sınır). O durumda satır yılsız kalmalı, uydurulmamalı."""
    curator = FakeCurator(["c01"])

    await run_llm_pipeline_v2(
        FakePicker(["A"]),
        FakeCatalog({"A": [_track("a1", "At Home", "A")]}),
        curator,
        prompt="p",
        profile=_profile(),
        target=1,
    )

    assert curator.rows[0].year is None


async def test_malformed_release_date_is_dropped() -> None:
    """Sağlayıcı 'YYYY', 'YYYY-MM' veya 'YYYY-MM-DD' döndürüyor; bunun dışındaki
    bir şey modele olgu diye gitmemeli."""
    curator = FakeCurator(["c01"])

    await run_llm_pipeline_v2(
        FakePicker(["A"]),
        FakeCatalog({"A": [_track("a1", "At Home", "A", release_date="bilinmiyor")]}),
        curator,
        prompt="p",
        profile=_profile(),
        target=1,
    )

    assert curator.rows[0].year is None


async def test_metadata_breaks_catalog_success_down_by_tier() -> None:
    """Katalog kaybı kademeye göre ölçülmeli: çapa çözülemezse liste kullanıcıya
    olan bağını kaybeder, keşif çözülemezse listenin gövdesi zayıflar. Tek bir
    "kaçı döndü" sayacı ikisini ayırt etmiyor."""
    picker = FakePicker([])
    picker._pick = ArtistPick(
        artists=[
            PickedArtist(name="A", tier=ArtistTier.anchor),
            PickedArtist(name="B", tier=ArtistTier.anchor),
            PickedArtist(name="C", tier=ArtistTier.discovery),
        ],
        plan="yol",
        usage=LlmUsage(),
    )
    catalog = FakeCatalog(
        {
            "A": [_track("a1", "A1", "A")],
            "B": [],
            "C": [_track("c1", "C1", "C")],
        }
    )

    result = await run_llm_pipeline_v2(
        picker, catalog, FakeCurator(["c01"]), prompt="p", profile=_profile(), target=1
    )

    assert result.metadata["capa_sayisi"] == 2
    assert result.metadata["kesif_sayisi"] == 1
    assert result.metadata["capa_katalog_basarili"] == 1
    assert result.metadata["kesif_katalog_basarili"] == 1


async def test_tier_counts_reflect_the_anchor_budget_filter() -> None:
    """Sayaçlar havuza GERÇEKTEN giden listeden alınmalı: çapa süzgeci ve kaçınma
    süzgeci pass 1'in çıktısını inceltiyor, ham sayıyı loglamak kırılımı yalan
    yapardı."""
    picker = FakePicker([])
    picker._pick = ArtistPick(
        artists=[
            PickedArtist(name="Ethel Cain", tier=ArtistTier.anchor),
            PickedArtist(name="C", tier=ArtistTier.discovery),
        ],
        plan="yol",
        usage=LlmUsage(),
    )
    catalog = FakeCatalog({"C": [_track("c1", "C1", "C")]})

    result = await run_llm_pipeline_v2(
        picker,
        catalog,
        FakeCurator(["c01"]),
        prompt="p",
        profile=_profile(avoided=["Ethel Cain"]),
        target=1,
    )

    assert result.metadata["capa_sayisi"] == 0
    assert result.metadata["kesif_sayisi"] == 1


async def test_audit_verdict_counts_reach_metadata() -> None:
    """Sıfır düşme iki farklı şey demek olabiliyordu: denetim hiç koşmadı, ya da
    koştu ve her şeyi yerinde buldu. Üç sayaç ikisini ayırıyor."""
    from app.services.generation.llm_audit import AuditResult

    class _Auditor:
        async def audit(self, prompt, plan, selected, alternatives, *, steering=DEFAULT):
            return AuditResult(drops=[], strong_fit=2, acceptable=1, breaks=0)

    result = await run_llm_pipeline_v2(
        FakePicker(["A"]),
        _catalog_for({"A": 3}),
        FakeCurator(["c01", "c02", "c03"]),
        prompt="p",
        profile=_profile(),
        target=3,
        auditor=_Auditor(),
    )

    assert result.metadata["denetim_saglam"] == 2
    assert result.metadata["denetim_kabul"] == 1
    assert result.metadata["denetim_kirik"] == 0


async def test_pass0_tokenlari_da_uretimin_hanesine_yaziliyor() -> None:
    """Pass 0 uçta koşuyor, ama faturası bu üretimin (spec 2026-08-30).

    Sayılmasaydı `llm_girdi_token` pass 1-2-3'ü sayar, pass 0'ı saymazdı: ölçüm
    kendi maliyetini gizlerdi ve "pass 0 üretim başına ~%1 ekliyor" iddiası
    doğrulanamaz kalırdı.
    """
    picker = FakePicker(["A"])
    catalog = _catalog_for({"A": 2})
    curator = FakeCurator(["c01"])

    result = await run_llm_pipeline_v2(
        picker,
        catalog,
        curator,
        prompt="p",
        profile=_profile(),
        target=1,
        familiarity=FamiliarityResult(
            read=FamiliarityRead.discovery,
            usage=LlmUsage(prompt_tokens=180, completion_tokens=5),
        ),
    )

    assert result.metadata["llm_girdi_token"] == 1480  # 1000 + 300 + 180
    assert result.metadata["llm_cikti_token"] == 195  # 150 + 40 + 5
    assert result.metadata["tanidiklik"] == "discovery"


async def test_okuma_yapilmadiginda_tanidiklik_NONE() -> None:
    """`None` ile `default` farklı şeyler: ilki kablonun koşmadığını (yeniden
    üretim / anahtarsız kurulum), ikincisi koşup talep bulamadığını söylüyor."""
    picker = FakePicker(["A"])
    catalog = _catalog_for({"A": 2})
    curator = FakeCurator(["c01"])

    result = await run_llm_pipeline_v2(
        picker, catalog, curator, prompt="p", profile=_profile(), target=1
    )

    assert result.metadata["tanidiklik"] is None
