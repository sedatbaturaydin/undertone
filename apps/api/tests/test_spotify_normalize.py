"""`to_track`'in albüm ve explicit alanlarını okuduğunun testi.

4B parça düzeyi semantiği bu üç alana dayanıyor; Faz 2'de okunmuyorlardı.
"""

from __future__ import annotations

from app.services.spotify.normalize import to_track


def test_to_track_reads_album_fields() -> None:
    item = {
        "id": "t1",
        "name": "Motion Sickness - Acoustic",
        "explicit": True,
        "artists": [{"id": "a1", "name": "Phoebe Bridgers"}],
        "album": {
            "name": "Stranger in the Alps",
            "album_type": "album",
            "release_date": "2017-09-22",
        },
        "external_ids": {"isrc": "USA2P1745501"},
        "duration_ms": 240000,
    }

    track = to_track(item)

    assert track.album_name == "Stranger in the Alps"
    assert track.album_type == "album"
    assert track.release_date == "2017-09-22"
    assert track.explicit is True


def test_to_track_without_album_leaves_fields_none() -> None:
    """`albums/{id}/tracks` sadeleştirilmiş nesne döndürüyor: `album` anahtarı yok."""
    item = {
        "id": "t2",
        "name": "Funeral",
        "artists": [{"id": "a1", "name": "Phoebe Bridgers"}],
        "duration_ms": 200000,
    }

    track = to_track(item)

    assert track.album_name is None
    assert track.album_type is None
    assert track.release_date is None
    assert track.explicit is False
