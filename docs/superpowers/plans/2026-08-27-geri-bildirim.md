# Geri Bildirim Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Kullanıcı playlist ve parça bazında geri bildirim verebilsin; "bu sanatçıdan daha az öner" sonraki üretimlerin sanatçı seçimini gerçekten etkilesin.

**Architecture:** Tek tablo (`user_feedback`) hedef başına tek satır tutuyor, iki kısmi tekil indeksle. API `PUT` ile durum yazıyor (`null` = sil), parçayı `position` ile adresliyor — böylece `Playlist` şeması ve okuma yolu hiç değişmiyor. Sanatçı kaçınması `TasteProfile` üzerinden hem pass 1 istemine hem de sunucu tarafı süzgece giriyor.

**Tech Stack:** FastAPI + SQLAlchemy 2 (async) + Alembic + Postgres (Supabase), pydantic v2, pytest/pytest-asyncio; mobil: Expo + React Native + React Query + TypeScript.

**Spec:** `docs/superpowers/specs/2026-08-27-geri-bildirim-design.md`

## Global Constraints

- Dil: kod yorumları, commit mesajları ve kullanıcıya görünen metinler **Türkçe**. Commit mesajlarında Türkçe karakter KULLANMA (mevcut geçmişin deseni: `fix(kredi): ...`).
- Yeni bağımlılık **yok**. (`docs/MVP.md §14.2`: yeni dependency'den önce mevcut stack ile çözüm değerlendirilir.)
- Her repository protokolünün **iki** implementasyonu var (`memory.py`, `sql.py`) ve ikisi aynı davranışı vermek zorunda (`tests/test_repositories.py` davranış eşitliği deseni).
- ORM'de native enum yok: **TEXT + CHECK constraint**.
- Başkasının kaynağına erişim **404** döner, 403 değil (varlık sızdırmamak için).
- SQL entegrasyon testleri `TEST_DATABASE_URL` istiyor; kabuğa verilecek değer `apps/api/.env.example`'da anlatılıyor. Koşum: `cd apps/api && TEST_DATABASE_URL="postgresql+asyncpg://postgres.<ref>:<sifre>@aws-0-eu-central-1.pooler.supabase.com:5432/undertone_test" uv run pytest tests/sql`
- **Her yeni test mutasyonla doğrulanacak:** testin koruduğu satırı geçici olarak boz, kırmızıya döndüğünü gör, geri al. Yeşil bir test, kırmızıya döndürülmeden hiçbir şey kanıtlamıyor (kredi sistemi planında dört ayrı "başarısız olamayan test" bu şekilde yakalandı).
- `position` **1 tabanlı** (`build_playlist_items`, `enumerate(..., start=1)`).
- Her task sonunda `uv run ruff check .` ve `uv run pyright` temiz olmalı.

---

## Dosya yapısı

**Yeni (backend):**

| Dosya | Sorumluluk |
|---|---|
| `apps/api/app/models/feedback.py` | `UserFeedback` ORM modeli, CHECK'ler ve kısmi tekil indeksler |
| `apps/api/migrations/versions/0012_user_feedback.py` | Tablo + indeksler |
| `apps/api/app/schemas/feedback.py` | `FeedbackValue`, `PlaylistFeedback`, iki yazma gövdesi |
| `apps/api/app/services/feedback/__init__.py` | boş paket |
| `apps/api/app/services/feedback/service.py` | Doğrulama, `artist_key` türetme, durum birleştirme |
| `apps/api/app/api/v1/feedback.py` | Üç uç |
| `apps/api/tests/test_feedback_service.py` | Servis birim testleri (DB'siz) |
| `apps/api/tests/test_feedback_api.py` | Uç testleri (bellek içi repo) |
| `apps/api/tests/sql/test_feedback_repo.py` | Şema garantileri + SQL repo |

**Yeni (mobil):**

| Dosya | Sorumluluk |
|---|---|
| `apps/mobile/src/components/TrackFeedbackSheet.tsx` | Parça menüsü (Modal) |

**Değişen:**

| Dosya | Değişiklik |
|---|---|
| `apps/api/app/models/__init__.py` | `UserFeedback` import + `__all__` |
| `apps/api/app/repositories/protocols.py` | `FeedbackRepository` protokolü |
| `apps/api/app/repositories/memory.py` | `InMemoryFeedbackRepository` |
| `apps/api/app/repositories/sql.py` | `SqlFeedbackRepository` |
| `apps/api/app/api/dependencies.py` | `get_feedback_repository`, `FeedbackRepoDep` |
| `apps/api/app/api/v1/router.py` | `feedback.router` |
| `apps/api/app/services/generation/taste_profile.py` | `avoided_artists` alanı + istem bölümü |
| `apps/api/app/services/generation/llm_artists.py` | Sistem isteminde kaçınma kuralı |
| `apps/api/app/services/generation/llm_pipeline_v2.py` | Pass 1 süzgeci + loglar |
| `apps/api/app/api/v1/generations.py` | Kaçınılan sanatçıları profile geçir |
| `apps/mobile/src/lib/types.ts` | `FeedbackValue`, `PlaylistFeedback` |
| `apps/mobile/src/lib/api.ts` | üç çağrı |
| `apps/mobile/src/components/ui/TrackRow.tsx` | `feedback` + `onMenu` prop'ları |
| `apps/mobile/src/app/result/[id].tsx` | menü, playlist düzeyi, mutation'lar |
| `docs/ROADMAP.md` | Faz 5 "geri bildirim" kalemi kapandı |

---

### Task 1: Tablo, ORM modeli ve migration 0012

**Files:**
- Create: `apps/api/app/models/feedback.py`
- Create: `apps/api/migrations/versions/0012_user_feedback.py`
- Modify: `apps/api/app/models/__init__.py`
- Test: `apps/api/tests/sql/test_feedback_repo.py`

**Interfaces:**
- Produces: `UserFeedback` ORM modeli (tablo `user_feedback`); kolonlar `id, user_id, playlist_id, playlist_item_id, feedback_type, artist_key, created_at`. Task 3 bu modeli sorguluyor.

- [ ] **Step 1: Şema garantilerinin başarısız testini yaz**

`apps/api/tests/sql/test_feedback_repo.py` (yeni dosya). Modül başlığı, `pytestmark` ve `sessionmaker` fixture'ı `tests/sql/test_credits_concurrency.py`'deki desenle birebir aynı olmalı — o dosyayı aç ve `TEST_DATABASE_URL` / `requires_db` / `sessionmaker` bloklarını oradan uyarla (TRUNCATE listesine `user_feedback` ekle).

```python
"""`user_feedback` şemasının kendi garantileri.

Bu iddialar uygulama kodunda DEĞİL şemada duruyor: kısmi tekil indeksler ve
CHECK'ler, repo'da bir hata olsa bile ikinci kayıt ya da tutarsız satır
oluşmasını engelliyor. Bellek içi repo bunları taklit ediyor (davranış eşitliği),
ama taklidin doğru olduğunu ancak gerçek Postgres gösterir.
"""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError


async def _seed_playlist(session) -> tuple[str, str, str]:
    """Bir kullanıcı, bir playlist ve iki parça yazar; (user_id, playlist_id, item_id)."""
    user_id, request_id = str(uuid.uuid4()), str(uuid.uuid4())
    playlist_id, item_id = str(uuid.uuid4()), str(uuid.uuid4())
    await session.execute(
        text("INSERT INTO users (id, email) VALUES (:id, :email)"),
        {"id": user_id, "email": f"{user_id}@example.com"},
    )
    await session.execute(
        text(
            "INSERT INTO generation_requests (id, user_id, raw_prompt, status)"
            " VALUES (:id, :user_id, 'test', 'completed')"
        ),
        {"id": request_id, "user_id": user_id},
    )
    await session.execute(
        text(
            "INSERT INTO generated_playlists (id, generation_request_id, user_id, title)"
            " VALUES (:id, :request_id, :user_id, 'liste')"
        ),
        {"id": playlist_id, "request_id": request_id, "user_id": user_id},
    )
    await session.execute(
        text(
            "INSERT INTO generated_playlist_items"
            " (id, playlist_id, position, track_name, artist_name)"
            " VALUES (:id, :playlist_id, 1, 'parca', 'Boards of Canada')"
        ),
        {"id": item_id, "playlist_id": playlist_id},
    )
    await session.commit()
    return user_id, playlist_id, item_id


async def test_playlist_level_feedback_is_unique_per_user(sessionmaker) -> None:
    """Kısmi indeks olmadan aynı kullanıcı aynı listeye sınırsız satır yazabilirdi."""
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        insert = text(
            "INSERT INTO user_feedback (id, user_id, playlist_id, feedback_type)"
            " VALUES (:id, :user_id, :playlist_id, 'up')"
        )
        await session.execute(insert, {"id": str(uuid.uuid4()), "user_id": user_id,
                                       "playlist_id": playlist_id})
        await session.commit()
        with pytest.raises(IntegrityError):
            await session.execute(insert, {"id": str(uuid.uuid4()), "user_id": user_id,
                                           "playlist_id": playlist_id})
            await session.commit()


async def test_item_level_feedback_is_unique_per_user(sessionmaker) -> None:
    async with sessionmaker() as session:
        user_id, playlist_id, item_id = await _seed_playlist(session)
        insert = text(
            "INSERT INTO user_feedback"
            " (id, user_id, playlist_id, playlist_item_id, feedback_type)"
            " VALUES (:id, :user_id, :playlist_id, :item_id, 'down')"
        )
        await session.execute(insert, {"id": str(uuid.uuid4()), "user_id": user_id,
                                       "playlist_id": playlist_id, "item_id": item_id})
        await session.commit()
        with pytest.raises(IntegrityError):
            await session.execute(insert, {"id": str(uuid.uuid4()), "user_id": user_id,
                                           "playlist_id": playlist_id, "item_id": item_id})
            await session.commit()


async def test_less_artist_without_item_is_rejected(sessionmaker) -> None:
    """Playlist düzeyinde 'bu sanatçıdan daha az' anlamsız: hangi sanatçı?"""
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        with pytest.raises(IntegrityError):
            await session.execute(
                text(
                    "INSERT INTO user_feedback"
                    " (id, user_id, playlist_id, feedback_type, artist_key)"
                    " VALUES (:id, :user_id, :playlist_id, 'less_artist', 'x')"
                ),
                {"id": str(uuid.uuid4()), "user_id": user_id, "playlist_id": playlist_id},
            )
            await session.commit()


async def test_up_row_cannot_carry_artist_key(sessionmaker) -> None:
    """`less_artist` -> `down` geçişinde bayat `artist_key` kalmasın."""
    async with sessionmaker() as session:
        user_id, playlist_id, item_id = await _seed_playlist(session)
        with pytest.raises(IntegrityError):
            await session.execute(
                text(
                    "INSERT INTO user_feedback"
                    " (id, user_id, playlist_id, playlist_item_id, feedback_type, artist_key)"
                    " VALUES (:id, :user_id, :playlist_id, :item_id, 'up', 'bayat')"
                ),
                {"id": str(uuid.uuid4()), "user_id": user_id,
                 "playlist_id": playlist_id, "item_id": item_id},
            )
            await session.commit()


async def test_rows_die_with_the_user(sessionmaker) -> None:
    """Hesap silme (DELETE /api/v1/me) geri bildirimi de götürmeli."""
    async with sessionmaker() as session:
        user_id, playlist_id, item_id = await _seed_playlist(session)
        await session.execute(
            text(
                "INSERT INTO user_feedback"
                " (id, user_id, playlist_id, playlist_item_id, feedback_type)"
                " VALUES (:id, :user_id, :playlist_id, :item_id, 'up')"
            ),
            {"id": str(uuid.uuid4()), "user_id": user_id,
             "playlist_id": playlist_id, "item_id": item_id},
        )
        await session.commit()
        await session.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})
        await session.commit()
        remaining = await session.execute(
            text("SELECT count(*) FROM user_feedback WHERE user_id = :id"), {"id": user_id}
        )
        assert remaining.scalar() == 0
```

- [ ] **Step 2: Testleri koş, tablo yok diye düştüklerini gör**

Run: `cd apps/api && TEST_DATABASE_URL="<undertone_test url>" uv run pytest tests/sql/test_feedback_repo.py -v`
Expected: FAIL — `relation "user_feedback" does not exist`.

- [ ] **Step 3: ORM modelini yaz**

`apps/api/app/models/feedback.py`:

```python
"""Kullanıcı geri bildirimi ORM modeli.

Hedef başına TEK satır tutuluyor (kısmi tekil indeksler): saklanan şey "kullanıcı
şu an ne düşünüyor", bir olay defteri değil. `credit_ledger`'ın append-only kuralı
buraya geçmiyor — arayüz verdiği geri bildirimi satırda görmek zorunda ve "en son
satırı bul" karmaşıklığının bugün hiçbir tüketicisi yok (spec §3.2).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class UserFeedback(Base):
    __tablename__ = "user_feedback"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    playlist_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("generated_playlists.id", ondelete="CASCADE"),
        nullable=False,
    )
    # NULL = playlist düzeyi geri bildirim.
    playlist_item_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("generated_playlist_items.id", ondelete="CASCADE"),
        nullable=True,
    )
    feedback_type: Mapped[str] = mapped_column(Text, nullable=False)
    # Yalnızca `less_artist` satırlarında dolu; yazma anında `normalize()` ile
    # üretiliyor ki motor okuma anında normalizasyon yapmasın (spec §3.3).
    artist_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "feedback_type IN ('up', 'down', 'less_artist')",
            name="feedback_type_valid",
        ),
        # `less_artist` bir sanatçıya ait: parçasız ve anahtarsız yazılamaz.
        CheckConstraint(
            "feedback_type <> 'less_artist'"
            " OR (playlist_item_id IS NOT NULL AND artist_key IS NOT NULL)",
            name="less_artist_needs_item",
        ),
        # Ters yön: `up`/`down` satırında bayat anahtar kalmasın.
        CheckConstraint(
            "feedback_type = 'less_artist' OR artist_key IS NULL",
            name="artist_key_only_for_less_artist",
        ),
        # Kısmi olmak ZORUNDA: tekil indekste NULL'lar birbirine eşit sayılmaz,
        # yani üç kolonluk düz bir indeks playlist düzeyinde sınırsız satır yazdırırdı.
        Index(
            "uq_feedback_playlist",
            "user_id",
            "playlist_id",
            unique=True,
            postgresql_where=text("playlist_item_id IS NULL"),
        ),
        Index(
            "uq_feedback_item",
            "user_id",
            "playlist_item_id",
            unique=True,
            postgresql_where=text("playlist_item_id IS NOT NULL"),
        ),
        # Motorun her üretimde koştuğu sorgu (spec §5).
        Index(
            "ix_feedback_less_artist",
            "user_id",
            "artist_key",
            postgresql_where=text("feedback_type = 'less_artist'"),
        ),
    )
```

`apps/api/app/models/__init__.py`: `from app.models.feedback import UserFeedback` satırını (alfabetik yerine, `credits` importundan sonra) ekle ve `__all__` listesine `"UserFeedback"` ekle (liste alfabetik sıralı — `"User"` ile `"WikidataSweepState"` arasına).

- [ ] **Step 4: Migration'ı üret**

```bash
cd apps/api
TEST_DATABASE_URL="<undertone_test url>" uv run alembic revision --autogenerate -m "user feedback"
```

Autogenerate dosyayı `migrations/versions/` altına yazar. Dosya adını `0012_user_feedback.py` yap, içindeki `revision` değerini `'0012'`, `down_revision`'ı `'0011'` yap (0011 dosyasındaki desen). Üretilen `upgrade()`'i gözden geçir: üç CHECK, iki kısmi UNIQUE indeks ve bir kısmi normal indeks olmalı; `downgrade()` hepsini geriye doğru düşürmeli.

**Dikkat:** autogenerate `.env`deki `DATABASE_URL`'e (dev Supabase) bakar. Karşılaştırma için sorun değil — hiçbir şey yazmıyor — ama emin olmak istersen `sqlalchemy.url`'ü test veritabanına verip koş.

- [ ] **Step 5: Migration'ı test veritabanına uygula ve testleri koş**

```bash
cd apps/api && TEST_DATABASE_URL="<undertone_test url>" uv run pytest tests/sql/test_feedback_repo.py -v
```
Expected: 5 passed. (Fixture `downgrade base` + `upgrade head` koştuğu için migration hem ileri hem geri yönde çalışmış oluyor.)

- [ ] **Step 6: Mutasyonla doğrula**

Sırayla: `uq_feedback_playlist` indeksinden `postgresql_where`'i kaldır → `test_playlist_level_feedback_is_unique_per_user` kırmızı olmalı. Geri al. `less_artist_needs_item` CHECK'ini sil → `test_less_artist_without_item_is_rejected` kırmızı olmalı. Geri al. Her mutasyondan sonra migration'ı yeniden üretmen gerekmiyor — fixture her koşuda şemayı modelden değil migration'dan kuruyor, bu yüzden mutasyonu **migration dosyasında** yap.

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/models/feedback.py apps/api/app/models/__init__.py \
        apps/api/migrations/versions/0012_user_feedback.py \
        apps/api/tests/sql/test_feedback_repo.py
git commit -m "feat(geri-bildirim): user_feedback tablosu ve migration 0012"
```

---

### Task 2: Şemalar, protokol ve bellek içi repo

**Files:**
- Create: `apps/api/app/schemas/feedback.py`
- Modify: `apps/api/app/repositories/protocols.py`
- Modify: `apps/api/app/repositories/memory.py`
- Test: `apps/api/tests/test_repositories.py`

**Interfaces:**
- Consumes: Task 1'in `UserFeedback` modeli (yalnızca kavramsal; bu task DB'ye dokunmuyor).
- Produces:
  - `FeedbackValue = Literal["up", "down", "less_artist"]`
  - `PlaylistVerdict = Literal["up", "down"]`
  - `class PlaylistFeedback(BaseModel): playlist: PlaylistVerdict | None; items: dict[int, FeedbackValue]`
  - `class PlaylistFeedbackWrite(BaseModel): value: PlaylistVerdict | None`
  - `class ItemFeedbackWrite(BaseModel): value: FeedbackValue | None`
  - `class FeedbackRepository(Protocol)` — `get_for_playlist(user_id, playlist_id) -> PlaylistFeedback`, `set_playlist(user_id, playlist_id, value)`, `set_item(user_id, playlist_id, position, value, artist_key)`, `avoided_artists(user_id, limit=50) -> list[str]`
  - `InMemoryFeedbackRepository`

- [ ] **Step 1: Şemaları yaz** (bu dosyada test edilecek davranış yok; tipler sonraki adımların testlerinde kullanılıyor)

`apps/api/app/schemas/feedback.py`:

```python
"""Geri bildirim API modelleri.

`items` anahtarı `position`: parça, listedeki sırasıyla adresleniyor (spec §4.2).
`provider_track_id` null olabiliyor ve item UUID'si API şemasında hiç açık değil;
`position` ise `uq_playlist_position` ile kararlı ve yanıtta zaten var.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

# Parça düzeyinde üç seçenek tek eksende: menüde de birbirini dışlıyorlar (spec §3.5).
FeedbackValue = Literal["up", "down", "less_artist"]
# Playlist düzeyinde `less_artist` anlamsız: hangi sanatçı?
PlaylistVerdict = Literal["up", "down"]


class PlaylistFeedback(BaseModel):
    """Bir listenin bütün geri bildirimi; üç ucun da döndürdüğü gövde."""

    playlist: PlaylistVerdict | None = None
    items: dict[int, FeedbackValue] = Field(default_factory=dict)


class PlaylistFeedbackWrite(BaseModel):
    # `None` = geri bildirimi kaldır. Toggle istemcide: PUT saf "bu değere ayarla"
    # kalıyor, aksi hâlde ağ tekrarı geri bildirimi sessizce silerdi (spec §3.2).
    value: PlaylistVerdict | None = None


class ItemFeedbackWrite(BaseModel):
    value: FeedbackValue | None = None
```

- [ ] **Step 2: Protokolü yaz**

`apps/api/app/repositories/protocols.py` sonuna (dosyanın kendi import bloğuna `from app.schemas.feedback import FeedbackValue, PlaylistFeedback` ekleyerek):

```python
class FeedbackRepository(Protocol):
    """Playlist ve parça geri bildirimi; hedef başına tek satır.

    `set_*` çağrıları upsert: `value=None` satırı siler. Toggle kararı istemcide
    (spec §3.2), bu yüzden burada "aynı değere tekrar dokunma" diye bir kavram yok.
    """

    async def get_for_playlist(self, user_id: str, playlist_id: str) -> PlaylistFeedback:
        """Sahiplik kontrolü YOK: çağıran playlist'i zaten `PlaylistRepository.get`
        ile okumuş oluyor ve o okuma `user_id` filtreliyor."""
        ...

    async def set_playlist(
        self, user_id: str, playlist_id: str, value: Literal["up", "down"] | None
    ) -> None: ...

    async def set_item(
        self,
        user_id: str,
        playlist_id: str,
        position: int,
        value: FeedbackValue | None,
        artist: tuple[str, str] | None,
    ) -> None:
        """`artist` = (normalize anahtar, gösterim adı); yalnızca `less_artist` iken dolu.

        Neden gösterim adı da parametre: SQL implementasyonu onu item satırından
        okuyabilirdi, ama o zaman iki implementasyon iki ayrı kaynaktan beslenir ve
        davranış eşitliği testi gerçek bir şey kanıtlamaz olurdu. Çağıran zaten
        elinde tutuyor (playlist'i okumuş durumda). Şema `artist_key`'i CHECK ile
        zorluyor: `up`/`down` satırında dolu kalamaz.
        """
        ...

    async def avoided_artists(self, user_id: str, limit: int = 50) -> list[str]:
        """"Daha az öner" denen sanatçıların GÖSTERİM adları, en yeniden eskiye.

        Aynı sanatçının iki işareti tek ada iniyor (`artist_key` üzerinden
        tekilleştirme). İstem bloğuna yazıldığı için normalize anahtar değil,
        okunabilir ad dönüyor (spec §3.3).
        """
        ...
```

- [ ] **Step 3: Bellek içi repo için başarısız test yaz**

`apps/api/tests/test_repositories.py` sonuna:

```python
async def test_memory_feedback_keeps_one_row_per_target() -> None:
    """Bellek içi repo kısmi tekil indeksleri taklit etmezse uç testleri (bellek
    içi repo ile koşuyor) şemanın izin vermediği bir dünyayı doğrulamış olur."""
    repo = InMemoryFeedbackRepository()
    await repo.set_playlist("u1", "p1", "up")
    await repo.set_playlist("u1", "p1", "down")
    await repo.set_item("u1", "p1", 3, "down", None)
    await repo.set_item("u1", "p1", 3, "less_artist", ("boards of canada", "Boards of Canada"))

    state = await repo.get_for_playlist("u1", "p1")
    assert state.playlist == "down"
    assert state.items == {3: "less_artist"}


async def test_memory_feedback_none_removes_the_row() -> None:
    repo = InMemoryFeedbackRepository()
    await repo.set_playlist("u1", "p1", "up")
    await repo.set_playlist("u1", "p1", None)
    assert (await repo.get_for_playlist("u1", "p1")).playlist is None


async def test_memory_feedback_is_scoped_to_the_user() -> None:
    repo = InMemoryFeedbackRepository()
    await repo.set_playlist("u1", "p1", "up")
    assert (await repo.get_for_playlist("u2", "p1")).playlist is None


async def test_memory_avoided_artists_dedupes_and_orders_newest_first() -> None:
    repo = InMemoryFeedbackRepository()
    await repo.set_item("u1", "p1", 1, "less_artist", ("boards of canada", "Boards of Canada"))
    await repo.set_item("u1", "p2", 1, "less_artist", ("aphex twin", "Aphex Twin"))
    await repo.set_item("u1", "p3", 1, "less_artist", ("boards of canada", "Boards of Canada"))
    assert await repo.avoided_artists("u1") == ["Boards of Canada", "Aphex Twin"]
```

- [ ] **Step 4: Testleri koş, düştüğünü gör**

Run: `cd apps/api && uv run pytest tests/test_repositories.py -k feedback -v`
Expected: FAIL — `InMemoryFeedbackRepository` yok (`ImportError`).

- [ ] **Step 5: Bellek içi repoyu yaz**

`apps/api/app/repositories/memory.py` sonuna:

```python
class InMemoryFeedbackRepository:
    """Geri bildirim; SQL şemasının kısmi tekil indekslerini sözlükle taklit ediyor.

    İki sözlük: playlist düzeyi `(user_id, playlist_id)`, parça düzeyi
    `(user_id, playlist_id, position)`. SQL tarafı parçayı item UUID'siyle
    tekilleştiriyor; `(playlist_id, position)` çifti o UUID ile birebir eşleşiyor
    (`uq_playlist_position`), yani iki implementasyon aynı davranışı veriyor.
    """

    def __init__(self) -> None:
        self._playlists: dict[tuple[str, str], str] = {}
        self._items: dict[tuple[str, str, int], str] = {}
        # Ekleme sırası korunuyor: `avoided_artists` en yeniyi başa alıyor.
        self._artists: dict[tuple[str, str, int], tuple[str, str]] = {}

    async def get_for_playlist(self, user_id: str, playlist_id: str) -> PlaylistFeedback:
        items = {
            position: cast(FeedbackValue, value)
            for (owner, pid, position), value in self._items.items()
            if owner == user_id and pid == playlist_id
        }
        playlist = self._playlists.get((user_id, playlist_id))
        return PlaylistFeedback(
            playlist=cast("Literal['up', 'down'] | None", playlist), items=items
        )

    async def set_playlist(
        self, user_id: str, playlist_id: str, value: Literal["up", "down"] | None
    ) -> None:
        key = (user_id, playlist_id)
        if value is None:
            self._playlists.pop(key, None)
        else:
            self._playlists[key] = value

    async def set_item(
        self,
        user_id: str,
        playlist_id: str,
        position: int,
        value: FeedbackValue | None,
        artist: tuple[str, str] | None,
    ) -> None:
        key = (user_id, playlist_id, position)
        self._items.pop(key, None)
        self._artists.pop(key, None)
        if value is None:
            return
        self._items[key] = value
        if value == "less_artist" and artist is not None:
            self._artists[key] = artist

    async def avoided_artists(self, user_id: str, limit: int = 50) -> list[str]:
        names: dict[str, str] = {}
        for (owner, _, _), (artist_key, display) in reversed(list(self._artists.items())):
            if owner != user_id:
                continue
            names.setdefault(artist_key, display)
        return list(names.values())[:limit]
```

Dosyanın import bloğuna gerekenleri ekle (`cast`, `Literal`, `FeedbackValue`, `PlaylistFeedback`).

- [ ] **Step 6: Testleri koş**

Run: `cd apps/api && uv run pytest tests/test_repositories.py -k feedback -v`
Expected: 4 passed.

- [ ] **Step 7: Mutasyonla doğrula**

`set_item` içindeki `self._items.pop(key, None)` satırını sil ve yerine koşulsuz ekleme koy → tekillik testi kırmızı olmalı. `avoided_artists`'taki `reversed(...)`'ı kaldır → sıralama testi kırmızı olmalı. İkisini de geri al.

- [ ] **Step 8: Commit**

```bash
git add apps/api/app/schemas/feedback.py apps/api/app/repositories/protocols.py \
        apps/api/app/repositories/memory.py apps/api/tests/test_repositories.py
git commit -m "feat(geri-bildirim): semalar, repo protokolu ve bellek ici repo"
```

---

### Task 3: SQL repo

**Files:**
- Modify: `apps/api/app/repositories/sql.py`
- Test: `apps/api/tests/sql/test_feedback_repo.py`

**Interfaces:**
- Consumes: Task 1'in `UserFeedback` modeli, Task 2'nin `FeedbackRepository` protokolü ve `PlaylistFeedback` şeması.
- Produces: `SqlFeedbackRepository(session)` — protokolün SQL implementasyonu.

- [ ] **Step 1: Başarısız testleri yaz**

`apps/api/tests/sql/test_feedback_repo.py` sonuna (Task 1'deki `_seed_playlist` yardımcısını kullanarak):

```python
async def test_sql_repo_upserts_instead_of_duplicating(sessionmaker) -> None:
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        repo = SqlFeedbackRepository(session)
        await repo.set_playlist(user_id, playlist_id, "up")
        await repo.set_playlist(user_id, playlist_id, "down")

        state = await repo.get_for_playlist(user_id, playlist_id)
        assert state.playlist == "down"
        rows = await session.execute(
            text("SELECT count(*) FROM user_feedback WHERE user_id = :id"), {"id": user_id}
        )
        assert rows.scalar() == 1


async def test_sql_repo_clears_artist_key_when_value_changes(sessionmaker) -> None:
    """`less_artist` -> `down` geçişi CHECK'i tetiklerse yazma patlar; temizlik şart."""
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        repo = SqlFeedbackRepository(session)
        await repo.set_item(user_id, playlist_id, 1, "less_artist",
                            ("boards of canada", "Boards of Canada"))
        await repo.set_item(user_id, playlist_id, 1, "down", None)

        state = await repo.get_for_playlist(user_id, playlist_id)
        assert state.items == {1: "down"}
        assert await repo.avoided_artists(user_id) == []


async def test_sql_repo_removes_the_row_on_none(sessionmaker) -> None:
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        repo = SqlFeedbackRepository(session)
        await repo.set_item(user_id, playlist_id, 1, "up", None)
        await repo.set_item(user_id, playlist_id, 1, None, None)
        assert (await repo.get_for_playlist(user_id, playlist_id)).items == {}


async def test_sql_repo_ignores_unknown_position(sessionmaker) -> None:
    """Olmayan sıra sessizce yok sayılıyor; uç zaten 404 veriyor (Task 4)."""
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        repo = SqlFeedbackRepository(session)
        await repo.set_item(user_id, playlist_id, 99, "up", None)
        assert (await repo.get_for_playlist(user_id, playlist_id)).items == {}


async def test_sql_avoided_artists_dedupes_across_playlists(sessionmaker) -> None:
    """Aynı sanatçı iki listede işaretlendiyse isteme iki kez yazılmamalı."""
    async with sessionmaker() as session:
        user_id, playlist_id, _ = await _seed_playlist(session)
        # İkinci bir parça: aynı sanatçı, farklı sıra.
        await session.execute(
            text(
                "INSERT INTO generated_playlist_items"
                " (id, playlist_id, position, track_name, artist_name)"
                " VALUES (:id, :playlist_id, 2, 'baska parca', 'Boards of Canada')"
            ),
            {"id": str(uuid.uuid4()), "playlist_id": playlist_id},
        )
        await session.commit()

        repo = SqlFeedbackRepository(session)
        await repo.set_item(user_id, playlist_id, 1, "less_artist",
                            ("boards of canada", "Boards of Canada"))
        await repo.set_item(user_id, playlist_id, 2, "less_artist",
                            ("boards of canada", "Boards of Canada"))

        assert await repo.avoided_artists(user_id) == ["Boards of Canada"]


async def test_sql_avoided_artists_is_scoped_and_limited(sessionmaker) -> None:
    async with sessionmaker() as session:
        first_user, playlist_id, _ = await _seed_playlist(session)
        other_user, other_playlist, _ = await _seed_playlist(session)
        repo = SqlFeedbackRepository(session)
        await repo.set_item(first_user, playlist_id, 1, "less_artist", ("aphex twin", "Aphex Twin"))
        await repo.set_item(other_user, other_playlist, 1, "less_artist",
                            ("boards of canada", "Boards of Canada"))

        assert await repo.avoided_artists(first_user) == ["Aphex Twin"]
        assert await repo.avoided_artists(first_user, limit=0) == []
```

- [ ] **Step 2: Koş, düştüğünü gör**

Run: `cd apps/api && TEST_DATABASE_URL="<undertone_test url>" uv run pytest tests/sql/test_feedback_repo.py -v`
Expected: FAIL — `SqlFeedbackRepository` import edilemiyor.

- [ ] **Step 3: SQL repoyu yaz**

`apps/api/app/repositories/sql.py` içine (`SqlCreditRepository`'den önce ya da sonra, dosyanın sırasına uygun bir yere):

```python
class SqlFeedbackRepository:
    """Geri bildirim yazma/okuma.

    Parça `position` ile adresleniyor ama satır item'ın UUID'sine bağlanıyor:
    adres API'nin kararlı doğal anahtarı, referans bütünlüğü ise FK'nin işi
    (CASCADE hesap silmede de çalışsın diye).
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_for_playlist(self, user_id: str, playlist_id: str) -> PlaylistFeedback:
        result = await self.session.execute(
            select(UserFeedback.feedback_type, GeneratedPlaylistItem.position)
            .outerjoin(
                GeneratedPlaylistItem,
                GeneratedPlaylistItem.id == UserFeedback.playlist_item_id,
            )
            .where(
                UserFeedback.user_id == _to_uuid(user_id),
                UserFeedback.playlist_id == _to_uuid(playlist_id),
            )
        )
        playlist: str | None = None
        items: dict[int, str] = {}
        for feedback_type, position in result:
            if position is None:
                playlist = feedback_type
            else:
                items[position] = feedback_type
        return PlaylistFeedback.model_validate({"playlist": playlist, "items": items})

    async def set_playlist(
        self, user_id: str, playlist_id: str, value: Literal["up", "down"] | None
    ) -> None:
        await self.session.execute(
            delete(UserFeedback).where(
                UserFeedback.user_id == _to_uuid(user_id),
                UserFeedback.playlist_id == _to_uuid(playlist_id),
                UserFeedback.playlist_item_id.is_(None),
            )
        )
        if value is not None:
            self.session.add(
                UserFeedback(
                    user_id=_to_uuid(user_id),
                    playlist_id=_to_uuid(playlist_id),
                    feedback_type=value,
                )
            )
        await self.session.commit()

    async def set_item(
        self,
        user_id: str,
        playlist_id: str,
        position: int,
        value: FeedbackValue | None,
        artist: tuple[str, str] | None,
    ) -> None:
        item_id = await self.session.scalar(
            select(GeneratedPlaylistItem.id).where(
                GeneratedPlaylistItem.playlist_id == _to_uuid(playlist_id),
                GeneratedPlaylistItem.position == position,
            )
        )
        if item_id is None:
            # Olmayan sıra sessizce yok sayılıyor; uç bunu zaten 404'e çeviriyor.
            return
        # Sil + ekle, `ON CONFLICT DO UPDATE` yerine: iki kısmi indeks var ve
        # `on_conflict_do_update` tek bir hedef indeks adı istiyor. Aynı
        # transaction içinde koştuğu için ara durum kimseye görünmüyor.
        await self.session.execute(
            delete(UserFeedback).where(
                UserFeedback.user_id == _to_uuid(user_id),
                UserFeedback.playlist_item_id == item_id,
            )
        )
        if value is not None:
            self.session.add(
                UserFeedback(
                    user_id=_to_uuid(user_id),
                    playlist_id=_to_uuid(playlist_id),
                    playlist_item_id=item_id,
                    feedback_type=value,
                    artist_key=artist[0] if value == "less_artist" and artist else None,
                )
            )
        await self.session.commit()

    async def avoided_artists(self, user_id: str, limit: int = 50) -> list[str]:
        # DISTINCT ON: aynı sanatçının birden çok işareti tek ada iniyor. Gösterim
        # adı item satırından geliyor -- isteme normalize anahtar yazılmamalı.
        inner = (
            select(
                UserFeedback.artist_key,
                GeneratedPlaylistItem.artist_name,
                UserFeedback.created_at,
            )
            .join(
                GeneratedPlaylistItem,
                GeneratedPlaylistItem.id == UserFeedback.playlist_item_id,
            )
            .where(
                UserFeedback.user_id == _to_uuid(user_id),
                UserFeedback.feedback_type == "less_artist",
            )
            .distinct(UserFeedback.artist_key)
            .order_by(UserFeedback.artist_key, UserFeedback.created_at.desc())
            .subquery()
        )
        result = await self.session.execute(
            select(inner.c.artist_name).order_by(inner.c.created_at.desc()).limit(limit)
        )
        return list(result.scalars())
```

Import bloğuna eklenecekler: `delete` (sqlalchemy'den, zaten varsa tekrarlama), `Literal`, `UserFeedback`, `FeedbackValue`, `PlaylistFeedback`.

- [ ] **Step 4: Koş**

Run: `cd apps/api && TEST_DATABASE_URL="<undertone_test url>" uv run pytest tests/sql/test_feedback_repo.py -v`
Expected: 11 passed (Task 1'in 5'i + bu task'ın 6'sı).

- [ ] **Step 5: Mutasyonla doğrula**

`set_item`'daki `delete(...)` çağrısını yorum satırına al → upsert testi (`test_sql_repo_upserts_instead_of_duplicating` parça karşılığı) ve `test_sql_repo_clears_artist_key_when_value_changes` kırmızı olmalı. `avoided_artists`'taki `.distinct(...)`'ı kaldır → dedup testi kırmızı olmalı. `where`'deki `user_id` filtresini kaldır → kapsam testi kırmızı olmalı. Üçünü de geri al.

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/repositories/sql.py apps/api/tests/sql/test_feedback_repo.py
git commit -m "feat(geri-bildirim): SQL repo ve sema garantisi testleri"
```

---

### Task 4: Servis ve uçlar

**Files:**
- Create: `apps/api/app/services/feedback/__init__.py` (boş), `apps/api/app/services/feedback/service.py`
- Create: `apps/api/app/api/v1/feedback.py`
- Modify: `apps/api/app/api/dependencies.py`, `apps/api/app/api/v1/router.py`, `apps/api/tests/conftest.py`
- Test: `apps/api/tests/test_feedback_service.py`, `apps/api/tests/test_feedback_api.py`

**Interfaces:**
- Consumes: Task 2'nin şemaları ve `FeedbackRepository`; `PlaylistRepoDep`, `CurrentUser`.
- Produces: `FeedbackService(repo)` — `get`, `set_playlist`, `set_item(user_id, playlist, position, value)`; `UnknownPosition` istisnası; `FeedbackRepoDep`; üç uç.

- [ ] **Step 1: Servis testlerini yaz**

`apps/api/tests/test_feedback_service.py`:

```python
"""Servis katmanı: doğrulama ve `artist_key` türetme. DB yok, HTTP yok."""

import pytest

from app.repositories.memory import InMemoryFeedbackRepository
from app.schemas.generation import Playlist, PlaylistItem
from app.services.feedback.service import FeedbackService, UnknownPosition


def _playlist() -> Playlist:
    return Playlist(
        id="p1",
        title="liste",
        description="",
        items=[
            PlaylistItem(position=1, track_name="parca", artist_name="Boards of Canada"),
            PlaylistItem(position=2, track_name="baska", artist_name="Aphex Twin"),
        ],
    )


async def test_less_artist_stores_the_normalized_key() -> None:
    """Anahtar yazma anında türüyor: motor okurken normalize etmek zorunda kalmasın."""
    repo = InMemoryFeedbackRepository()
    service = FeedbackService(repo)
    await service.set_item("u1", _playlist(), 1, "less_artist")
    assert await repo.avoided_artists("u1") == ["Boards of Canada"]


async def test_up_does_not_store_an_artist() -> None:
    repo = InMemoryFeedbackRepository()
    service = FeedbackService(repo)
    await service.set_item("u1", _playlist(), 1, "up")
    assert await repo.avoided_artists("u1") == []


async def test_unknown_position_raises() -> None:
    service = FeedbackService(InMemoryFeedbackRepository())
    with pytest.raises(UnknownPosition):
        await service.set_item("u1", _playlist(), 99, "up")


async def test_set_item_returns_the_full_state() -> None:
    """İstemci yazdıktan sonra ikinci bir GET atmıyor (spec §4.1)."""
    service = FeedbackService(InMemoryFeedbackRepository())
    await service.set_playlist("u1", "p1", "up")
    state = await service.set_item("u1", _playlist(), 2, "down")
    assert state.playlist == "up"
    assert state.items == {2: "down"}
```

- [ ] **Step 2: Koş, düştüğünü gör**

Run: `cd apps/api && uv run pytest tests/test_feedback_service.py -v`
Expected: FAIL — `app.services.feedback.service` yok.

- [ ] **Step 3: Servisi yaz**

`apps/api/app/services/feedback/service.py`:

```python
"""Geri bildirim servisi: doğrulama, `artist_key` türetme, durum birleştirme.

Uçtan ayrı: `artist_key`'in nasıl türediği (spec §3.3) ve olmayan sıranın nasıl
karşılandığı HTTP'siz test edilebilmeli.
"""

from __future__ import annotations

from typing import Literal

from app.repositories.protocols import FeedbackRepository
from app.schemas.feedback import FeedbackValue, PlaylistFeedback
from app.schemas.generation import Playlist
from app.services.catalog.matching import normalize


class UnknownPosition(Exception):
    """Listede o sırada bir parça yok."""


class FeedbackService:
    def __init__(self, repo: FeedbackRepository) -> None:
        self._repo = repo

    async def get(self, user_id: str, playlist_id: str) -> PlaylistFeedback:
        return await self._repo.get_for_playlist(user_id, playlist_id)

    async def set_playlist(
        self, user_id: str, playlist_id: str, value: Literal["up", "down"] | None
    ) -> PlaylistFeedback:
        await self._repo.set_playlist(user_id, playlist_id, value)
        return await self._repo.get_for_playlist(user_id, playlist_id)

    async def set_item(
        self, user_id: str, playlist: Playlist, position: int, value: FeedbackValue | None
    ) -> PlaylistFeedback:
        item = next((i for i in playlist.items if i.position == position), None)
        if item is None:
            raise UnknownPosition(position)
        # `normalize()` seçildi, `name_key()` değil: ikincisi artist|track çifti
        # üretiyor, burada parça alakasız (spec §3.3).
        artist = (
            (normalize(item.artist_name), item.artist_name)
            if value == "less_artist"
            else None
        )
        await self._repo.set_item(user_id, playlist.id, position, value, artist)
        return await self._repo.get_for_playlist(user_id, playlist.id)
```

- [ ] **Step 4: Servis testlerini koş**

Run: `cd apps/api && uv run pytest tests/test_feedback_service.py -v`
Expected: 4 passed.

- [ ] **Step 5: Uç testlerini yaz**

`apps/api/tests/test_feedback_api.py`. Bir playlist'e ihtiyacı var; `tests/test_playlists.py`'nin playlist üretme/yerleştirme desenini oradan oku ve aynısını kullan (bellek içi generation repo'ya doğrudan yazan yardımcı).

```python
"""Geri bildirim uçları. Bellek içi repo ile koşuyor (client fixture'ı öyle kuruyor)."""

def test_put_playlist_feedback_returns_state(client, auth_headers, seeded_playlist):
    response = client.put(
        f"/api/v1/playlists/{seeded_playlist.id}/feedback",
        json={"value": "up"},
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.json() == {"playlist": "up", "items": {}}


def test_get_returns_what_put_wrote(client, auth_headers, seeded_playlist):
    client.put(f"/api/v1/playlists/{seeded_playlist.id}/feedback",
               json={"value": "down"}, headers=auth_headers)
    client.put(f"/api/v1/playlists/{seeded_playlist.id}/items/1/feedback",
               json={"value": "less_artist"}, headers=auth_headers)
    response = client.get(f"/api/v1/playlists/{seeded_playlist.id}/feedback",
                          headers=auth_headers)
    assert response.json() == {"playlist": "down", "items": {"1": "less_artist"}}


def test_null_clears_the_feedback(client, auth_headers, seeded_playlist):
    client.put(f"/api/v1/playlists/{seeded_playlist.id}/feedback",
               json={"value": "up"}, headers=auth_headers)
    response = client.put(f"/api/v1/playlists/{seeded_playlist.id}/feedback",
                          json={"value": None}, headers=auth_headers)
    assert response.json()["playlist"] is None


def test_repeated_put_is_idempotent(client, auth_headers, seeded_playlist):
    """Toggle istemcide: aynı değeri iki kez yazmak silmemeli (spec §3.2)."""
    for _ in range(2):
        response = client.put(f"/api/v1/playlists/{seeded_playlist.id}/feedback",
                              json={"value": "up"}, headers=auth_headers)
    assert response.json()["playlist"] == "up"


def test_less_artist_is_rejected_at_playlist_level(client, auth_headers, seeded_playlist):
    response = client.put(f"/api/v1/playlists/{seeded_playlist.id}/feedback",
                          json={"value": "less_artist"}, headers=auth_headers)
    assert response.status_code == 422


def test_invalid_value_is_rejected(client, auth_headers, seeded_playlist):
    response = client.put(f"/api/v1/playlists/{seeded_playlist.id}/items/1/feedback",
                          json={"value": "harika"}, headers=auth_headers)
    assert response.status_code == 422


def test_unknown_position_is_404(client, auth_headers, seeded_playlist):
    response = client.put(f"/api/v1/playlists/{seeded_playlist.id}/items/99/feedback",
                          json={"value": "up"}, headers=auth_headers)
    assert response.status_code == 404


def test_someone_elses_playlist_is_404(client, seeded_playlist):
    """403 varlığı sızdırır; mevcut desen 404."""
    from tests.conftest import make_token

    other = {"Authorization": f"Bearer {make_token(sub='00000000-0000-0000-0000-0000000000ff')}"}
    response = client.put(f"/api/v1/playlists/{seeded_playlist.id}/feedback",
                          json={"value": "up"}, headers=other)
    assert response.status_code == 404


def test_feedback_requires_auth(client, seeded_playlist):
    assert client.get(f"/api/v1/playlists/{seeded_playlist.id}/feedback").status_code == 401
```

`seeded_playlist` fixture'ını bu dosyanın başında tanımla: bellek içi generation repo'ya iki parçalı tamamlanmış bir üretim yazıp `Playlist` nesnesini döndürsün (`tests/test_playlists.py`'deki mevcut yardımcıyı örnek al; oradaki fixture yeniden kullanılabiliyorsa import etme, kopyala — route dosyaları arası bağımlılık kurma).

- [ ] **Step 6: Koş, düştüğünü gör**

Run: `cd apps/api && uv run pytest tests/test_feedback_api.py -v`
Expected: FAIL — 404 (router yok).

- [ ] **Step 7: Uçları ve bağımlılıkları yaz**

`apps/api/app/api/dependencies.py`:

```python
_memory_feedback = InMemoryFeedbackRepository()


async def get_feedback_repository(settings: SettingsDep) -> AsyncIterator[FeedbackRepository]:
    if not settings.has_database:
        yield _memory_feedback
        return
    maker = get_sessionmaker()
    assert maker is not None
    async with maker() as session:
        yield SqlFeedbackRepository(session)


FeedbackRepoDep = Annotated[FeedbackRepository, Depends(get_feedback_repository)]
```

(`_memory_feedback` diğer `_memory_*` tanımlarının yanına, fonksiyon `get_playlist_repository`'nin yanına, `FeedbackRepoDep` diğer `*Dep` tanımlarının yanına.)

`apps/api/app/api/v1/feedback.py`:

```python
"""Playlist ve parça geri bildirimi uçları.

`playlists.py`'ye değil ayrı dosyaya konuldu: o dosya Spotify export'unun taşıyıcısı
(transport sahteleme, token yönetimi, altı hata dalı) ve geri bildirimin bunlarla
hiçbir ilişkisi yok. Prefix yine `/playlists`.

Sahiplik her üç uçta da playlist okumasıyla doğrulanıyor: `PlaylistRepository.get`
`user_id` filtreliyor, başkasının listesi `None` dönüyor ve 404'e çevriliyor.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from app.api.dependencies import CurrentUser, FeedbackRepoDep, PlaylistRepoDep
from app.schemas.feedback import ItemFeedbackWrite, PlaylistFeedback, PlaylistFeedbackWrite
from app.schemas.generation import Playlist
from app.services.feedback.service import FeedbackService, UnknownPosition

router = APIRouter(prefix="/playlists", tags=["feedback"])

_NOT_FOUND = "Playlist bulunamadı"


async def _owned(playlists: PlaylistRepoDep, user_id: str, playlist_id: str) -> Playlist:
    playlist = await playlists.get(user_id, playlist_id)
    if playlist is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND)
    return playlist


@router.get("/{playlist_id}/feedback", response_model=PlaylistFeedback)
async def get_feedback(
    playlist_id: str, user: CurrentUser, playlists: PlaylistRepoDep, feedback: FeedbackRepoDep
) -> PlaylistFeedback:
    await _owned(playlists, user.id, playlist_id)
    return await FeedbackService(feedback).get(user.id, playlist_id)


@router.put("/{playlist_id}/feedback", response_model=PlaylistFeedback)
async def set_playlist_feedback(
    playlist_id: str,
    payload: PlaylistFeedbackWrite,
    user: CurrentUser,
    playlists: PlaylistRepoDep,
    feedback: FeedbackRepoDep,
) -> PlaylistFeedback:
    await _owned(playlists, user.id, playlist_id)
    return await FeedbackService(feedback).set_playlist(user.id, playlist_id, payload.value)


@router.put("/{playlist_id}/items/{position}/feedback", response_model=PlaylistFeedback)
async def set_item_feedback(
    playlist_id: str,
    position: int,
    payload: ItemFeedbackWrite,
    user: CurrentUser,
    playlists: PlaylistRepoDep,
    feedback: FeedbackRepoDep,
) -> PlaylistFeedback:
    playlist = await _owned(playlists, user.id, playlist_id)
    try:
        return await FeedbackService(feedback).set_item(
            user.id, playlist, position, payload.value
        )
    except UnknownPosition as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Parça bulunamadı") from exc
```

`apps/api/app/api/v1/router.py`: `feedback` import'unu ve `api_router.include_router(feedback.router)` satırını ekle (alfabetik: `credits`'ten sonra).

`apps/api/tests/conftest.py`: `client` fixture'ına `app.dependency_overrides[get_feedback_repository] = lambda: InMemoryFeedbackRepository()` ekle. **Her testte taze repo** — testler arası sızıntı olmasın (mevcut `_memory_*` tekilleri modül seviyesinde yaşıyor).

- [ ] **Step 8: Koş**

Run: `cd apps/api && uv run pytest tests/test_feedback_api.py tests/test_feedback_service.py -v`
Expected: 13 passed.

- [ ] **Step 9: Mutasyonla doğrula**

`_owned` içindeki `if playlist is None` bloğunu kaldır → `test_someone_elses_playlist_is_404` kırmızı olmalı. `PlaylistFeedbackWrite.value` tipini `FeedbackValue | None` yap → `test_less_artist_is_rejected_at_playlist_level` kırmızı olmalı. `UnknownPosition` yakalamasını kaldır → 404 testi kırmızı (500) olmalı. Üçünü de geri al.

- [ ] **Step 10: Commit**

```bash
git add apps/api/app/services/feedback apps/api/app/api/v1/feedback.py \
        apps/api/app/api/v1/router.py apps/api/app/api/dependencies.py \
        apps/api/tests/conftest.py apps/api/tests/test_feedback_api.py \
        apps/api/tests/test_feedback_service.py
git commit -m "feat(geri-bildirim): servis ve uclar"
```

---

### Task 5: Motor — kaçınılan sanatçılar

**Files:**
- Modify: `apps/api/app/services/generation/taste_profile.py`
- Modify: `apps/api/app/services/generation/llm_artists.py`
- Modify: `apps/api/app/services/generation/llm_pipeline_v2.py`
- Modify: `apps/api/app/api/v1/generations.py`
- Test: `apps/api/tests/test_taste_profile.py` (varsa; yoksa oluştur), `apps/api/tests/test_llm_pipeline_v2.py` (mevcut dosya adını `ls apps/api/tests` ile doğrula)

**Interfaces:**
- Consumes: Task 2/3'ün `FeedbackRepository.avoided_artists(user_id, limit)`.
- Produces: `TasteProfile.avoided_artists: list[str]` (gösterim adları); `llm_pipeline_v2` bu listedeki sanatçıları pass 1 çıktısından düşürüyor.

- [ ] **Step 1: İstem bloğu testini yaz**

Mevcut `TasteProfile` testlerinin bulunduğu dosyaya (bul: `grep -rln "as_prompt_block" apps/api/tests`):

```python
def test_avoided_artists_appear_in_the_prompt_block() -> None:
    profile = TasteProfile(
        core_artists=["Slowdive"],
        current_artists=[],
        core_tracks=[],
        recent_tracks=[],
        known=build_known_set([], []),
        avoided_artists=["Boards of Canada"],
    )
    block = profile.as_prompt_block()
    assert "KAÇINILACAK SANATÇILAR" in block
    assert "Boards of Canada" in block


def test_empty_avoid_list_prints_no_section() -> None:
    """Boş başlık hem token israfı hem modele gürültü."""
    profile = TasteProfile(
        core_artists=["Slowdive"],
        current_artists=[],
        core_tracks=[],
        recent_tracks=[],
        known=build_known_set([], []),
    )
    assert "KAÇINILACAK" not in profile.as_prompt_block()
```

(`build_known_set` çağrısının imzasını o dosyadaki mevcut testlerden kopyala.)

- [ ] **Step 2: Koş, düştüğünü gör**

Run: `cd apps/api && uv run pytest tests/test_taste_profile.py -k avoid -v`
Expected: FAIL — `TasteProfile` `avoided_artists` argümanını tanımıyor.

- [ ] **Step 3: `TasteProfile`'ı genişlet**

`avoided_artists: list[str] = field(default_factory=list)` alanını ekle (dataclass `frozen=True`, `field` import'u gerekebilir) ve şu yorumla:

```python
    # "Bu sanatçıdan daha az öner" denenler; GÖSTERİM adları (istem bloğuna
    # normalize anahtar yazılmamalı). Profil "kullanıcı hakkında bildiğimiz şey"in
    # taşıyıcısı olduğu için burada duruyor: `ArtistPicker` protokolüne dokunmadan
    # hem isteme hem hatta ulaşıyor (spec §5.1). Dosyanın saflığı korunuyor --
    # veriyi çağıran okuyor, bu modül yalnızca biçimlendiriyor.
    avoided_artists: list[str] = field(default_factory=list)
```

`as_prompt_block()` sonuna, liste boş değilse:

```text
KAÇINILACAK SANATÇILAR (kullanıcı bunlardan daha az istedi)
- ...
```

- [ ] **Step 4: Koş**

Run: `cd apps/api && uv run pytest tests/test_taste_profile.py -v` → PASS.

- [ ] **Step 5: Süzgeç testini yaz**

`tests/test_llm_pipeline_v2.py` (mevcut dosyanın sahte `ArtistPicker`/`catalog` desenini kullan):

```python
async def test_avoided_artist_is_dropped_from_pass_one(caplog) -> None:
    """Modelin itaatine güvenilmiyor: kural istemde VAR ama süzgeç de var.

    Dosyanın kendi ilkesi -- deterministik kurallar öneri algoritması değil,
    kalite kontrolü (spec §5.2).
    """
    picker = FakePicker(["Boards of Canada", "Slowdive", ...])  # dosyadaki sahteyi kullan
    profile = _profile(avoided_artists=["boards of canada"])  # yazım farkı bilinçli

    with caplog.at_level(logging.INFO):
        result = await run_llm_pipeline_v2(picker, catalog, curator, prompt="x", profile=profile)

    artists = {item.artist_name for item in result.items}
    assert "Boards of Canada" not in artists
    assert any("kaçınılan" in message for message in caplog.messages)
```

Testin `avoided_artists` değerini kasten farklı yazımla vermesi önemli: süzgeç `normalize()` üzerinden çalışmazsa test kırmızı olur.

- [ ] **Step 6: Koş, düştüğünü gör** → FAIL (sanatçı listede kalıyor).

- [ ] **Step 7: Süzgeci yaz**

`llm_pipeline_v2.py`, `pick = await picker.pick(...)` çağrısından hemen sonra:

```python
    if profile.avoided_artists:
        avoided = {normalize(name) for name in profile.avoided_artists}
        kept = [a for a in pick.artists if normalize(a.name) not in avoided]
        dropped = len(pick.artists) - len(kept)
        if dropped:
            # Sessiz süzme, eski motorun `source_cap_relaxed` hatasıydı: kısıt
            # devreye giriyor, kalite iddiası değişiyor, kimse görmüyor.
            logger.info("pass 1: %d kaçınılan sanatçı düşürüldü", dropped)
        pick = replace(pick, artists=kept)

    if len(pick.artists) < MIN_VIABLE_ARTISTS:
        # Tur DÜŞMÜYOR: kullanıcı krediyi harcadı ve "çok fazla sanatçıyı
        # reddettin" ona anlamlı bir hata değil. Ama kalite iddiası zayıfladı.
        logger.warning(
            "pass 1: süzme sonrası yalnızca %d sanatçı kaldı (alt sınır %d)",
            len(pick.artists),
            MIN_VIABLE_ARTISTS,
        )
```

Modül başına sabit:

```python
# 25 parçalık liste `MAX_PER_ARTIST = 2` altında en az 13 tekil sanatçı istiyor;
# 12'nin altı listeyi kurmayı gerçekten zorlaştırıyor (llm_artists.py'nin hesabı).
MIN_VIABLE_ARTISTS = 12
```

`normalize` import'u: `from app.services.catalog.matching import name_key, normalize` (dosya `name_key`'i zaten kullanıyor).

Mevcut `if not pick.artists: raise PlaylistGenerationFailed(...)` kontrolü süzmeden **sonraya** taşınmalı — hepsi süzülürse havuz kurulamaz.

- [ ] **Step 8: Koş** → PASS.

- [ ] **Step 9: Uç noktayı bağla**

`apps/api/app/api/v1/generations.py`: üretim yolunda profil kurulurken kaçınılan sanatçıları oku ve profile geçir. `FeedbackRepoDep`'i endpoint imzasına ekle, `build_taste_profile(stored)` çağrılarını şu hâle getir:

```python
        avoided = await feedback.avoided_artists(user.id)
        profile = replace(build_taste_profile(stored), avoided_artists=avoided)
```

ve V1/V2 dallarında `profile=profile` kullan. `replace` (`dataclasses`) import'u gerekiyor. Okuma üretim başına tek sorgu; LLM çağrısından önce, ücret kesiminden sonra koşacak yere koy (kredi akışının sırası değişmemeli).

- [ ] **Step 10: Uçtan uca testi koş**

Run: `cd apps/api && uv run pytest tests/test_generations.py -v`
Expected: hepsi yeşil (mevcut testler bozulmadı).

- [ ] **Step 11: Mutasyonla doğrula**

Süzgeç bloğunu yorum satırına al → süzgeç testi kırmızı olmalı. İstem bloğundaki bölümü kaldır → istem testi kırmızı olmalı. Geri al.

- [ ] **Step 12: Commit**

```bash
git add apps/api/app/services/generation apps/api/app/api/v1/generations.py apps/api/tests
git commit -m "feat(geri-bildirim): kacinilan sanatcilar pass 1 seciminden dusuyor"
```

---

### Task 6: Mobil arayüz

**Files:**
- Modify: `apps/mobile/src/lib/types.ts`, `apps/mobile/src/lib/api.ts`
- Modify: `apps/mobile/src/components/ui/TrackRow.tsx`
- Create: `apps/mobile/src/components/TrackFeedbackSheet.tsx`
- Modify: `apps/mobile/src/app/result/[id].tsx`

**Interfaces:**
- Consumes: Task 4'ün üç ucu ve `PlaylistFeedback` gövdesi.
- Produces: `api.getPlaylistFeedback`, `api.setPlaylistFeedback`, `api.setTrackFeedback`.

**Not:** mobil test altyapısı placeholder (Faz 6). Bu task'ta otomatik test **yok**; doğrulama elle. Bunu gizleme — sessiz atlanan test, atlanmadığı sanılan testtir.

- [ ] **Step 1: Tipler ve istemci**

`apps/mobile/src/lib/types.ts`:

```ts
export type FeedbackValue = 'up' | 'down' | 'less_artist';
export type PlaylistVerdict = 'up' | 'down';

export interface PlaylistFeedback {
  playlist: PlaylistVerdict | null;
  /** Anahtar `position` (JSON nesne anahtarı olduğu için string). */
  items: Record<string, FeedbackValue>;
}
```

`apps/mobile/src/lib/api.ts`, `api` nesnesine:

```ts
  getPlaylistFeedback: (playlistId: string) =>
    request<PlaylistFeedback>(`/playlists/${playlistId}/feedback`),
  setPlaylistFeedback: (playlistId: string, value: PlaylistVerdict | null) =>
    request<PlaylistFeedback>(`/playlists/${playlistId}/feedback`, {
      method: 'PUT',
      body: JSON.stringify({ value }),
    }),
  setTrackFeedback: (playlistId: string, position: number, value: FeedbackValue | null) =>
    request<PlaylistFeedback>(`/playlists/${playlistId}/items/${position}/feedback`, {
      method: 'PUT',
      body: JSON.stringify({ value }),
    }),
```

- [ ] **Step 2: `TrackRow`'a tutamak ekle**

`TrackRowProps`'a iki opsiyonel alan; `onMenu` verilmezse satır **bugünkü hâlinde** kalıyor (bileşen geçmiş ekranında da kullanılıyor olabilir, orada değişmemeli):

```tsx
interface TrackRowProps {
  trackName: string;
  artistName: string;
  durationMs: number | null;
  albumImageUrl: string | null;
  /** Verilmişse satırın sonunda ⋯ çıkıyor. */
  onMenu?: () => void;
  feedback?: FeedbackValue | null;
}
```

Süre `Text`'inden sonra:

```tsx
      {/* Verilen geri bildirim satırda görünüyor: kullanıcı ne verdiğini
          hatırlamak zorunda kalmamalı. */}
      {feedback != null && (
        <Text style={[type.micro, { color: palette.textMuted }]}>
          {feedback === 'up' ? '♥' : feedback === 'down' ? '✕' : '↓'}
        </Text>
      )}
      {onMenu !== undefined && (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={`${trackName} için geri bildirim`}
          onPress={onMenu}
          hitSlop={8}
          style={styles.menuButton}
        >
          <Text style={[styles.menuIcon, { color: palette.textFaint }]}>⋯</Text>
        </Pressable>
      )}
```

`styles`'a: `menuButton: { minWidth: 32, minHeight: 32, alignItems: 'flex-end', justifyContent: 'center' }`, `menuIcon: { fontSize: 20, lineHeight: 22 }`. `Pressable` import'unu ekle.

- [ ] **Step 3: Menüyü yaz**

`apps/mobile/src/components/TrackFeedbackSheet.tsx` — `Modal` (`transparent`, `animationType="fade"`), karartılmış arka plana basınca kapanıyor, içinde `Card`. Seçenekler: Beğendim / Beğenmedim / Bu sanatçıdan daha az öner / *(mevcut geri bildirim varsa)* Geri bildirimi kaldır / Vazgeç.

```tsx
interface TrackFeedbackSheetProps {
  visible: boolean;
  trackName: string;
  current: FeedbackValue | null;
  onSelect: (value: FeedbackValue | null) => void;
  onClose: () => void;
}
```

Seçili seçenek vurgulu (`palette.text`), diğerleri `palette.textMuted`. Seçime dokunmak `onSelect` çağırıp menüyü kapatıyor. **Alert kullanma** — modal diyaloglar oturumu kilitliyor ve zaten `Card` yeterli.

- [ ] **Step 4: Sonuç ekranını bağla**

`apps/mobile/src/app/result/[id].tsx`:

```tsx
  const feedback = useQuery({
    queryKey: userKey(userId, 'playlist-feedback', playlistId),
    queryFn: () => api.getPlaylistFeedback(playlistId as string),
    enabled: !!playlistId,
  });

  const feedbackKey = userKey(userId, 'playlist-feedback', playlistId);

  // Optimistik: dokunuş anında işaret görünsün, ağ turu beklenmesin. Hata olursa
  // önceki durum geri konuyor -- yanlış bir işaret bırakmak sessiz yalan olurdu.
  const playlistFeedback = useMutation({
    mutationFn: (value: PlaylistVerdict | null) =>
      api.setPlaylistFeedback(playlistId as string, value),
    onMutate: async (value) => {
      await queryClient.cancelQueries({ queryKey: feedbackKey });
      const previous = queryClient.getQueryData<PlaylistFeedback>(feedbackKey);
      queryClient.setQueryData<PlaylistFeedback>(feedbackKey, {
        playlist: value,
        items: previous?.items ?? {},
      });
      return { previous };
    },
    onError: (_error, _value, context) => {
      queryClient.setQueryData(feedbackKey, context?.previous);
    },
    onSuccess: (state) => queryClient.setQueryData(feedbackKey, state),
  });
```

`trackFeedback` mutation'ı aynı desende (`{ position, value }` alıyor, `items` sözlüğünü yamalıyor; `value === null` ise anahtarı siliyor).

Liste render'ı:

```tsx
          {playlist.items.map((item) => (
            <TrackRow
              key={item.position}
              trackName={item.track_name}
              artistName={item.artist_name}
              durationMs={item.duration_ms}
              albumImageUrl={item.album_image_url}
              feedback={feedback.data?.items[String(item.position)] ?? null}
              onMenu={() => setSheetPosition(item.position)}
            />
          ))}
```

Playlist düzeyi, aksiyon düğmelerinin altına:

```tsx
        <View style={styles.verdict}>
          <Text style={[type.small, { color: palette.textMuted }]}>Bu liste nasıldı?</Text>
          {/* İkinci dokunuş null gönderiyor: toggle kararı istemcide, PUT saf
              "bu değere ayarla" kalıyor (spec §3.2). */}
          <Pressable onPress={() => playlistFeedback.mutate(current === 'up' ? null : 'up')} ...>
```

`sheetPosition` state'i (`number | null`) ve ekranın sonunda `<TrackFeedbackSheet ... />`.

- [ ] **Step 5: Tip ve lint kontrolü**

Run: `pnpm --filter mobile typecheck && pnpm --filter mobile lint`
Expected: temiz.

- [ ] **Step 6: Elle doğrula**

`pnpm --filter mobile start` ile aç ve şunları gör: bir parçanın `⋯` menüsünden "Beğenmedim" seç → satırda `✕` çıkıyor; ekranı kapatıp aç → işaret duruyor; "Geri bildirimi kaldır" → işaret gidiyor; playlist düzeyinde ikinci dokunuş seçimi kaldırıyor.

- [ ] **Step 7: Commit**

```bash
git add apps/mobile/src
git commit -m "feat(mobil): playlist ve parca geri bildirimi"
```

---

### Task 7: Kapanış — tam koşum, dokümanlar, entegrasyon

**Files:**
- Modify: `docs/ROADMAP.md`
- Test: bütün suite

- [ ] **Step 1: Bütün backend testlerini koş**

```bash
cd apps/api && uv run pytest -q
cd apps/api && TEST_DATABASE_URL="<undertone_test url>" uv run pytest tests/sql tests/test_repositories.py -q
```
Expected: ikisi de yeşil, atlanan SQL testi yok.

- [ ] **Step 2: Lint ve tip**

```bash
cd apps/api && uv run ruff check . && uv run pyright
pnpm -r lint && pnpm -r typecheck
```

- [ ] **Step 3: Migration'ı dev veritabanına uygula**

```bash
cd apps/api && uv run alembic upgrade head
cd apps/api && uv run alembic current   # 0012 (head) yazmalı
```

- [ ] **Step 4: `docs/ROADMAP.md`'yi güncelle**

Faz 5'in "Geri bildirim" kalemini kapandı olarak işaretle ve MVP §12'nin artık **bütün** kabul kriterlerinin karşılandığını yaz. ROADMAP 2026-08-15'te dondu; bu düzeltme yalnızca geri bildirim kalemini kapsıyor, genel bir tazeleme değil.

- [ ] **Step 5: Kabul kriterlerini elle geç**

Spec §9'daki altı maddeyi tek tek doğrula. 4. madde (kaçınılan sanatçı sonraki üretimde yok) gerçek bir üretim turu ve log kontrolü istiyor — 1 kredi harcıyor, ölçüm hesabında bakiye var.

- [ ] **Step 6: Commit ve main'e al**

```bash
git add docs/ROADMAP.md
git commit -m "docs(rota): geri bildirim kalemi kapandi"
git checkout main && git merge --no-ff <dal> && git push origin main
```

---

## Self-Review Notları

- Spec §3 (veri modeli) → Task 1; §3.2 tekillik → Task 1 Step 1 testleri; §3.3 `artist_key` → Task 4 servis testi + Task 3 repo testi; §3.4 CHECK'ler → Task 1.
- Spec §4 (API) → Task 4; §4.2 sapmaların davranışı (`items/{position}`, PUT idempotent) → Task 4 Step 5 testleri.
- Spec §5 (motor) → Task 5; §5.2 iki katman → Step 1 (istem) ve Step 5 (süzgeç); §5.3 açlık → Step 7 `MIN_VIABLE_ARTISTS`.
- Spec §6 (mobil) → Task 6; §6.3 önbellek → Step 4.
- Spec §8 (test) → her task'ın kendi test adımları + Task 7 tam koşum.
- Spec §9 (kabul) → Task 7 Step 5.
