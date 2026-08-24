"""Kredi döneminin ay sınırı.

Saf modül: repo, transaction ve I/O yok. Dönem mantığı tek başına test edilebilmeli,
yoksa her dönem testi bir repo ve bir transaction kurmak zorunda kalır.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

# Sabit UTC+03 — `zoneinfo.ZoneInfo("Europe/Istanbul")` DEĞİL.
#
# İki gerekçe: (1) Windows'ta zoneinfo `tzdata` paketini istiyor, repoda yok ve
# yeni bağımlılık eklemek kullanıcı onayına tabi; (2) Türkiye 2016'da yaz saati
# uygulamasını kaldırdı, kalıcı UTC+3 — sabit offset doğru sonucu veriyor.
# Bu değişirse burası kırılır ve testi (`test_offset_is_fixed_utc_plus_three`)
# haber verir.
ISTANBUL = timezone(timedelta(hours=3))


def period_key(moment: datetime) -> str:
    """Kredi dönemi anahtarı: `'2026-08'`, İstanbul takvimine göre."""
    local = moment.astimezone(ISTANBUL)
    return f"{local.year:04d}-{local.month:02d}"


def next_refresh_at(moment: datetime) -> datetime:
    """Gelecek dönemin başladığı an: ayın 1'i, İstanbul gece yarısı."""
    local = moment.astimezone(ISTANBUL)
    year = local.year + 1 if local.month == 12 else local.year
    month = 1 if local.month == 12 else local.month + 1
    return datetime(year, month, 1, tzinfo=ISTANBUL)
