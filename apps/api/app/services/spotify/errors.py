"""Spotify servis katmanı hataları.

Servis katmanı HTTPException fırlatmaz: endpoint'ler bu tipleri kendi durum koduna
çevirir. Böylece servisler FastAPI'den bağımsız kalır ve doğrudan unit test edilebilir
(docs/TECH_STACK.md §5.3'ün öneri motoru için koyduğu ilkenin aynısı).
"""

from __future__ import annotations


class SpotifyError(Exception):
    """Tüm Spotify servis hatalarının ortak atası."""


class SpotifyAuthError(SpotifyError):
    """Authorization code geçersiz, kullanılmış ya da redirect_uri eşleşmiyor. → 400"""


class SpotifyReauthRequired(SpotifyError):
    """Refresh token reddedildi; kullanıcı yeniden yetkilendirmeli. → 409"""


class SpotifyUnavailable(SpotifyError):
    """Spotify 5xx döndü, zaman aşımına uğradı veya rate limit'te ısrar etti. → 502"""


class SpotifyNotConnected(SpotifyError):
    """Kullanıcının aktif Spotify bağlantısı yok. → 409"""


class SpotifyNotFound(SpotifyError):
    """İstenen Spotify kaynağı yok. → çağıran karar verir.

    Ayrı tip olması export için gerekli: kullanıcı playlist'i Spotify'da silmişse
    içeriği değiştirmek 404 veriyor ve doğru tepki hata değil, yenisini açmak.
    """
