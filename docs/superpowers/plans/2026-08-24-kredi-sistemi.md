# Kredi Sistemi Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Playlist üretimini ücretsizden kredi tabanlına çevirmek: hoş geldin 15 kredi, aylık yenilenen 10 ücretsiz kredi, üretim başına 1 kredi.

**Architecture:** İki bakiye kovası (`free` yenilenir, `paid` bitmez) tek `credit_accounts` satırında; `credit_ledger` append-only otorite. Harcama `SELECT ... FOR UPDATE` altında peşin düşülüyor, başarıda `settle` (delta=0) satırıyla kesinleşiyor, hatada `refund` ile geri veriliyor. Dönem yenilemesi ve bayat rezervasyon onarımı cron değil, hesaba her dokunuşta tembel çalışıyor.

**Tech Stack:** FastAPI, SQLAlchemy 2 (async), Alembic, PostgreSQL/Supabase, pytest; mobil tarafta Expo Router + React Query + zustand.

**Spec:** `docs/superpowers/specs/2026-08-24-kredi-sistemi-design.md`

## Global Constraints

- **Ekonomi sabitleri:** üretim 1 kredi, hoş geldin **15** (`paid` kovası), aylık ücretsiz **10** (`free` kovası). Hepsi `Settings`'ten okunur, koda gömülmez.
- **Zaman dilimi:** dönem sınırı **UTC+03 sabit offset** (`timezone(timedelta(hours=3))`). `zoneinfo.ZoneInfo` KULLANMA — Windows'ta `tzdata` paketi gerekiyor, repoda yok ve yeni bağımlılık eklemek kullanıcı onayına tabi. Türkiye 2016'dan beri kalıcı UTC+3, sabit offset doğru sonucu veriyor.
- **Ledger append-only:** `credit_ledger` satırı asla UPDATE veya DELETE edilmez. Bakiye değişimi her zaman yeni satır.
- **Invariant:** `credit_accounts.free_balance == SUM(delta WHERE bucket='free')`, aynısı `paid` için. Her testte doğrulanabilir olmalı.
- **Tekillik veritabanında:** hoş geldin, dönem yenilemesi, üretim başına harcama/iade/settle ve idempotency anahtarı partial unique index'lerle korunuyor; uygulama mantığıyla değil.
- **Zaman enjekte edilir:** servis içinde `datetime.now()` çağrılmaz, `now: Callable[[], datetime]` parametresi kullanılır.
- **Türkçe kullanıcı metinleri.** Hata mesajları ve arayüz metinleri Türkçe. Büyük harf gerekiyorsa `upperTr` (mobil) — `toUpperCase()` "i"yi noktasız "I" yapıyor.
- **Mobilde ekran dosyalarında hex renk YOK.** Bütün renkler `src/theme/tokens.ts`'ten (`arayuz-yenileme` spec'inin değişmezi).
- **Mobilde test altyapısı yok.** Saf mantık `src/lib/format.ts` içine konur, ekran kodu test edilmez.
- **Doğrulama komutları:** `pnpm api:test`, `pnpm api:migrate:check`, `pnpm -r lint`, `pnpm -r typecheck`.

---

## File Structure

**Oluşturulacak:**

| Dosya | Sorumluluk |
|---|---|
| `apps/api/app/services/credits/period.py` | Saf dönem mantığı: `period_key`, `next_refresh_at` |
| `apps/api/app/models/credits.py` | `CreditAccount`, `CreditLedgerEntry` ORM modelleri |
| `apps/api/migrations/versions/0011_credits.py` | İki tablo + partial unique index'ler |
| `apps/api/app/schemas/credits.py` | `CreditBalance`, `LedgerKind`, `Bucket` |
| `apps/api/app/services/credits/service.py` | `CreditService`: hesap açma, dönem yenileme, harcama, settle, iade, bayat onarım |
| `apps/api/app/services/credits/__init__.py` | Dışa açılan isimler |
| `apps/api/app/api/v1/credits.py` | `GET /credits` |
| `apps/api/scripts/grant_credits.py` | Elle bakiye verme (ölçüm hesabı) |
| `apps/api/tests/test_credits_period.py` | Dönem mantığı testleri |
| `apps/api/tests/test_credits_service.py` | Servis davranış testleri |
| `apps/api/tests/test_credits_api.py` | Uç testleri (402, GET /credits, idempotency) |
| `apps/api/tests/sql/test_credits_concurrency.py` | `FOR UPDATE` yarış testi (TEST_DATABASE_URL) |

**Değiştirilecek:**

| Dosya | Değişiklik |
|---|---|
| `apps/api/app/core/config.py` | `credits_enforced`, `credits_welcome_amount`, `credits_monthly_amount` |
| `apps/api/app/repositories/protocols.py` | `CreditRepository` protokolü |
| `apps/api/app/repositories/memory.py` | `InMemoryCreditRepository` |
| `apps/api/app/repositories/sql.py` | `SqlCreditRepository` |
| `apps/api/app/api/dependencies.py` | `CreditServiceDep` |
| `apps/api/app/api/v1/router.py` | credits router kaydı |
| `apps/api/app/api/v1/generations.py` | 402 kontrolü, `settle`, iade sarmalayıcı, `generation_id` yukarı |
| `apps/mobile/src/lib/query.ts` | (Task 1) oturum değişiminde cache temizliği |
| `apps/mobile/src/lib/auth.ts` | (Task 1) `onAuthStateChange`'de kullanıcı kimliği takibi |
| `apps/mobile/src/lib/types.ts` | `CreditBalance` |
| `apps/mobile/src/lib/api.ts` | `getCredits`, `ApiError.body` |
| `apps/mobile/src/lib/format.ts` | `nextRefreshLabel` |
| `apps/mobile/src/app/index.tsx` | Bakiye göstergesi, "kredin bitti" durumu, 402 yanıtı |

`period.py` bilerek ayrı ve saf: dönem mantığı tek başına test edilebilmeli, yoksa her dönem testi bir repo ve transaction kurmak zorunda kalır.

`generations.py` şu an 400+ satır ve 15 dependency alıyor. Kredi mantığı **oraya gömülmüyor**: `CreditService` tek dependency olarak giriyor, endpoint üç çağrı görüyor (`spend`, `settle`, `refund`).

---

### Task 1: Oturum değişiminde React Query cache temizliği

Spec §9.1. Bu **kredi işi değil ama ilk sırada**: bakiye de bir sorgu anahtarı olacak ve mevcut sızıntı kredi sistemiyle birlikte "yeni kullanıcı bir an başkasının bakiyesini görür"e dönüşüyor. ROADMAP Faz 5'te 2026-08-20'den beri kayıtlı, canlıda gözlendi.

**Files:**
- Modify: `apps/mobile/src/lib/auth.ts`
- Modify: `apps/mobile/src/lib/query.ts`

**Interfaces:**
- Consumes: yok (ilk task)
- Produces: `queryClient` oturum değiştiğinde temizlenmiş olur; sonraki task'lar `['credits']` anahtarını güvenle kullanır

- [ ] **Step 1: `initAuth`'u kullanıcı kimliğini izleyecek şekilde değiştir**

`apps/mobile/src/lib/auth.ts` içinde `initAuth`'u değiştir:

```ts
import { queryClient } from './query';

/** Oturum aboneliğini başlatır. Döndürdüğü fonksiyon aboneliği kapatır. */
export function initAuth(): () => void {
  // Hangi kullanıcının verisinin cache'te olduğunu izliyoruz. `queryClient` modül
  // seviyesinde singleton, yani oturum değişince ÖNCEKİ kullanıcının verisi
  // `staleTime: 30_000` boyunca taze sayılıp render ediliyor. Canlı gözlem
  // (2026-08-20): yeni açılan hesapta eski hesabın 4 playlist'i göründü. Kredi
  // bakiyesi de bir sorgu anahtarı olacağı için bu, para gösteren bir hataya döner.
  let cachedUserId: string | null = null;

  const apply = (session: Session | null): void => {
    const nextUserId = session?.user?.id ?? null;
    if (nextUserId !== cachedUserId) {
      queryClient.clear();
      cachedUserId = nextUserId;
    }
    useAuth.getState().setSession(session);
  };

  void supabase.auth.getSession().then(({ data }) => {
    apply(data.session);
  });

  const { data } = supabase.auth.onAuthStateChange((_event, session) => {
    apply(session);
  });

  return () => data.subscription.unsubscribe();
}
```

- [ ] **Step 2: Sorgu anahtarlarını kullanıcı kimliğiyle kapsamla (derinlikte savunma)**

`apps/mobile/src/lib/query.ts` içine yardımcı ekle:

```ts
import { QueryClient } from '@tanstack/react-query';

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      staleTime: 30_000,
    },
  },
});

/**
 * Sorgu anahtarını kullanıcıya kapsamlar: `userKey(id, 'generations')`.
 *
 * `queryClient.clear()` (auth.ts) birinci savunma; bu ikincisi. Temizlik bir
 * yarışta geç kalırsa bile farklı kullanıcının anahtarı farklı olduğu için
 * önceki kullanıcının verisi okunmaz.
 */
export function userKey(userId: string | null, ...parts: readonly string[]): readonly unknown[] {
  return [userId ?? 'anon', ...parts];
}
```

- [ ] **Step 3: Mevcut sorguları `userKey` ile kapsamla**

`apps/mobile/src/app/index.tsx`, `apps/mobile/src/app/archive.tsx`, `apps/mobile/src/app/result/[id].tsx` ve `apps/mobile/src/app/settings/integrations.tsx` içindeki her `useQuery({ queryKey: [...] })` çağrısını `userKey` kullanacak şekilde güncelle. Örneğin:

```ts
const userId = useAuth((s) => s.session?.user?.id ?? null);

const spotify = useQuery({
  queryKey: userKey(userId, 'spotify-status'),
  queryFn: api.getSpotifyStatus,
});
```

`invalidateQueries` çağrıları da aynı anahtarı kullanmalı.

- [ ] **Step 4: Doğrula**

Run: `pnpm -r typecheck && pnpm -r lint`
Expected: sıfır hata.

Elle doğrulama (mobilde test altyapısı yok): iki hesapla giriş yap, ilkinde geçmiş dolu olsun, çıkış yapıp ikinciyle gir — ana ekranda ve arşivde ilk hesabın playlist'leri **görünmemeli**.

- [ ] **Step 5: Commit**

```bash
git add apps/mobile/src/lib/auth.ts apps/mobile/src/lib/query.ts apps/mobile/src/app
git commit -m "fix(mobil): oturum degisiminde React Query cachei temizlenmiyordu

queryClient modul seviyesinde singleton ve signOut yalnizca supabase.auth.signOut
cagiriyordu; staleTime 30 sn ile yeni kullanici onceki kullanicinin verisini taze
sayilmis halde goruyordu (canli gozlem 2026-08-20). Kimlik degisiminde clear() +
derinlikte savunma olarak sorgu anahtarlari kullaniciya kapsamlandi."
```

---

### Task 2: Dönem mantığı (saf modül)

**Files:**
- Create: `apps/api/app/services/credits/__init__.py`
- Create: `apps/api/app/services/credits/period.py`
- Test: `apps/api/tests/test_credits_period.py`

**Interfaces:**
- Consumes: yok
- Produces: `period_key(moment: datetime) -> str` ve `next_refresh_at(moment: datetime) -> datetime`; Task 5 ve Task 6 bunları kullanır

- [ ] **Step 1: Failing test yaz**

`apps/api/tests/test_credits_period.py`:

```python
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


def test_offset_is_fixed_utc_plus_three() -> None:
    # tzdata'ya bağımlı olmadığımızın testi: Türkiye 2016'dan beri kalıcı UTC+3.
    assert ISTANBUL.utcoffset(None) == timedelta(hours=3)
    assert ISTANBUL == timezone(timedelta(hours=3))
```

- [ ] **Step 2: Testi koş, başarısız olduğunu gör**

Run: `cd apps/api && python -m pytest tests/test_credits_period.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.credits'`

- [ ] **Step 3: Modülü yaz**

`apps/api/app/services/credits/__init__.py`:

```python
"""Kredi sistemi (spec: docs/superpowers/specs/2026-08-24-kredi-sistemi-design.md)."""
```

`apps/api/app/services/credits/period.py`:

```python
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
```

- [ ] **Step 4: Testi koş, geçtiğini gör**

Run: `cd apps/api && python -m pytest tests/test_credits_period.py -v`
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/credits apps/api/tests/test_credits_period.py
git commit -m "feat(kredi): donem mantigi -- ay siniri Istanbul takviminde

zoneinfo yerine sabit UTC+03: Windows'ta zoneinfo tzdata paketi istiyor (repoda
yok, yeni bagimlilik kullanici onayina tabi) ve Turkiye 2016'dan beri kalici UTC+3.
UTC siniri yenilemeyi ayin son gunu 21:00'de yapardi ve bu kullaniciya aciklanamaz."
```

---

### Task 3: Şema — modeller ve migration 0011

**Files:**
- Create: `apps/api/app/models/credits.py`
- Create: `apps/api/migrations/versions/0011_credits.py`
- Modify: `apps/api/app/core/config.py`

**Interfaces:**
- Consumes: yok
- Produces: `CreditAccount` (`user_id`, `free_balance`, `paid_balance`, `period_key`, `created_at`, `updated_at`), `CreditLedgerEntry` (`id`, `user_id`, `delta`, `bucket`, `kind`, `generation_id`, `period_key`, `idempotency_key`, `reason`, `created_at`); `Settings.credits_enforced`, `Settings.credits_welcome_amount`, `Settings.credits_monthly_amount`

- [ ] **Step 1: ORM modellerini yaz**

`apps/api/app/models/credits.py`:

```python
"""Kredi hesabı ve ledger ORM modelleri.

`credit_ledger` append-only otorite; `credit_accounts` ondan türetilmiş hızlı okuma
ve kilit hedefi. İkisi her zaman aynı transaction'da güncellenir.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class CreditAccount(Base):
    __tablename__ = "credit_accounts"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    # İki kova: `free` her dönem başında set edilir ve devretmez, `paid` bitmez.
    # Tek sayıda anlatılamaz — "aylık yenilenir" ile "hoş geldin paketi senindir"
    # farklı yaşam döngüleri.
    free_balance: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    paid_balance: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    period_key: Mapped[str] = mapped_column(String(7), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        # Uygulama mantığında bir hata olsa bile negatif bakiye oluşamasın:
        # yarış durumuna karşı ikinci savunma.
        CheckConstraint("free_balance >= 0", name="free_balance_non_negative"),
        CheckConstraint("paid_balance >= 0", name="paid_balance_non_negative"),
    )


class CreditLedgerEntry(Base):
    __tablename__ = "credit_ledger"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    delta: Mapped[int] = mapped_column(Integer, nullable=False)
    bucket: Mapped[str] = mapped_column(String(4), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    # FK YOK, bilerek: generations.py üretim satırını YALNIZCA başarıdan sonra
    # yazıyor, kredi ise en başta düşülüyor — FK olsaydı `spend` var olmayan bir
    # satıra referans verip patlardı. Ayrıca ledger append-only para geçmişi;
    # başka bir tablonun yaşam döngüsüne bağlanmamalı.
    generation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    period_key: Mapped[str | None] = mapped_column(String(7), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint("bucket IN ('free', 'paid')", name="bucket_valid"),
        CheckConstraint(
            "kind IN ('welcome', 'monthly', 'expire', 'grant', 'purchase', "
            "'spend', 'settle', 'refund')",
            name="kind_valid",
        ),
        # Aşağıdaki tekillikler UYGULAMADA değil VERİTABANINDA: para sisteminde
        # "iki kez çalışmaz çünkü kodu öyle yazdım" yeterli bir garanti değil.
        Index(
            "uq_credit_ledger_welcome",
            "user_id",
            unique=True,
            postgresql_where=text("kind = 'welcome'"),
        ),
        Index(
            "uq_credit_ledger_period",
            "user_id",
            "kind",
            "period_key",
            unique=True,
            postgresql_where=text("kind IN ('monthly', 'expire')"),
        ),
        Index(
            "uq_credit_ledger_generation",
            "generation_id",
            "kind",
            unique=True,
            postgresql_where=text("generation_id IS NOT NULL"),
        ),
        Index(
            "uq_credit_ledger_idempotency",
            "user_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
        Index("ix_credit_ledger_user_created", "user_id", text("created_at DESC")),
    )
```

- [ ] **Step 2: Modeli `app/models/__init__.py`'ye kaydet**

`apps/api/app/models/__init__.py` içindeki mevcut import listesine ekle (Alembic autogenerate'in tabloları görmesi için şart):

```python
from app.models.credits import CreditAccount, CreditLedgerEntry
```

`__all__` listesi varsa `"CreditAccount"` ve `"CreditLedgerEntry"` girdilerini de ekle.

- [ ] **Step 3: Ayarları ekle**

`apps/api/app/core/config.py` içinde, `Settings` sınıfına yeni bir bölüm ekle (mevcut bölüm yorumu stiline uyarak):

```python
    # --- Kredi sistemi (spec 2026-08-24) ---
    # Kaçış kapısı: bu özellik hatalı davranırsa BÜTÜN kullanıcıları üründen
    # kilitler. `false` iken ledger yine yazılır, yalnızca 402 atılmaz — yani
    # kapatmak veriyi bozmuyor. Global; kullanıcı bazlı muafiyet bilinçli olarak
    # YOK (production'a sızan bedava kredi kod yolu olmasın, spec §6.2).
    credits_enforced: bool = True
    credits_welcome_amount: int = 15
    credits_monthly_amount: int = 10
```

- [ ] **Step 4: Migration'ı üret ve elden geçir**

Run: `cd apps/api && python -m alembic revision --autogenerate -m "credits"`

Üretilen dosyayı `0011_credits.py` olarak yeniden adlandır, `revision = '0011'` ve `down_revision = '0010'` olduğundan emin ol. Autogenerate partial index'lerin `postgresql_where`'ini üretir ama gözden geçir; beklenen `upgrade()` gövdesi:

```python
def upgrade() -> None:
    op.create_table(
        'credit_accounts',
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('free_balance', sa.Integer(), server_default='0', nullable=False),
        sa.Column('paid_balance', sa.Integer(), server_default='0', nullable=False),
        sa.Column('period_key', sa.String(length=7), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('free_balance >= 0', name=op.f('ck_credit_accounts_free_balance_non_negative')),
        sa.CheckConstraint('paid_balance >= 0', name=op.f('ck_credit_accounts_paid_balance_non_negative')),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_credit_accounts_user_id_users'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id', name=op.f('pk_credit_accounts')),
    )
    op.create_table(
        'credit_ledger',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('delta', sa.Integer(), nullable=False),
        sa.Column('bucket', sa.String(length=4), nullable=False),
        sa.Column('kind', sa.String(length=16), nullable=False),
        sa.Column('generation_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('period_key', sa.String(length=7), nullable=True),
        sa.Column('idempotency_key', sa.String(length=128), nullable=True),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("bucket IN ('free', 'paid')", name=op.f('ck_credit_ledger_bucket_valid')),
        sa.CheckConstraint(
            "kind IN ('welcome', 'monthly', 'expire', 'grant', 'purchase', 'spend', 'settle', 'refund')",
            name=op.f('ck_credit_ledger_kind_valid'),
        ),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_credit_ledger_user_id_users'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_credit_ledger')),
    )
    op.create_index('uq_credit_ledger_welcome', 'credit_ledger', ['user_id'], unique=True, postgresql_where=sa.text("kind = 'welcome'"))
    op.create_index('uq_credit_ledger_period', 'credit_ledger', ['user_id', 'kind', 'period_key'], unique=True, postgresql_where=sa.text("kind IN ('monthly', 'expire')"))
    op.create_index('uq_credit_ledger_generation', 'credit_ledger', ['generation_id', 'kind'], unique=True, postgresql_where=sa.text('generation_id IS NOT NULL'))
    op.create_index('uq_credit_ledger_idempotency', 'credit_ledger', ['user_id', 'idempotency_key'], unique=True, postgresql_where=sa.text('idempotency_key IS NOT NULL'))
    op.create_index('ix_credit_ledger_user_created', 'credit_ledger', ['user_id', sa.text('created_at DESC')], unique=False)


def downgrade() -> None:
    op.drop_index('ix_credit_ledger_user_created', table_name='credit_ledger')
    op.drop_index('uq_credit_ledger_idempotency', table_name='credit_ledger')
    op.drop_index('uq_credit_ledger_generation', table_name='credit_ledger')
    op.drop_index('uq_credit_ledger_period', table_name='credit_ledger')
    op.drop_index('uq_credit_ledger_welcome', table_name='credit_ledger')
    op.drop_table('credit_ledger')
    op.drop_table('credit_accounts')
```

**Veri doldurma YOK.** Mevcut kullanıcılar bir sonraki isteklerinde hesaplarını ve 15 kredilerini alacak (spec §5.1); tablo boş deploy edilebilir olmalı ki geri alınabilir olsun.

- [ ] **Step 5: Migration'ın modelle uyuştuğunu doğrula**

Run: `pnpm api:migrate:check`
Expected: "No changes detected" benzeri temiz çıktı (autogenerate ile model arasında fark kalmamalı).

Run: `cd apps/api && python -m pytest -q`
Expected: mevcut suite geçmeye devam ediyor (613+ test, yeni tablo kimseyi kırmamalı).

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/models/credits.py apps/api/app/models/__init__.py apps/api/migrations/versions/0011_credits.py apps/api/app/core/config.py
git commit -m "feat(kredi): sema -- credit_accounts + credit_ledger (migration 0011)

Iki kova tek hesap satirinda; ledger append-only otorite. Tekillikler partial
unique indexlerle veritabaninda: hos geldin tek sefer, donem yenilemesi tek sefer,
uretim basina harcama/settle/iade tek sefer, idempotency anahtari tek sefer.

generation_id'de FK yok: uretim satiri yalnizca basaridan sonra yaziliyor, kredi
en basta dusuluyor. CHECK (>= 0) yaris durumuna karsi ikinci savunma.

Migration veri doldurmuyor -- mevcut kullanicilar bir sonraki isteklerinde hesabini
aliyor, yani bos tabloyla deploy edilebilir ve geri alinabilir."
```

---

### Task 4: Repository katmanı

**Files:**
- Modify: `apps/api/app/repositories/protocols.py`
- Modify: `apps/api/app/repositories/memory.py`
- Modify: `apps/api/app/repositories/sql.py`
- Create: `apps/api/app/schemas/credits.py`

**Interfaces:**
- Consumes: Task 3'ün `CreditAccount`, `CreditLedgerEntry` modelleri
- Produces: `CreditRepository` protokolü — `lock_account`, `create_account`, `insert_entry`, `update_balances`, `set_period`, `stale_spends`, `ledger_totals`, `commit`; `AccountRow` ve `LedgerEntry` dataclass'ları; `Bucket`/`LedgerKind` StrEnum'ları

- [ ] **Step 1: Şemaları yaz**

`apps/api/app/schemas/credits.py`:

```python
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
```

- [ ] **Step 2: Protokolü yaz**

`apps/api/app/repositories/protocols.py` dosyasının sonuna ekle (üstteki import bloğuna `from dataclasses import dataclass` ve `from app.schemas.credits import Bucket, LedgerKind` gerekiyorsa ekle):

```python
@dataclass(frozen=True)
class AccountRow:
    user_id: str
    free_balance: int
    paid_balance: int
    period_key: str


@dataclass(frozen=True)
class LedgerEntry:
    user_id: str
    delta: int
    bucket: Bucket
    kind: LedgerKind
    generation_id: str | None = None
    period_key: str | None = None
    idempotency_key: str | None = None
    reason: str | None = None


class CreditRepository(Protocol):
    async def lock_account(self, user_id: str) -> AccountRow | None:
        """Hesabı satır kilidiyle okur (SQL'de `SELECT ... FOR UPDATE`).

        Kilit, çağıranın transaction'ı bitene kadar sürer. Kilitsiz okuma 1 kredili
        kullanıcının paralel isteklerle birden çok üretim almasına izin verir.
        """
        ...

    async def create_account(self, user_id: str, period_key: str) -> AccountRow:
        """Hesabı sıfır bakiyeyle açar ve kilitli döner. Varsa mevcut olanı döner."""
        ...

    async def insert_entry(self, entry: LedgerEntry) -> bool:
        """Ledger satırı yazar. Unique index çakışırsa False döner (satır zaten var)."""
        ...

    async def update_balances(self, user_id: str, *, free: int, paid: int) -> None: ...

    async def set_period(self, user_id: str, period_key: str) -> None:
        """Hesabın dönem damgasını günceller. Bakiyeye dokunmaz."""
        ...

    async def stale_spends(
        self, user_id: str, *, older_than: datetime
    ) -> list[tuple[str, Bucket]]:
        """`settle` ve `refund` satırı olmayan, verilen andan eski `spend`'ler.

        `(generation_id, bucket)` çiftleri döner; iade harcamanın çıktığı kovaya
        geri gitmeli.
        """
        ...

    async def ledger_totals(self, user_id: str) -> tuple[int, int]:
        """`(free_toplam, paid_toplam)` — invariant testi için."""
        ...

    async def commit(self) -> None:
        """Transaction'ı kapatır ve kilidi bırakır."""
        ...
```

- [ ] **Step 3: In-memory implementasyonu yaz**

`apps/api/app/repositories/memory.py` sonuna:

```python
class InMemoryCreditRepository:
    """Veritabanısız kurulum için kredi deposu.

    `asyncio.Lock` gerçek `SELECT ... FOR UPDATE`'in yerine geçmiyor — yalnızca
    aynı süreçteki eşzamanlılığı serileştiriyor. `FOR UPDATE`'in gerçekten
    yazıldığını SQL entegrasyon testi kanıtlıyor (tests/sql/test_credits_concurrency.py).
    """

    def __init__(self) -> None:
        self._accounts: dict[str, AccountRow] = {}
        self._entries: list[tuple[LedgerEntry, datetime]] = []
        self._locks: dict[str, asyncio.Lock] = {}
        self._held: dict[str, asyncio.Lock] = {}

    def _lock_for(self, user_id: str) -> asyncio.Lock:
        return self._locks.setdefault(user_id, asyncio.Lock())

    async def lock_account(self, user_id: str) -> AccountRow | None:
        lock = self._lock_for(user_id)
        await lock.acquire()
        self._held[user_id] = lock
        return self._accounts.get(user_id)

    async def create_account(self, user_id: str, period_key: str) -> AccountRow:
        existing = self._accounts.get(user_id)
        if existing is not None:
            return existing
        row = AccountRow(user_id=user_id, free_balance=0, paid_balance=0, period_key=period_key)
        self._accounts[user_id] = row
        return row

    async def insert_entry(self, entry: LedgerEntry) -> bool:
        if self._conflicts(entry):
            return False
        self._entries.append((entry, datetime.now(UTC)))
        return True

    def _conflicts(self, entry: LedgerEntry) -> bool:
        for existing, _ in self._entries:
            if existing.user_id != entry.user_id and existing.generation_id != entry.generation_id:
                continue
            if entry.kind is LedgerKind.welcome and existing.user_id == entry.user_id:
                if existing.kind is LedgerKind.welcome:
                    return True
            if entry.kind in (LedgerKind.monthly, LedgerKind.expire):
                if (
                    existing.user_id == entry.user_id
                    and existing.kind == entry.kind
                    and existing.period_key == entry.period_key
                ):
                    return True
            if entry.generation_id is not None:
                if (
                    existing.generation_id == entry.generation_id
                    and existing.kind == entry.kind
                ):
                    return True
            if entry.idempotency_key is not None:
                if (
                    existing.user_id == entry.user_id
                    and existing.idempotency_key == entry.idempotency_key
                ):
                    return True
        return False

    async def update_balances(self, user_id: str, *, free: int, paid: int) -> None:
        if free < 0 or paid < 0:
            raise ValueError("negatif bakiye")
        current = self._accounts[user_id]
        self._accounts[user_id] = AccountRow(
            user_id=user_id, free_balance=free, paid_balance=paid, period_key=current.period_key
        )

    async def set_period(self, user_id: str, period_key: str) -> None:
        current = self._accounts[user_id]
        self._accounts[user_id] = AccountRow(
            user_id=user_id,
            free_balance=current.free_balance,
            paid_balance=current.paid_balance,
            period_key=period_key,
        )

    async def stale_spends(
        self, user_id: str, *, older_than: datetime
    ) -> list[tuple[str, Bucket]]:
        settled = {
            e.generation_id
            for e, _ in self._entries
            if e.kind in (LedgerKind.settle, LedgerKind.refund)
        }
        return [
            (e.generation_id, e.bucket)
            for e, at in self._entries
            if e.kind is LedgerKind.spend
            and e.user_id == user_id
            and e.generation_id is not None
            and e.generation_id not in settled
            and at < older_than
        ]

    async def ledger_totals(self, user_id: str) -> tuple[int, int]:
        free = sum(
            e.delta for e, _ in self._entries if e.user_id == user_id and e.bucket is Bucket.free
        )
        paid = sum(
            e.delta for e, _ in self._entries if e.user_id == user_id and e.bucket is Bucket.paid
        )
        return free, paid

    async def commit(self) -> None:
        for user_id, lock in list(self._held.items()):
            if lock.locked():
                lock.release()
            del self._held[user_id]
```

Dosyanın başındaki import'lara `asyncio`, `from datetime import UTC, datetime`, ve `AccountRow`, `LedgerEntry`, `Bucket`, `LedgerKind` ekle.

- [ ] **Step 4: SQL implementasyonu yaz**

`apps/api/app/repositories/sql.py` sonuna:

```python
class SqlCreditRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_account(self, user_id: str) -> AccountRow | None:
        # `with_for_update()` bu tasarımın kilit taşı: bakiye kontrolü ile düşüm
        # arasında kilit olmadan 1 kredili kullanıcı N paralel istekle N üretim alır.
        stmt = (
            select(CreditAccount)
            .where(CreditAccount.user_id == uuid.UUID(user_id))
            .with_for_update()
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return AccountRow(
            user_id=str(row.user_id),
            free_balance=row.free_balance,
            paid_balance=row.paid_balance,
            period_key=row.period_key,
        )

    async def create_account(self, user_id: str, period_key: str) -> AccountRow:
        stmt = (
            pg_insert(CreditAccount)
            .values(user_id=uuid.UUID(user_id), free_balance=0, paid_balance=0, period_key=period_key)
            .on_conflict_do_nothing(index_elements=[CreditAccount.user_id])
        )
        await self._session.execute(stmt)
        locked = await self.lock_account(user_id)
        assert locked is not None  # az önce yazıldı ya da zaten vardı
        return locked

    async def insert_entry(self, entry: LedgerEntry) -> bool:
        stmt = (
            pg_insert(CreditLedgerEntry)
            .values(
                id=uuid.uuid4(),
                user_id=uuid.UUID(entry.user_id),
                delta=entry.delta,
                bucket=entry.bucket.value,
                kind=entry.kind.value,
                generation_id=uuid.UUID(entry.generation_id) if entry.generation_id else None,
                period_key=entry.period_key,
                idempotency_key=entry.idempotency_key,
                reason=entry.reason,
            )
            .on_conflict_do_nothing()
        )
        result = await self._session.execute(stmt)
        return result.rowcount > 0

    async def update_balances(self, user_id: str, *, free: int, paid: int) -> None:
        await self._session.execute(
            update(CreditAccount)
            .where(CreditAccount.user_id == uuid.UUID(user_id))
            .values(free_balance=free, paid_balance=paid)
        )

    async def set_period(self, user_id: str, period_key: str) -> None:
        await self._session.execute(
            update(CreditAccount)
            .where(CreditAccount.user_id == uuid.UUID(user_id))
            .values(period_key=period_key)
        )

    async def stale_spends(
        self, user_id: str, *, older_than: datetime
    ) -> list[tuple[str, Bucket]]:
        closed = select(CreditLedgerEntry.generation_id).where(
            CreditLedgerEntry.kind.in_(("settle", "refund")),
            CreditLedgerEntry.generation_id.is_not(None),
        )
        stmt = select(CreditLedgerEntry.generation_id, CreditLedgerEntry.bucket).where(
            CreditLedgerEntry.user_id == uuid.UUID(user_id),
            CreditLedgerEntry.kind == "spend",
            CreditLedgerEntry.generation_id.is_not(None),
            CreditLedgerEntry.created_at < older_than,
            CreditLedgerEntry.generation_id.not_in(closed),
        )
        rows = (await self._session.execute(stmt)).all()
        return [(str(gid), Bucket(bucket)) for gid, bucket in rows]

    async def ledger_totals(self, user_id: str) -> tuple[int, int]:
        stmt = (
            select(CreditLedgerEntry.bucket, func.coalesce(func.sum(CreditLedgerEntry.delta), 0))
            .where(CreditLedgerEntry.user_id == uuid.UUID(user_id))
            .group_by(CreditLedgerEntry.bucket)
        )
        totals = {bucket: total for bucket, total in (await self._session.execute(stmt)).all()}
        return int(totals.get("free", 0)), int(totals.get("paid", 0))

    async def commit(self) -> None:
        await self._session.commit()
```

Gerekli import'ları dosyanın başındaki bloğa ekle: `from sqlalchemy.dialects.postgresql import insert as pg_insert`, `from app.models.credits import CreditAccount, CreditLedgerEntry`, `from app.repositories.protocols import AccountRow, LedgerEntry`, `from app.schemas.credits import Bucket, LedgerKind`.

- [ ] **Step 5: Doğrula**

Run: `cd apps/api && python -m pytest -q && python -m ruff check . && python -m pyright`
Expected: mevcut testler geçiyor, lint ve tip kontrolü sıfır hata.

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/repositories apps/api/app/schemas/credits.py
git commit -m "feat(kredi): repository katmani -- protokol, bellek ve SQL

lock_account SQL'de SELECT ... FOR UPDATE: bakiye kontrolu ile dusum arasinda
kilit olmadan 1 kredili kullanici N paralel istekle N uretim alir.

insert_entry unique cakismasinda False donuyor (patlamiyor): tekillik garantileri
veritabaninda ve cakisma normal bir sonuc -- ayni donem iki kez yenilenmeye
calisilabilir, istemci ayni idempotency anahtariyla iki kez gelebilir."
```

---

### Task 5: CreditService

**Files:**
- Create: `apps/api/app/services/credits/service.py`
- Test: `apps/api/tests/test_credits_service.py`

**Interfaces:**
- Consumes: Task 2'nin `period_key`/`next_refresh_at`, Task 4'ün `CreditRepository`/`AccountRow`/`LedgerEntry`/`Bucket`/`LedgerKind`
- Produces: `CreditService(repo, *, welcome_amount, monthly_amount, now)` ile metodları: `balance(user_id) -> CreditBalance`, `spend(user_id, generation_id, idempotency_key=None) -> Bucket` (yetersizse `InsufficientCredits` fırlatır), `settle(user_id, generation_id, bucket)`, `refund(user_id, generation_id, bucket)`, `grant(user_id, amount, reason)`; ve `InsufficientCredits` istisnası

- [ ] **Step 1: Failing testleri yaz**

`apps/api/tests/test_credits_service.py`:

```python
"""CreditService davranış testleri (spec §4, §5, §7)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.repositories.memory import InMemoryCreditRepository
from app.schemas.credits import Bucket
from app.services.credits.service import CreditService, InsufficientCredits

USER = "11111111-1111-1111-1111-111111111111"


def make_service(
    repo: InMemoryCreditRepository, moment: datetime
) -> tuple[CreditService, dict[str, datetime]]:
    """Servisi ve saatini birlikte döner.

    Saat sözlük üzerinden enjekte ediliyor ki test dönemi ileri sarabilsin;
    `datetime.now()` servis içinden çağrılsaydı dönem dönümü testi ayın son
    gününü beklemek zorunda kalırdı.
    """
    clock = {"now": moment}
    service = CreditService(
        repo, welcome_amount=15, monthly_amount=10, now=lambda: clock["now"]
    )
    return service, clock


@pytest.mark.asyncio
async def test_first_touch_grants_welcome_package() -> None:
    repo = InMemoryCreditRepository()
    service, _ = make_service(repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))

    balance = await service.balance(USER)

    # Hoş geldin `paid` kovasına gidiyor: bitmemeli.
    assert balance.paid_balance == 15
    assert balance.free_balance == 10
    assert balance.total == 25


@pytest.mark.asyncio
async def test_welcome_is_granted_only_once() -> None:
    repo = InMemoryCreditRepository()
    service, _ = make_service(repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))

    await service.balance(USER)
    await service.balance(USER)

    assert (await service.balance(USER)).paid_balance == 15


@pytest.mark.asyncio
async def test_spend_takes_from_free_first() -> None:
    repo = InMemoryCreditRepository()
    service, _ = make_service(repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)

    bucket = await service.spend(USER, generation_id="22222222-2222-2222-2222-222222222222")

    # Kullanıcı ücretsiz kotasını yakmadan parasını harcamamalı.
    assert bucket is Bucket.free
    balance = await service.balance(USER)
    assert balance.free_balance == 9
    assert balance.paid_balance == 15


@pytest.mark.asyncio
async def test_spend_falls_back_to_paid_when_free_is_empty() -> None:
    repo = InMemoryCreditRepository()
    service, _ = make_service(repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)
    for i in range(10):
        await service.spend(USER, generation_id=f"33333333-3333-3333-3333-{i:012d}")

    bucket = await service.spend(USER, generation_id="44444444-4444-4444-4444-444444444444")

    assert bucket is Bucket.paid
    assert (await service.balance(USER)).free_balance == 0


@pytest.mark.asyncio
async def test_spend_raises_when_balance_is_zero() -> None:
    repo = InMemoryCreditRepository()
    service, _ = make_service(repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)
    for i in range(25):
        await service.spend(USER, generation_id=f"55555555-5555-5555-5555-{i:012d}")

    with pytest.raises(InsufficientCredits):
        await service.spend(USER, generation_id="66666666-6666-6666-6666-666666666666")


@pytest.mark.asyncio
async def test_refund_returns_to_the_bucket_it_came_from() -> None:
    repo = InMemoryCreditRepository()
    service, _ = make_service(repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)
    for i in range(10):
        await service.spend(USER, generation_id=f"77777777-7777-7777-7777-{i:012d}")
    gen = "88888888-8888-8888-8888-888888888888"
    bucket = await service.spend(USER, generation_id=gen)

    await service.refund(USER, generation_id=gen, bucket=bucket)

    balance = await service.balance(USER)
    assert balance.paid_balance == 15
    assert balance.free_balance == 0


@pytest.mark.asyncio
async def test_period_rollover_resets_free_and_leaves_paid() -> None:
    repo = InMemoryCreditRepository()
    service, clock = make_service(repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)
    for i in range(5):
        await service.spend(USER, generation_id=f"99999999-9999-9999-9999-{i:012d}")
    assert (await service.balance(USER)).free_balance == 5

    clock["now"] = datetime(2026, 9, 2, 12, 0, tzinfo=UTC)
    balance = await service.balance(USER)

    assert balance.free_balance == 10  # eklendi değil, SET edildi
    assert balance.paid_balance == 15  # dokunulmadı


@pytest.mark.asyncio
async def test_period_is_refreshed_only_once_per_period() -> None:
    repo = InMemoryCreditRepository()
    service, clock = make_service(repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)
    await service.spend(USER, generation_id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")

    clock["now"] = datetime(2026, 9, 2, 12, 0, tzinfo=UTC)
    await service.balance(USER)
    await service.spend(USER, generation_id="bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
    balance = await service.balance(USER)

    # İkinci okuma yenilemeyi TEKRAR uygulamamalı, yoksa harcama silinirdi.
    assert balance.free_balance == 9


@pytest.mark.asyncio
async def test_ledger_invariant_holds_after_mixed_operations() -> None:
    repo = InMemoryCreditRepository()
    service, clock = make_service(repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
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


@pytest.mark.asyncio
async def test_settled_spend_is_never_refunded_as_stale() -> None:
    repo = InMemoryCreditRepository()
    service, clock = make_service(repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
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


@pytest.mark.asyncio
async def test_unsettled_spend_is_refunded_after_ten_minutes() -> None:
    repo = InMemoryCreditRepository()
    service, clock = make_service(repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)
    await service.spend(USER, generation_id="ffffffff-ffff-ffff-ffff-ffffffffffff")
    assert (await service.balance(USER)).free_balance == 9

    # Süreç harcama ile settle arasında öldü.
    clock["now"] = datetime(2026, 8, 24, 12, 11, tzinfo=UTC)
    balance = await service.balance(USER)

    assert balance.free_balance == 10


@pytest.mark.asyncio
async def test_grant_adds_to_paid_bucket() -> None:
    repo = InMemoryCreditRepository()
    service, _ = make_service(repo, datetime(2026, 8, 24, 12, 0, tzinfo=UTC))
    await service.balance(USER)

    await service.grant(USER, amount=500, reason="olcum hesabi")

    assert (await service.balance(USER)).paid_balance == 515
```

- [ ] **Step 2: Testleri koş, başarısız olduklarını gör**

Run: `cd apps/api && python -m pytest tests/test_credits_service.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.credits.service'`

- [ ] **Step 3: Servisi yaz**

`apps/api/app/services/credits/service.py`:

```python
"""Kredi hesabının davranışı: hesap açma, dönem yenileme, harcama, settle, iade.

Bütün bakiye değişiklikleri hesap kilidi altında ve tek transaction'da olur; ledger
satırı ile hesap satırı asla ayrı commit'lere düşmez.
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
        account = await self._open(user_id, moment)
        await self._repo.commit()
        return self._to_balance(account, moment)

    async def spend(
        self, user_id: str, *, generation_id: str, idempotency_key: str | None = None
    ) -> Bucket:
        moment = self._now()
        account = await self._open(user_id, moment)

        if account.free_balance + account.paid_balance < 1:
            await self._repo.commit()
            raise InsufficientCredits(self._to_balance(account, moment))

        # Ücretsiz kota önce yakılır: kullanıcı bedavası dururken parasını harcamamalı.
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
            # Aynı `generation_id` ya da aynı idempotency anahtarı: bu harcama zaten
            # yapılmış. Bakiye düşülmez, çağıran orijinal sonucu döndürür.
            await self._repo.commit()
            return bucket

        free = account.free_balance - (1 if bucket is Bucket.free else 0)
        paid = account.paid_balance - (1 if bucket is Bucket.paid else 0)
        await self._repo.update_balances(user_id, free=free, paid=paid)
        await self._repo.commit()
        return bucket

    async def settle(self, user_id: str, *, generation_id: str, bucket: Bucket) -> None:
        """Harcamanın kesinleştiğini kaydeder. Bakiyeyi değiştirmez (`delta=0`)."""
        await self._repo.insert_entry(
            LedgerEntry(
                user_id=user_id,
                delta=0,
                bucket=bucket,
                kind=LedgerKind.settle,
                generation_id=generation_id,
            )
        )
        await self._repo.commit()

    async def refund(self, user_id: str, *, generation_id: str, bucket: Bucket) -> None:
        moment = self._now()
        account = await self._open(user_id, moment)
        await self._credit(account, generation_id=generation_id, bucket=bucket)
        await self._repo.commit()

    async def grant(self, user_id: str, *, amount: int, reason: str) -> None:
        if amount <= 0:
            raise ValueError("grant miktarı pozitif olmalı")
        moment = self._now()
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

    # --- iç yardımcılar ---

    async def _open(self, user_id: str, moment: datetime) -> AccountRow:
        """Hesabı kilitler; yoksa açar, hoş geldini verir, dönemi yeniler, bayatı onarır.

        Bu dört iş tek yerde: hesaba dokunan her yol (okuma da harcama da) aynı
        bakımı görmeli, yoksa yenileme yalnızca üretim yapan kullanıcıya çalışırdı.
        """
        account = await self._repo.lock_account(user_id)
        if account is None:
            account = await self._repo.create_account(user_id, period_key(moment))
            account = await self._grant_welcome(account)

        account = await self._refresh_period(account, moment)
        return await self._repair_stale(account, moment)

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
```

Ayrıca `apps/api/app/services/credits/__init__.py`'yi güncelle:

```python
"""Kredi sistemi (spec: docs/superpowers/specs/2026-08-24-kredi-sistemi-design.md)."""

from app.services.credits.service import CreditService, InsufficientCredits

__all__ = ["CreditService", "InsufficientCredits"]
```

- [ ] **Step 4: Testleri koş, geçtiklerini gör**

Run: `cd apps/api && python -m pytest tests/test_credits_service.py -v`
Expected: 12 passed

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/credits apps/api/tests/test_credits_service.py
git commit -m "feat(kredi): CreditService -- harcama, settle, iade, donem yenileme

_open() dort isi tek yerde topluyor (hesap acma, hos geldin, donem yenileme, bayat
onarim) cunku hesaba dokunan her yol ayni bakimi gormeli: yenileme yalnizca uretim
yapan kullaniciya calissaydi, bir ay uretim yapmayan kullanicinin kotasi yenilenmezdi.

Donem yenilemesi iki satir yaziyor (expire + monthly): '10'a set et' tek delta ile
yazilamaz ve balance == SUM(delta) invariantini kirardi.

Bayat rezervasyon penceresi 10 dk -- olculen uretim medyani 9,7 sn, kuyruk 16 sn;
daha kisa bir pencere hala kosan uretimi bedavaya cevirirdi."
```

---

### Task 6: `GET /credits` ucu ve dependency wiring

**Files:**
- Create: `apps/api/app/api/v1/credits.py`
- Modify: `apps/api/app/api/dependencies.py`
- Modify: `apps/api/app/api/v1/router.py`
- Test: `apps/api/tests/test_credits_api.py`

**Interfaces:**
- Consumes: Task 5'in `CreditService`
- Produces: `CreditServiceDep` (Annotated dependency), `GET /api/v1/credits` → `CreditBalance`

- [ ] **Step 1: Failing test yaz**

`apps/api/tests/test_credits_api.py`:

```python
"""Kredi uçları (spec §6.4)."""

from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_get_credits_opens_account_with_welcome_package(client, auth_headers) -> None:
    res = await client.get("/api/v1/credits", headers=auth_headers)

    assert res.status_code == 200
    body = res.json()
    # Ana ekranın ilk açılışı kullanıcıyı kredili hâle getiriyor; üretim denemesini
    # beklemiyor.
    assert body["paid_balance"] == 15
    assert body["free_balance"] == 10
    assert body["total"] == 25
    assert body["next_refresh_at"].endswith("+03:00")


@pytest.mark.asyncio
async def test_get_credits_requires_auth(client) -> None:
    res = await client.get("/api/v1/credits")
    assert res.status_code in (401, 403)
```

Mevcut test dosyalarındaki `client` / `auth_headers` fixture'larını `apps/api/tests/conftest.py`'den kontrol edip aynı adlarla kullan.

- [ ] **Step 2: Testi koş, başarısız olduğunu gör**

Run: `cd apps/api && python -m pytest tests/test_credits_api.py -v`
Expected: FAIL — 404 (route yok)

- [ ] **Step 3: Dependency'yi yaz**

`apps/api/app/api/dependencies.py` sonuna:

```python
async def get_credit_service(settings: SettingsDep) -> AsyncIterator[CreditService]:
    def now() -> datetime:
        return datetime.now(UTC)

    if not settings.has_database:
        yield CreditService(
            _memory_credits,
            welcome_amount=settings.credits_welcome_amount,
            monthly_amount=settings.credits_monthly_amount,
            now=now,
        )
        return
    maker = get_sessionmaker()
    assert maker is not None
    async with maker() as session:
        yield CreditService(
            SqlCreditRepository(session),
            welcome_amount=settings.credits_welcome_amount,
            monthly_amount=settings.credits_monthly_amount,
            now=now,
        )


CreditServiceDep = Annotated[CreditService, Depends(get_credit_service)]
```

Dosyanın başındaki modül seviyesi bellek depoları listesine ekle (diğerleriyle aynı yerde):

```python
_memory_credits = InMemoryCreditRepository()
```

Import'lara `from datetime import UTC, datetime`, `InMemoryCreditRepository`, `SqlCreditRepository`, `from app.services.credits import CreditService` ekle.

- [ ] **Step 4: Router'ı yaz ve kaydet**

`apps/api/app/api/v1/credits.py`:

```python
"""Kredi bakiyesi ucu."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.dependencies import CreditServiceDep, CurrentUser
from app.schemas.credits import CreditBalance

router = APIRouter(prefix="/credits", tags=["credits"])


@router.get("", response_model=CreditBalance)
async def get_credits(user: CurrentUser, credits: CreditServiceDep) -> CreditBalance:
    # Hesabı olmayan kullanıcı burada açılıyor ve hoş geldin paketini alıyor:
    # ana ekranın ilk açılışı kullanıcıyı kredili yapmalı, üretim denemesini
    # beklememeli (spec §6.4).
    return await credits.balance(user.id)
```

`apps/api/app/api/v1/router.py` içine mevcut router kayıtlarının yanına:

```python
from app.api.v1 import credits

api_router.include_router(credits.router)
```

- [ ] **Step 5: Testleri koş**

Run: `cd apps/api && python -m pytest tests/test_credits_api.py -v`
Expected: 2 passed

Run: `cd apps/api && python -m pytest -q && python -m ruff check . && python -m pyright`
Expected: tamamı temiz.

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/api apps/api/tests/test_credits_api.py
git commit -m "feat(kredi): GET /credits ve CreditService dependencysi

Hesabi olmayan kullanici bu ucta aciliyor ve hos geldin paketini aliyor: ana ekranin
ilk acilisi kullaniciyi kredili yapmali, uretim denemesini beklememeli."
```

---

### Task 7: `POST /generations` zorlaması

**Files:**
- Modify: `apps/api/app/api/v1/generations.py`
- Test: `apps/api/tests/test_credits_api.py` (genişletme)

**Interfaces:**
- Consumes: Task 5'in `CreditService`/`InsufficientCredits`, Task 6'nın `CreditServiceDep`
- Produces: `POST /generations` 402 sözleşmesi; başarıda `settle`, hatada `refund`

- [ ] **Step 1: Failing testleri yaz**

`apps/api/tests/test_credits_api.py` sonuna ekle:

```python
@pytest.mark.asyncio
async def test_generation_returns_402_when_out_of_credits(
    client, auth_headers, credit_service
) -> None:
    # 25 kredinin tamamını yak.
    for i in range(25):
        await credit_service.spend(
            TEST_USER_ID, generation_id=f"aaaaaaaa-0000-0000-0000-{i:012d}"
        )

    res = await client.post(
        "/api/v1/generations", json={"prompt": "gece yürüyüşü"}, headers=auth_headers
    )

    assert res.status_code == 402
    body = res.json()["detail"]
    assert body["code"] == "insufficient_credits"
    assert body["free_balance"] == 0
    assert body["paid_balance"] == 0
    assert "next_refresh_at" in body


@pytest.mark.asyncio
async def test_generation_does_not_call_llm_when_out_of_credits(
    client, auth_headers, credit_service, spy_picker
) -> None:
    for i in range(25):
        await credit_service.spend(
            TEST_USER_ID, generation_id=f"bbbbbbbb-0000-0000-0000-{i:012d}"
        )

    await client.post(
        "/api/v1/generations", json={"prompt": "gece yürüyüşü"}, headers=auth_headers
    )

    # Kredi kontrolü LLM'den ÖNCE: yoksa parası olmayan kullanıcı için token
    # harcanırdı ve tavan işlevini görmezdi.
    assert spy_picker.call_count == 0


@pytest.mark.asyncio
async def test_successful_generation_spends_one_credit(client, auth_headers) -> None:
    before = (await client.get("/api/v1/credits", headers=auth_headers)).json()["total"]

    res = await client.post(
        "/api/v1/generations", json={"prompt": "gece yürüyüşü"}, headers=auth_headers
    )
    assert res.status_code == 201

    after = (await client.get("/api/v1/credits", headers=auth_headers)).json()["total"]
    assert after == before - 1


@pytest.mark.asyncio
async def test_failed_generation_refunds_the_credit(
    client, auth_headers, failing_pipeline
) -> None:
    before = (await client.get("/api/v1/credits", headers=auth_headers)).json()["total"]

    res = await client.post(
        "/api/v1/generations", json={"prompt": "gece yürüyüşü"}, headers=auth_headers
    )
    assert res.status_code == 502

    after = (await client.get("/api/v1/credits", headers=auth_headers)).json()["total"]
    # 502 "havuz boş" canlıda görüldü; kullanıcı alamadığı playlist için ödememeli.
    assert after == before


@pytest.mark.asyncio
async def test_enforcement_can_be_switched_off(
    client, auth_headers, credit_service, credits_disabled
) -> None:
    for i in range(25):
        await credit_service.spend(
            TEST_USER_ID, generation_id=f"cccccccc-0000-0000-0000-{i:012d}"
        )

    res = await client.post(
        "/api/v1/generations", json={"prompt": "gece yürüyüşü"}, headers=auth_headers
    )

    assert res.status_code == 201
```

Gerekli fixture'ları `apps/api/tests/conftest.py`'ye ekle: `credit_service` (uygulama ile aynı `InMemoryCreditRepository`'yi paylaşan servis), `spy_picker` (`ArtistPicker` yerine çağrı sayan sahte), `failing_pipeline` (`run_llm_pipeline_v2`'yi `PlaylistGenerationFailed` fırlatacak şekilde monkeypatch eden), `credits_disabled` (`credits_enforced=False` ayarını override eden). Mevcut fixture'ların stiline uy; `TEST_USER_ID` conftest'te tanımlıysa oradan al, yoksa ekle.

- [ ] **Step 2: Testleri koş, başarısız olduklarını gör**

Run: `cd apps/api && python -m pytest tests/test_credits_api.py -v`
Expected: yeni testler FAIL (402 yerine 201 geliyor, kredi düşmüyor)

- [ ] **Step 3: Endpoint'i değiştir**

`apps/api/app/api/v1/generations.py`:

1. İmzaya `credits: CreditServiceDep` ekle ve `Idempotency-Key` başlığını al:

```python
async def create_generation(
    payload: GenerationCreate,
    user: CurrentUser,
    generations: GenerationRepoDep,
    credits: CreditServiceDep,
    settings: SettingsDep,
    # ... mevcut dependency'ler ...
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Generation:
```

2. `generation_id = str(uuid.uuid4())` satırını (şu an ~271) **yukarı taşı**, kredi düşümünden önce gelsin. `spend` satırı onu taşıyacak.

3. Mevcut 429 kontrolünden hemen sonra, motor seçiminden **önce**, kredi bloğunu ekle:

```python
    generation_id = str(uuid.uuid4())
    spent_from: Bucket | None = None
    if settings.credits_enforced:
        try:
            spent_from = await credits.spend(
                user.id, generation_id=generation_id, idempotency_key=idempotency_key
            )
        except InsufficientCredits as exc:
            # LLM'e gitmeden önce: yoksa kredisi olmayan kullanıcı için token
            # harcanır ve kredi bir tavan olmaktan çıkardı.
            raise HTTPException(
                status.HTTP_402_PAYMENT_REQUIRED,
                detail={
                    "code": "insufficient_credits",
                    "free_balance": exc.balance.free_balance,
                    "paid_balance": exc.balance.paid_balance,
                    "next_refresh_at": exc.balance.next_refresh_at.isoformat(),
                },
            ) from exc
```

4. Kredi düşüldükten sonraki **her** hata yolunu iade ile sarmala. Mevcut gövdenin (Spotify token kontrolü, snapshot kontrolü, hat çağrıları) tamamını tek bir `try` içine al:

```python
    try:
        ...  # mevcut gövde: tokens, stored, pipeline çağrıları, logger, generation kurulumu
        created = await generations.create(user.id, generation)
    except BaseException:
        # `Exception` değil `BaseException`: iptal edilen istek (CancelledError)
        # de krediyi yakmamalı — mobilde kullanıcı ekrandan çıkınca bu oluyor.
        if spent_from is not None:
            await credits.refund(user.id, generation_id=generation_id, bucket=spent_from)
        raise

    if spent_from is not None:
        await credits.settle(user.id, generation_id=generation_id, bucket=spent_from)
    return created
```

`Bucket`, `InsufficientCredits`, `CreditServiceDep` ve `Header` import'larını ekle.

- [ ] **Step 4: Testleri koş**

Run: `cd apps/api && python -m pytest tests/test_credits_api.py -v`
Expected: tamamı passed

Run: `cd apps/api && python -m pytest -q`
Expected: mevcut generation testleri de geçiyor. Kredi zorlaması varsayılan açık olduğu için bazı eski testler 402 alabilir — o testlerin fixture'ına yeterli bakiye ver (`credit_service.grant`), zorlamayı kapatarak **geçme**: kapatmak testin kapsamını sessizce daraltır.

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/api/v1/generations.py apps/api/tests
git commit -m "feat(kredi): POST /generations kredi zorlamasi

Kontrol LLM cagrisindan ONCE: sonra olsaydi kredisi olmayan kullanici icin token
harcanir ve kredi bir tavan olmaktan cikardi.

Iade BaseException yakaliyor, Exception degil: iptal edilen istek (CancelledError,
mobilde kullanici ekrandan cikinca oluyor) de krediyi yakmamali.

Mevcut 429 duruyor -- o Spotify'in kayan penceresini koruyor, kredi ekonomiyi;
ikisi farkli dert."
```

---

### Task 8: Eşzamanlılık entegrasyon testi

**Files:**
- Create: `apps/api/tests/sql/test_credits_concurrency.py`

**Interfaces:**
- Consumes: Task 4'ün `SqlCreditRepository`, Task 5'in `CreditService`
- Produces: yok (doğrulama task'ı)

- [ ] **Step 1: Testi yaz**

`apps/api/tests/sql/test_credits_concurrency.py`:

```python
"""`SELECT ... FOR UPDATE` gerçekten yazılmış mı.

In-memory repo aynı iddiayı `asyncio.Lock` ile karşılıyor ama o, SQL'de kilidin
var olduğunu KANITLAMAZ: `with_for_update()` unutulsa in-memory testler yine geçerdi.
Bu yüzden bu test gerçek veritabanı istiyor (TEST_DATABASE_URL).
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from app.repositories.sql import SqlCreditRepository
from app.services.credits.service import CreditService, InsufficientCredits

pytestmark = pytest.mark.sql


@pytest.mark.asyncio
async def test_parallel_spends_with_one_credit_let_exactly_one_through(
    sessionmaker, seeded_user_id
) -> None:
    def now() -> datetime:
        return datetime(2026, 8, 24, 12, 0, tzinfo=UTC)

    def service_for(session):
        return CreditService(
            SqlCreditRepository(session), welcome_amount=1, monthly_amount=0, now=now
        )

    # Hesabı 1 krediyle aç.
    async with sessionmaker() as session:
        await service_for(session).balance(seeded_user_id)

    async def attempt(index: int) -> bool:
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
```

`sessionmaker` ve `seeded_user_id` fixture'larını mevcut SQL entegrasyon testlerinin conftest'inden al; yoksa aynı desende ekle.

- [ ] **Step 2: TEST_DATABASE_URL olmadan koş, atlandığını gör**

Run: `cd apps/api && python -m pytest tests/sql/test_credits_concurrency.py -v`
Expected: SKIPPED (mevcut SQL testleriyle aynı davranış)

- [ ] **Step 3: Gerçek veritabanıyla koş**

Run: `cd apps/api && TEST_DATABASE_URL="postgresql+asyncpg://..." python -m pytest tests/sql/test_credits_concurrency.py -v`
Expected: PASSED

**Bu adım atlanamaz.** Atlanırsa `with_for_update()`'in gerçekten çalıştığına dair hiçbir kanıt yok ve tasarımın kilit taşı doğrulanmamış olur. Atılabilir bir veritabanı yoksa görevi tamamlanmış sayma — kullanıcıya söyle.

- [ ] **Step 4: `with_for_update()`'i geçici kaldırıp testin gerçekten yakaladığını doğrula**

`SqlCreditRepository.lock_account` içindeki `.with_for_update()` çağrısını geçici olarak kaldır ve testi tekrar koş.
Expected: FAIL (birden fazla istek geçiyor). Doğruladıktan sonra geri koy.

Bir testin başarısız olabildiğini görmeden geçtiğine güvenilmez.

- [ ] **Step 5: Commit**

```bash
git add apps/api/tests/sql/test_credits_concurrency.py
git commit -m "test(kredi): FOR UPDATE esszamanlilik entegrasyon testi

In-memory repo ayni iddiayi asyncio.Lock ile karsiliyor ama with_for_update()
unutulsa o testler yine gecerdi. Bu test gercek veritabani istiyor ve kilidi
kaldirdigimda basarisiz oldugu dogrulandi."
```

---

### Task 9: `grant_credits.py` script'i

**Files:**
- Create: `apps/api/scripts/grant_credits.py`

**Interfaces:**
- Consumes: Task 5'in `CreditService.grant`, Task 4'ün `SqlCreditRepository`
- Produces: komut satırı aracı

- [ ] **Step 1: Script'i yaz**

`apps/api/scripts/grant_credits.py`:

```python
"""Bir kullanıcıya elle kredi verir.

Kullanıcı bazlı muafiyet bayrağı yerine bunu tercih ettik (spec §6.2): bayrak
production'a sızdığında sessizce bedava kredi dağıtan bir KOD YOLU olur; bu ise
yalnızca VERİ yazar. Ölçüm hesabı bu şekilde besleniyor ve ölçüm turları
tüketimini gerçekten harcadığı için tüketim dürüst ölçülüyor.

Kullanım:
    python scripts/grant_credits.py <user_id> <miktar> --reason "olcum hesabi"
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, datetime

from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.repositories.sql import SqlCreditRepository
from app.services.credits.service import CreditService


async def main() -> None:
    parser = argparse.ArgumentParser(description="Kullanıcıya kredi ekler")
    parser.add_argument("user_id")
    parser.add_argument("amount", type=int)
    parser.add_argument("--reason", required=True, help="Ledger'a yazılacak gerekçe")
    args = parser.parse_args()

    if args.amount <= 0:
        parser.error("miktar pozitif olmalı")

    settings = get_settings()
    maker = get_sessionmaker()
    if maker is None:
        raise SystemExit("DATABASE_URL tanımlı değil")

    async with maker() as session:
        service = CreditService(
            SqlCreditRepository(session),
            welcome_amount=settings.credits_welcome_amount,
            monthly_amount=settings.credits_monthly_amount,
            now=lambda: datetime.now(UTC),
        )
        await service.grant(args.user_id, amount=args.amount, reason=args.reason)
        balance = await service.balance(args.user_id)

    print(
        f"{args.user_id}: +{args.amount} kredi ({args.reason}). "
        f"Yeni bakiye: free={balance.free_balance} paid={balance.paid_balance}"
    )


if __name__ == "__main__":
    asyncio.run(main())
```

- [ ] **Step 2: Ölçüm hesabına bakiye ver**

Run:
```bash
cd apps/api && python scripts/grant_credits.py 2179e599-4dad-4905-80bf-37012aa161b2 500 --reason "olcum hesabi"
```
Expected: `Yeni bakiye: free=10 paid=515` benzeri çıktı.

`measure_llm_playlist.py` bir turda 7 üretim yapıyor; 500 kredi ~70 tur demek.

- [ ] **Step 3: Lint ve tip kontrolü**

Run: `cd apps/api && python -m ruff check . && python -m pyright`
Expected: sıfır hata.

- [ ] **Step 4: Commit**

```bash
git add apps/api/scripts/grant_credits.py
git commit -m "feat(kredi): grant_credits scripti

Kullanici bazli muafiyet bayragi yerine: bayrak productiona sizdiginda sessizce
bedava kredi dagitan bir kod yolu olur, bu ise yalnizca veri yaziyor. Olcum hesabi
boyle besleniyor ve olcum turlari tuketimini gercekten harcadigi icin tuketim
durust olculuyor."
```

---

### Task 10: Mobil veri katmanı

**Files:**
- Modify: `apps/mobile/src/lib/types.ts`
- Modify: `apps/mobile/src/lib/api.ts`
- Modify: `apps/mobile/src/lib/format.ts`

**Interfaces:**
- Consumes: Task 6'nın `GET /credits` sözleşmesi, Task 7'nin 402 gövdesi
- Produces: `CreditBalance` tipi, `api.getCredits()`, `ApiError.body`, `isInsufficientCredits(error)`, `nextRefreshLabel(iso)`

- [ ] **Step 1: Tipi ekle**

`apps/mobile/src/lib/types.ts` sonuna:

```ts
export interface CreditBalance {
  free_balance: number;
  paid_balance: number;
  total: number;
  next_refresh_at: string;
}

/** `POST /generations` 402 gövdesi (backend `detail` alanında gönderiyor). */
export interface InsufficientCreditsDetail {
  code: 'insufficient_credits';
  free_balance: number;
  paid_balance: number;
  next_refresh_at: string;
}
```

- [ ] **Step 2: `ApiError`'ı yapılandırılmış gövdeyi taşıyacak hâle getir**

`apps/mobile/src/lib/api.ts` içinde:

```ts
export class ApiError extends Error {
  status: number;
  /**
   * `detail` alanının ham hâli. 402 gövdesi bir nesne (bakiye + yenileme tarihi);
   * `message`'a stringify edilseydi arayüz tarihi geri ayrıştırmak zorunda kalırdı.
   */
  body: unknown;
  constructor(status: number, message: string, body?: unknown) {
    super(message);
    this.status = status;
    this.body = body;
  }
}
```

`request` içindeki hata dalını güncelle:

```ts
  if (!res.ok) {
    let detail: unknown = res.statusText;
    try {
      const body = await res.json();
      detail = body?.detail ?? res.statusText;
    } catch {
      // gövde JSON değil
    }
    const message = typeof detail === 'string' ? detail : 'İstek başarısız oldu.';
    throw new ApiError(res.status, message, detail);
  }
```

`api` nesnesine ekle:

```ts
  getCredits: () => request<CreditBalance>('/credits'),
```

Ve bir tip koruyucu:

```ts
/** 402 mı ve gövdesi beklediğimiz şekilde mi? */
export function insufficientCredits(error: unknown): InsufficientCreditsDetail | null {
  if (!(error instanceof ApiError) || error.status !== 402) return null;
  const body = error.body;
  if (typeof body !== 'object' || body === null) return null;
  const detail = body as Partial<InsufficientCreditsDetail>;
  return detail.code === 'insufficient_credits' ? (detail as InsufficientCreditsDetail) : null;
}
```

- [ ] **Step 3: `nextRefreshLabel`'ı yaz**

`apps/mobile/src/lib/format.ts` sonuna:

```ts
const MONTHS_TR = [
  'Ocak', 'Şubat', 'Mart', 'Nisan', 'Mayıs', 'Haziran',
  'Temmuz', 'Ağustos', 'Eylül', 'Ekim', 'Kasım', 'Aralık',
];

/**
 * `"2026-09-01T00:00:00+03:00"` → `"1 Eylül"`.
 *
 * `Intl.DateTimeFormat` yerine elle, `relativeTime` ile aynı gerekçe: Hermes'in
 * Intl kapsamı platforma göre değişiyor ve eksik olduğunda sessizce İngilizce'ye
 * düşüyor — "1 September" yazan bir Türkçe arayüz.
 *
 * Tarih backend'de UTC+03'e göre üretiliyor; burada yerel saate çevirmiyoruz,
 * çünkü cihaz başka bir dilimdeyse "1 Eylül" yine doğru gün olmalı.
 */
export function nextRefreshLabel(iso: string): string | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (!match) return null;
  const month = Number(match[2]);
  if (month < 1 || month > 12) return null;
  return `${Number(match[3])} ${MONTHS_TR[month - 1]}`;
}
```

- [ ] **Step 4: Doğrula**

Run: `pnpm -r typecheck && pnpm -r lint`
Expected: sıfır hata.

- [ ] **Step 5: Commit**

```bash
git add apps/mobile/src/lib
git commit -m "feat(mobil): kredi veri katmani

ApiError artik detail'in ham halini tasiyor: 402 govdesi bir nesne (bakiye +
yenileme tarihi) ve stringify edilseydi arayuz tarihi geri ayristirmak zorunda
kalirdi.

nextRefreshLabel Intl kullanmiyor -- relativeTime ile ayni gerekce: Hermes'in Intl
kapsami platforma gore degisiyor ve eksik oldugunda '1 September' yazan bir Turkce
arayuz cikiyor."
```

---

### Task 11: Ana ekranda bakiye ve "kredin bitti"

**Files:**
- Modify: `apps/mobile/src/app/index.tsx`

**Interfaces:**
- Consumes: Task 10'un `api.getCredits`, `insufficientCredits`, `nextRefreshLabel`; Task 1'in `userKey`
- Produces: yok (son task)

- [ ] **Step 1: Bakiye sorgusunu ekle**

`apps/mobile/src/app/index.tsx` içinde, mevcut `spotify` ve `overview` sorgularının yanına:

```tsx
  const credits = useQuery({
    queryKey: userKey(userId, 'credits'),
    queryFn: api.getCredits,
  });
```

- [ ] **Step 2: Bakiyeyi prompt alanının üstünde göster**

Mevcut `Overline` bileşenini kullan; yeni bileşen yazma. Renkler `tokens.ts`'ten, hex yok:

```tsx
  {credits.data ? (
    <Overline style={{ color: theme.textMuted }}>
      {upperTr(`${credits.data.total} kredi`)}
    </Overline>
  ) : null}
```

- [ ] **Step 3: Kredi bittiğinde üretim butonunu kapat**

```tsx
  const outOfCredits = credits.data !== undefined && credits.data.total < 1;
  const refreshLabel = credits.data ? nextRefreshLabel(credits.data.next_refresh_at) : null;
```

Butonu `disabled={outOfCredits || create.isPending}` yap ve altına tek satır ekle:

```tsx
  {outOfCredits && refreshLabel ? (
    <Text style={{ color: theme.textMuted }}>
      Kredin bitti — {refreshLabel} tarihinde 10 kredi yenilenecek
    </Text>
  ) : null}
```

**"Kredi al" butonu EKLEME.** Satın alma yolu yok (spec §2.1); çalışmayan bir buton olmayan bir özelliği vaat eder.

Arşiv ve ayarlar ekranlarına dokunma: kredisiz kullanıcı geçmişini okuyabilmeli.

- [ ] **Step 4: Üretim sonrası ve 402'de bakiyeyi tazele**

`create` mutation'ına ekle:

```tsx
  const create = useMutation({
    mutationFn: api.createGeneration,
    onSuccess: (generation) => {
      void queryClient.invalidateQueries({ queryKey: userKey(userId, 'credits') });
      // ... mevcut yönlendirme ...
    },
    onError: (error) => {
      // Bakiye önbellekten geliyor: kullanıcı 1 kredi görüp 402 alabilir (başka
      // cihazdan harcamış olabilir). Sessizce yutulmamalı — neden üretemediğini
      // bilmeli — ve bakiye gerçekle eşitlenmeli.
      const detail = insufficientCredits(error);
      if (detail) {
        void queryClient.invalidateQueries({ queryKey: userKey(userId, 'credits') });
      }
    },
  });
```

Ekranda mevcut hata gösterimi varsa 402 için mesajı `Kredin bitti — ${nextRefreshLabel(detail.next_refresh_at)} tarihinde yenilenecek` yap; yoksa hata metnini gösteren mevcut yolu kullan.

- [ ] **Step 5: Doğrula**

Run: `pnpm -r typecheck && pnpm -r lint`
Expected: sıfır hata.

Elle doğrulama (mobilde test altyapısı yok):
1. Yeni hesapla gir → ana ekranda `25 KREDİ` görünmeli.
2. Bir playlist üret → bakiye `24 KREDİ` olmalı.
3. `grant_credits.py` ile bakiyeyi 0'a düşüremezsin (script yalnızca ekliyor) — bunun yerine backend'de geçici olarak `credits_welcome_amount=0`, `credits_monthly_amount=0` ile yeni bir hesap aç: buton kapalı ve "Kredin bitti — 1 Eylül tarihinde 10 kredi yenilenecek" satırı görünmeli.
4. Aynı hesapta arşiv açılabilmeli.

- [ ] **Step 6: Commit**

```bash
git add apps/mobile/src/app/index.tsx
git commit -m "feat(mobil): ana ekranda kredi bakiyesi ve kredin bitti durumu

'Kredi al' butonu bilincli olarak YOK: satin alma yolu yok ve calismayan bir buton
olmayan bir ozelligi vaat eder.

402 sessizce yutulmuyor: bakiye onbellekten geliyor, kullanici 1 kredi gorup 402
alabilir (baska cihazdan harcamis olabilir); hata gosteriliyor ve bakiye
gerceklestiriliyor.

Arsiv ve ayarlara dokunulmadi -- kredisiz kullanici gecmisini okuyabilmeli."
```

---

## Kapanış doğrulaması

Bütün task'lar bittiğinde:

- [ ] Run: `pnpm api:test` — tamamı yeşil
- [ ] Run: `pnpm api:migrate:check` — model ile migration uyumlu
- [ ] Run: `pnpm -r lint && pnpm -r typecheck` — sıfır hata
- [ ] Run: `TEST_DATABASE_URL=... python -m pytest tests/sql -v` — eşzamanlılık testi dahil geçiyor
- [ ] `docs/ROADMAP.md` Faz 6'daki "maliyet takibi" kalemini kredi sistemine referansla güncelle; Faz 5'in "kullanıcılar arası cache sızıntısı" bilinen hatasını **düzeltildi** olarak işaretle (Task 1)
- [ ] `docs/ROADMAP.md` "Özet" tablosunun 2026-08-15'te donduğunu düzelt: arayüz yenileme, RecEngine V2 ve LLM playlist V2 işlenmemiş
