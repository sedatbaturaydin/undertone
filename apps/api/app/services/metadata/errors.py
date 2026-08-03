"""Metadata katmanının hata tipleri.

Sağlayıcıya özgü hata sınıfları yok: çağıran (worker) MusicBrainz ile Wikidata'yı ayırt
etmek zorunda değil, ikisinde de yapacağı şey aynı — işi geri kuyruğa almak.
"""

from __future__ import annotations


class MetadataError(Exception):
    """Metadata katmanının taban hatası."""


class MetadataUnavailable(MetadataError):
    """Sağlayıcıya ulaşılamadı veya beklenmeyen yanıt verdi.

    Geçici kabul edilir: iş backoff ile yeniden denenir.
    """
