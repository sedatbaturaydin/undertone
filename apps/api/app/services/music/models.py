"""Sağlayıcıdan bağımsız müzik modelleri.

Spotify, ileride Apple Music ve öneri motoru bu tiplerle konuşur; sağlayıcıya özgü
yanıt şekilleri bu sınırın ötesine geçmez (docs/TECH_STACK.md §5.4, §15.23).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


class TimeRange(StrEnum):
    """Top items zaman aralıkları.

    Değerler Spotify'ın kullandığı adlarla aynı; nötr bir isimlendirme uydurup
    her sınırda çevirmek, kazandırdığından fazla gürültü çıkarırdı.
    """

    short_term = "short_term"
    medium_term = "medium_term"
    long_term = "long_term"


@dataclass(frozen=True)
class ProviderArtist:
    provider_id: str
    name: str
    genres: list[str] = field(default_factory=list)
    popularity: int | None = None
    image_url: str | None = None


@dataclass(frozen=True)
class ProviderTrack:
    provider_id: str
    name: str
    artist_names: list[str] = field(default_factory=list)
    artist_provider_ids: list[str] = field(default_factory=list)
    album_name: str | None = None
    # 2C'nin kimlik eşleştirmesi buna dayanıyor: ISRC varsa MusicBrainz'e hiç gitmeden
    # eşleşme yapılabiliyor (docs/DESIGN_NOTES.md §2.2).
    isrc: str | None = None
    duration_ms: int | None = None
    popularity: int | None = None
    # 4B parça düzeyi semantiği bu üçünü kullanıyor. `albums/{id}/tracks`
    # sadeleştirilmiş nesne döndürdüğü için albüm alanları orada boş kalır ve
    # çağıran (`get_album_tracks`) albüm bağlamını dışarıdan doldurur.
    album_type: str | None = None
    # Spotify 'YYYY', 'YYYY-MM' veya 'YYYY-MM-DD' döndürüyor; parse edilmiyor çünkü
    # tüketicisi yok (PromptIntent'te era alanı yok, spec §1.1).
    release_date: str | None = None
    # Liste satırındaki kapak. `albums/{id}/tracks` sadeleştirilmiş nesne
    # döndürdüğü için o yoldan gelen parçalarda None kalır (kabul edilen sınır,
    # spec §6).
    album_image_url: str | None = None
    explicit: bool = False


@dataclass(frozen=True)
class PlayEvent:
    track: ProviderTrack
    played_at: datetime


@dataclass(frozen=True)
class ProviderAlbum:
    """Sanatçı kataloğundaki bir albüm.

    `albums/{id}/tracks` yanıtı albüm bilgisi taşımıyor; parçalara albüm bağlamını
    bu nesneden veriyoruz.
    """

    provider_id: str
    name: str
    album_type: str | None = None
    release_date: str | None = None
