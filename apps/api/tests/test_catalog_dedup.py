"""Sürüm tekilleştirmesi: nötr sürümler tek adaya iner, semantik sürümler ayrı kalır.

`candidates.py`'de doğdu, V2'nin katalog havuzu da kullanıyor; ortak modülün kendi
testi burada (eski motorun testleri davranışı dolaylı örtüyordu).
"""

from __future__ import annotations

from app.services.catalog.dedup import dedup_by_version, dedup_key, version_rank
from app.services.music.models import ProviderTrack


def _track(
    pid: str, name: str, *, album_type: str | None = "album", album: str = "A"
) -> ProviderTrack:
    return ProviderTrack(
        provider_id=pid,
        name=name,
        artist_names=["Radiohead"],
        album_name=album,
        album_type=album_type,
    )


def test_album_version_beats_single_and_compilation() -> None:
    assert version_rank("album") < version_rank("single") < version_rank("compilation")
    assert version_rank(None) > version_rank("compilation")


def test_remaster_collapses_into_one_candidate() -> None:
    """Remaster nötr bir ek: aynı kayıt, listede iki kez görünmemeli."""
    tracks = [
        _track("t1", "Creep - 2008 Remaster", album_type="compilation"),
        _track("t2", "Creep", album_type="album"),
    ]

    result = dedup_by_version(tracks)

    assert [t.provider_id for t in result] == ["t2"]


def test_live_version_stays_a_separate_candidate() -> None:
    """`Live` semantik bir sürüm: farklı bir kayıt, farklı bir dinleme deneyimi."""
    tracks = [_track("t1", "Creep"), _track("t2", "Creep (Live)")]

    result = dedup_by_version(tracks)

    assert {t.provider_id for t in result} == {"t1", "t2"}


def test_acoustic_version_stays_separate() -> None:
    tracks = [_track("t1", "Brazil"), _track("t2", "Brazil - Acoustic")]

    assert len(dedup_by_version(tracks)) == 2


def test_dedup_is_deterministic_regardless_of_input_order() -> None:
    """Kazanan `(rütbe, provider_track_id)` ile seçiliyor; girdi sırası sonucu
    değiştirmemeli, yoksa aynı üretim iki farklı liste verir."""
    a = _track("t2", "Creep", album_type="album")
    b = _track("t1", "Creep - Remastered", album_type="album")

    forward = dedup_by_version([a, b])
    backward = dedup_by_version([b, a])

    assert [t.provider_id for t in forward] == [t.provider_id for t in backward] == ["t1"]


def test_same_title_different_artist_is_not_deduped() -> None:
    mine = _track("t1", "Tempest")
    theirs = ProviderTrack(
        provider_id="t2", name="Tempest", artist_names=["Ethel Cain"], album_type="album"
    )

    assert len(dedup_by_version([mine, theirs])) == 2


def test_dedup_key_ignores_missing_artist() -> None:
    """Sanatçısız parça (sadeleştirilmiş nesne) çökmemeli."""
    bare = ProviderTrack(provider_id="t1", name="Creep")

    assert dedup_key(bare)[0]
    assert dedup_by_version([bare]) == [bare]


def test_empty_input() -> None:
    assert dedup_by_version([]) == []
