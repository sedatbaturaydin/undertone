"""Kredi sistemi şemaları."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel


class Bucket(StrEnum):
    free = "free"
    paid = "paid"


class LedgerKind(StrEnum):
    welcome = "welcome"
    monthly = "monthly"
    expire = "expire"
    grant = "grant"
    purchase = "purchase"
    spend = "spend"
    # delta=0. Tuhaf görünüyor ama ledger bir denetim kaydı ve "bu harcama
    # kesinleşti" bir denetim olayı. Bayat rezervasyonu bunsuz ayırt etmek
    # için üretim satırının varlığına bakmak gerekirdi ve o bir istismar açıyor
    # (11 dk sonra playlist'i sil, iade kazan).
    settle = "settle"
    refund = "refund"


class CreditBalance(BaseModel):
    free_balance: int
    paid_balance: int
    total: int
    next_refresh_at: datetime
