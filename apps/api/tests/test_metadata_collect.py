"""Dinleme snapshot'larından sanatçı çıkarma ve zevk profili hesabı.

Saf fonksiyonlar; snapshot şekli değiştiğinde ilk burası kırılsın diye ayrı test
dosyasında.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.metadata.collect import collect_artist_refs, taste_tags
from app.services.metadata.models import Tag, TagSource
from app.services.music.models import TimeRange


def artists_snapshot(*items: SnapshotItem) -> Snapshot:
    return Snapshot(
        snapshot_type=SnapshotType.top_artists,
        time_range=TimeRange.medium_term,
        captured_at=datetime.now(UTC),
        items=list(items),
    )


def tracks_snapshot(*items: SnapshotItem, recently_played: bool = False) -> Snapshot:
    return Snapshot(
        snapshot_type=(
            SnapshotType.recently_played if recently_played else SnapshotType.top_tracks
        ),
        time_range=None if recently_played else TimeRange.short_term,
        captured_at=datetime.now(UTC),
        items=list(items),
    )


def artist_item(
    rank: int, provider_artist_id: str, name: str, genres: list[str] | None = None
) -> SnapshotItem:
    return SnapshotItem(
        rank=rank,
        provider_artist_id=provider_artist_id,
        weight=1.0 - (rank - 1) / 10,
        item_metadata={"name": name, "genres": genres or []},
    )


def track_item(rank: int, artist_ids: list[str], artist_names: list[str]) -> SnapshotItem:
    return SnapshotItem(
        rank=rank,
        provider_track_id=f"tr-{rank}",
        weight=1.0,
        item_metadata={
            "name": f"Şarkı {rank}",
            "artist_provider_ids": artist_ids,
            "artist_names": artist_names,
        },
    )


# --- Sanatçı çıkarma --------------------------------------------------------------


def test_collects_artists_from_top_artists_with_genres() -> None:
    snapshot = artists_snapshot(artist_item(1, "sp-1", "Radiohead", ["art rock"]))

    refs = collect_artist_refs([snapshot], "spotify")

    assert len(refs) == 1
    assert refs[0].provider_artist_id == "sp-1"
    assert refs[0].name == "Radiohead"
    assert refs[0].provider_genres == ["art rock"]


def test_collects_artists_from_top_tracks() -> None:
    snapshot = tracks_snapshot(track_item(1, ["sp-2"], ["Duman"]))

    refs = collect_artist_refs([snapshot], "spotify")

    assert [(r.provider_artist_id, r.name) for r in refs] == [("sp-2", "Duman")]
    # Parça nesnesi genre taşımıyor; çapraz kontrol bu sanatçıda devre dışı kalır.
    assert refs[0].provider_genres == []


def test_collects_artists_from_recently_played() -> None:
    """2B'nin ISRC boşluğu 2C'yi etkilemiyor: bu uç sanatçı kimliğini veriyor."""
    snapshot = tracks_snapshot(track_item(1, ["sp-3"], ["Ezhel"]), recently_played=True)

    refs = collect_artist_refs([snapshot], "spotify")

    assert [r.provider_artist_id for r in refs] == ["sp-3"]


def test_collects_every_artist_of_a_track() -> None:
    snapshot = tracks_snapshot(track_item(1, ["sp-1", "sp-2"], ["A", "B"]))

    refs = collect_artist_refs([snapshot], "spotify")

    assert {r.provider_artist_id for r in refs} == {"sp-1", "sp-2"}
    assert {r.name for r in refs} == {"A", "B"}


def test_deduplicates_across_snapshots() -> None:
    refs = collect_artist_refs(
        [
            artists_snapshot(artist_item(1, "sp-1", "Radiohead", ["art rock"])),
            tracks_snapshot(track_item(1, ["sp-1"], ["Radiohead"])),
        ],
        "spotify",
    )

    assert len(refs) == 1


def test_genre_carrying_entry_wins_on_duplicate() -> None:
    """Aynı sanatçı hem parçadan hem top_artists'ten gelirse genre'lı olan tutulmalı.

    Aksi halde çapraz kontrol sırf sıralamaya bağlı olarak kaybolurdu.
    """
    refs = collect_artist_refs(
        [
            tracks_snapshot(track_item(1, ["sp-1"], ["Radiohead"])),
            artists_snapshot(artist_item(1, "sp-1", "Radiohead", ["art rock"])),
        ],
        "spotify",
    )

    assert refs[0].provider_genres == ["art rock"]


def test_skips_items_without_artist_id() -> None:
    snapshot = tracks_snapshot(track_item(1, [], ["Adı Var Kimliği Yok"]))

    assert collect_artist_refs([snapshot], "spotify") == []


def test_skips_artists_without_a_name() -> None:
    """Ad olmadan MusicBrainz'de arama yapılamaz; iş oluşturmanın anlamı yok."""
    snapshot = artists_snapshot(
        SnapshotItem(rank=1, provider_artist_id="sp-1", weight=1.0, item_metadata={})
    )

    assert collect_artist_refs([snapshot], "spotify") == []


def test_handles_mismatched_id_and_name_lengths() -> None:
    """Sağlayıcı listeleri farklı uzunlukta gelirse kimlik/ad eşleşmesi kaymamalı."""
    item = SnapshotItem(
        rank=1,
        provider_track_id="tr-1",
        weight=1.0,
        item_metadata={"artist_provider_ids": ["sp-1", "sp-2"], "artist_names": ["Tek Ad"]},
    )

    refs = collect_artist_refs([tracks_snapshot(item)], "spotify")

    assert [(r.provider_artist_id, r.name) for r in refs] == [("sp-1", "Tek Ad")]


def test_empty_input() -> None:
    assert collect_artist_refs([], "spotify") == []


def test_none_snapshots_are_ignored() -> None:
    assert collect_artist_refs([None], "spotify") == []


# --- Zevk profili -----------------------------------------------------------------


def test_taste_tags_are_weighted_by_rank() -> None:
    snapshot = artists_snapshot(
        artist_item(1, "sp-1", "A"),
        artist_item(2, "sp-2", "B"),
    )
    tags = {
        "sp-1": [Tag("indie_rock", 1.0, TagSource.wikidata)],
        "sp-2": [Tag("jazz", 1.0, TagSource.wikidata)],
    }

    result = taste_tags(snapshot, tags, limit=8)

    # En üst sıradaki sanatçının etiketi 1.0'a normalize ediliyor.
    assert result[0].value == "indie_rock"
    assert result[0].weight == 1.0
    assert result[1].value == "jazz"
    assert 0.0 < result[1].weight < 1.0


def test_taste_tags_accumulate_across_artists() -> None:
    snapshot = artists_snapshot(
        artist_item(1, "sp-1", "A"),
        artist_item(2, "sp-2", "B"),
        artist_item(3, "sp-3", "C"),
    )
    shared = [Tag("slowcore", 1.0, TagSource.wikidata)]
    tags = {
        "sp-1": [Tag("jazz", 1.0, TagSource.wikidata)],
        "sp-2": shared,
        "sp-3": shared,
    }

    result = taste_tags(snapshot, tags, limit=8)

    # İki sanatçıdan gelen etiket, tek sanatçıdan gelen daha üst sıralıyı geçebiliyor.
    assert result[0].value == "slowcore"


def test_taste_tags_are_normalized_to_one() -> None:
    snapshot = artists_snapshot(artist_item(1, "sp-1", "A"))
    tags = {"sp-1": [Tag("jazz", 0.3, TagSource.wikidata)]}

    result = taste_tags(snapshot, tags, limit=8)

    assert result[0].weight == 1.0


def test_taste_tags_respect_the_limit() -> None:
    snapshot = artists_snapshot(artist_item(1, "sp-1", "A"))
    tags = {
        "sp-1": [Tag(f"tag{i}", 1.0 - i / 20, TagSource.wikidata) for i in range(12)]
    }

    result = taste_tags(snapshot, tags, limit=8)

    assert len(result) == 8


def test_taste_tags_ignore_unenriched_artists() -> None:
    snapshot = artists_snapshot(artist_item(1, "sp-1", "A"), artist_item(2, "sp-2", "B"))

    result = taste_tags(snapshot, {"sp-2": [Tag("jazz", 1.0, TagSource.wikidata)]}, limit=8)

    assert [t.value for t in result] == ["jazz"]


def test_taste_tags_without_snapshot() -> None:
    assert taste_tags(None, {}, limit=8) == []


def test_taste_tags_without_any_enrichment() -> None:
    snapshot = artists_snapshot(artist_item(1, "sp-1", "A"))

    assert taste_tags(snapshot, {}, limit=8) == []
