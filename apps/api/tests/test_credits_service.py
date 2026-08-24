"""CreditService davranış testleri (spec §4, §5, §7).

`asyncio_mode = "auto"` (pyproject.toml) sayesinde `@pytest.mark.asyncio` işareti
gerekmiyor -- bu depodaki hiçbir test dosyası onu kullanmıyor (bkz.
tests/test_credits_repository.py). Her testte YENİ bir `InMemoryCreditRepository`
kuruluyor, paylaşılmıyor: `asyncio.Lock` ilk kullanıldığı event loop'a bağlanır.
"""

from __future__ import annotations

import asyncio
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


async def test_refund_across_a_month_boundary_does_not_exceed_the_monthly_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """İade AY SINIRINI geçtiğinde yeni dönemin bakiyesini ŞİŞİRMEMELİ.

    Eski koda karşı FAIL eder (`free == 11`): `refund` önce `_open()` çağırıyordu,
    o da dönemi yeniliyordu (`free = 10`), ardından Ağustos'un harcaması +1 olarak
    ekleniyordu. Ledger invariantı (`balance == SUM(delta)`) o hâlde de sağlam
    kaldığı için -- 11 gerçekten toplamın kendisi -- mevcut testlerin hiçbiri
    yakalamıyordu; kırılan şey tasarımın ayrı bir sözü: ücretsiz kredi DEVİR
    ETMEZ (spec §5). Aksi hâlde ayın son dakikasında bilerek başarısız üretim
    tetikleyen bir kullanıcı her ay tavanın üstüne kredi taşıyabilirdi.

    Saatler İstanbul'a (UTC+3) göre seçildi: 20:55Z = 31 Ağustos 23:55,
    21:02Z = 1 Eylül 00:02. Harcama 7 dakikalıktır, yani bayat DEĞİLDİR --
    doğrulanan yol `_repair_stale` değil, DOĞRUDAN iade yolu.
    """
    repo = InMemoryCreditRepository()
    service, clock = make_service(monkeypatch, repo, datetime(2026, 8, 31, 20, 55, tzinfo=UTC))
    await service.balance(USER)
    # `free`yi 1'e indir; son krediyi ayrıca harcayıp 0'a çekeceğiz.
    for i in range(9):
        await service.spend(USER, generation_id=f"18181818-1818-1818-1818-{i:012d}")
    assert (await service.balance(USER)).free_balance == 1

    gen = "19191919-1919-1919-1919-191919191919"
    bucket = await service.spend(USER, generation_id=gen)
    assert bucket is Bucket.free
    assert (await service.balance(USER)).free_balance == 0

    # Üretim 502 verdi; iade artık YENİ dönemde çalışıyor.
    clock["now"] = datetime(2026, 8, 31, 21, 2, tzinfo=UTC)
    await service.refund(USER, generation_id=gen, bucket=bucket)

    balance = await service.balance(USER)
    assert balance.free_balance == 10  # 11 DEĞİL: Ağustos kredisi Eylül'e sızmamalı
    assert balance.paid_balance == 15
    free_total, paid_total = await repo.ledger_totals(USER)
    assert (balance.free_balance, balance.paid_balance) == (free_total, paid_total)


async def test_period_is_not_rolled_back_when_the_clock_moves_backwards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Saat geriye giderse (NTP düzeltmesi, saatleri kaymış iki instance) dönem
    yenilemesi HİÇBİR ŞEY yapmamalı.

    Eski koda karşı FAIL eder: Eylül'de olan hesap için `expire`
    (period_key="2026-09") ledger'da yoktu, YAZILIRDI (-10); `monthly`
    (period_key="2026-08") Ağustos'tan zaten vardı, ÇAKIŞIRDI. Kısmi yazma
    `expired or granted`i True yaptığı için bakiye 10'a yeniden SET edilir,
    ledger 10 azalmış olurdu: `balance == SUM(delta)` kalıcı olarak bozulur.
    Onarılamaz da -- ledger append-only, bir satırı UPDATE/DELETE etmek çözüm
    değil.
    """
    repo = InMemoryCreditRepository()
    service, clock = make_service(monkeypatch, repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)
    clock["now"] = datetime(2026, 9, 2, 12, 0, tzinfo=UTC)
    assert (await service.balance(USER)).free_balance == 10

    clock["now"] = datetime(2026, 8, 31, 20, 55, tzinfo=UTC)  # saat geri gitti
    balance = await service.balance(USER)

    assert balance.free_balance == 10
    free_total, paid_total = await repo.ledger_totals(USER)
    assert (balance.free_balance, balance.paid_balance) == (free_total, paid_total)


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


async def test_stale_repaired_spend_is_reported_as_refunded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Task 7 kontrolör bulgusu A'nın ilişkili deliği: bir harcama `refund()` ile
    DEĞİL `_repair_stale` ile (süreç harcama ile settle arasında öldü, 10 dk
    geçti) kapanmış olsa bile `spend_was_refunded` bunu True görmeli.

    `POST /generations`in Idempotency-Key replay kontrolü doğrudan buna dayanıyor:
    `spend_was_refunded` yanlışlıkla False dönseydi, bayat-onarımdan geçmiş
    (yani artık var olmayan bir üretime karşılık gelen) bir harcamayı hâlâ
    "ödenmiş" sanıp üretimi (hiç yaratılmamış bir kaydı) sessizce "replay"
    etmeye çalışırdı.
    """
    repo = InMemoryCreditRepository()
    service, clock = make_service(monkeypatch, repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)
    gen = "11111111-2222-3333-4444-555555555555"
    await service.spend(USER, generation_id=gen, idempotency_key="ayni-anahtar")

    assert await service.spend_was_refunded(USER, gen) is False

    # Bakım (`balance` -> `_open` -> `_repair_stale`) bunu bayat sayıp iade eder
    # (`_credit` -> `LedgerKind.refund`) -- `refund()` public metodu HİÇ çağrılmadı.
    clock["now"] = datetime(2026, 8, 24, 12, 11, tzinfo=UTC)
    await service.balance(USER)

    assert await service.spend_was_refunded(USER, gen) is True
    # Anahtar hâlâ AYNI generation_id'ye çözülüyor: `refund` bir satır EKLEDİ,
    # `spend` satırını SİLMEDİ. Endpoint'in replay mantığı tam olarak bunun
    # üzerine kurulu -- anahtar çözülür AMA `spend_was_refunded` True olduğu
    # için bu bir replay değil, yeni bir ücretlendirmedir.
    assert await service.generation_for_idempotency_key(USER, "ayni-anahtar") == gen


async def test_grant_adds_to_paid_bucket(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = InMemoryCreditRepository()
    service, _ = make_service(monkeypatch, repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)

    await service.grant(USER, amount=500, reason="olcum hesabi")

    assert (await service.balance(USER)).paid_balance == 515


# --- Review round 2: retry idempotency, bucket-on-retry, settle locking, lock-leak ---


async def test_retry_of_a_fully_drained_spend_returns_original_bucket_not_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ağ koptu, istemci aynı `generation_id` ile tekrar denedi -- üretim zaten
    harcanmış (belki tamamlanmış) olsa da retry `InsufficientCredits` ALMAMALI.
    Bakiye kontrolünden ÖNCE aynı generation_id'nin zaten harcanmış olup
    olmadığına bakılmazsa, kullanıcının son kredisini yakan bu spend'in retry'si
    reddedilir -- tam da retry'nin var olma sebebi olan durumda."""
    repo = InMemoryCreditRepository()
    service, _ = make_service(monkeypatch, repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)
    for i in range(24):
        await service.spend(USER, generation_id=f"12121212-1212-1212-1212-{i:012d}")
    gen = "13131313-1313-1313-1313-131313131313"
    first = await service.spend(USER, generation_id=gen)  # bakiyenin SON kredisi

    retried = await service.spend(USER, generation_id=gen)  # ağ koptu, istemci tekrar denedi

    assert retried is first
    # Retry ikinci kez düşmemeli -- 24 önceki + bu harcama tam 25'i (welcome+
    # monthly) tüketmiş olmalı, tekrar düşseydi negatif/eksi bir şey beklerdik.
    balance = await service.balance(USER)
    assert balance.total == 0


async def test_retry_returns_the_bucket_the_original_spend_actually_used(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Orijinal harcama `free`den yakıldı; retry sırasında `free_balance` başka
    harcamalarla tükenmiş olsa bile retry'nin döndürdüğü kova YİNE `free` olmalı
    -- güncel bakiyeden yeniden tahmin etmek burada `paid` döndürürdü, ve sonraki
    bir `refund` o zaman yanlış kovaya (aslında hiç bitmeyen `paid`'e) kredi
    yazardı."""
    repo = InMemoryCreditRepository()
    service, _ = make_service(monkeypatch, repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)
    gen = "14141414-1414-1414-1414-141414141414"
    first = await service.spend(USER, generation_id=gen)
    assert first is Bucket.free

    # `free`yi tüket ki retry anında güncel bakiyeden tahmin `paid` çıksın.
    for i in range(9):
        await service.spend(USER, generation_id=f"15151515-1515-1515-1515-{i:012d}")
    assert (await service.balance(USER)).free_balance == 0

    retried = await service.spend(USER, generation_id=gen)

    assert retried is Bucket.free  # güncel bakiyeden tahmin edilseydi `paid` olurdu


async def test_settle_locks_account_so_it_serializes_with_stale_repair(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`settle` hesabı kilitlemezse, aynı üretimi bayat sayan eşzamanlı bir
    `_repair_stale` ile yarışabilir; `kind` farklı olduğundan unique index'ler
    HEM `settle` HEM `refund` satırının aynı generation_id'ye yazılmasına izin
    verir ve kullanıcı bedava bir üretim kazanır. Burada gerçek eşzamanlılık
    kurmuyoruz (o zaten test_credits_repository.py'nin konusu) -- yalnızca
    `settle`in kilit aldığını, dolayısıyla serileştiğini doğruluyoruz.

    Kritik nokta: iddia edilen sıralama `settle`in `commit()`'i BİTTİKTEN SONRA
    ekli bir işaretle ("settle:committed") kanıtlanıyor, `insert_entry`
    sırasında eklenen bir işaretle DEĞİL. `insert_entry` sırasındaki bir işaret
    kilitlemeyen bir `settle`de de aynı sırada görünürdü (rakip zaten
    `release_settle.set()`'ten SONRA çalışabilir), o yüzden hiçbir şey
    kanıtlamaz. `settle:committed` farklı: kilitlemeyen bir `settle`de rakip,
    `settle` daha `commit()`'e ulaşmadan (blokta beklerken) kilidi hemen alıp
    biter -- bu yüzden bu işaretin sırası kilitleme davranışına gerçekten
    duyarlı."""
    repo = InMemoryCreditRepository()
    service, _ = make_service(monkeypatch, repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)
    gen = "16161616-1616-1616-1616-161616161616"
    bucket = await service.spend(USER, generation_id=gen)

    order: list[str] = []
    release_settle = asyncio.Event()

    original_insert = repo.insert_entry

    async def slow_insert_entry(entry: object) -> bool:
        # `settle`in `insert_entry`i tam kilit tutulurken, biz kontrollü olarak
        # ilerletene kadar duraklat -- böylece rakip task'ın kilide çarpıp
        # BEKLEDİĞİNİ zaman sıralamasıyla kanıtlayabiliriz.
        order.append("settle:insert_entry:blocked")
        await release_settle.wait()
        return await original_insert(entry)  # type: ignore[arg-type]

    monkeypatch.setattr(repo, "insert_entry", slow_insert_entry)

    async def do_settle() -> None:
        await service.settle(USER, generation_id=gen, bucket=bucket)
        # Yalnızca `commit()` GERÇEKTEN döndükten SONRA eklenir -- iddianın
        # dayandığı işaret bu.
        order.append("settle:committed")

    async def contend_for_lock() -> None:
        await asyncio.sleep(0.01)  # settle'ın kilidi almış olmasını garantile
        order.append("contender:attempting")
        await repo.lock_account(USER)
        order.append("contender:locked")
        await repo.commit()

    settle_task = asyncio.create_task(do_settle())
    contender_task = asyncio.create_task(contend_for_lock())
    await asyncio.sleep(0.02)
    release_settle.set()
    await asyncio.wait_for(asyncio.gather(settle_task, contender_task), timeout=2.0)

    # Rakip task kilide çarpmayı `settle` bitmeden ÖNCE denemiş olmalı (yarışı
    # gerçekten kurduğumuzun kanıtı) ama kilidi ancak `settle` COMMIT ETTİKTEN
    # SONRA alabilmiş olmalı (serileştiğinin kanıtı). `settle` kilitlemeseydi,
    # rakip 0.01sn'de hemen kilitlenip biterdi -- çok daha önce, "settle:committed"
    # ancak 0.02sn'deki `release_settle.set()`'ten sonra eklenebilir.
    assert order.index("contender:attempting") < order.index("contender:locked")
    assert order.index("settle:committed") < order.index("contender:locked")


async def test_lock_is_released_when_update_balances_raises_between_lock_and_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """En tehlikeli hata modu: `lock_account`/`create_account` ile `commit()`
    arasında bir istisna fırlarsa, kullanıcının kilidi sonsuza dek tutulur ve
    sonraki HER isteği asılı bırakır. İstisnanın çağırana ulaştığını doğrulamak
    tek başına HİÇBİR ŞEY KANITLAMAZ -- bir sonraki isteğin de tamamlandığını
    doğrulamadan, `finally` bloğunun gerçekten `rollback()` çağırıp kilidi
    bıraktığını göstermiş olmayız.

    Takip çağrısı MUTLAKA ayrı bir `asyncio.create_task` içinde çalıştırılıyor,
    doğrudan `await`/`asyncio.wait_for(coro, ...)` ile DEĞİL: Python 3.12'de
    `wait_for` bir coroutine'i (Task değil) AYNI task içinde bekler, ve kilit
    sahipliği `asyncio.current_task()` ile takip edildiğinden (`_acquire`), aynı
    task'ın ikinci `lock_account` çağrısı reentrant no-op sayılır. Yani kilit
    hiç bırakılmasa bile aynı task'tan gelen bir takip çağrısı sessizce
    "başarılı" görünür -- test hiçbir şey kanıtlamaz. Ayrı bir task, gerçekten
    BAŞKA bir kilit sahibi arıyor: kilit sızdıysa bu task gerçekten bloke olur."""
    repo = InMemoryCreditRepository()
    service, _ = make_service(monkeypatch, repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)  # hesabı kur

    original_update_balances = repo.update_balances

    async def boom(user_id: str, *, free: int, paid: int) -> None:
        raise RuntimeError("simulated update_balances failure")

    monkeypatch.setattr(repo, "update_balances", boom)

    with pytest.raises(RuntimeError):
        await service.spend(USER, generation_id="17171717-1717-1717-1717-171717171717")

    # Bozuk `update_balances`'ı geri al ki sıradaki istek normal yolu izlesin.
    monkeypatch.setattr(repo, "update_balances", original_update_balances)

    # Kilit gerçekten bırakıldıysa bu HEMEN dönmeli; kilit sızdıysa bu AYRI task
    # (yukarıdaki docstring'e bak) gerçekten bloke olur ve zaman aşımına uğrar --
    # test'in asıl kanıtladığı şey bu.
    followup = asyncio.create_task(service.balance(USER))
    balance = await asyncio.wait_for(followup, timeout=1.0)
    assert balance.free_balance == 10
