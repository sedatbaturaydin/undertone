"""Metadata sağlayıcı arayüzleri.

`TECH_STACK §7.4` tek bir `MetadataProvider` gösteriyor; burada iki Protocol'e bölündü.
Gerekçe: kimlik çözümü ve etiket çekimi farklı servislere, farklı rate limit'lere
(MusicBrainz 1 istek/sn, Wikidata batch) ve farklı hata modlarına sahip. Tek arayüzde
birleştirmek MusicBrainz'i Wikidata'nın yavaşlığına bağlardı.

Dokümandaki `enrich_track` ve `get_similar_artists` yok: parça düzeyi enrichment kapsam
dışı, benzerlik ise dış sağlayıcıdan değil kendi co-occurrence grafiğimizden gelecek
(spec §2 kasıtlı sapmalar).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from app.services.metadata.models import ResolvedArtist

if TYPE_CHECKING:
    from app.services.metadata.wikidata import SpotifyLookupResult


class IdentityProvider(Protocol):
    async def resolve_artist(self, name: str) -> ResolvedArtist:
        """Sanatçı adını kanonik kimliğe çevirir.

        Eşleşme bulunamazsa hata atmaz: `mbid=None` ve `MatchMethod.none` döner, çünkü
        "bulunamadı" saklanmaya değer bir sonuç (negatif cache).
        """
        ...


class GenreProvider(Protocol):
    async def get_genres(self, mbids: list[str]) -> dict[str, list[str]]:
        """MBID'lerin ham genre etiketlerini döndürür.

        Yalnızca veri bulunan MBID'ler anahtar olarak yer alır; eksik anahtar "genre
        yok" demektir.
        """
        ...


class SpotifyLookupProvider(Protocol):
    """Spotify artist ID'sinden Wikidata öğesine (spec 2026-08-15 §4.1)."""

    async def lookup(self, spotify_ids: list[str]) -> dict[str, SpotifyLookupResult]: ...
