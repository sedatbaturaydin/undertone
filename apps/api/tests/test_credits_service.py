"""CreditService davranış testleri (spec §4, §5, §7).

`asyncio_mode = "auto"` (pyproject.toml) sayesinde `@pytest.mark.asyncio` işareti
gerekmiyor -- bu depodaki hiçbir test dosyası onu kullanmıyor (bkz.
tests/test_credits_repository.py). Her testte YENİ bir `InMemoryCreditRepository`
kuruluyor, paylaşılmıyor: `asyncio.Lock` ilk kullanıldığı event loop'a bağlanır.
"""

from __future__ import annotations

from datetime import UTC, datetime, tzinfo

import pytest

import app.repositories.memory as memory_module
from app.repositories.memory import InMemoryCreditRepository
from app.schemas.credits import Bucket
from app.services.credits.service import CreditService, InsufficientCredits

USER = "11111111-1111-1111-1111-111111111111"


def make_service(
    monkeypatch: pytest.MonkeyPatch, repo: InMemoryCreditRepository, moment: datetime
) -> tuple[CreditService, dict[str, datetime]]:
    """Servisi ve saatini birlikte döner; depo modülünün saatini de aynı sahte saate bağlar.

    Saat sözlük üzerinden enjekte ediliyor ki test dönemi ileri sarabilsin;
    `datetime.now()` servis içinden çağrılsaydı dönem dönümü testi ayın son
    gününü beklemek zorunda kalırdı.

    İkinci patch olmadan bu yetmiyor: `InMemoryCreditRepository.insert_entry`
    ledger satırının zamanını GERÇEK duvar saatinden alıyor (`app/repositories/
    memory.py:660`, `datetime.now(UTC)`) -- servise enjekte edilen sahte saatten
    tamamen bağımsız bir kaynak. Prod'da ikisi de gerçek saat olduğundan bu hiç
    sorun çıkarmaz, ama burada saati günler/aylar ileri sarıyoruz: patch'lenmezse
    bayat rezervasyon tespiti (`stale_spends`) küçük sıçramalarda testin çalıştığı
    GERÇEK saatin gün içindeki anına göre rastgele davranır, büyük sıçramalarda
    (dönem testleri) ise her zaman yanlış tetiklenir -- çünkü gerçek satır zamanı
    yeni sahte döneme göre her zaman "aylar önce" kalır. Depo modülündeki
    `datetime` adını da aynı enjekte edilen saate bağlayan bir alt sınıfla
    değiştirmek, tüm çağrı zincirinin TEK bir zaman kaynağı kullanmasını sağlıyor.
    Bu, `app/repositories/memory.py`'ye DOKUNMUYOR -- yalnızca bu test dosyasının
    kendi import ettiği modül nesnesindeki adı değiştiriyor.
    """
    clock = {"now": moment}

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> datetime:
            current = clock["now"]
            return current if tz is None else current.astimezone(tz)

    monkeypatch.setattr(memory_module, "datetime", FrozenDateTime)

    service = CreditService(
        repo, welcome_amount=15, monthly_amount=10, now=lambda: clock["now"]
    )
    return service, clock


async def test_first_touch_grants_welcome_package(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = InMemoryCreditRepository()
    service, _ = make_service(monkeypatch, repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))

    balance = await service.balance(USER)

    # Hoş geldin `paid` kovasına gidiyor: bitmemeli.
    assert balance.paid_balance == 15
    assert balance.free_balance == 10
    assert balance.total == 25


async def test_welcome_is_granted_only_once(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = InMemoryCreditRepository()
    service, _ = make_service(monkeypatch, repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))

    await service.balance(USER)
    await service.balance(USER)

    assert (await service.balance(USER)).paid_balance == 15


async def test_spend_takes_from_free_first(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = InMemoryCreditRepository()
    service, _ = make_service(monkeypatch, repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)

    bucket = await service.spend(USER, generation_id="22222222-2222-2222-2222-222222222222")

    # Kullanıcı ücretsiz kotasını yakmadan parasını harcamamalı.
    assert bucket is Bucket.free
    balance = await service.balance(USER)
    assert balance.free_balance == 9
    assert balance.paid_balance == 15


async def test_spend_falls_back_to_paid_when_free_is_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = InMemoryCreditRepository()
    service, _ = make_service(monkeypatch, repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)
    for i in range(10):
        await service.spend(USER, generation_id=f"33333333-3333-3333-3333-{i:012d}")

    bucket = await service.spend(USER, generation_id="44444444-4444-4444-4444-444444444444")

    assert bucket is Bucket.paid
    assert (await service.balance(USER)).free_balance == 0


async def test_spend_raises_when_balance_is_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = InMemoryCreditRepository()
    service, _ = make_service(monkeypatch, repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)
    for i in range(25):
        await service.spend(USER, generation_id=f"55555555-5555-5555-5555-{i:012d}")

    with pytest.raises(InsufficientCredits):
        await service.spend(USER, generation_id="66666666-6666-6666-6666-666666666666")


async def test_refund_returns_to_the_bucket_it_came_from(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = InMemoryCreditRepository()
    service, _ = make_service(monkeypatch, repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)
    for i in range(10):
        await service.spend(USER, generation_id=f"77777777-7777-7777-7777-{i:012d}")
    gen = "88888888-8888-8888-8888-888888888888"
    bucket = await service.spend(USER, generation_id=gen)

    await service.refund(USER, generation_id=gen, bucket=bucket)

    balance = await service.balance(USER)
    assert balance.paid_balance == 15
    assert balance.free_balance == 0


async def test_period_rollover_resets_free_and_leaves_paid(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = InMemoryCreditRepository()
    service, clock = make_service(monkeypatch, repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)
    for i in range(5):
        await service.spend(USER, generation_id=f"99999999-9999-9999-9999-{i:012d}")
    assert (await service.balance(USER)).free_balance == 5

    clock["now"] = datetime(2026, 9, 2, 12, 0, tzinfo=UTC)
    balance = await service.balance(USER)

    assert balance.free_balance == 10  # eklendi değil, SET edildi
    assert balance.paid_balance == 15  # dokunulmadı


async def test_period_is_refreshed_only_once_per_period(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = InMemoryCreditRepository()
    service, clock = make_service(monkeypatch, repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)
    await service.spend(USER, generation_id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")

    clock["now"] = datetime(2026, 9, 2, 12, 0, tzinfo=UTC)
    await service.balance(USER)
    await service.spend(USER, generation_id="bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
    balance = await service.balance(USER)

    # İkinci okuma yenilemeyi TEKRAR uygulamamalı, yoksa harcama silinirdi.
    assert balance.free_balance == 9


async def test_ledger_invariant_holds_after_mixed_operations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = InMemoryCreditRepository()
    service, clock = make_service(monkeypatch, repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)
    gen = "cccccccc-cccc-cccc-cccc-cccccccccccc"
    bucket = await service.spend(USER, generation_id=gen)
    await service.settle(USER, generation_id=gen, bucket=bucket)
    other = "dddddddd-dddd-dddd-dddd-dddddddddddd"
    bucket2 = await service.spend(USER, generation_id=other)
    await service.refund(USER, generation_id=other, bucket=bucket2)
    clock["now"] = datetime(2026, 9, 2, 12, 0, tzinfo=UTC)
    await service.balance(USER)

    free_total, paid_total = await repo.ledger_totals(USER)
    balance = await service.balance(USER)
    assert balance.free_balance == free_total
    assert balance.paid_balance == paid_total


async def test_settled_spend_is_never_refunded_as_stale(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = InMemoryCreditRepository()
    service, clock = make_service(monkeypatch, repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)
    gen = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee"
    bucket = await service.spend(USER, generation_id=gen)
    await service.settle(USER, generation_id=gen, bucket=bucket)

    # İstismar senaryosu: kullanıcı 11 dakika sonra playlist'ini siler. `settle`
    # satırı ledger'da durduğu için harcama bayat sayılmamalı — yoksa beklemek
    # bedava üretim üretirdi.
    clock["now"] = datetime(2026, 8, 24, 12, 11, tzinfo=UTC)
    await service.balance(USER)

    assert (await service.balance(USER)).free_balance == 9


async def test_unsettled_spend_is_refunded_after_ten_minutes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = InMemoryCreditRepository()
    service, clock = make_service(monkeypatch, repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)
    await service.spend(USER, generation_id="ffffffff-ffff-ffff-ffff-ffffffffffff")
    assert (await service.balance(USER)).free_balance == 9

    # Süreç harcama ile settle arasında öldü.
    clock["now"] = datetime(2026, 8, 24, 12, 11, tzinfo=UTC)
    balance = await service.balance(USER)

    assert balance.free_balance == 10


async def test_grant_adds_to_paid_bucket(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = InMemoryCreditRepository()
    service, _ = make_service(monkeypatch, repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)

    await service.grant(USER, amount=500, reason="olcum hesabi")

    assert (await service.balance(USER)).paid_balance == 515
