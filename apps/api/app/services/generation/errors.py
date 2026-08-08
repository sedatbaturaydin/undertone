"""Üretim hattının alan hataları.

Servis katmanı `HTTPException` fırlatmaz; endpoint bunları duruma çevirir
(`app/services/spotify/errors.py` ile aynı ilke).

Spotify bağlantısı ve yeniden yetkilendirme için ayrı tip **tanımlanmadı**:
`SpotifyNotConnected` ve `SpotifyReauthRequired` zaten var ve `generations.py` onları
doğrudan yakalayacak. İkinci bir hiyerarşi kurmak aynı durumu iki adla anlatırdı.
"""

from __future__ import annotations


class GenerationError(Exception):
    """Üretim hattı hatalarının ortak atası."""


class NoListeningData(GenerationError):
    """Kullanıcının hiç dinleme snapshot'ı yok; önce senkron gerekiyor. → 409"""
