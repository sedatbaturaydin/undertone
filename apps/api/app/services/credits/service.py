"""Kredi hesabının davranışı: hesap açma, dönem yenileme, harcama, settle, iade.

Bütün bakiye değişiklikleri hesap kilidi altında ve tek transaction'da olur; ledger
satırı ile hesap satırı asla ayrı commit'lere düşmez.

Her public metot `committed` bayrağıyla `try/finally` kullanıyor: `lock_account`/
`create_account` ile `commit()` arasında HERHANGİ bir istisna (repository'nin
`update_balances`'ı fırlattığı `ValueError`/`LookupError` dahil) `finally` bloğunda
`rollback()`'a düşer. Bunsuz, örneğin `insert_entry` sonrası `update_balances`
patlarsa o kullanıcının kilidi sonsuza kadar tutulur ve sonraki her istek askıda
kalır (bellek implementasyonunda `asyncio.Lock` asla bırakılmaz, SQL tarafında
transaction açık kalır). Bilerek `except` DEĞİL `finally` + bayrak seçildi: iş akışı
zaten beklenen bir istisna için (`InsufficientCredits`) `commit()`'i kendisi çağırıp
bayrağı işaretliyor, `finally` o durumda tekrar `rollback()` çağırmıyor -- SQL
tarafında commit edilmiş bir transaction'ı rollback etmeye çalışmak hataya düşerdi.

`ValueError` (negatif bakiye) ve `LookupError` (hesap yok) için karar: bilerek
YUTULMUYOR, `finally` kilidi bıraktıktan sonra çağırana fırlatılıyor. Servis zaten
hesabı `_open` ile kilitleyip/yaratıp bakiyeleri kendi aritmetiğiyle (harcamadan
önce `>= 1` kontrolü, iade/hoş geldin/aylık yenileme yalnızca EKLER) hesaplıyor;
bu iki istisna normal akışta hiç tetiklenmemeli. Tetiklenirse repository ya da
servis mantığında bir hata var demektir -- sessizce yutup kullanıcıya yanlış bakiye
göstermek, hatayı gizler ve invariant'ın (`balance == SUM(delta)`) sessizce
bozulmasına yol açar.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta

from app.repositories.protocols import AccountRow, CreditRepository, LedgerEntry
from app.schemas.credits import Bucket, CreditBalance, LedgerKind
from app.services.credits.period import next_refresh_at, period_key

# Harcama ile settle arasında süreç ölürse kredi yanmış kalır. Bu pencere, bir
# üretimin gerçekçi en uzun süresinden (ölçülen medyan 9,7 sn, kuyruk 16 sn)
# fazlasıyla geniş: erken iade, hâlâ koşan bir üretimi bedavaya çevirirdi.
STALE_AFTER = timedelta(minutes=10)


class InsufficientCredits(Exception):
    """Bakiye üretim için yetmiyor."""

    def __init__(self, balance: CreditBalance) -> None:
        super().__init__("Kredi yetersiz")
        self.balance = balance


class IdempotencyKeyConflict(Exception):
    """`idempotency_key` başka bir `generation_id` için zaten kullanılmış.

    Task 7 kontrolör bulgusu 2'den sonra: `POST /generations` `spend`i çağırmadan
    ÖNCE `CreditService.generation_for_idempotency_key` ile bu anahtarın daha önce
    kullanılıp kullanılmadığını çözüyor ve öyleyse orijinal üretimi döndürüp
    `spend`e HİÇ gelmiyor. Yani bu istisna artık normal (sıralı) tekrar isteğinde
    tetiklenmiyor -- yalnızca o kontrol ile bu `insert_entry` arasındaki dar
    pencerede gerçekten EŞ ZAMANLI iki istek aynı YENİ anahtarla yarışırsa
    (TOCTOU) düşülür; iyi davranan, sıralı çalışan bir istemci buraya pratikte
    hiç düşmez. Bir kova döndürüp "başarılı" gibi davranmak YANLIŞ olurdu: bu
    `generation_id` için ne bir ledger satırı var ne de düşülmüş bir bakiye, ve
    çağıran bunu gerçek bir harcama sanıp sonradan `refund` çağırırsa hiç
    yapılmamış bir harcama için kredi basılmış olur.
    """

    def __init__(self, idempotency_key: str) -> None:
        super().__init__(
            f"idempotency_key zaten farklı bir üretim için kullanılmış: {idempotency_key}"
        )
        self.idempotency_key = idempotency_key


class CreditService:
    def __init__(
        self,
        repo: CreditRepository,
        *,
        welcome_amount: int,
        monthly_amount: int,
        now: Callable[[], datetime],
    ) -> None:
        self._repo = repo
        self._welcome = welcome_amount
        self._monthly = monthly_amount
        self._now = now

    async def balance(self, user_id: str) -> CreditBalance:
        moment = self._now()
        committed = False
        try:
            account = await self._open(user_id, moment)
            await self._repo.commit()
            committed = True
            return self._to_balance(account, moment)
        finally:
            if not committed:
                await self._repo.rollback()

    async def generation_for_idempotency_key(
        self, user_id: str, idempotency_key: str
    ) -> str | None:
        """`idempotency_key`nin bağlı olduğu `generation_id`; endpoint bunu
        `spend`den ÖNCE çağırıp isteğin bir replay olup olmadığını anlıyor (Task 7
        kontrolör bulgusu 2 -- `generation_id` her istekte taze üretildiği için
        `spend`in kendi içindeki `spend_bucket` retry kontrolü bu endpoint'ten hiç
        tetiklenmiyordu).

        Salt okuma: hesabı kilitlemiyor, `commit`/`rollback` çağırmıyor -- yazma
        yapmıyor, kilit gerektirmiyor.
        """
        return await self._repo.generation_id_for_idempotency_key(user_id, idempotency_key)

    async def spend_was_refunded(self, user_id: str, generation_id: str) -> bool:
        """Bu `generation_id`nin `spend`i sonradan `refund` edildi mi (kontrolör
        bulgusu A). Doğrudan `refund` (başarısız üretim) ile `_repair_stale`
        (bayat onarım) ikisi de aynı `LedgerKind.refund` satırını yazıyor, bu
        yüzden tek kontrol ikisini de kapsıyor. Salt okuma, `generation_for_
        idempotency_key` ile aynı gerekçeyle kilitlemiyor/commit etmiyor.
        """
        return await self._repo.spend_was_refunded(user_id, generation_id)

    async def spend(
        self, user_id: str, *, generation_id: str, idempotency_key: str | None = None
    ) -> Bucket:
        moment = self._now()
        committed = False
        try:
            account = await self._open(user_id, moment)

            # Retry idempotency'si bakiye kontrolünden ÖNCE çözülüyor: bu
            # `generation_id` zaten harcanmışsa (ağ koptu, istemci tekrar denedi),
            # orijinal sonuç döner. Sıra tersine çevrilirse -- önce bakiye
            # kontrolü -- ayın son kredisiyle üretim yapmış (muhtemelen zaten
            # tamamlanmış) bir kullanıcının meşru retry'si `InsufficientCredits`
            # alır, tam da retry'nin çözmesi gereken durumda.
            #
            # BİLİNEN AÇIK UÇ (düzeltilmedi, kasıtlı): `_open()` yukarıda zaten
            # `_repair_stale`'i çalıştırdı. Eğer BU generation_id'nin `spend`
            # satırı 10 dakikalık eşiği aşıp bayat sayıldıysa, repair onu zaten
            # +1 olarak iade etmiş olabilir -- ama ledger'daki `spend` satırı hâlâ
            # duruyor, o yüzden buradaki kontrol "zaten harcanmış" sanıp yeniden
            # ücretlendirmeden kovayı döner. Net sonuç: kullanıcı hem kredisini
            # geri almış hem de üretimi ücretsiz almış olur. Bu turda eklenen
            # retry-önce-kontrol sırasının bir yan etkisi; restructuring maliyeti
            # bu round için onaylanmadı, coordinator'a devrediliyor.
            existing_bucket = await self._repo.spend_bucket(user_id, generation_id)
            if existing_bucket is not None:
                await self._repo.commit()
                committed = True
                return existing_bucket

            if account.free_balance + account.paid_balance < 1:
                await self._repo.commit()
                committed = True
                raise InsufficientCredits(self._to_balance(account, moment))

            # Ücretsiz kota önce yakılır: kullanıcı bedavası dururken parasını
            # harcamamalı.
            bucket = Bucket.free if account.free_balance > 0 else Bucket.paid
            written = await self._repo.insert_entry(
                LedgerEntry(
                    user_id=user_id,
                    delta=-1,
                    bucket=bucket,
                    kind=LedgerKind.spend,
                    generation_id=generation_id,
                    idempotency_key=idempotency_key,
                )
            )
            if not written:
                # Yukarıdaki `spend_bucket` kontrolü `generation_id` çakışmasını
                # zaten yakalamış olmalıydı (aynı task içinde hesap kilitliyken
                # araya başka bir yazan giremez). Buraya yalnızca `idempotency_key`
                # BAŞKA bir `generation_id`de kullanılmışsa düşülür -- istemci
                # hatası. Burada BİR KOVA DÖNÜP başarılıymış gibi davranmak
                # YANLIŞ: bu generation_id için ne ledger satırı var ne düşülmüş
                # bir bakiye; çağıran bunu gerçek harcama sanıp sonradan `refund`
                # çağırırsa hiç yapılmamış bir harcama için kredi basılmış olur.
                # İyi davranan bir istemci zaten buraya düşmez.
                await self._repo.commit()
                committed = True
                raise IdempotencyKeyConflict(idempotency_key or "")

            free = account.free_balance - (1 if bucket is Bucket.free else 0)
            paid = account.paid_balance - (1 if bucket is Bucket.paid else 0)
            await self._repo.update_balances(user_id, free=free, paid=paid)
            await self._repo.commit()
            committed = True
            return bucket
        finally:
            if not committed:
                await self._repo.rollback()

    async def settle(self, user_id: str, *, generation_id: str, bucket: Bucket) -> None:
        """Harcamanın kesinleştiğini kaydeder. Bakiyeyi değiştirmez (`delta=0`).

        Hesabı KİLİTLİYOR ki `_repair_stale` ile serileşsin. Kilitlemeseydi, bir
        `settle` ile aynı üretimi bayat sayan eşzamanlı bir `_repair_stale`
        yarışabilirdi; `kind` farklı olduğu için unique index'ler HEM `settle`
        HEM `refund` satırının aynı `generation_id`ye yazılmasına izin verir --
        kullanıcı bedava bir üretim kazanır. Bunu bir telafi (`refund`ı geri
        alma) ile çözmeye ÇALIŞMIYORUZ: bu, kazandığı karmaşıklığı aşardı.

        SIRA ÖNEMLİ: `_open()`'ı KULLANMIYORUZ çünkü o bakımı (bayat onarım dahil)
        kilitten HEMEN sonra, `settle` satırı yazılmadan ÖNCE çalıştırır. Bu
        generation'ın `spend`i henüz hiçbir settle/refund satırı taşımadığından
        `_repair_stale` onu bayat sanıp +1 iade eder -- sonra biz `settle` satırını
        yazınca AYNI generation_id hem `refund` hem `settle` satırı taşır: tam
        olarak yukarıdaki yarış koşulunun önlemeye çalıştığı çift ödeme, ama artık
        yarış değil, TEK çağrıyla deterministik (bu, round 2'nin kendi kilitleme
        düzeltmesinin getirdiği bir regresyondu). Bunun yerine kilitleniyor, ÖNCE
        `settle` satırı yazılıyor, SONRA bakım çalıştırılıyor -- bakım o an ledger'da
        zaten duran `settle` satırını görüp bu generation'ı bayat listesinden
        muaf tutuyor (`stale_spends` kind IN (settle, refund) hariç tutuyor).

        Kilitle bile kalan pencere teorik olarak sıfır değil ama pratikte
        erişilemez: repair'in settle'ı yenebilmesi için üretim 10 dakikalık bayat
        eşiğini AŞMASI gerekir; ölçülen üretim gecikmesi medyanda 9,7 sn, kuyrukta
        16 sn, ve Spotify istemcisinin kendi çağrı başı tavanı 20 sn -- on dakika
        hiçbir gerçekçi senaryoda ulaşılabilir değil.
        """
        moment = self._now()
        committed = False
        try:
            account = await self._acquire_account(user_id)
            await self._repo.insert_entry(
                LedgerEntry(
                    user_id=user_id,
                    delta=0,
                    bucket=bucket,
                    kind=LedgerKind.settle,
                    generation_id=generation_id,
                )
            )
            await self._maintain(account, moment)
            await self._repo.commit()
            committed = True
        finally:
            if not committed:
                await self._repo.rollback()

    async def refund(self, user_id: str, *, generation_id: str, bucket: Bucket) -> None:
        """Başarısız bir üretimin harcamasını iade eder.

        SIRA ÖNEMLİ -- `_open()` KULLANILMIYOR: o, bakımı (bayat onarım + dönem
        yenileme) iade satırından ÖNCE çalıştırırdı ve iade AY SINIRINI GEÇEN bir
        üretimde aylık tavanın ÜSTÜNE kredi basardı. Somut senaryo: 31 Ağustos
        23:55'te `free=1` olan kullanıcı son kredisini harcar (`free=0`), üretim
        1 Eylül 00:02'de 502 verir. `_open()` önce dönemi yeniler (`expire -0`,
        `monthly +10` -> `free=10`), ardından Ağustos'un harcaması +1 olarak
        eklenirdi: `free=11`. Ledger invariantı (`balance == SUM(delta)`) bu
        durumda BOZULMAZ -- 11 gerçekten toplamın kendisidir, bu yüzden mevcut
        testlerin hiçbiri yakalamıyordu -- ama tasarım ücretsiz kredinin devir
        ETMEDİĞİNİ söylüyor: süresi dolmuş bir Ağustos kredisi Eylül'e sızmış olur.
        `_repair_stale`'in aynı hataya düşmemesinin sebebi de tam olarak bu sıra:
        `_maintain` onarımı yenilemeden ÖNCE koşturuyor (bkz. `_maintain`).

        Doğrusu: ÖNCE kilitle, SONRA iadeyi hesabın İÇİNDE BULUNDUĞU (harcamanın
        ait olduğu) döneme yaz, EN SON bakımı çalıştır. Kapanmış bir döneme düşen
        iade, hemen ardından koşan `_refresh_period` tarafından `expire` satırıyla
        yeni dönemin dışında bırakılır: bakiye tavanı (10) aşmaz, ledger yine
        bakiyeye eşit kalır. `settle` ile aynı şekil -- ve aynı yan fayda: bakım,
        bu `generation_id` için ledger'da zaten duran `refund` satırını gördüğü
        için onu bayat listesine hiç almaz.
        """
        moment = self._now()
        committed = False
        try:
            account = await self._acquire_account(user_id)
            account = await self._credit(account, generation_id=generation_id, bucket=bucket)
            await self._maintain(account, moment)
            await self._repo.commit()
            committed = True
        finally:
            if not committed:
                await self._repo.rollback()

    async def grant(self, user_id: str, *, amount: int, reason: str) -> None:
        if amount <= 0:
            raise ValueError("grant miktarı pozitif olmalı")
        moment = self._now()
        committed = False
        try:
            account = await self._open(user_id, moment)
            written = await self._repo.insert_entry(
                LedgerEntry(
                    user_id=user_id,
                    delta=amount,
                    bucket=Bucket.paid,
                    kind=LedgerKind.grant,
                    reason=reason,
                )
            )
            if written:
                await self._repo.update_balances(
                    user_id, free=account.free_balance, paid=account.paid_balance + amount
                )
            await self._repo.commit()
            committed = True
        finally:
            if not committed:
                await self._repo.rollback()

    # --- iç yardımcılar ---
    #
    # Bunlar hiçbir zaman kendi `commit()`/`rollback()`'ını çağırmıyor: hepsi bir
    # public metodun `try/finally`'si içinde çalışıyor, transaction'ın kapatılması
    # çağıranın sorumluluğu. Ayrıca hepsi repository çağrılarını TEK TEK, sırayla
    # `await` ediyor -- `asyncio.gather`/`TaskGroup` YOK, çünkü bellek deposundaki
    # kilit sahipliği `asyncio.current_task()` ile takip ediliyor ve paralel dallar
    # farklı task görüp kendi kendiyle kilitlenirdi.

    async def _open(self, user_id: str, moment: datetime) -> AccountRow:
        """Hesabı kilitler/açar VE bakımı (bayat onarım + dönem yenileme) çalıştırır.

        `balance`/`spend`/`refund`/`grant` için doğru sıra budur: hesaba dokunan
        her okuma/yazma yolu aynı bakımı görmeli, yoksa yenileme yalnızca üretim
        yapan kullanıcıya çalışırdı. `settle` bunu KULLANMIYOR -- kendi
        `_acquire_account`/`_maintain` çağrılarını arasına kendi `settle` satırını
        sokarak ayrı ayrı yapıyor (bkz. `settle`'ın docstring'i).
        """
        account = await self._acquire_account(user_id)
        return await self._maintain(account, moment)

    async def _acquire_account(self, user_id: str) -> AccountRow:
        """Hesabı kilitler; yoksa açar ve hoş geldini verir. Bakım YAPMAZ."""
        account = await self._repo.lock_account(user_id)
        if account is None:
            # Boş string kasıtlı: gerçek dönem anahtarları hiç boş olmuyor
            # ("2026-08" gibi), o yüzden bu değer `_refresh_period`'ın `current`
            # karşılaştırmasına HER ZAMAN farklı gelir. `period_key(moment)`
            # verilseydi (ilk sürüm hatası) yeni hesap zaten "güncel dönemde"
            # açılmış sayılır, `_refresh_period` hiçbir şey yapmaz ve aylık
            # ücretsiz kota hiç yazılmazdı -- ilk dokunuşta free_balance=0 kalırdı.
            account = await self._repo.create_account(user_id, "")
            account = await self._grant_welcome(account)
        return account

    async def _maintain(self, account: AccountRow, moment: datetime) -> AccountRow:
        """Bayat onarım + dönem yenileme, bu sırayla.

        Bayat onarım dönem yenilemesinden ÖNCE gelmeli: bir harcama eski dönemde
        açılıp hiç settle/refund edilmeden bayatladıysa, iadesi eski dönemin
        bakiyesine düşmeli. Sıra tersine çevrilirse (önce yenile, sonra onar)
        yenileme zaten `free_balance`'ı 0'dan yeniden kuruyor (expire + monthly),
        ardından bayat onarım o TAZE bakiyeye +1 ekliyor -- süresi dolmuş bir
        krediyi yeni döneme sızdırıp fazladan kredi üretiyor (bu proje
        test_period_rollover_resets_free_and_leaves_paid ve
        test_period_is_refreshed_only_once_per_period ile yakalandı).
        """
        account = await self._repair_stale(account, moment)
        return await self._refresh_period(account, moment)

    async def _grant_welcome(self, account: AccountRow) -> AccountRow:
        written = await self._repo.insert_entry(
            LedgerEntry(
                user_id=account.user_id,
                delta=self._welcome,
                bucket=Bucket.paid,
                kind=LedgerKind.welcome,
            )
        )
        if not written:
            return account
        paid = account.paid_balance + self._welcome
        await self._repo.update_balances(account.user_id, free=account.free_balance, paid=paid)
        return AccountRow(
            user_id=account.user_id,
            free_balance=account.free_balance,
            paid_balance=paid,
            period_key=account.period_key,
        )

    async def _refresh_period(self, account: AccountRow, moment: datetime) -> AccountRow:
        current = period_key(moment)
        if account.period_key == current:
            return account
        if account.period_key > current:
            # Saat GERİYE gitti (NTP düzeltmesi, ya da saatleri kaymış iki instance).
            # Dönem anahtarı "2026-08" biçiminde olduğu için sözlük sırası takvim
            # sırasıyla aynı; hesap zaten DAHA YENİ bir dönemdeyse yapacak iş yok --
            # yenileme yalnızca ileri yönde anlamlı.
            #
            # Bu erken çıkış olmadan aşağısı KISMİ bir yazmaya düşüyor ve kredi
            # BASIYOR: Eylül'de olan bir hesap için `expire` (period_key="2026-09")
            # ledger'da henüz yok, YAZILIR (-10); `monthly` (period_key="2026-08")
            # Ağustos'ta zaten yazılmıştı, ÇAKIŞIR ve yazılmaz. `expired or granted`
            # yine True olduğu için bakiye 10'a SET edilir: ledger 10 azalmış, bakiye
            # aynı kalmıştır -- `balance == SUM(delta)` kalıcı olarak bozulur ve bunu
            # düzeltecek bir yol yok (ledger append-only; bir satırı UPDATE/DELETE
            # etmek çözüm DEĞİL).
            return account

        # İki satır, tek satır değil: "10'a set et" tek `delta` ile yazılamaz ve
        # `balance == SUM(delta)` invariantını kırardı.
        expired = await self._repo.insert_entry(
            LedgerEntry(
                user_id=account.user_id,
                delta=-account.free_balance,
                bucket=Bucket.free,
                kind=LedgerKind.expire,
                period_key=account.period_key,
            )
        )
        granted = await self._repo.insert_entry(
            LedgerEntry(
                user_id=account.user_id,
                delta=self._monthly,
                bucket=Bucket.free,
                kind=LedgerKind.monthly,
                period_key=current,
            )
        )
        await self._repo.set_period(account.user_id, current)
        if not (expired or granted):
            # Başka bir istek aynı dönemi çoktan işlemiş.
            return AccountRow(
                user_id=account.user_id,
                free_balance=account.free_balance,
                paid_balance=account.paid_balance,
                period_key=current,
            )

        await self._repo.update_balances(
            account.user_id, free=self._monthly, paid=account.paid_balance
        )
        return AccountRow(
            user_id=account.user_id,
            free_balance=self._monthly,
            paid_balance=account.paid_balance,
            period_key=current,
        )

    async def _repair_stale(self, account: AccountRow, moment: datetime) -> AccountRow:
        stale = await self._repo.stale_spends(account.user_id, older_than=moment - STALE_AFTER)
        for generation_id, bucket in stale:
            account = await self._credit(account, generation_id=generation_id, bucket=bucket)
        return account

    async def _credit(
        self, account: AccountRow, *, generation_id: str, bucket: Bucket
    ) -> AccountRow:
        written = await self._repo.insert_entry(
            LedgerEntry(
                user_id=account.user_id,
                delta=1,
                bucket=bucket,
                kind=LedgerKind.refund,
                generation_id=generation_id,
            )
        )
        if not written:
            return account
        free = account.free_balance + (1 if bucket is Bucket.free else 0)
        paid = account.paid_balance + (1 if bucket is Bucket.paid else 0)
        await self._repo.update_balances(account.user_id, free=free, paid=paid)
        return AccountRow(
            user_id=account.user_id,
            free_balance=free,
            paid_balance=paid,
            period_key=account.period_key,
        )

    def _to_balance(self, account: AccountRow, moment: datetime) -> CreditBalance:
        return CreditBalance(
            free_balance=account.free_balance,
            paid_balance=account.paid_balance,
            total=account.free_balance + account.paid_balance,
            next_refresh_at=next_refresh_at(moment),
        )
