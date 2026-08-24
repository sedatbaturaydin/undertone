"""SQL fixture'larının yıkıcı adımını koruyan bekçinin testleri.

`tests/conftest.py::_migrated_database` `alembic downgrade base` çalıştırıyor ve
`tests/sql/test_credits_concurrency.py` `users`'ı TRUNCATE ediyor. Bu projeden
erişilebilen tek Postgres geliştirme veritabanı: bekçi tek bir ortam değişkeni
uzaklıktaki "bütün geliştirme verisini sil" kazasını reddediyor. Bekçinin kendisi
test edilmezse sessizce etkisiz hâle gelebilir (ör. bir refactor'da erken çıkış
kaybolur) ve o zaman koruma yalnızca kâğıt üzerinde kalır.

Bekçi ÇAĞRILIYOR ama fixture'ın kendisi burada hiç koşmuyor: hiçbir test
veritabanına bağlanmıyor, migration çalıştırmıyor.
"""

from __future__ import annotations

import pytest

from tests.conftest import _refuse_destructive_database

DEV_URL = "postgresql+asyncpg://undertone:parola@localhost:5432/undertone"


def test_refuses_when_test_url_points_at_the_development_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sürücü öneki ve kimlik bilgileri FARKLI olsa bile aynı veritabanı reddedilir:
    karşılaştırma ham string üzerinde değil, (host, port, db adı) üzerinde."""
    monkeypatch.setenv("DATABASE_URL", DEV_URL)

    with pytest.raises(pytest.fail.Exception) as excinfo:
        _refuse_destructive_database("postgresql://baska_kullanici@localhost:5432/undertone")

    assert "DATABASE_URL" in str(excinfo.value)


def test_refuses_when_database_name_carries_no_test_marker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """İkinci kural, birincisinin körlüğünü kapatıyor: `DATABASE_URL` env'de hiç
    tanımlı olmayabilir (`.env`den okunuyor), o zaman kıyaslanacak bir şey kalmaz."""
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(pytest.fail.Exception) as excinfo:
        _refuse_destructive_database("postgresql+asyncpg://u:p@localhost:5432/undertone_prod")

    assert "undertone_prod" in str(excinfo.value)


def test_allows_a_separate_database_named_test(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", DEV_URL)

    _refuse_destructive_database("postgresql+asyncpg://u:p@localhost:5432/undertone_test")
