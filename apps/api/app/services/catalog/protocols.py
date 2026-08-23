"""Katalog okuma ve playlist yazma arayüzleri.

`TECH_STACK §7.4` bu metotların hepsini tek `MusicProvider`'a koyuyor; burada ikiye
bölündü. Okuma ile yazmanın üç şeyi farklı: izin profili (katalog okuması kullanıcı
yazma scope'u istemiyor), hata modu (başarısız okuma yeniden denenebilir, yarım kalmış
playlist yazımı denemez) ve idempotency (`replace_tracks` tasarımı gereği idempotent,
arama değil). Tek arayüzde birleşince export'un kısıtları okumalara bulaşıyor. 2C'de
`IdentityProvider` / `GenreProvider` ayrımı aynı gerekçeyle yapıldı.
"""

from __future__ import annotations

from typing import Protocol

from app.services.catalog.models import CatalogQuery, Resolution, TrackRef
from app.services.music.models import ProviderTrack


class CatalogProvider(Protocol):
    async def get_tracks(self, provider_ids: list[str]) -> dict[str, ProviderTrack]:
        """Kimlikten parça okur. Yalnızca bulunanlar anahtar olur.

        Eksik anahtar "katalogda yok" demek: parça kaldırılmış olabilir. Hata atmıyor,
        çünkü çağıran zaten eksikliği ele almak zorunda.
        """
        ...

    async def search_tracks(
        self, query: CatalogQuery, limit: int, *, offset: int = 0
    ) -> list[ProviderTrack]:
        """Katalogda arar. Sağlayıcının verdiği sıra korunur — ilk sonuç en alakalısı.

        `offset`: sayfalama. Şubat 2026'da limit tavanı 10'a inince aday üretimi
        genre başına birden çok sayfa istemek zorunda kaldı (2026-08-15).
        """
        ...


class TrackResolving(Protocol):
    async def resolve(self, refs: list[TrackRef]) -> list[Resolution]:
        """Girdi sırasını koruyarak çözümler. Somut karşılığı `resolver.TrackResolver`;
        Protocol olarak duruyor ki çağıranlar ve testler somut sınıfa bağlanmasın."""
        ...


class PlaylistExporter(Protocol):
    async def create_playlist(self, title: str, description: str, *, public: bool) -> str:
        """Playlist açar ve sağlayıcı kimliğini döndürür.

        Sahip kimliği parametre değil: sağlayıcı bunu access token'dan çıkarıyor. Apple
        Music eklendiğinde de aynı olacak — "kimin adına" sorusunun cevabı her zaman
        token.
        """
        ...

    async def replace_tracks(self, playlist_id: str, provider_track_ids: list[str]) -> None:
        """Playlist içeriğini verilen listeyle değiştirir.

        İdempotent: aynı listeyle iki kez çağırmak kopya oluşturmuyor. Sağlayıcının
        çağrı başına parça sınırı varsa partileme implementasyonun içinde kalır.
        """
        ...
