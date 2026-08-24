"""`SELECT ... FOR UPDATE` gerçekten yazılmış mı.

In-memory repo aynı iddiayı `asyncio.Lock` ile karşılıyor ama o, SQL'de kilidin
var olduğunu KANITLAMAZ: `with_for_update()` unutulsa in-memory testler yine geçerdi.
Bu yüzden bu test gerçek veritabanı istiyor (TEST_DATABASE_URL) -- diğer SQL
entegrasyon testleriyle aynı `requires_db` deseni, bkz. tests/test_repositories.py.

İkinci dosya-amacı: `SqlCreditRepository.stale_spends`'in `NOT IN` alt sorgusu hiçbir
yerde test edilmiyordu. Alt sorgu ÖNCE `kind IN ('settle', 'refund')` ile filtreliyor,
SONRA `generation_id IS NOT NULL` ile. Yani bir `welcome`/`monthly` gibi kapanış-dışı
bir `kind`in `generation_id`si NULL olsa da `kind` filtresi onu zaten alt sorgudan
düşürür -- `.is_not(None)` koruması yalnızca `settle`/`refund` KİNDİNDE `generation_id`
NULL olduğunda devreye girer. `CreditService` normal akışta böyle bir satır hiç
üretmiyor (her `settle`/`refund` çağrısı bir `generation_id` taşıyor), ama şema bunu
engellemiyor (`generation_id` nullable, hiçbir CHECK `kind`e bağlamıyor). Bu yüzden
gerçek riski tetiklemek için ikinci test böyle bir satırı REPOSİTORY üzerinden
DOĞRUDAN yazıyor -- servisin asla üretmediği ama şemanın izin verdiği durumu.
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


async def test_stale_spends_excludes_settled_and_refunded_spends(
    sessionmaker: async_sessionmaker[AsyncSession], seeded_user_id: str
) -> None:
    """Normal (gerçekçi) kapanış durumu: her `settle`/`refund` kendi `generation_id`sini
    taşıyor -- `CreditService`nin ürettiği TEK biçim bu. Bu test yalnızca `kind IN
    ('settle','refund')` eşleşmesinin ve `generation_id` karşılaştırmasının doğru
    çalıştığını kanıtlıyor; `.is_not(None)` korumasını HİÇ tetiklemiyor (bu dosyadaki
    ikinci teste bırakıldı) çünkü burada hiçbir satırın `generation_id`si NULL değil.
    """
    stale_id = str(uuid.uuid4())
    settled_id = str(uuid.uuid4())
    refunded_id = str(uuid.uuid4())

    async with sessionmaker() as session:
        repo = SqlCreditRepository(session)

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
        "yalnızca kapanmamış harcama dönmeli; settle/refund ile kapanmış satırlar "
        "sonuca girmemeli"
    )

    async with sessionmaker() as session:
        repo = SqlCreditRepository(session)
        # Sağlık kontrolü: `older_than` gerçekten filtreliyor -- her şey uzak
        # geçmişten "daha yeni" olduğu için hiçbir şey dönmemeli. Bu olmasa
        # yukarıdaki test `older_than`ı hiç dikkate almayan bozuk bir
        # implementasyonu da geçirirdi.
        far_past = datetime(2000, 1, 1, tzinfo=UTC)
        assert await repo.stale_spends(seeded_user_id, older_than=far_past) == []


async def test_stale_spends_is_not_blinded_by_a_null_generation_id_closing_row(
    sessionmaker: async_sessionmaker[AsyncSession], seeded_user_id: str
) -> None:
    """Asıl regresyon senaryosu: ledger'da `generation_id`si NULL olan bir `refund`
    satırı VARKEN, ayrıca kapanmamış bir `spend` de var. `CreditService` böyle bir
    `refund` satırı hiç yazmaz (her zaman bir `generation_id` verir) ama şema bunu
    engellemiyor -- bu yüzden satır burada `SqlCreditRepository.insert_entry` ile
    DOĞRUDAN yazılıyor, servisi bypass ederek.

    Mekanik (app/repositories/sql.py, SqlCreditRepository.stale_spends):

        closed = SELECT generation_id FROM credit_ledger
                 WHERE kind IN ('settle', 'refund') AND generation_id IS NOT NULL

    KORUMA VARKEN: ledger'da kind='refund' olan tek satır bu NULL satır; kind IN
    (...) onu seçer ama generation_id IS NOT NULL onu hemen eler. Sonuç: closed BOŞ
    küme. Dış sorgudaki "generation_id NOT IN (closed)" boş kümeye karşı HER ZAMAN
    TRUE'dur (karşılaştırılacak hiçbir değer yok) -- yani kapanmamış spend normal
    şekilde döner: stale_spends(...) == [(hazard_id, Bucket.free)].

    KORUMA (is_not(None)) KALDIRILSA: closed artık generation_id IS NOT NULL
    filtresiz, yani NULL'ın kendisini içerir: closed = {NULL}. SQL'in üç değerli
    mantığında "x NOT IN (NULL)", x'in değeri ne olursa olsun UNKNOWN'dur (x <> NULL
    hiçbir zaman TRUE/FALSE değil, hep UNKNOWN) -- bir WHERE yalnızca TRUE olan
    satırları tutar, UNKNOWN'ı da FALSE gibi atar. Sonuç: dış sorgu HİÇBİR satır
    döndürmez, stale_spends(...) == [] olur -- kapanmamış spend bile artık görünmez.
    Bu yüzden bu testin assert'i koruma kaldırılırsa [(hazard_id, Bucket.free)] == []
    karşılaştırmasında FAIL eder; koruma yerindeyken PASS eder.
    """
    hazard_id = str(uuid.uuid4())

    async with sessionmaker() as session:
        repo = SqlCreditRepository(session)

        # Kapanmamış harcama -- closed boşken normal şekilde dönmesi gereken satır.
        await repo.insert_entry(
            LedgerEntry(
                user_id=seeded_user_id,
                delta=-1,
                bucket=Bucket.free,
                kind=LedgerKind.spend,
                generation_id=hazard_id,
            )
        )

        # Şemanın izin verdiği ama servisin asla üretmediği satır: kind='refund',
        # generation_id=None. Repository'yi doğrudan çağırıyoruz çünkü
        # `CreditService.refund` her zaman bir generation_id ister -- bu satırı
        # servis üzerinden üretmenin bir yolu yok, tam da bunun neden şema
        # seviyesinde (CHECK constraint yok) engellenmediğinin kanıtı.
        await repo.insert_entry(
            LedgerEntry(
                user_id=seeded_user_id,
                delta=0,
                bucket=Bucket.free,
                kind=LedgerKind.refund,
                generation_id=None,
            )
        )
        await repo.commit()

        far_future = datetime(2100, 1, 1, tzinfo=UTC)
        stale = await repo.stale_spends(seeded_user_id, older_than=far_future)

    assert stale == [(hazard_id, Bucket.free)], (
        "NULL generation_id'li bir settle/refund satırı ledger'da dururken bile "
        "kapanmamış harcama dönmeli -- boş liste dönmesi .is_not(None) korumasının "
        "kaldırıldığının işareti olurdu"
    )
