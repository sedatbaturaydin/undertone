"""LLM playlist montajı: üret -> çöz -> playlist öğesi.

Sahte üretici/çözümleyici/katalog — ağa çıkılmıyor.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.catalog.models import CatalogMatchMethod, Resolution, TrackRef
from app.services.generation.llm_pipeline import run_llm_pipeline
from app.services.generation.llm_playlist import SuggestedTrack
from app.services.generation.taste_profile import build_taste_profile
from app.services.music.models import ProviderTrack


class FakeGenerator:
    def __init__(self, tracks: list[SuggestedTrack]) -> None:
        self._tracks = tracks
        self.requested_count: int | None = None

    async def generate(self, prompt, profile, *, count):
        self.requested_count = count
        return self._tracks


class FakeResolver:
    """`resolved` = çözülecek (başlık, sanatçı) kümesi; gerisi `no_match`."""

    def __init__(self, resolved: dict[tuple[str, str], str]) -> None:
        self._resolved = resolved

    async def resolve(self, refs: list[TrackRef]) -> list[Resolution]:
        out = []
        for ref in refs:
            tid = self._resolved.get((ref.track_name, ref.artist_name))
            out.append(
                Resolution(
                    ref=ref,
                    provider_track_id=tid,
                    match_method=(
                        CatalogMatchMethod.search if tid else CatalogMatchMethod.none
                    ),
                    reason=None if tid else "no_match",
                )
            )
        return out


class FakeCatalog:
    def __init__(self, tracks: dict[str, ProviderTrack]) -> None:
        self._tracks = tracks
        self.get_tracks_calls = 0

    async def get_tracks(self, provider_ids: list[str]) -> dict[str, ProviderTrack]:
        self.get_tracks_calls += 1
        return {i: self._tracks[i] for i in provider_ids if i in self._tracks}


def _provider_track(
    tid: str, name: str, artist: str, album: str = "Bir Album"
) -> ProviderTrack:
    return ProviderTrack(
        provider_id=tid,
        name=name,
        artist_names=[artist],
        # Tanıdık sanatçı ölçümü kimlikle yapılıyor (V2 spec §5); `_profile` aynı
        # kimlik şemasını yazıyor.
        artist_provider_ids=[f"a-{artist}"],
        album_name=album,
        duration_ms=200_000,
        album_image_url=f"https://i/{tid}",
    )


def _profile(known: list[tuple[str, str, str]]):
    """known = [(track_id, ad, sanatçı)] — kullanıcının dinleme geçmişi."""
    items = [
        SnapshotItem(
            rank=i,
            provider_track_id=tid,
            weight=1.0,
            item_metadata={
                "name": name,
                "artist_names": [artist],
                # `sync.py::_track_metadata` bu alanı yazıyor; tanıdık SANATÇI
                # ölçümü buna dayanıyor (V2 spec §5).
                "artist_provider_ids": [f"a-{artist}"],
            },
        )
        for i, (tid, name, artist) in enumerate(known, start=1)
    ]
    return build_taste_profile(
        [
            Snapshot(
                snapshot_type=SnapshotType.top_tracks,
                captured_at=datetime.now(UTC),
                items=items,
            )
        ]
    )


async def test_builds_items_from_catalog_truth_not_llm_text() -> None:
    """Ad/sanatçı/süre/kapak katalogtan gelir. LLM 'Bobbie' yazsa bile satırda
    sağlayıcının yazdığı 'Bobby' görünür."""
    generator = FakeGenerator([SuggestedTrack(title="Bobbie", artist="Alex G")])
    resolver = FakeResolver({("Bobbie", "Alex G"): "sp1"})
    catalog = FakeCatalog({"sp1": _provider_track("sp1", "Bobby", "Alex G")})

    result = await run_llm_pipeline(
        generator, resolver, catalog, prompt="umutlu", profile=_profile([])
    )

    item = result.playlist_items[0]
    assert item.position == 1
    assert item.track_name == "Bobby"
    assert item.album_image_url == "https://i/sp1"
    assert item.duration_ms == 200_000
    assert item.provider_track_id == "sp1"
    # Bu yolda skor yok: alan boş kalır, uydurma bir sayı yazılmaz.
    assert item.relevance_score is None


async def test_stops_at_target_even_if_more_resolve() -> None:
    suggested = [SuggestedTrack(title=f"S{i}", artist="A") for i in range(30)]
    resolved = {(f"S{i}", "A"): f"sp{i}" for i in range(30)}
    catalog = FakeCatalog({f"sp{i}": _provider_track(f"sp{i}", f"S{i}", "A") for i in range(30)})

    result = await run_llm_pipeline(
        FakeGenerator(suggested),
        FakeResolver(resolved),
        catalog,
        prompt="umutlu",
        profile=_profile([]),
        target=25,
    )

    assert len(result.playlist_items) == 25
    assert result.metadata["kisa_kaldi"] == 0
    # Tek toplu çağrı: 25 parça için 25 istek değil 1.
    assert catalog.get_tracks_calls == 1


async def test_short_list_is_reported_not_hidden() -> None:
    """2D dersi: sessizce kesilen playlist'in teşhisi zor."""
    suggested = [SuggestedTrack(title=f"S{i}", artist="A") for i in range(30)]
    resolved = {(f"S{i}", "A"): f"sp{i}" for i in range(3)}
    catalog = FakeCatalog({f"sp{i}": _provider_track(f"sp{i}", f"S{i}", "A") for i in range(3)})

    result = await run_llm_pipeline(
        FakeGenerator(suggested),
        FakeResolver(resolved),
        catalog,
        prompt="umutlu",
        profile=_profile([]),
        target=25,
    )

    assert len(result.playlist_items) == 3
    assert result.metadata["istenen"] == 30
    assert result.metadata["cozulen"] == 3
    assert result.metadata["kisa_kaldi"] == 22


async def test_counts_familiar_tracks_against_history() -> None:
    """Tanıdıklık LLM'e sorulmuyor, dinleme geçmişine karşı ölçülüyor (spec §3.3)."""
    generator = FakeGenerator(
        [
            SuggestedTrack(title="Tempest", artist="Ethel Cain"),
            SuggestedTrack(title="Bobby", artist="Alex G"),
        ]
    )
    resolver = FakeResolver({("Tempest", "Ethel Cain"): "sp1", ("Bobby", "Alex G"): "sp2"})
    catalog = FakeCatalog(
        {
            "sp1": _provider_track("sp1", "Tempest", "Ethel Cain"),
            "sp2": _provider_track("sp2", "Bobby", "Alex G"),
        }
    )

    result = await run_llm_pipeline(
        generator,
        resolver,
        catalog,
        prompt="umutlu",
        profile=_profile([("sp1", "Tempest", "Ethel Cain")]),
    )

    assert result.metadata["tanidik"] == 1
    assert result.metadata["tanidik_orani"] == 0.5


async def test_counts_familiar_artists_separately_from_familiar_tracks() -> None:
    """Tanıdık PARÇA yok ama tanıdık SANATÇI var: bilinen sanatçının bilinmeyen
    şarkısı keşif değil, komşuluk. İki oran ayrışmazsa keşfin türü sorulamaz."""
    generator = FakeGenerator([SuggestedTrack(title="Thoroughfare", artist="Ethel Cain")])
    resolver = FakeResolver({("Thoroughfare", "Ethel Cain"): "sp2"})
    catalog = FakeCatalog({"sp2": _provider_track("sp2", "Thoroughfare", "Ethel Cain")})

    result = await run_llm_pipeline(
        generator,
        resolver,
        catalog,
        prompt="umutlu",
        profile=_profile([("sp1", "Tempest", "Ethel Cain")]),
    )

    assert result.metadata["tanidik"] == 0
    assert result.metadata["tanidik_sanatci"] == 1
    assert result.metadata["tanidik_sanatci_orani"] == 1.0


async def test_isrc_match_counts_as_familiar_across_releases() -> None:
    """Aynı kaydın albüm sürümü farklı `provider_track_id` taşıyor; ISRC aynı.
    Kimliğe bakan eski ölçüm bunu 'yeni keşif' sayıyordu (V2 spec §5)."""
    item = SnapshotItem(
        rank=1,
        provider_track_id="sp1",
        weight=1.0,
        item_metadata={
            "name": "Tempest",
            "artist_names": ["Ethel Cain"],
            "artist_provider_ids": ["a-Ethel Cain"],
            "isrc": "USX1",
        },
    )
    profile = build_taste_profile(
        [
            Snapshot(
                snapshot_type=SnapshotType.top_tracks,
                captured_at=datetime.now(UTC),
                items=[item],
            )
        ]
    )
    generator = FakeGenerator([SuggestedTrack(title="Tempest", artist="Ethel Cain")])
    resolver = FakeResolver({("Tempest", "Ethel Cain"): "sp-baska"})
    catalog = FakeCatalog(
        {
            "sp-baska": ProviderTrack(
                provider_id="sp-baska",
                name="Tempest",
                artist_names=["Ethel Cain"],
                artist_provider_ids=["a-Ethel Cain"],
                album_name="Preacher's Daughter",
                isrc="USX1",
            )
        }
    )

    result = await run_llm_pipeline(
        generator, resolver, catalog, prompt="umutlu", profile=profile
    )

    assert result.metadata["tanidik"] == 1


async def test_resolved_id_missing_from_catalog_is_dropped() -> None:
    """`get_tracks` eksik anahtar döndürebilir (parça kaldırılmış). Satır düşer,
    tur çökmez."""
    generator = FakeGenerator([SuggestedTrack(title="Yok", artist="A")])
    resolver = FakeResolver({("Yok", "A"): "sp9"})

    result = await run_llm_pipeline(
        generator, resolver, FakeCatalog({}), prompt="umutlu", profile=_profile([])
    )

    assert result.playlist_items == []
    assert result.metadata["cozulen"] == 0


async def test_generator_returning_nothing_yields_empty_playlist() -> None:
    result = await run_llm_pipeline(
        FakeGenerator([]), FakeResolver({}), FakeCatalog({}), prompt="x", profile=_profile([])
    )

    assert result.playlist_items == []
    assert result.metadata["donen"] == 0


async def test_duplicate_resolution_is_deduplicated_and_frees_a_slot() -> None:
    """İki farklı LLM önerisi aynı katalog parçasına çözülebilir (spec §5): ad
    araması "Bobby" ve "Bobby - Live" için ikisi de sp1'e düşebilir. Tekrar
    listede bir kez görünmeli ve boşa gitmeyen yuva bir sonraki farklı parçaya
    gitmeli."""
    generator = FakeGenerator(
        [
            SuggestedTrack(title="Bobby", artist="Alex G"),
            SuggestedTrack(title="Bobby - Live", artist="Alex G"),
            SuggestedTrack(title="Tempest", artist="Ethel Cain"),
        ]
    )
    resolver = FakeResolver(
        {
            ("Bobby", "Alex G"): "sp1",
            ("Bobby - Live", "Alex G"): "sp1",
            ("Tempest", "Ethel Cain"): "sp2",
        }
    )
    catalog = FakeCatalog(
        {
            "sp1": _provider_track("sp1", "Bobby", "Alex G"),
            "sp2": _provider_track("sp2", "Tempest", "Ethel Cain"),
        }
    )

    result = await run_llm_pipeline(
        generator,
        resolver,
        catalog,
        prompt="umutlu",
        profile=_profile([]),
        target=2,
    )

    ids = [item.provider_track_id for item in result.playlist_items]
    assert ids == ["sp1", "sp2"]
    assert [item.position for item in result.playlist_items] == [1, 2]
    assert result.metadata["cozulen"] == 2
    assert result.metadata["kisa_kaldi"] == 0
    assert catalog.get_tracks_calls == 1


async def test_metadata_carries_timing_breakdown() -> None:
    """Gecikmenin hangi katmanda geçtiği görünmezse ölçüm turu kör (V2 spec §3).

    Toplam süre yerine kırılım: V1'in tahmini (~12 sn LLM + ~2-3 sn çözümleme)
    doğrulanmadan Faz 2'nin fan-out kararı ölçüye oturmuyor.
    """
    generator = FakeGenerator([SuggestedTrack(title="Tempest", artist="Ethel Cain")])
    resolver = FakeResolver({("Tempest", "Ethel Cain"): "sp1"})
    catalog = FakeCatalog({"sp1": _provider_track("sp1", "Tempest", "Ethel Cain")})

    result = await run_llm_pipeline(
        generator, resolver, catalog, prompt="umutlu", profile=_profile([])
    )

    for key in ("uretim_ms", "cozumleme_ms", "katalog_ms"):
        assert key in result.metadata
        value = result.metadata[key]
        assert isinstance(value, int)
        assert value >= 0


async def test_metadata_counts_unique_artists_and_albums() -> None:
    """Çeşitlilik kotaları Faz 2'de geliyor; tabanı şimdi kaydediyoruz (spec §13)."""
    generator = FakeGenerator(
        [
            SuggestedTrack(title="Tempest", artist="Ethel Cain"),
            SuggestedTrack(title="Thoroughfare", artist="Ethel Cain"),
            SuggestedTrack(title="Bobby", artist="Alex G"),
        ]
    )
    resolver = FakeResolver(
        {
            ("Tempest", "Ethel Cain"): "sp1",
            ("Thoroughfare", "Ethel Cain"): "sp2",
            ("Bobby", "Alex G"): "sp3",
        }
    )
    catalog = FakeCatalog(
        {
            "sp1": _provider_track("sp1", "Tempest", "Ethel Cain", "Preacher's Daughter"),
            "sp2": _provider_track(
                "sp2", "Thoroughfare", "Ethel Cain", "Preacher's Daughter"
            ),
            "sp3": _provider_track("sp3", "Bobby", "Alex G", "Rocket"),
        }
    )

    result = await run_llm_pipeline(
        generator, resolver, catalog, prompt="umutlu", profile=_profile([])
    )

    assert result.metadata["tekil_sanatci"] == 2
    assert result.metadata["tekil_album"] == 2


async def test_unique_album_count_ignores_missing_album_name() -> None:
    """`albums/{id}/tracks` sadeleştirilmiş nesne döndürüyor, `album_name` None
    gelebilir. O satır albüm sayısına girmemeli; 0 albüm 1 albümden farklı."""
    generator = FakeGenerator([SuggestedTrack(title="Tempest", artist="Ethel Cain")])
    resolver = FakeResolver({("Tempest", "Ethel Cain"): "sp1"})
    catalog = FakeCatalog(
        {
            "sp1": ProviderTrack(
                provider_id="sp1", name="Tempest", artist_names=["Ethel Cain"]
            )
        }
    )

    result = await run_llm_pipeline(
        generator, resolver, catalog, prompt="umutlu", profile=_profile([])
    )

    assert result.metadata["tekil_sanatci"] == 1
    assert result.metadata["tekil_album"] == 0
