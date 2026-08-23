"""LLM katmanının iç hataları. Protocol sınırının dışına çıkmazlar:
`interpret` bunları yakalayıp fallback intent'e çevirir."""

from __future__ import annotations


class LLMResponseInvalid(Exception):
    """Yanıt JSON'u şemaya uydurulamıyor; kurtarma yok, fallback var."""


class PlaylistGenerationFailed(Exception):
    """Playlist üretilemedi. `LLMResponseInvalid`'den farkı: burada fallback YOK.

    Yorumlayıcı hatada fallback intent'e, betimleyici boş listeye düşer — ikisinin
    de anlamlı bir düşüş yolu var. Playlist üretiminde yok: boş playlist kullanıcı
    için sessiz başarısızlıktır, bu yüzden hata Protocol sınırının dışına çıkar.
    """
