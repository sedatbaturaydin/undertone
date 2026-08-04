"""Katalog ve export katmanının sağlayıcıdan bağımsız hataları."""

from __future__ import annotations


class TargetPlaylistMissing(Exception):
    """Sağlayıcıdaki hedef playlist yok; büyük olasılıkla kullanıcı silmiş.

    `SpotifyNotFound`'ın nötr karşılığı. Orkestrasyon (`services/playlists/export.py`)
    Spotify'ı bilmemeli, o yüzden adaptör kendi hatasını sınırda buna çeviriyor —
    `SpotifyUnavailable`'ın endpoint'te 502'ye çevrilmesiyle aynı ilke.
    """
