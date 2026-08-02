"""Dinleme senkronu hataları."""

from __future__ import annotations


class ListeningSyncFailed(RuntimeError):
    """Yedi çağrının hiçbiri başarılı olmadı; yazılacak veri yok. → 502"""
