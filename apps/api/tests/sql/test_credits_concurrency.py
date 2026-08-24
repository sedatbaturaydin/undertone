"""`SELECT ... FOR UPDATE` gerçekten yazılmış mı.

In-memory repo aynı iddiayı `asyncio.Lock` ile karşılıyor ama o, SQL'de kilidin
var olduğunu KANITLAMAZ: `with_for_update()` unutulsa in-memory testler yine geçerdi.
Bu yüzden bu test gerçek veritabanı istiyor (TEST_DATABASE_URL) -- diğer SQL
entegrasyon testleriyle aynı `requires_db` deseni, bkz. tests/test_repositories.py.

İkinci dosya-amacı: `SqlCreditRepository.stale_spends`'in `NOT IN` alt sorgusu hiçbir
yerde test edilmiyordu. Alt sorgudaki `generation_id IS NOT NULL` filtresi kaldırılırsa
(gerçek ledger'da welcome/monthly gibi `generation_id IS NULL` satırlar HER ZAMAN var),
`NOT IN` bir NULL'a çarpıp UNKNOWN döner ve bayat harcamalar SESSİZCE hiç eşleşmez --
kullanıcı çökmüş bir üretim için kredisini temelli kaybeder. Bu regresyonu yakalamak
için test kasıtlı olarak `generation_id IS NULL` bir satır (welcome) da ekliyor.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.repositories.protocols import LedgerEntry
from app.repositories.sql import SqlCreditRepository, SqlUserRepository
from app.schemas.credits import Bucket, LedgerKind
from app.services.credits.service import CreditService, InsufficientCredits

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

# Diğer SQL entegrasyon dosyalarıyla (tests/test_repositories.py vb.) birebir aynı
# desen: `pytest.mark.sql` gibi bu repoda hiç kullanılmayan bir marker icat etmek
# yerine mevcut `skipif`. `pytestmark` modül seviyesinde: dosyadaki HER test SQL
# gerektiriyor, tek tek `@requires_db` tekrarlamaya gerek yok.
requires_db = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="TEST_DATABASE_URL ayarlı değil; SQL entegrasyon testleri atlanıyor",
)
pytestmark = requires_db


# `_migrated_database` fixture'ı conftest.py'de (session scope, migration'ları bir kez
# uygular). Buradaki `sessionmaker`, tests/test_repositories.py'deki `sql_repos` ile
# aynı gerekçeyle dosyaya özel: her test TRUNCATE ile temiz tablolarla başlıyor.
@pytest.fixture
async def sessionmaker(
    _migrated_database: str,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Her test temiz `users`/`credit_accounts`/`credit_ledger` ile başlar.

    `NullPool`: eşzamanlılık testi ayrı DB bağlantıları üzerinden GERÇEK paralel
    transaction'lar kurmak zorunda -- havuzlanmış bir engine bağlantıyı seri
    kullanıma sokup kilidin hiç çarpışmadığı (dolayısıyla hiçbir şey ispatlamayan)
    yanlış-pozitif bir teste yol açabilirdi.
    """
    engine = create_async_engine(_migrated_database, poolclass=NullPool)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        # `credit_accounts` ve `credit_ledger` ikisi de `users.id`ye CASCADE FK'li;
        # `users`ı temizlemek ikisini de boşaltıyor.
        await session.execute(text("TRUNCATE TABLE users CASCADE"))
        await session.commit()
    yield maker
    await engine.dispose()


@pytest.fixture
async def seeded_user_id(sessionmaker: async_sessionmaker[AsyncSession]) -> str:
    """`credit_accounts`/`credit_ledger` ikisi de `users.id`ye FK'li -- kredi
    testleri önce gerçek bir kullanıcı satırı açmak zorunda, yoksa ilk `insert_entry`
    FK ihlaliyle patlar."""
    user_id = str(uuid.uuid4())
    async with sessionmaker() as session:
        await SqlUserRepository(session).ensure_user(user_id, f"{user_id}@example.com")
    return user_id


async def test_parallel_spends_with_one_credit_let_exactly_one_through(
    sessionmaker: async_sessionmaker[AsyncSession], seeded_user_id: str
) -> None:
    def now() -> datetime:
        return datetime(2026, 8, 24, 12, 0, tzinfo=UTC)

    def service_for(session: AsyncSession) -> CreditService:
        return CreditService(
            SqlCreditRepository(session), welcome_amount=1, monthly_amount=0, now=now
        )

    # Hesabı 1 krediyle aç.
    async with sessionmaker() as session:
        await service_for(session).balance(seeded_user_id)

    async def attempt(index: int) -> bool:
        # Her deneme kendi session'ını/transaction'ını açıyor -- gerçek bir API
        # isteğinin taze bir DB bağlantısıyla gelmesini taklit ediyor. Tek bir
        # session paylaşılsaydı SQLAlchemy'nin kendi senkron transaction sırası
        # kilidi test etmeden önce eşzamanlılığı ortadan kaldırırdı.
        async with sessionmaker() as session:
            try:
                await service_for(session).spend(
                    seeded_user_id, generation_id=f"dddddddd-0000-0000-0000-{index:012d}"
                )
                return True
            except InsufficientCredits:
                return False

    results = await asyncio.gather(*(attempt(i) for i in range(8)))

    assert sum(results) == 1, "1 kredi 8 paralel istekten yalnızca birini geçirmeli"

    async with sessionmaker() as session:
        repo = SqlCreditRepository(session)
        free_total, paid_total = await repo.ledger_totals(seeded_user_id)
        account = await repo.lock_account(seeded_user_id)
        await repo.commit()
    assert account is not None
    assert account.free_balance == free_total
    assert account.paid_balance == paid_total


# --- `stale_spends`: NOT IN alt sorgusu ------------------------------------------


async def test_stale_spends_excludes_settled_refunded_and_ignores_null_generation_rows(
    sessionmaker: async_sessionmaker[AsyncSession], seeded_user_id: str
) -> None:
    """`stale_spends`, kapanmamış (`settle`/`refund` görmemiş) `spend` satırlarını
    döner. Ledger'da HER ZAMAN `generation_id IS NULL` satırlar da var (welcome/
    monthly/expire/grant); bu test kasıtlı olarak bir tane ekliyor çünkü asıl risk
    şu: alt sorgudaki `generation_id.is_not(None)` filtresi kaldırılırsa `NOT IN`
    bu NULL'a çarpıp UNKNOWN döner ve fonksiyon HİÇBİR satır döndürmez -- yani bu
    test, filtre kaldırılırsa aşağıdaki "kapanmamış satır dönmeli" iddiasıyla
    yakalar (boş liste döner, assert patlar).
    """
    stale_id = str(uuid.uuid4())
    settled_id = str(uuid.uuid4())
    refunded_id = str(uuid.uuid4())

    async with sessionmaker() as session:
        repo = SqlCreditRepository(session)

        # Gerçek ledger'da her zaman bulunan, generation_id'siz bir satır (welcome
        # kredisi). Bu satır olmadan da doğru kod geçer -- amacı NULL'ı sahneye
        # sokmak, yani regresyonu (`.is_not(None)` filtresinin kaldırılması) test
        # eden şey tam olarak bu satırın VARLIĞI.
        await repo.insert_entry(
            LedgerEntry(
                user_id=seeded_user_id, delta=1, bucket=Bucket.paid, kind=LedgerKind.welcome
            )
        )

        # Kapanmamış harcama: settle/refund YOK -- bayat sayılmalı.
        await repo.insert_entry(
            LedgerEntry(
                user_id=seeded_user_id,
                delta=-1,
                bucket=Bucket.free,
                kind=LedgerKind.spend,
                generation_id=stale_id,
            )
        )

        # Settle ile kapanmış harcama -- bayat sayılMAMALI.
        await repo.insert_entry(
            LedgerEntry(
                user_id=seeded_user_id,
                delta=-1,
                bucket=Bucket.paid,
                kind=LedgerKind.spend,
                generation_id=settled_id,
            )
        )
        await repo.insert_entry(
            LedgerEntry(
                user_id=seeded_user_id,
                delta=0,
                bucket=Bucket.paid,
                kind=LedgerKind.settle,
                generation_id=settled_id,
            )
        )

        # Refund ile kapanmış harcama -- bayat sayılMAMALI.
        await repo.insert_entry(
            LedgerEntry(
                user_id=seeded_user_id,
                delta=-1,
                bucket=Bucket.free,
                kind=LedgerKind.spend,
                generation_id=refunded_id,
            )
        )
        await repo.insert_entry(
            LedgerEntry(
                user_id=seeded_user_id,
                delta=1,
                bucket=Bucket.free,
                kind=LedgerKind.refund,
                generation_id=refunded_id,
            )
        )
        await repo.commit()

        # Uzak gelecek: `created_at < older_than` her satır için doğru olsun,
        # test zaman aşımı eşiğiyle değil kapanma mantığıyla ilgileniyor.
        far_future = datetime(2100, 1, 1, tzinfo=UTC)
        stale = await repo.stale_spends(seeded_user_id, older_than=far_future)

    assert stale == [(stale_id, Bucket.free)], (
        "yalnızca kapanmamış harcama dönmeli; NULL generation_id'li welcome satırı "
        "veya settle/refund ile kapanmış satırlar NOT IN'i bozmamalı"
    )

    async with sessionmaker() as session:
        repo = SqlCreditRepository(session)
        # Sağlık kontrolü: `older_than` gerçekten filtreliyor -- her şey uzak
        # geçmişten "daha yeni" olduğu için hiçbir şey dönmemeli. Bu olmasa
        # yukarıdaki test `older_than`ı hiç dikkate almayan bozuk bir
        # implementasyonu da geçirirdi.
        far_past = datetime(2000, 1, 1, tzinfo=UTC)
        assert await repo.stale_spends(seeded_user_id, older_than=far_past) == []
