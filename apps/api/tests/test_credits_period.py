"""Dönem mantığı: kredi yenilemesinin ay sınırı."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

from app.services.credits.period import ISTANBUL, next_refresh_at, period_key


def test_period_key_uses_istanbul_not_utc() -> None:
    # 31 Ağustos 22:00 UTC = 1 Eylül 01:00 İstanbul. Kullanıcı "ayın 1'i" derken
    # kendi takvimini kastediyor; UTC sınırı yenilemeyi ayın son günü 21:00'de yapardı.
    moment = datetime(2026, 8, 31, 22, 0, tzinfo=UTC)
    assert period_key(moment) == "2026-09"


def test_period_key_before_local_midnight_stays_in_old_period() -> None:
    moment = datetime(2026, 8, 31, 20, 59, tzinfo=UTC)  # 23:59 İstanbul
    assert period_key(moment) == "2026-08"


def test_period_key_pads_single_digit_month() -> None:
    assert period_key(datetime(2026, 1, 5, 12, 0, tzinfo=ISTANBUL)) == "2026-01"


def test_next_refresh_at_is_first_of_next_month_local_midnight() -> None:
    moment = datetime(2026, 8, 24, 15, 30, tzinfo=ISTANBUL)
    assert next_refresh_at(moment) == datetime(2026, 9, 1, 0, 0, tzinfo=ISTANBUL)


def test_next_refresh_at_rolls_over_year() -> None:
    moment = datetime(2026, 12, 15, 9, 0, tzinfo=ISTANBUL)
    assert next_refresh_at(moment) == datetime(2027, 1, 1, 0, 0, tzinfo=ISTANBUL)


def test_next_refresh_at_converts_from_utc_to_local() -> None:
    # UTC 31 Ağustos 22:00 = 1 Eylül 01:00 İstanbul. Sonraki yenileme 1 Ekim gece yarısı.
    # Eğer astimezone silinirse bu test başarısız olur (regresyon yakayıcı).
    moment = datetime(2026, 8, 31, 22, 0, tzinfo=UTC)
    assert next_refresh_at(moment) == datetime(2026, 10, 1, 0, 0, tzinfo=ISTANBUL)


def test_offset_is_fixed_utc_plus_three() -> None:
    # tzdata'ya bağımlı olmadığımızın testi: Türkiye 2016'dan beri kalıcı UTC+3.
    assert ISTANBUL.utcoffset(None) == timedelta(hours=3)
    assert ISTANBUL == timezone(timedelta(hours=3))
