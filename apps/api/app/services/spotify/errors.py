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


class SpotifyQuotaExceeded(SpotifyUnavailable):
    """429 gövdesinde `reason: QUOTA_EXCEEDED`: dev-mode uç kotası tükendi.

    Rate limit'ten farklı (canlı gözlem 2026-08-15/16): Retry-After ile geçmiyor,
    saatler sürüyor ve her yeniden deneme kotayı tazeliyor. Çağıran, aynı üretimdeki
    kalan çağrıları İPTAL etmeli — denemeye devam etmek kuyuyu derinleştirir.
    """


class SpotifyForbidden(SpotifyUnavailable):
    """Spotify isteği 403 ile reddetti: kalıcı bir erişim sorunu, tekrar denemek boşuna.

    2D canlı denemesinin dersi: Şubat 2026'da kaldırılan uçlar 403 veriyor ve bu
    `SpotifyUnavailable`'a düşünce kullanıcıya "sonra tekrar dene" deniyordu — yanlış.
    `SpotifyUnavailable`'dan türemesi kasıtlı: özel olarak ele almayan her çağıran onu
    yine geçici hata gibi 502'ye düşürür (güvenli varsayılan), ele almak isteyen ise
    önce bunu yakalar. → 403
    """


class SpotifyNotConnected(SpotifyError):
    """Kullanıcının aktif Spotify bağlantısı yok. → 409"""


class SpotifyNotFound(SpotifyError):
    """İstenen Spotify kaynağı yok. → çağıran karar verir.

    Ayrı tip olması export için gerekli: kullanıcı playlist'i Spotify'da silmişse
    içeriği değiştirmek 404 veriyor ve doğru tepki hata değil, yenisini açmak.
    """
