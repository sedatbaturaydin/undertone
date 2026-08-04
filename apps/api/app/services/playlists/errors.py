"""Playlist export hataları.

Servis katmanı `HTTPException` fırlatmaz; endpoint bu tipleri durum koduna çevirir
(`app/services/spotify/errors.py` ile aynı ilke).
"""

from __future__ import annotations


class PlaylistNotFound(Exception):
    """Playlist yok ya da başka kullanıcının. → 404

    İkisi ayrılmıyor: başkasının playlist'i için 403 döndürmek varlığını sızdırır.
    """


class NoTracksResolved(Exception):
    """Hiçbir parça katalogda bulunamadı. → 422

    Bu durumda Spotify'da playlist **açılmıyor**: kullanıcının hesabında boş bir
    playlist bırakmak, hata döndürmekten daha kötü.
    """
