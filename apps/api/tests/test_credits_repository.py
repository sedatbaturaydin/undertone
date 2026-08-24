"""`InMemoryCreditRepository`'nin kilit ömrü ve `_conflicts` davranışı.

Bu depo süreç genelinde tek örnek olarak yaşıyor (bkz. app/api/dependencies.py) ve
kilit sahipliği `asyncio.current_task()` ile takip ediliyor -- bu yüzden testler
gerçek `asyncio.create_task` ile ayrı task'lar kurup aralarındaki karşılıklı dışlamayı
zaman sıralamasıyla kanıtlıyor; tek bir coroutine içinde `await` etmek hiçbir zaman
gerçek eşzamanlılık kurmaz.

Her testte YENİ bir `InMemoryCreditRepository` oluşturuluyor, paylaşılmıyor:
`asyncio.Lock` ilk kullanıldığı event loop'a bağlanır, testler arasında paylaşım
farklı loop'larda "got Future attached to a different loop" gibi arızalara yol açar.
"""

from __future__ import annotations

import asyncio

import pytest

from app.repositories.memory import InMemoryCreditRepository
from app.repositories.protocols import LedgerEntry
from app.schemas.credits import Bucket, LedgerKind


async def test_second_task_waits_for_same_user_lock() -> None:
    """Aynı `user_id` için kilit isteyen ikinci task, ilki bırakana kadar beklemeli."""
    repo = InMemoryCreditRepository()
    order: list[str] = []

    async def holder() -> None:
        await repo.lock_account("alice")
        order.append("holder:locked")
        await asyncio.sleep(0.05)
        order.append("holder:before_commit")
        await repo.commit()

    async def waiter() -> None:
        await asyncio.sleep(0.01)  # holder'ın kilidi almış olmasını garantile
        order.append("waiter:attempting")
        await repo.lock_account("alice")
        order.append("waiter:locked")
        await repo.commit()

    t1 = asyncio.create_task(holder())
    t2 = asyncio.create_task(waiter())
    await asyncio.wait_for(asyncio.gather(t1, t2), timeout=2.0)

    # waiter kilidi denemesi holder commit etmeden önce başlamış olmalı (yarışı
    # gerçekten kurduğumuzun kanıtı) ama ancak holder commit ettikten SONRA
    # ilerleyebilmiş olmalı (bekleyip proceed etmediğinin kanıtı).
    assert order.index("waiter:attempting") < order.index("holder:before_commit")
    assert order.index("holder:before_commit") < order.index("waiter:locked")


async def test_commit_releases_only_this_tasks_locks() -> None:
    """Bir task iki kullanıcıyı kilitleyip commit ediyor; başka bir task'ın tuttuğu
    üçüncü bir kullanıcının kilidine dokunmamalı (Critical 2 regresyonu)."""
    repo = InMemoryCreditRepository()

    async def hold_bob_without_committing() -> None:
        await repo.lock_account("bob")
        await asyncio.sleep(0.3)
        await repo.commit()

    holder = asyncio.create_task(hold_bob_without_committing())
    await asyncio.sleep(0.02)  # bob'un kilitlenmiş olduğunu garantile

    # Test'in kendi task'ı: alice VE carol için kilit al, sonra tek commit.
    await repo.lock_account("alice")
    await repo.create_account("carol", "2026-08")
    await repo.commit()

    # alice ve carol artık serbest -- hemen yeniden kilitlenebilmeli (alice hiç
    # `create_account` edilmedi, `None` dönmesi normal; asıl kanıt zaman aşımına
    # uğramadan dönmüş olmaları).
    await asyncio.wait_for(repo.lock_account("alice"), timeout=0.1)
    carol = await asyncio.wait_for(repo.lock_account("carol"), timeout=0.1)
    assert carol is not None
    await repo.commit()

    # bob hâlâ `holder` tarafından tutuluyor -- yukarıdaki commit'ler ona dokunmamış
    # olmalı, yoksa burada hemen kilitlenebilirdi.
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(repo.lock_account("bob"), timeout=0.05)

    await holder  # arka plandaki task'ı bitir, kendi kilidini kendi bıraksın


async def test_reentrant_lock_then_single_commit_releases_exactly_once() -> None:
    """Aynı task içinde `lock_account`/`create_account` art arda çağrılabilir
    (reentrant no-op); TEK bir `commit()` RuntimeError fırlatmadan kilidi tam
    bırakmalı -- ne erken (sayaç eksik kapanır) ne hiç (sayaç taşar) değil."""
    repo = InMemoryCreditRepository()

    row1 = await repo.lock_account("dave")
    assert row1 is None
    row2 = await repo.create_account("dave", "2026-08")
    assert row2.user_id == "dave"
    row3 = await repo.lock_account("dave")  # reentrant -- deadlock OLMAMALI
    assert row3 is not None and row3.user_id == "dave"

    await repo.commit()  # tek çağrı; RuntimeError fırlamadı == test zaten geçti

    # Kilit tam olarak serbest: başka bir task hemen alabilmeli.
    async def relock() -> None:
        row = await repo.lock_account("dave")
        assert row is not None
        await repo.commit()

    await asyncio.wait_for(asyncio.create_task(relock()), timeout=0.1)


async def test_rollback_restores_ledger_and_balances() -> None:
    """`rollback()` yarım uygulanmış bir işlemi (ledger satırı + bakiye düşümü)
    transaction öncesine döndürmeli -- ikisi birlikte, biri değil."""
    repo = InMemoryCreditRepository()

    # Kurulum: welcome krediyle bir hesap aç ve COMMIT et (kalıcı olsun).
    await repo.lock_account("erin")
    await repo.create_account("erin", "2026-08")
    assert await repo.insert_entry(
        LedgerEntry(user_id="erin", delta=10, bucket=Bucket.free, kind=LedgerKind.welcome)
    )
    await repo.update_balances("erin", free=10, paid=0)
    await repo.commit()

    assert await repo.ledger_totals("erin") == (10, 0)

    # Yeni transaction: bir `spend` uygula ama COMMIT etme -- ROLLBACK et.
    await repo.lock_account("erin")
    assert await repo.insert_entry(
        LedgerEntry(
            user_id="erin",
            delta=-1,
            bucket=Bucket.free,
            kind=LedgerKind.spend,
            generation_id="gen-1",
        )
    )
    await repo.update_balances("erin", free=9, paid=0)
    await repo.rollback()

    # Ledger toplamı VE bakiye ikisi de transaction öncesine dönmüş olmalı.
    assert await repo.ledger_totals("erin") == (10, 0)
    account = await repo.lock_account("erin")
    assert account is not None
    assert account.free_balance == 10
    assert account.paid_balance == 0
    await repo.commit()


async def test_spend_and_settle_coexist_but_duplicate_spend_is_rejected() -> None:
    """Aynı `generation_id` için `spend` + `settle` ikisi de yazılabilmeli
    (farklı `kind`); ama ikinci bir `spend` `uq_credit_ledger_generation`'a çarpar."""
    repo = InMemoryCreditRepository()

    spend = LedgerEntry(
        user_id="frank",
        delta=-1,
        bucket=Bucket.free,
        kind=LedgerKind.spend,
        generation_id="gen-2",
    )
    settle = LedgerEntry(
        user_id="frank",
        delta=0,
        bucket=Bucket.free,
        kind=LedgerKind.settle,
        generation_id="gen-2",
    )
    duplicate_spend = LedgerEntry(
        user_id="frank",
        delta=-1,
        bucket=Bucket.free,
        kind=LedgerKind.spend,
        generation_id="gen-2",
    )

    assert await repo.insert_entry(spend) is True
    assert await repo.insert_entry(settle) is True
    assert await repo.insert_entry(duplicate_spend) is False
