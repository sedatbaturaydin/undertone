# Faz 1 Tamamlama — Supabase, Kalıcı Veri Katmanı ve Gerçek Auth Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `docs/MVP.md §13 Faz 1`'in eksik iki kalemini kapatmak — Supabase kurulumu ve gerçek auth akışı — böylece üretimler kalıcı olarak saklanır ve kullanıcılar gerçek e-posta/şifre hesabıyla giriş yapar.

**Architecture:** FastAPI, veri erişimini `Protocol` tabanlı repository katmanının arkasına alır; iki implementasyon vardır (async SQLAlchemy ve bellek içi). `DATABASE_URL` boşsa bellek içi olan devreye girer, böylece anahtarsız geliştirme bozulmaz. Şemanın tek sahibi Alembic'tir; Supabase CLI yalnızca projeyi açmak ve anahtar çekmek için kullanılır. Mobil taraf `@supabase/supabase-js` ile gerçek oturum yönetir; oturum, parçalayan bir SecureStore adapter'ı üzerinden kalıcı saklanır.

**Tech Stack:** Python 3.12 / FastAPI / SQLAlchemy 2.x async / Alembic / asyncpg / PyJWT + cryptography / pytest. Expo SDK 57 / React Native 0.86 / TypeScript / `@supabase/supabase-js` / expo-secure-store / react-hook-form / TanStack Query / Zustand. Supabase (PostgreSQL 17 + Auth), GitHub Actions.

**Referans spec:** `docs/superpowers/specs/2026-08-02-faz1-supabase-auth-db-design.md`

## Global Constraints

- **Commit atılmaz.** Kullanıcı açık talimatı: "henüz commite gerek yok". Repo'da hiç commit yok ve bu iş boyunca da olmayacak. Her task'ın son adımı commit değil, doğrulama komutlarının çalıştırılmasıdır.
- Python `>=3.12`; ruff `line-length = 100`, `select = ["E", "F", "I", "UP", "B", "ASYNC"]`; pyright `typeCheckingMode = "basic"`, `include = ["app", "tests"]`; pytest `asyncio_mode = "auto"`, `testpaths = ["tests"]`.
- TypeScript `strict: true`; path alias `@/*` → `./src/*`.
- Kod yorumları **Türkçe** ve **ne yapıldığını değil neden yapıldığını** açıklar (`docs/TECH_STACK.md §15.16`). Mevcut dosyaların yorum yoğunluğunu ve üslubunu taklit et.
- Yeni dependency eklerken kısa gerekçe yazılır (`§15.4`). Bu planda eklenen dependency'ler ve gerekçeleri Task 1, 2, 10'da açıkça belirtilmiştir; bunların dışında paket eklenmez.
- Secret değerler asla commit'lenen dosyaya yazılmaz (`§15.12`). Yalnızca `.env` (gitignore'da) ve ortam değişkenleri.
- Supabase org id: `<supabase-org-id>`, org slug `sedatbaturaydin`, region `eu-central-1`, proje adı `theneedledrop-dev`.
- Supabase personal access token ortam değişkeni olarak verilir: `SUPABASE_ACCESS_TOKEN`. Hiçbir komutta düz metin olarak dosyaya yazılmaz.
- Spotify `Audio Features`, `Audio Analysis`, `Recommendations`, `Related Artists` endpointlerine dokunulmaz (`§15.21`). Bu planda Spotify hiç yok.
- Tüm dosya yolları repo kökü (`C:\Users\sedat\source\repos\theneedledrop`) baz alınarak verilmiştir.

---

## Dosya Yapısı

**Backend — oluşturulacak:**

| Dosya | Sorumluluk |
|---|---|
| `apps/api/alembic.ini` | Alembic yapılandırması (script konumu, sys.path) |
| `apps/api/migrations/env.py` | Alembic runtime; `DATABASE_URL`'i settings'ten okur, async engine kurar |
| `apps/api/migrations/script.py.mako` | Migration dosya şablonu |
| `apps/api/migrations/versions/0001_faz1_initial.py` | 4 tablonun ilk migration'ı |
| `apps/api/app/db/base.py` | `DeclarativeBase` + constraint naming convention |
| `apps/api/app/db/session.py` | Async engine, sessionmaker, `get_session` dependency |
| `apps/api/app/models/user.py` | `User` ORM modeli |
| `apps/api/app/models/generation.py` | `GenerationRequest`, `GeneratedPlaylist`, `GeneratedPlaylistItem` |
| `apps/api/app/repositories/protocols.py` | `UserRepository`, `GenerationRepository` Protocol'leri |
| `apps/api/app/repositories/memory.py` | Bellek içi implementasyon (mevcut dict'in yeni evi) |
| `apps/api/app/repositories/sql.py` | Async SQLAlchemy implementasyonu |
| `apps/api/app/services/auth/admin.py` | Supabase Admin API istemcisi (kullanıcı silme) |
| `apps/api/tests/test_repositories.py` | Repository entegrasyon testleri (`TEST_DATABASE_URL` ile koşullu) |
| `apps/api/tests/test_security.py` | JWT doğrulama modlarının unit testleri |
| `apps/api/tests/test_account_deletion.py` | Hesap silme akışı testleri |

**Backend — değiştirilecek:**

| Dosya | Değişiklik |
|---|---|
| `apps/api/pyproject.toml` | `alembic` bağımlılığı |
| `apps/api/app/core/config.py` | `supabase_jwks_url` property, `has_database` property |
| `apps/api/app/core/security.py` | JWKS/ES256 modu |
| `apps/api/app/api/dependencies.py` | UUID doğrulaması, repository dependency'leri, JIT upsert |
| `apps/api/app/api/v1/generations.py` | Modül seviyesi dict yerine repository |
| `apps/api/app/api/v1/auth.py` | Gerçek hesap silme |
| `apps/api/app/main.py` | `/health` db durumu |
| `apps/api/app/services/playlists/stub_generator.py` | UUID formatlı playlist id |
| `apps/api/.env.example` | Yeni değişkenler |
| `apps/api/tests/conftest.py` | UUID `sub`, repository override fixture'ları |
| `apps/api/tests/test_auth.py` | UUID beklentisi |

**Mobil — oluşturulacak:**

| Dosya | Sorumluluk |
|---|---|
| `apps/mobile/src/lib/secure-storage.ts` | 2048 byte sınırını aşan değerleri parçalayan storage adapter |
| `apps/mobile/src/lib/supabase.ts` | Supabase client örneği + otomatik yenileme yaşam döngüsü |
| `apps/mobile/.env.example` | Mobil ortam değişkeni şablonu |

**Mobil — değiştirilecek:**

| Dosya | Değişiklik |
|---|---|
| `apps/mobile/package.json` | `@supabase/supabase-js`, `expo-secure-store`, `react-native-url-polyfill`, `react-hook-form` |
| `apps/mobile/src/lib/auth.ts` | Dev token üreticisi kaldırılır, Supabase session'ını yansıtır |
| `apps/mobile/src/lib/api.ts` | Token Supabase'den; 401'de bir kez yenileme |
| `apps/mobile/src/app/_layout.tsx` | Oturum geri yükleme kapısı |
| `apps/mobile/src/app/login.tsx` | E-posta/şifre formu, giriş ↔ kayıt modu |
| `apps/mobile/src/app/index.tsx` | `signOut` çağrısı async olur |

**Repo geneli — değiştirilecek:** `package.json` (migrate script'i), `Makefile` (parite), `.github/workflows/ci.yml` (postgres service), `README.md`, `docs/TECH_STACK.md §10`, `infra/migrations/` (kaldırılır).

---

## Task 1: Supabase projesini oluştur ve ortamı yapılandır

Bu task kod değil altyapı üretir; TDD döngüsü yerine doğrulanabilir çıktılar üzerinden ilerler.

**Files:**
- Modify: `package.json` (kök — `supabase` devDependency ve script)
- Modify: `apps/api/.env.example`
- Create: `apps/api/.env` (gitignore'da — commit'lenmez)
- Create: `apps/mobile/.env.example`
- Create: `apps/mobile/.env` (gitignore'da — commit'lenmez)

**Interfaces:**
- Consumes: `SUPABASE_ACCESS_TOKEN` ortam değişkeni
- Produces: `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY` (backend `.env`); `EXPO_PUBLIC_SUPABASE_URL`, `EXPO_PUBLIC_SUPABASE_ANON_KEY` (mobil `.env`). Sonraki tüm task'lar bunlara dayanır.

- [ ] **Step 1: Supabase CLI'ı pinli devDependency olarak ekle**

Gerekçe (`§15.4`): CLI'ı global kurmak yerine repo'ya pinlemek, sürümü tüm ortamlarda aynı tutar ve `pnpm install` dışında kurulum adımı gerektirmez. Docker gerekmez; yalnızca cloud yönetim komutları kullanılacak.

```bash
cd C:/Users/sedat/source/repos/theneedledrop
pnpm add -Dw supabase@2.111.0
```

- [ ] **Step 2: Projeyi oluştur**

Veritabanı şifresini üret ve **not al** (bir daha gösterilmez). Şifrede `@ : / ? # [ ] %` karakterleri bulunmamalı — bağlantı dizesine URL-encode gerektirmeden gömülecek.

```bash
export SUPABASE_ACCESS_TOKEN=<token>
DB_PASSWORD=$(openssl rand -base64 24 | tr -d '/+=@:?#[]%' | cut -c1-24)
echo "DB_PASSWORD=$DB_PASSWORD"   # not al, bir yere kaydet
pnpm exec supabase projects create theneedledrop-dev \
  --org-id <supabase-org-id> \
  --region eu-central-1 \
  --db-password "$DB_PASSWORD"
```

- [ ] **Step 3: Projenin hazır olmasını bekle ve ref'i al**

Yeni proje birkaç dakika `COMING_UP` durumunda kalır. `ACTIVE_HEALTHY` olana kadar bekle:

```bash
pnpm exec supabase projects list
```

Beklenen: `theneedledrop-dev` satırı, `ACTIVE_HEALTHY` durumu. `ref` değerini not al.

- [ ] **Step 4: Anahtarları çek**

```bash
pnpm exec supabase projects api-keys --project-ref <ref>
```

Beklenen: `anon` ve `service_role` anahtarları. İkisini de not al.

- [ ] **Step 5: E-posta onayını kapat**

Bu olmadan `signUp` session döndürmez ve Task 11'deki giriş akışı test edilemez. Yalnızca **dev** projesi için yapılır.

```bash
curl -sS -X PATCH "https://api.supabase.com/v1/projects/<ref>/config/auth" \
  -H "Authorization: Bearer $SUPABASE_ACCESS_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"mailer_autoconfirm": true}'
```

Beklenen: yanıt JSON'unda `"mailer_autoconfirm": true`.

- [ ] **Step 6: `apps/api/.env.example`'ı güncelle**

`SUPABASE_URL` satırının altına, hangi değerin nereden geldiğini açıklayan yorumlar ekle. `DATABASE_URL` satırını session pooler formatını gösterecek şekilde değiştir:

```text
# --- Altyapı ---
# Supabase session pooler (port 5432). Direct host db.<ref>.supabase.co artık
# yalnızca IPv6 üzerinden erişilebilir; transaction pooler (6543) ise asyncpg'nin
# prepared statement cache'iyle çakışır ve statement_cache_size=0 gerektirir.
DATABASE_URL=postgresql+asyncpg://postgres.<ref>:<password>@aws-0-eu-central-1.pooler.supabase.com:5432/postgres
TOKEN_ENCRYPTION_KEY=
SENTRY_DSN=
```

- [ ] **Step 7: `apps/api/.env` dosyasını yaz**

`.env.example`'ı kopyala, gerçek değerleri doldur:

```text
APP_ENV=development
SUPABASE_URL=https://<ref>.supabase.co
SUPABASE_ANON_KEY=<anon key>
SUPABASE_SERVICE_ROLE_KEY=<service role key>
SUPABASE_JWT_SECRET=
DATABASE_URL=postgresql+asyncpg://postgres.<ref>:<DB_PASSWORD>@aws-0-eu-central-1.pooler.supabase.com:5432/postgres
```

`SUPABASE_JWT_SECRET` **boş bırakılır** — Task 5'te JWKS modu bunu gereksiz kılıyor.

- [ ] **Step 8: `apps/mobile/.env.example` ve `.env` dosyalarını oluştur**

`.env.example` içeriği:

```text
# Expo, EXPO_PUBLIC_ önekli değişkenleri build'e gömer. Anon key client'ta
# durmak üzere tasarlanmıştır ve RLS ile korunur (bkz. docs/TECH_STACK.md §4.3).
# Service role key BURAYA ASLA YAZILMAZ.
EXPO_PUBLIC_SUPABASE_URL=
EXPO_PUBLIC_SUPABASE_ANON_KEY=

# Backend base URL (boşsa localhost / Android emülatöründe 10.0.2.2 kullanılır)
EXPO_PUBLIC_API_URL=
```

`.env` içeriği aynı anahtarlarla, gerçek `<ref>` ve anon key doldurulmuş.

- [ ] **Step 9: `.env` dosyalarının gerçekten yoksayıldığını doğrula**

```bash
cd C:/Users/sedat/source/repos/theneedledrop
git check-ignore -v apps/api/.env apps/mobile/.env
```

Beklenen: her iki dosya için `.gitignore:...:.env` eşleşmesi. Eşleşme yoksa **dur** ve `.gitignore`'u düzelt.

- [ ] **Step 10: Veritabanı bağlantısını doğrula**

```bash
cd C:/Users/sedat/source/repos/theneedledrop/apps/api
uv run python -c "
import asyncio, asyncpg
from app.core.config import get_settings
url = get_settings().database_url.replace('postgresql+asyncpg://', 'postgresql://')
async def main():
    conn = await asyncpg.connect(url)
    print('server_version:', await conn.fetchval('show server_version'))
    await conn.close()
asyncio.run(main())
"
```

Beklenen: PostgreSQL 17.x sürüm çıktısı. Bağlantı reddedilirse şifreyi ve pooler host adını kontrol et.

- [ ] **Step 11: Token'ı iptal et hatırlatmasını yap**

Kullanıcıya, kurulum bittiğine göre personal access token'ı https://supabase.com/dashboard/account/tokens üzerinden iptal etmesini söyle (token sohbet geçmişinde açıkta kaldı).

---

## Task 2: Alembic iskeleti ve ilk migration

**Files:**
- Modify: `apps/api/pyproject.toml`
- Create: `apps/api/alembic.ini`
- Create: `apps/api/migrations/env.py`
- Create: `apps/api/migrations/script.py.mako`
- Create: `apps/api/app/db/base.py`
- Create: `apps/api/app/models/__init__.py`
- Create: `apps/api/app/models/user.py`
- Create: `apps/api/app/models/generation.py`
- Create: `apps/api/migrations/versions/0001_faz1_initial.py`
- Modify: `package.json`, `Makefile`
- Delete: `infra/migrations/.gitkeep`

**Interfaces:**
- Consumes: Task 1'in `DATABASE_URL`'i; `app.core.config.get_settings`
- Produces: `app.db.base.Base` (metadata sahibi); ORM sınıfları `User`, `GenerationRequest`, `GeneratedPlaylist`, `GeneratedPlaylistItem`; `alembic upgrade head` komutu

- [ ] **Step 1: Alembic bağımlılığını ekle**

Gerekçe (`§15.4`): `docs/TECH_STACK.md §3.5` migration aracı olarak Alembic'i zorunlu tutuyor; SQLAlchemy zaten bağımlılıklarda.

`apps/api/pyproject.toml` içindeki `dependencies` listesine, `"asyncpg>=0.30",` satırının hemen ardına ekle:

```toml
    "alembic>=1.14",
```

Ardından:

```bash
cd C:/Users/sedat/source/repos/theneedledrop/apps/api
uv sync
```

- [ ] **Step 2: `app/db/base.py` dosyasını yaz**

```python
"""SQLAlchemy declarative temel sınıfı.

Constraint isimlendirme sözleşmesi burada tanımlanır çünkü Alembic autogenerate,
isimsiz constraint'leri karşılaştıramaz; sabit bir şablon olmadan her çalıştırmada
farklı isimler üretip yanlış diff çıkarır.
"""

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
```

- [ ] **Step 3: `app/models/user.py` dosyasını yaz**

```python
"""Kullanıcı ORM modeli.

`id`, Supabase `auth.users.id` ile aynı UUID'yi taşır ama foreign key konmaz:
FK, migration'ları Supabase'e bağımlı hale getirir ve `auth` şeması olmayan düz bir
PostgreSQL'de (CI, entegrasyon testleri) şema kurulamaz. Karşılığında referans
bütünlüğünü ve silmeyi backend yönetir (bkz. app/api/v1/auth.py).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    # Token'da e-posta claim'i her zaman bulunmayabilir, bu yüzden nullable.
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
```

- [ ] **Step 4: `app/models/generation.py` dosyasını yaz**

```python
"""Playlist üretimi ORM modelleri.

`status` native PostgreSQL enum yerine TEXT + CHECK constraint olarak tutulur: enum'a
değer eklemek ayrı bir ALTER TYPE gerektirir ve transaction içinde kısıtlıdır, CHECK
constraint'i değiştirmek ise düz bir işlem.

İlişkiler `lazy="selectin"` ile yüklenir çünkü async session'da lazy load implicit IO
hatası verir; playlist ve item'lar her zaman birlikte okunuyor.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

_STATUS_VALUES = ("pending", "processing", "completed", "failed")


class GenerationRequest(Base):
    __tablename__ = "generation_requests"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    raw_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    # Faz 3'te LLM intent'i buraya yazılacak; o zamana kadar boş.
    parsed_intent_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    playlist: Mapped[GeneratedPlaylist | None] = relationship(
        back_populates="request",
        cascade="all, delete-orphan",
        uselist=False,
        lazy="selectin",
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'processing', 'completed', 'failed')",
            name="status_valid",
        ),
        # Geçmiş listesi kullanıcı başına en yeniden eskiye okunuyor.
        Index("ix_generation_requests_user_created", "user_id", text("created_at DESC")),
    )


class GeneratedPlaylist(Base):
    __tablename__ = "generated_playlists"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    generation_request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("generation_requests.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    # Faz 2'de Spotify export'u dolduracak.
    provider_playlist_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    overall_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    request: Mapped[GenerationRequest] = relationship(back_populates="playlist")
    items: Mapped[list[GeneratedPlaylistItem]] = relationship(
        back_populates="playlist",
        cascade="all, delete-orphan",
        order_by="GeneratedPlaylistItem.position",
        lazy="selectin",
    )


class GeneratedPlaylistItem(Base):
    __tablename__ = "generated_playlist_items"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    playlist_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("generated_playlists.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    # Spotify katalog eşleşmesi Faz 2'de gelene kadar parça kimliği ad üzerinden taşınıyor.
    track_name: Mapped[str] = mapped_column(Text, nullable=False)
    artist_name: Mapped[str] = mapped_column(Text, nullable=False)
    album_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider_track_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    relevance_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    diversity_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    transition_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)

    playlist: Mapped[GeneratedPlaylist] = relationship(back_populates="items")

    __table_args__ = (UniqueConstraint("playlist_id", "position", name="uq_playlist_position"),)
```

- [ ] **Step 5: `app/models/__init__.py` dosyasını yaz**

Alembic'in `Base.metadata`'yı dolu görmesi için tüm modeller tek yerden import edilir.

```python
"""Tüm ORM modellerini tek noktadan açar.

Alembic autogenerate ve `create_all`, yalnızca import edilmiş modelleri
`Base.metadata` içinde görebilir; bu modül o import'u garanti eder.
"""

from app.models.generation import (
    GeneratedPlaylist,
    GeneratedPlaylistItem,
    GenerationRequest,
)
from app.models.user import User

__all__ = [
    "GeneratedPlaylist",
    "GeneratedPlaylistItem",
    "GenerationRequest",
    "User",
]
```

- [ ] **Step 6: `apps/api/alembic.ini` dosyasını yaz**

`sqlalchemy.url` bilinçli olarak boş: gerçek değer `env.py` içinde settings'ten okunur, böylece bağlantı bilgisi tek yerde (`.env`) kalır.

```ini
[alembic]
script_location = migrations
prepend_sys_path = .
path_separator = os
sqlalchemy.url =

[loggers]
keys = root,sqlalchemy,alembic

[handlers]
keys = console

[formatters]
keys = generic

[logger_root]
level = WARNING
handlers = console
qualname =

[logger_sqlalchemy]
level = WARNING
handlers =
qualname = sqlalchemy.engine

[logger_alembic]
level = INFO
handlers =
qualname = alembic

[handler_console]
class = StreamHandler
args = (sys.stderr,)
level = NOTSET
formatter = generic

[formatter_generic]
format = %(levelname)-5.5s [%(name)s] %(message)s
datefmt = %H:%M:%S
```

- [ ] **Step 7: `apps/api/migrations/env.py` dosyasını yaz**

```python
"""Alembic runtime yapılandırması.

URL çözümleme sırası: alembic.ini'ye programatik olarak yazılan değer (testler bunu
kullanır) → settings.database_url. Böylece hem `alembic upgrade head` hem de
entegrasyon test fixture'ı aynı env.py'yi paylaşır.
"""

from __future__ import annotations

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.core.config import get_settings
from app.db.base import Base
from app.models import *  # noqa: F401,F403  (metadata'yı doldurur)

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _database_url() -> str:
    from_ini = config.get_main_option("sqlalchemy.url", "")
    if from_ini:
        return from_ini
    url = get_settings().database_url
    if not url:
        raise RuntimeError(
            "DATABASE_URL ayarlı değil; migration çalıştırılamaz. apps/api/.env dosyasını kontrol et."
        )
    return url


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    # set_main_option, '%' karakterlerini kendisi kaçırır; şifrede geçerse bozulmaz.
    config.set_main_option("sqlalchemy.url", _database_url())
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_async_migrations())
```

- [ ] **Step 8: `apps/api/migrations/script.py.mako` dosyasını yaz**

```mako
"""${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
Create Date: ${create_date}
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
${imports if imports else ""}

revision: str = ${repr(up_revision)}
down_revision: str | None = ${repr(down_revision)}
branch_labels: str | Sequence[str] | None = ${repr(branch_labels)}
depends_on: str | Sequence[str] | None = ${repr(depends_on)}


def upgrade() -> None:
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    ${downgrades if downgrades else "pass"}
```

- [ ] **Step 9: Migration'ı autogenerate ile üret**

```bash
cd C:/Users/sedat/source/repos/theneedledrop/apps/api
uv run alembic revision --autogenerate -m "faz1 initial" --rev-id 0001
```

Beklenen: `migrations/versions/0001_faz1_initial.py` oluştu ve içinde dört `op.create_table` çağrısı var.

- [ ] **Step 10: Üretilen migration'ı gözden geçir**

Dosyayı aç ve doğrula:
- Dört tablo: `users`, `generation_requests`, `generated_playlists`, `generated_playlist_items`
- `status` CHECK constraint'i `ck_generation_requests_status_valid` adıyla var
- `ix_generation_requests_user_created` index'i `created_at DESC` içeriyor (autogenerate `text()` index'ini bazen atlar — yoksa elle ekle:
  `op.create_index("ix_generation_requests_user_created", "generation_requests", ["user_id", sa.text("created_at DESC")])`)
- Tüm FK'lar `ondelete="CASCADE"`
- `downgrade()` tabloları ters sırada düşürüyor

- [ ] **Step 11: Migration'ı Supabase'e uygula**

```bash
cd C:/Users/sedat/source/repos/theneedledrop/apps/api
uv run alembic upgrade head
```

Beklenen: `Running upgrade  -> 0001, faz1 initial`, hata yok.

- [ ] **Step 12: Şemanın modellerle eşleştiğini doğrula**

```bash
uv run alembic check
```

Beklenen: `No new upgrade operations detected.` Fark çıkarsa migration eksiktir — düzelt ve 11-12'yi yinele.

- [ ] **Step 13: Kök script'leri ve Makefile'ı güncelle**

`package.json` scripts bloğuna, `api:test` satırının ardına ekle:

```json
    "api:migrate": "uv run --project apps/api alembic upgrade head",
    "api:migrate:check": "uv run --project apps/api alembic check"
```

`Makefile`'a parite için ekle (`.PHONY` satırına `migrate` ekle):

```makefile
migrate:
	uv run --project apps/api alembic upgrade head
```

- [ ] **Step 14: Boş `infra/migrations/` dizinini kaldır**

Alembic `apps/api/migrations/` altında yaşıyor; iki migration konumu kafa karıştırır.

```bash
cd C:/Users/sedat/source/repos/theneedledrop
rm infra/migrations/.gitkeep
rmdir infra/migrations
```

- [ ] **Step 15: Lint ve typecheck**

```bash
cd C:/Users/sedat/source/repos/theneedledrop/apps/api
uv run ruff check . && uv run pyright && uv run pytest
```

Beklenen: ruff temiz, pyright temiz, 8 test geçiyor. `migrations/` pyright `include` listesinde değil, o yüzden `env.py`'deki wildcard import sorun çıkarmaz; ruff için `noqa` zaten var.

---

## Task 3: Repository Protocol'leri ve bellek içi implementasyon

Bu task davranış değiştirmez — mevcut modül seviyesi dict'i bir arayüzün arkasına alır. Mevcut 8 test değişmeden geçmeye devam etmeli; bu, refactor'ın doğruluk kanıtıdır.

**Files:**
- Create: `apps/api/app/repositories/__init__.py`
- Create: `apps/api/app/repositories/protocols.py`
- Create: `apps/api/app/repositories/memory.py`
- Modify: `apps/api/app/api/dependencies.py`
- Modify: `apps/api/app/api/v1/generations.py`
- Modify: `apps/api/tests/conftest.py`
- Modify: `apps/api/tests/test_auth.py`
- Modify: `apps/api/app/services/playlists/stub_generator.py`

**Interfaces:**
- Consumes: `app.schemas.generation.Generation`, `app.schemas.user.User`
- Produces:
  - `UserRepository` Protocol: `async ensure_user(user_id: str, email: str | None) -> None`, `async delete_user(user_id: str) -> bool`
  - `GenerationRepository` Protocol: `async create(user_id: str, generation: Generation) -> Generation`, `async get(user_id: str, generation_id: str) -> Generation | None`, `async list_for_user(user_id: str) -> list[Generation]`
  - `InMemoryUserRepository`, `InMemoryGenerationRepository` sınıfları
  - `UserRepoDep`, `GenerationRepoDep` Annotated dependency tipleri

- [ ] **Step 1: Testi yaz — kalıcılık arayüz üzerinden çalışıyor**

`apps/api/tests/test_repositories.py` dosyasını oluştur (bu dosya Task 4'te SQL testleriyle büyüyecek):

```python
"""Repository implementasyonlarının davranış testleri.

Bellek içi ve SQL implementasyonları aynı Protocol'ü karşılamak zorunda, bu yüzden
davranış testleri tek yerde yazılır ve her implementasyona uygulanır.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from app.repositories.memory import InMemoryGenerationRepository, InMemoryUserRepository
from app.schemas.generation import Generation, GenerationStatus, Playlist, PlaylistItem

USER_A = str(uuid.uuid4())
USER_B = str(uuid.uuid4())


def make_generation(prompt: str = "test prompt") -> Generation:
    generation_id = str(uuid.uuid4())
    now = datetime.now(UTC)
    return Generation(
        id=generation_id,
        status=GenerationStatus.completed,
        prompt=prompt,
        created_at=now,
        completed_at=now,
        playlist=Playlist(
            id=str(uuid.uuid4()),
            title="Test Playlist",
            description="açıklama",
            items=[
                PlaylistItem(
                    position=1,
                    track_name="Motion Sickness",
                    artist_name="Phoebe Bridgers",
                    album_name="Stranger in the Alps",
                    relevance_score=0.95,
                    explanation="test",
                )
            ],
        ),
        is_stub=True,
    )


@pytest.fixture
def repos() -> tuple[InMemoryUserRepository, InMemoryGenerationRepository]:
    users = InMemoryUserRepository()
    generations = InMemoryGenerationRepository()
    # Bellek içi implementasyonda cascade'i veritabanı yapmıyor; silme sırasında
    # üretimlerin de gitmesi için depolar birbirine bağlanır.
    users.bind_generations(generations)
    return users, generations


async def test_create_then_get(repos) -> None:
    _, generations = repos
    generation = make_generation()
    await generations.create(USER_A, generation)

    fetched = await generations.get(USER_A, generation.id)
    assert fetched is not None
    assert fetched.id == generation.id
    assert fetched.playlist is not None
    assert fetched.playlist.items[0].track_name == "Motion Sickness"


async def test_get_is_scoped_to_user(repos) -> None:
    _, generations = repos
    generation = make_generation()
    await generations.create(USER_A, generation)

    assert await generations.get(USER_B, generation.id) is None


async def test_list_returns_newest_first(repos) -> None:
    _, generations = repos
    first = make_generation("ilk")
    second = make_generation("ikinci")
    second.created_at = datetime.now(UTC)
    await generations.create(USER_A, first)
    await generations.create(USER_A, second)

    listed = await generations.list_for_user(USER_A)
    assert [g.prompt for g in listed] == ["ikinci", "ilk"]


async def test_ensure_user_is_idempotent(repos) -> None:
    users, _ = repos
    await users.ensure_user(USER_A, "a@example.com")
    await users.ensure_user(USER_A, "yeni@example.com")

    assert users.emails[USER_A] == "yeni@example.com"


async def test_delete_user_removes_generations(repos) -> None:
    users, generations = repos
    await users.ensure_user(USER_A, "a@example.com")
    await generations.create(USER_A, make_generation())

    assert await users.delete_user(USER_A) is True
    assert await generations.list_for_user(USER_A) == []
    assert await users.delete_user(USER_A) is False
```

- [ ] **Step 2: Testi çalıştır, başarısız olduğunu gör**

```bash
cd C:/Users/sedat/source/repos/theneedledrop/apps/api
uv run pytest tests/test_repositories.py -v
```

Beklenen: FAIL — `ModuleNotFoundError: No module named 'app.repositories'`

- [ ] **Step 3: `app/repositories/protocols.py` dosyasını yaz**

```python
"""Veri erişim arayüzleri.

Endpoint'ler yalnızca bu Protocol'leri bilir, SQLAlchemy'yi bilmez
(bkz. docs/TECH_STACK.md §3.4). İki implementasyon vardır: memory.py ve sql.py.

Sınır tipi olarak şimdilik `app.schemas.generation.Generation` kullanılıyor. Bu, API
modeliyle domain modelini ayırma kuralına (§15.6) geçici bir istisna: Faz 1'de sahte
üretici zaten bu şekli üretiyor ve tek kullanıcısı olan bir domain modeli kopyası
üretmek YAGNI olurdu. Faz 4'te gerçek öneri motoru domain modelini getirdiğinde
repository imzaları o modele geçecek.
"""

from __future__ import annotations

from typing import Protocol

from app.schemas.generation import Generation


class UserRepository(Protocol):
    async def ensure_user(self, user_id: str, email: str | None) -> None:
        """Kullanıcı kaydını oluşturur veya e-postasını günceller. Idempotent."""
        ...

    async def delete_user(self, user_id: str) -> bool:
        """Kullanıcıyı ve bağlı tüm verisini siler. Kayıt yoksa False döner."""
        ...


class GenerationRepository(Protocol):
    async def create(self, user_id: str, generation: Generation) -> Generation:
        ...

    async def get(self, user_id: str, generation_id: str) -> Generation | None:
        ...

    async def list_for_user(self, user_id: str) -> list[Generation]:
        """En yeniden eskiye sıralı döner."""
        ...
```

- [ ] **Step 4: `app/repositories/memory.py` dosyasını yaz**

```python
"""Bellek içi repository implementasyonu.

`DATABASE_URL` ayarlı olmadığında devreye girer; böylece hiçbir dış servis anahtarı
olmadan `pnpm api:dev` çalışmaya devam eder (app/core/config.py'ın felsefesi).
Endpoint testleri de bunu kullanır — testlerin DB'ye ihtiyacı olmaz.

Süreç ömrüyle sınırlıdır: yeniden başlatmada veri kaybolur.
"""

from __future__ import annotations

from app.schemas.generation import Generation


class InMemoryUserRepository:
    def __init__(self) -> None:
        self.emails: dict[str, str | None] = {}
        self._generations: InMemoryGenerationRepository | None = None

    def bind_generations(self, generations: InMemoryGenerationRepository) -> None:
        """Silme sırasında cascade'i taklit edebilmek için üretim deposuna bağlanır."""
        self._generations = generations

    async def ensure_user(self, user_id: str, email: str | None) -> None:
        self.emails[user_id] = email

    async def delete_user(self, user_id: str) -> bool:
        existed = self.emails.pop(user_id, "__missing__") != "__missing__"
        if self._generations is not None:
            self._generations.drop_user(user_id)
        return existed


class InMemoryGenerationRepository:
    def __init__(self) -> None:
        self._store: dict[str, dict[str, Generation]] = {}

    async def create(self, user_id: str, generation: Generation) -> Generation:
        self._store.setdefault(user_id, {})[generation.id] = generation
        return generation

    async def get(self, user_id: str, generation_id: str) -> Generation | None:
        return self._store.get(user_id, {}).get(generation_id)

    async def list_for_user(self, user_id: str) -> list[Generation]:
        items = self._store.get(user_id, {}).values()
        return sorted(items, key=lambda g: g.created_at, reverse=True)

    def drop_user(self, user_id: str) -> None:
        self._store.pop(user_id, None)
```

`InMemoryUserRepository.delete_user`'daki `pop` karşılaştırması sentinel kullanıyor çünkü `email` değeri meşru olarak `None` olabilir.

- [ ] **Step 5: `app/repositories/__init__.py` dosyasını yaz**

```python
"""Veri erişim katmanı."""
```

- [ ] **Step 6: Testi çalıştır, geçtiğini gör**

```bash
uv run pytest tests/test_repositories.py -v
```

Beklenen: 5 test PASS.

- [ ] **Step 7: `stub_generator.py`'da playlist id'sini UUID yap**

Tablolar UUID kolonu kullanıyor; `stub-playlist-<id>` formatı SQL implementasyonunda kabul edilmez.

`apps/api/app/services/playlists/stub_generator.py` içinde:

```python
    playlist = Playlist(
        id=f"stub-playlist-{generation_id}",
```

satırını şu şekilde değiştir:

```python
    playlist = Playlist(
        # UUID formatı zorunlu: generated_playlists.id bir UUID kolonu.
        id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"stub-playlist:{generation_id}")),
```

Dosyanın import bloğuna `import uuid` ekle. `uuid5` deterministiktir — dosyanın docstring'indeki "aynı generation_id → aynı çıktı" garantisi korunur.

- [ ] **Step 8: `dependencies.py`'a repository dependency'lerini ekle**

`apps/api/app/api/dependencies.py` dosyasının sonuna ekle:

```python
_memory_users = InMemoryUserRepository()
_memory_generations = InMemoryGenerationRepository()
_memory_users.bind_generations(_memory_generations)


def get_user_repository() -> UserRepository:
    """Faz 1: DB yapılandırılmamışsa bellek içi depo. SQL implementasyonu Task 4'te bağlanır."""
    return _memory_users


def get_generation_repository() -> GenerationRepository:
    return _memory_generations


UserRepoDep = Annotated[UserRepository, Depends(get_user_repository)]
GenerationRepoDep = Annotated[GenerationRepository, Depends(get_generation_repository)]
```

Import bloğuna ekle:

```python
from app.repositories.memory import InMemoryGenerationRepository, InMemoryUserRepository
from app.repositories.protocols import GenerationRepository, UserRepository
```

- [ ] **Step 9: `generations.py`'ı repository kullanacak şekilde yaz**

`apps/api/app/api/v1/generations.py` dosyasının tamamını değiştir:

```python
"""Playlist üretimi endpoint'leri.

Üretim hâlâ sahte (`stub_generator`); gerçek boru hattı Faz 3-5'te gelecek. Saklama
artık repository katmanı üzerinden yapılıyor, yani DATABASE_URL varsa kalıcı.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status

from app.api.dependencies import CurrentUser, GenerationRepoDep
from app.schemas.generation import Generation, GenerationCreate
from app.services.playlists.stub_generator import generate_stub

router = APIRouter(prefix="/generations", tags=["generations"])


@router.post("", response_model=Generation, status_code=status.HTTP_201_CREATED)
async def create_generation(
    payload: GenerationCreate, user: CurrentUser, generations: GenerationRepoDep
) -> Generation:
    generation_id = str(uuid.uuid4())
    generation = generate_stub(generation_id, payload.prompt, payload.playlist_length)
    return await generations.create(user.id, generation)


@router.get("", response_model=list[Generation])
async def list_generations(user: CurrentUser, generations: GenerationRepoDep) -> list[Generation]:
    return await generations.list_for_user(user.id)


@router.get("/{generation_id}", response_model=Generation)
async def get_generation(
    generation_id: str, user: CurrentUser, generations: GenerationRepoDep
) -> Generation:
    generation = await generations.get(user.id, generation_id)
    if generation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Üretim bulunamadı")
    return generation
```

`uuid.uuid4().hex` yerine `str(uuid.uuid4())` kullanılıyor — UUID kolonu tiresiz hex kabul eder ama tutarlılık için kanonik form seçiliyor.

- [ ] **Step 10: `conftest.py`'ı UUID `sub` ve izole repo kullanacak şekilde güncelle**

`apps/api/tests/conftest.py` dosyasının tamamını değiştir:

```python
from __future__ import annotations

from collections.abc import Iterator

import jwt
import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_generation_repository, get_user_repository
from app.main import app
from app.repositories.memory import InMemoryGenerationRepository, InMemoryUserRepository

# Supabase her zaman UUID formatında `sub` üretir; testler de bunu taklit eder çünkü
# users.id bir UUID kolonu ve get_current_user formatı doğruluyor.
TEST_USER_ID = "3f1b9c4e-8a2d-4c7f-9e51-2b6d0a7c1e84"
TEST_USER_EMAIL = "test@example.com"


@pytest.fixture
def repos() -> tuple[InMemoryUserRepository, InMemoryGenerationRepository]:
    """Her test için taze bellek içi depo — testler arası sızıntı olmaz."""
    users = InMemoryUserRepository()
    generations = InMemoryGenerationRepository()
    users.bind_generations(generations)
    return users, generations


@pytest.fixture
def client(
    repos: tuple[InMemoryUserRepository, InMemoryGenerationRepository],
) -> Iterator[TestClient]:
    users, generations = repos
    app.dependency_overrides[get_user_repository] = lambda: users
    app.dependency_overrides[get_generation_repository] = lambda: generations
    yield TestClient(app)
    app.dependency_overrides.clear()


def make_token(sub: str = TEST_USER_ID, email: str = TEST_USER_EMAIL) -> str:
    """Dev-mode auth için imza doğrulaması yapılmadan çözülebilen bir token üretir."""
    return jwt.encode(
        {"sub": sub, "email": email},
        "dev-secret-key-at-least-32-bytes-long!!",
        algorithm="HS256",
    )


@pytest.fixture
def auth_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token()}"}
```

- [ ] **Step 11: `test_auth.py`'daki kimlik beklentisini güncelle**

```python
from fastapi.testclient import TestClient

from tests.conftest import TEST_USER_EMAIL, TEST_USER_ID


def test_me_requires_auth(client: TestClient) -> None:
    resp = client.get("/api/v1/me")
    assert resp.status_code == 401


def test_me_returns_user(client: TestClient, auth_headers: dict[str, str]) -> None:
    resp = client.get("/api/v1/me", headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == TEST_USER_ID
    assert body["email"] == TEST_USER_EMAIL


def test_invalid_token_rejected(client: TestClient) -> None:
    resp = client.get("/api/v1/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert resp.status_code == 401
```

- [ ] **Step 12: Tüm testleri çalıştır**

```bash
cd C:/Users/sedat/source/repos/theneedledrop/apps/api
uv run pytest -v
```

Beklenen: 13 test PASS (8 mevcut + 5 repository). Mevcut testlerin hiçbirinin beklentisi değişmedi — `test_auth.py`'daki iki sabit dışında.

- [ ] **Step 13: Lint ve typecheck**

```bash
uv run ruff check . && uv run pyright
```

Beklenen: temiz.

---

## Task 4: SQLAlchemy repository implementasyonu

**Files:**
- Create: `apps/api/app/db/session.py`
- Create: `apps/api/app/repositories/sql.py`
- Modify: `apps/api/app/core/config.py`
- Modify: `apps/api/app/api/dependencies.py`
- Modify: `apps/api/tests/test_repositories.py`

**Interfaces:**
- Consumes: Task 2'nin ORM modelleri ve `Base`; Task 3'ün Protocol'leri
- Produces: `SqlUserRepository`, `SqlGenerationRepository` (aynı Protocol'leri karşılar); `app.db.session.get_engine() -> AsyncEngine | None`, `get_sessionmaker()`, `session_scope()` async context manager; `Settings.has_database` property

- [ ] **Step 1: Entegrasyon testlerini yaz**

`apps/api/tests/test_repositories.py` dosyasının sonuna ekle. Testler `TEST_DATABASE_URL` yoksa atlanır; CI bu değişkeni verir.

```python
import os

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.repositories.sql import SqlGenerationRepository, SqlUserRepository

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

requires_db = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="TEST_DATABASE_URL ayarlı değil; SQL entegrasyon testleri atlanıyor",
)


@pytest.fixture(scope="session")
def _migrated_database() -> str:
    """Alembic migration'larını test veritabanına uygular.

    `create_all` yerine gerçek migration çalıştırılıyor çünkü doğrulanmak istenen şey
    migration'ların kendisi (bkz. TECH_STACK §12 "migration validation").
    """
    assert TEST_DATABASE_URL is not None
    from alembic import command
    from alembic.config import Config

    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", TEST_DATABASE_URL)
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    return TEST_DATABASE_URL


@pytest.fixture
async def sql_repos(_migrated_database: str):
    """Her test kendi transaction'ında çalışır ve sonunda geri alınır."""
    engine = create_async_engine(_migrated_database, poolclass=None)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        users = SqlUserRepository(session)
        generations = SqlGenerationRepository(session)
        yield users, generations
        await session.rollback()
    await engine.dispose()


@requires_db
async def test_sql_create_then_get(sql_repos) -> None:
    users, generations = sql_repos
    await users.ensure_user(USER_A, "a@example.com")
    generation = make_generation()
    await generations.create(USER_A, generation)

    fetched = await generations.get(USER_A, generation.id)
    assert fetched is not None
    assert fetched.prompt == generation.prompt
    assert fetched.playlist is not None
    assert fetched.playlist.items[0].artist_name == "Phoebe Bridgers"


@requires_db
async def test_sql_get_is_scoped_to_user(sql_repos) -> None:
    users, generations = sql_repos
    await users.ensure_user(USER_A, None)
    await users.ensure_user(USER_B, None)
    generation = make_generation()
    await generations.create(USER_A, generation)

    assert await generations.get(USER_B, generation.id) is None


@requires_db
async def test_sql_list_returns_newest_first(sql_repos) -> None:
    users, generations = sql_repos
    await users.ensure_user(USER_A, None)
    older = make_generation("ilk")
    older.created_at = datetime(2026, 1, 1, tzinfo=UTC)
    newer = make_generation("ikinci")
    newer.created_at = datetime(2026, 6, 1, tzinfo=UTC)
    await generations.create(USER_A, older)
    await generations.create(USER_A, newer)

    listed = await generations.list_for_user(USER_A)
    assert [g.prompt for g in listed] == ["ikinci", "ilk"]


@requires_db
async def test_sql_ensure_user_is_idempotent(sql_repos) -> None:
    users, _ = sql_repos
    await users.ensure_user(USER_A, "a@example.com")
    await users.ensure_user(USER_A, "yeni@example.com")

    from sqlalchemy import select

    from app.models import User

    result = await users.session.execute(select(User).where(User.id == uuid.UUID(USER_A)))
    rows = result.scalars().all()
    assert len(rows) == 1
    assert rows[0].email == "yeni@example.com"


@requires_db
async def test_sql_delete_user_cascades(sql_repos) -> None:
    users, generations = sql_repos
    await users.ensure_user(USER_A, "a@example.com")
    await generations.create(USER_A, make_generation())

    assert await users.delete_user(USER_A) is True
    assert await generations.list_for_user(USER_A) == []
    assert await users.delete_user(USER_A) is False


@requires_db
async def test_sql_rejects_unknown_user(sql_repos) -> None:
    """FK ihlali sessizce yutulmamalı — kullanıcı kaydı yoksa üretim yazılamaz."""
    from sqlalchemy.exc import IntegrityError

    _, generations = sql_repos
    with pytest.raises(IntegrityError):
        await generations.create(str(uuid.uuid4()), make_generation())
```

- [ ] **Step 2: Testleri çalıştır, başarısız olduklarını gör**

Yerel Postgres yok, bu yüzden Supabase dev projesini test hedefi olarak kullan. **Uyarı:** `_migrated_database` fixture'ı `downgrade base` çalıştırır, yani tabloları düşürür. Dev projesinde bu kabul edilebilir (henüz gerçek veri yok), ama bunu bilerek yap.

```bash
cd C:/Users/sedat/source/repos/theneedledrop/apps/api
TEST_DATABASE_URL=$(grep '^DATABASE_URL=' .env | cut -d= -f2-) uv run pytest tests/test_repositories.py -v
```

Beklenen: FAIL — `ModuleNotFoundError: No module named 'app.repositories.sql'`

- [ ] **Step 3: `config.py`'a yardımcı property'ler ekle**

`Settings` sınıfının `is_dev` property'sinin yanına ekle:

```python
    @property
    def has_database(self) -> bool:
        return bool(self.database_url)

    @property
    def supabase_jwks_url(self) -> str | None:
        """Supabase'in asimetrik JWT imzalama anahtarlarının adresi.

        Yeni Supabase projeleri varsayılan olarak ES256 ile imzalar; doğrulama için
        paylaşılan bir secret değil, bu JWKS endpoint'i kullanılır.
        """
        if not self.supabase_url:
            return None
        return f"{self.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
```

- [ ] **Step 4: `app/db/session.py` dosyasını yaz**

```python
"""Async veritabanı engine ve session yönetimi.

Engine modül seviyesinde değil, `lru_cache` ile tembel kurulur: DATABASE_URL yokken
uygulama boot edebilmeli (app/core/config.py'ın felsefesi) ve import zamanında ağ
bağlantısı denenmemeli.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings


@lru_cache
def get_engine() -> AsyncEngine | None:
    """DATABASE_URL ayarlı değilse None döner — çağıran bellek içi depoya düşer."""
    settings = get_settings()
    if not settings.database_url:
        return None
    # pool_pre_ping: Supabase pooler boşta kalan bağlantıları kapatıyor, ölü
    # bağlantının ilk sorguda hata vermesini engeller.
    return create_async_engine(settings.database_url, pool_pre_ping=True, pool_size=5)


@lru_cache
def get_sessionmaker() -> async_sessionmaker[AsyncSession] | None:
    engine = get_engine()
    if engine is None:
        return None
    return async_sessionmaker(engine, expire_on_commit=False)


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """Tek bir iş birimi; başarıda commit, hatada rollback."""
    maker = get_sessionmaker()
    if maker is None:
        raise RuntimeError("DATABASE_URL ayarlı değil; session açılamaz.")
    async with maker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
```

- [ ] **Step 5: `app/repositories/sql.py` dosyasını yaz**

```python
"""SQLAlchemy tabanlı repository implementasyonu.

ORM nesneleri bu katmanın dışına çıkmaz; sınırda `app.schemas.generation` modellerine
çevrilir. Böylece endpoint'ler ve testler ORM'e bağlanmaz.
"""

from __future__ import annotations

import uuid
from datetime import UTC

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    GeneratedPlaylist,
    GeneratedPlaylistItem,
    GenerationRequest,
    User,
)
from app.schemas.generation import Generation, GenerationStatus, Playlist, PlaylistItem


def _to_uuid(value: str) -> uuid.UUID:
    return uuid.UUID(value)


def _to_schema(row: GenerationRequest) -> Generation:
    playlist: Playlist | None = None
    if row.playlist is not None:
        playlist = Playlist(
            id=str(row.playlist.id),
            title=row.playlist.title,
            description=row.playlist.description,
            provider_playlist_id=row.playlist.provider_playlist_id,
            items=[
                PlaylistItem(
                    position=item.position,
                    track_name=item.track_name,
                    artist_name=item.artist_name,
                    album_name=item.album_name,
                    provider_track_id=item.provider_track_id,
                    relevance_score=item.relevance_score,
                    explanation=item.explanation,
                )
                for item in row.playlist.items
            ],
        )
    return Generation(
        id=str(row.id),
        status=GenerationStatus(row.status),
        prompt=row.raw_prompt,
        created_at=row.created_at,
        completed_at=row.completed_at,
        playlist=playlist,
        # Faz 1: üretim hâlâ sahte. Faz 4'te gerçek boru hattı gelince bu alan
        # generation_requests'e kolon olarak taşınacak.
        is_stub=True,
    )


class SqlUserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def ensure_user(self, user_id: str, email: str | None) -> None:
        # Tek statement'lık upsert: token doğrulandıktan sonra her istekte çalışıyor,
        # SELECT+INSERT ikilisi gereksiz round trip ve yarış koşulu demek olurdu.
        statement = (
            insert(User)
            .values(id=_to_uuid(user_id), email=email)
            .on_conflict_do_update(
                index_elements=[User.id],
                set_={"email": email, "updated_at": func.now()},
            )
        )
        await self.session.execute(statement)
        await self.session.commit()

    async def delete_user(self, user_id: str) -> bool:
        result = await self.session.execute(delete(User).where(User.id == _to_uuid(user_id)))
        await self.session.commit()
        return result.rowcount > 0


class SqlGenerationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, user_id: str, generation: Generation) -> Generation:
        request = GenerationRequest(
            id=_to_uuid(generation.id),
            user_id=_to_uuid(user_id),
            raw_prompt=generation.prompt,
            status=generation.status.value,
            created_at=generation.created_at.astimezone(UTC),
            completed_at=generation.completed_at,
        )
        if generation.playlist is not None:
            request.playlist = GeneratedPlaylist(
                id=_to_uuid(generation.playlist.id),
                user_id=_to_uuid(user_id),
                title=generation.playlist.title,
                description=generation.playlist.description,
                provider_playlist_id=generation.playlist.provider_playlist_id,
                items=[
                    GeneratedPlaylistItem(
                        position=item.position,
                        track_name=item.track_name,
                        artist_name=item.artist_name,
                        album_name=item.album_name,
                        provider_track_id=item.provider_track_id,
                        relevance_score=item.relevance_score,
                        explanation=item.explanation,
                    )
                    for item in generation.playlist.items
                ],
            )
        self.session.add(request)
        await self.session.commit()
        await self.session.refresh(request)
        return _to_schema(request)

    async def get(self, user_id: str, generation_id: str) -> Generation | None:
        try:
            request_id = _to_uuid(generation_id)
        except ValueError:
            # Geçersiz formatlı id, 404 olarak ele alınır; 500 değil.
            return None
        result = await self.session.execute(
            select(GenerationRequest).where(
                GenerationRequest.id == request_id,
                GenerationRequest.user_id == _to_uuid(user_id),
            )
        )
        row = result.scalar_one_or_none()
        return None if row is None else _to_schema(row)

    async def list_for_user(self, user_id: str) -> list[Generation]:
        result = await self.session.execute(
            select(GenerationRequest)
            .where(GenerationRequest.user_id == _to_uuid(user_id))
            .order_by(GenerationRequest.created_at.desc())
        )
        return [_to_schema(row) for row in result.scalars().all()]
```

- [ ] **Step 6: Testleri çalıştır, geçtiklerini gör**

```bash
cd C:/Users/sedat/source/repos/theneedledrop/apps/api
TEST_DATABASE_URL=$(grep '^DATABASE_URL=' .env | cut -d= -f2-) uv run pytest tests/test_repositories.py -v
```

Beklenen: 11 test PASS (5 bellek içi + 6 SQL).

- [ ] **Step 7: Repository dependency'lerini DB varsa SQL'e yönlendir**

`apps/api/app/api/dependencies.py` içindeki `get_user_repository` ve `get_generation_repository` fonksiyonlarını değiştir:

```python
async def get_user_repository(settings: SettingsDep) -> AsyncIterator[UserRepository]:
    """DATABASE_URL varsa SQL, yoksa bellek içi depo."""
    if not settings.has_database:
        yield _memory_users
        return
    maker = get_sessionmaker()
    assert maker is not None  # has_database True ise maker da vardır
    async with maker() as session:
        yield SqlUserRepository(session)


async def get_generation_repository(settings: SettingsDep) -> AsyncIterator[GenerationRepository]:
    if not settings.has_database:
        yield _memory_generations
        return
    maker = get_sessionmaker()
    assert maker is not None
    async with maker() as session:
        yield SqlGenerationRepository(session)
```

Import bloğuna ekle:

```python
from collections.abc import AsyncIterator

from app.db.session import get_sessionmaker
from app.repositories.sql import SqlGenerationRepository, SqlUserRepository
```

- [ ] **Step 8: Tüm testleri iki modda çalıştır**

```bash
uv run pytest -v
TEST_DATABASE_URL=$(grep '^DATABASE_URL=' .env | cut -d= -f2-) uv run pytest -v
```

Beklenen: birinci komutta 13 PASS + 6 SKIP, ikincisinde 19 PASS. Endpoint testleri her iki durumda da bellek içi depoyu kullanır (`conftest.py` override ediyor).

- [ ] **Step 9: Uçtan uca kalıcılığı elle doğrula**

```bash
cd C:/Users/sedat/source/repos/theneedledrop
pnpm api:dev
```

Ayrı bir kabukta:

```bash
TOKEN=$(cd apps/api && uv run python -c "
import jwt
print(jwt.encode({'sub':'3f1b9c4e-8a2d-4c7f-9e51-2b6d0a7c1e84','email':'t@e.com'},'x',algorithm='HS256'))
")
curl -sS -X POST localhost:8000/api/v1/generations -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"prompt":"gece yürüyüşü","playlist_length":12}' | head -c 300
```

Sunucuyu durdur, yeniden başlat, sonra:

```bash
curl -sS localhost:8000/api/v1/generations -H "Authorization: Bearer $TOKEN" | head -c 200
```

Beklenen: yeniden başlatmadan sonra üretim listede duruyor. Bu, kalıcılığın çalıştığının kanıtı.

- [ ] **Step 10: Lint ve typecheck**

```bash
cd C:/Users/sedat/source/repos/theneedledrop/apps/api
uv run ruff check . && uv run pyright
```

---

## Task 5: JWKS / ES256 token doğrulama

**Files:**
- Modify: `apps/api/app/core/security.py`
- Create: `apps/api/tests/test_security.py`

**Interfaces:**
- Consumes: `Settings.supabase_jwks_url` (Task 4)
- Produces: `decode_supabase_jwt(token: str, settings: Settings) -> dict` — imzası değişmez, davranışı genişler. `AuthError` (401) ve yeni `AuthUnavailableError` (503).

- [ ] **Step 1: Testleri yaz**

`apps/api/tests/test_security.py`:

```python
"""JWT doğrulama modlarının testleri.

JWKS modu ağ çağrısı yapar; testte `PyJWKClient` sahte bir nesneyle değiştirilir ve
yerel olarak üretilmiş bir EC anahtar çifti kullanılır. Böylece gerçek ES256 imza
doğrulaması test edilirken ağa çıkılmaz.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app.core import security
from app.core.config import Settings

USER_ID = "3f1b9c4e-8a2d-4c7f-9e51-2b6d0a7c1e84"


@pytest.fixture
def ec_key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


def make_es256_token(key: ec.EllipticCurvePrivateKey, **claims) -> str:
    payload = {
        "sub": USER_ID,
        "email": "t@example.com",
        "aud": "authenticated",
        "exp": datetime.now(UTC) + timedelta(hours=1),
        **claims,
    }
    return jwt.encode(payload, key, algorithm="ES256")


@pytest.fixture
def jwks_settings(monkeypatch, ec_key) -> Settings:
    """JWKS modunu açar ve anahtar çekmeyi yerel anahtara yönlendirir."""
    settings = Settings(
        app_env="production",
        supabase_url="https://example.supabase.co",
        supabase_jwt_secret=None,
    )

    class StubSigningKey:
        key = ec_key.public_key()

    class StubJWKClient:
        def get_signing_key_from_jwt(self, token: str) -> StubSigningKey:
            return StubSigningKey()

    monkeypatch.setattr(security, "_jwk_client", lambda url: StubJWKClient())
    return settings


def test_jwks_mode_accepts_valid_token(jwks_settings, ec_key) -> None:
    claims = security.decode_supabase_jwt(make_es256_token(ec_key), jwks_settings)
    assert claims["sub"] == USER_ID


def test_jwks_mode_rejects_expired_token(jwks_settings, ec_key) -> None:
    token = make_es256_token(ec_key, exp=datetime.now(UTC) - timedelta(hours=1))
    with pytest.raises(security.AuthError):
        security.decode_supabase_jwt(token, jwks_settings)


def test_jwks_mode_rejects_wrong_key(jwks_settings) -> None:
    other_key = ec.generate_private_key(ec.SECP256R1())
    with pytest.raises(security.AuthError):
        security.decode_supabase_jwt(make_es256_token(other_key), jwks_settings)


def test_hs256_mode_still_works() -> None:
    secret = "dev-secret-key-at-least-32-bytes-long!!"
    settings = Settings(app_env="production", supabase_jwt_secret=secret)
    token = jwt.encode({"sub": USER_ID, "aud": "authenticated"}, secret, algorithm="HS256")

    claims = security.decode_supabase_jwt(token, settings)
    assert claims["sub"] == USER_ID


def test_hs256_mode_rejects_wrong_secret() -> None:
    settings = Settings(app_env="production", supabase_jwt_secret="a" * 40)
    token = jwt.encode({"sub": USER_ID}, "b" * 40, algorithm="HS256")

    with pytest.raises(security.AuthError):
        security.decode_supabase_jwt(token, settings)


def test_dev_fallback_decodes_without_verification() -> None:
    settings = Settings(app_env="development")
    token = jwt.encode({"sub": USER_ID}, "herhangi-bir-secret", algorithm="HS256")

    claims = security.decode_supabase_jwt(token, settings)
    assert claims["sub"] == USER_ID


def test_production_without_config_refuses() -> None:
    settings = Settings(app_env="production")
    token = jwt.encode({"sub": USER_ID}, "x", algorithm="HS256")

    with pytest.raises(security.AuthError):
        security.decode_supabase_jwt(token, settings)
```

`Settings(...)` çağrıları `.env` dosyasını da okur; test ortamında `SUPABASE_URL` gibi değerler sızmasın diye `pytest` çalıştırırken `apps/api/.env` mevcut olacak. Bu yüzden testler ihtiyaç duyduğu her alanı **açıkça** geçiyor (`supabase_jwt_secret=None` dahil).

- [ ] **Step 2: Testleri çalıştır, başarısız olduklarını gör**

```bash
cd C:/Users/sedat/source/repos/theneedledrop/apps/api
uv run pytest tests/test_security.py -v
```

Beklenen: FAIL — `AttributeError: module 'app.core.security' has no attribute '_jwk_client'`

- [ ] **Step 3: `security.py`'ı üç modlu hale getir**

Dosyanın tamamını değiştir:

```python
"""Supabase JWT doğrulama.

Üç mod, bu sırayla denenir:

1. **JWKS / asimetrik (varsayılan):** SUPABASE_URL varsa imzalama anahtarı Supabase'in
   JWKS endpoint'inden çekilir ve ES256/RS256 doğrulanır. Yeni Supabase projeleri
   varsayılan olarak asimetrik imzalıyor; paylaşılan secret artık üretilmiyor.
2. **HS256 legacy:** SUPABASE_JWT_SECRET ayarlıysa eski paylaşılan secret ile doğrulanır.
3. **Development fallback:** ikisi de yoksa ve APP_ENV dev ise imza doğrulanmadan
   decode edilir. Yalnızca yerel geliştirme; production'da asla.

Client'tan gelen user_id'ye asla güvenilmez; kimlik yalnızca token içinden alınır
(bkz. docs/TECH_STACK.md §4.2).
"""

from __future__ import annotations

from functools import lru_cache

import jwt
from fastapi import HTTPException, status
from jwt import PyJWKClient

from app.core.config import Settings

# Supabase access token'ları 'authenticated' audience'ı ile gelir. Doğrulamayı kapalı
# tutuyoruz çünkü self-hosted ve farklı proje yapılandırmalarında bu değer değişebiliyor;
# imza doğrulaması kimlik güvencesini zaten sağlıyor.
_DECODE_OPTIONS = {"verify_aud": False}
_ASYMMETRIC_ALGORITHMS = ["ES256", "RS256"]


class AuthError(HTTPException):
    def __init__(self, detail: str) -> None:
        super().__init__(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)


class AuthUnavailableError(HTTPException):
    """Doğrulama altyapısına ulaşılamıyor — kullanıcı hatası değil, geçici arıza."""

    def __init__(self, detail: str) -> None:
        super().__init__(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail)


@lru_cache
def _jwk_client(jwks_url: str) -> PyJWKClient:
    # PyJWKClient anahtarları kendi içinde cache'ler; her istekte JWKS çekmemek için
    # istemcinin kendisi de süreç boyunca tekil tutuluyor.
    return PyJWKClient(jwks_url, cache_keys=True, lifespan=3600)


def _decode_with_jwks(token: str, jwks_url: str) -> dict:
    try:
        signing_key = _jwk_client(jwks_url).get_signing_key_from_jwt(token)
    except jwt.PyJWKClientConnectionError as exc:
        raise AuthUnavailableError("Kimlik doğrulama anahtarlarına ulaşılamıyor") from exc
    except jwt.PyJWKClientError as exc:
        raise AuthError("Token imzalama anahtarı bulunamadı") from exc

    try:
        return jwt.decode(
            token,
            signing_key.key,
            algorithms=_ASYMMETRIC_ALGORITHMS,
            options=_DECODE_OPTIONS,
        )
    except jwt.PyJWTError as exc:
        raise AuthError("Geçersiz veya süresi dolmuş token") from exc


def _decode_with_secret(token: str, secret: str) -> dict:
    try:
        return jwt.decode(token, secret, algorithms=["HS256"], options=_DECODE_OPTIONS)
    except jwt.PyJWTError as exc:
        raise AuthError("Geçersiz veya süresi dolmuş token") from exc


def _decode_without_verification(token: str) -> dict:
    try:
        return jwt.decode(token, options={"verify_signature": False})
    except jwt.PyJWTError as exc:
        raise AuthError("Token çözülemedi") from exc


def decode_supabase_jwt(token: str, settings: Settings) -> dict:
    """Token'ı doğrula/çöz ve claim'leri döndür. Geçersizse AuthError fırlatır."""
    jwks_url = settings.supabase_jwks_url
    if jwks_url:
        return _decode_with_jwks(token, jwks_url)

    if settings.supabase_jwt_secret:
        return _decode_with_secret(token, settings.supabase_jwt_secret)

    if settings.is_dev:
        return _decode_without_verification(token)

    raise AuthError("Auth yapılandırılmamış (SUPABASE_URL veya SUPABASE_JWT_SECRET eksik)")
```

- [ ] **Step 4: Testleri çalıştır, geçtiklerini gör**

```bash
uv run pytest tests/test_security.py -v
```

Beklenen: 7 test PASS.

- [ ] **Step 5: Endpoint testlerini dev auth moduna sabitle**

`apps/api/.env` içinde `SUPABASE_URL` dolu olduğu için `get_settings()` artık JWKS modunu seçer ve `conftest.py`'nin ürettiği imzasız token reddedilir. Endpoint testleri auth modundan bağımsız olmalı — auth modlarının kendisi `test_security.py`'de ayrıca test ediliyor.

Çözüm FastAPI'nin dependency override mekanizması: `monkeypatch.setattr` ile modül attribute'unu değiştirmek işe **yaramaz**, çünkü `Annotated[..., Depends(get_settings)]` fonksiyon nesnesini import anında yakalar. `app.dependency_overrides` ise tam bu anahtarla çözüm yapar.

`apps/api/tests/conftest.py` içindeki `client` fixture'ını değiştir:

```python
@pytest.fixture
def client(
    repos: tuple[InMemoryUserRepository, InMemoryGenerationRepository],
) -> Iterator[TestClient]:
    users, generations = repos
    # _env_file=None: .env okunmaz, böylece geliştiricinin gerçek Supabase ayarları
    # endpoint testlerinin auth modunu değiştirmez.
    test_settings = Settings(_env_file=None, app_env="development")  # type: ignore[call-arg]
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_user_repository] = lambda: users
    app.dependency_overrides[get_generation_repository] = lambda: generations
    yield TestClient(app)
    app.dependency_overrides.clear()
```

Import bloğuna ekle:

```python
from app.core.config import Settings, get_settings
```

`app.main` modül seviyesinde `get_settings()` çağırıyor, yani CORS ayarı testlerde hâlâ `.env`'den gelir — CORS test edilmediği için zararsız.

- [ ] **Step 6: Tüm testleri çalıştır**

```bash
uv run pytest -v && uv run ruff check . && uv run pyright
```

Beklenen: 20 PASS + 6 SKIP (DB'siz), lint ve typecheck temiz.

---

## Task 6: Kimlik doğrulama sertleştirme ve JIT kullanıcı kaydı

**Files:**
- Modify: `apps/api/app/api/dependencies.py`
- Modify: `apps/api/tests/test_auth.py`

**Interfaces:**
- Consumes: Task 3'ün `UserRepoDep`, Task 5'in `decode_supabase_jwt`
- Produces: `get_current_user` artık UUID formatını doğrular ve `users` kaydını garanti eder. `CurrentUser` tipi değişmez.

- [ ] **Step 1: Testleri yaz**

`apps/api/tests/test_auth.py` dosyasına ekle:

```python
def test_non_uuid_subject_rejected(client: TestClient) -> None:
    """Supabase her zaman UUID sub üretir; başka bir şey ya sahte ya bozuk token."""
    from tests.conftest import make_token

    resp = client.get("/api/v1/me", headers={"Authorization": f"Bearer {make_token(sub='abc')}"})
    assert resp.status_code == 401


def test_missing_subject_rejected(client: TestClient) -> None:
    import jwt

    token = jwt.encode({"email": "t@example.com"}, "x", algorithm="HS256")
    resp = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 401


def test_authenticated_request_creates_user_row(
    client: TestClient, auth_headers: dict[str, str], repos
) -> None:
    users, _ = repos
    assert users.emails == {}

    client.get("/api/v1/me", headers=auth_headers)

    assert users.emails[TEST_USER_ID] == TEST_USER_EMAIL


def test_email_change_updates_user_row(client: TestClient, repos) -> None:
    from tests.conftest import make_token

    users, _ = repos
    client.get("/api/v1/me", headers={"Authorization": f"Bearer {make_token()}"})
    client.get(
        "/api/v1/me",
        headers={"Authorization": f"Bearer {make_token(email='yeni@example.com')}"},
    )

    assert users.emails[TEST_USER_ID] == "yeni@example.com"
```

- [ ] **Step 2: Testleri çalıştır, başarısız olduklarını gör**

```bash
uv run pytest tests/test_auth.py -v
```

Beklenen: `test_non_uuid_subject_rejected` 200 alıp FAIL; `test_authenticated_request_creates_user_row` `KeyError` ile FAIL.

- [ ] **Step 3: `get_current_user`'ı güncelle**

`apps/api/app/api/dependencies.py` içindeki `get_current_user` fonksiyonunu değiştir:

```python
async def get_current_user(
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    users: UserRepoDep,
) -> User:
    if credentials is None:
        raise AuthError("Authorization header eksik")

    claims = decode_supabase_jwt(credentials.credentials, settings)
    user_id = claims.get("sub")
    if not user_id:
        raise AuthError("Token 'sub' claim'i içermiyor")

    try:
        # Supabase daima UUID sub üretir. Format doğrulaması, UUID kolonuna geçersiz
        # değer gitmesini engeller ve 500 yerine 401 döndürmemizi sağlar.
        uuid.UUID(str(user_id))
    except ValueError as exc:
        raise AuthError("Token 'sub' claim'i geçerli bir UUID değil") from exc

    email = claims.get("email")
    user = User(id=str(user_id), email=email)
    # Kullanıcı kaydı ilk kimlikli istekte oluşturulur (JIT provisioning): trigger
    # kurmaya veya auth.users'a FK bağlamaya gerek kalmaz.
    await users.ensure_user(user.id, email)
    return user
```

Dosyanın import bloğuna `import uuid` ekle. `UserRepoDep` tanımı `get_current_user`'dan **önce** gelmeli — dosyadaki tanım sırasını buna göre düzenle: önce `SettingsDep`, repository fonksiyonları ve `UserRepoDep`/`GenerationRepoDep`, sonra `get_current_user` ve `CurrentUser`.

- [ ] **Step 4: Testleri çalıştır, geçtiklerini gör**

```bash
uv run pytest -v
```

Beklenen: 24 PASS + 6 SKIP.

- [ ] **Step 5: Lint ve typecheck**

```bash
uv run ruff check . && uv run pyright
```

---

## Task 7: Gerçek hesap silme

**Files:**
- Create: `apps/api/app/services/auth/__init__.py`
- Create: `apps/api/app/services/auth/admin.py`
- Modify: `apps/api/app/api/v1/auth.py`
- Create: `apps/api/tests/test_account_deletion.py`

**Interfaces:**
- Consumes: `UserRepoDep`, `SettingsDep`
- Produces: `SupabaseAdminClient` (`async delete_user(user_id: str) -> None`), `get_admin_client(settings) -> SupabaseAdminClient | None` dependency

- [ ] **Step 1: Testleri yaz**

`apps/api/tests/test_account_deletion.py`:

```python
"""Hesap silme akışı.

Sıra bilinçli: önce uygulama verisi, sonra Supabase auth kaydı. Ters sırada auth kaydı
silinip app verisi kalırsa erişilemeyen yetim veri oluşur.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_admin_client
from app.main import app
from tests.conftest import TEST_USER_ID


class FakeAdminClient:
    def __init__(self, fail: bool = False) -> None:
        self.deleted: list[str] = []
        self.fail = fail

    async def delete_user(self, user_id: str) -> None:
        if self.fail:
            raise RuntimeError("admin API hatası")
        self.deleted.append(user_id)


@pytest.fixture
def admin() -> FakeAdminClient:
    client = FakeAdminClient()
    app.dependency_overrides[get_admin_client] = lambda: client
    yield client
    app.dependency_overrides.pop(get_admin_client, None)


def test_delete_me_removes_app_data_and_auth_user(
    client: TestClient, auth_headers: dict[str, str], repos, admin: FakeAdminClient
) -> None:
    users, generations = repos
    client.post("/api/v1/generations", headers=auth_headers, json={"prompt": "test"})

    resp = client.delete("/api/v1/me", headers=auth_headers)

    assert resp.status_code == 204
    assert users.emails == {}
    assert admin.deleted == [TEST_USER_ID]


def test_delete_me_requires_auth(client: TestClient) -> None:
    assert client.delete("/api/v1/me").status_code == 401


def test_delete_me_without_admin_client_still_clears_app_data(
    client: TestClient, auth_headers: dict[str, str], repos
) -> None:
    """Service role key yoksa (yerel geliştirme) app verisi yine silinir."""
    app.dependency_overrides[get_admin_client] = lambda: None
    try:
        users, _ = repos
        resp = client.delete("/api/v1/me", headers=auth_headers)
        assert resp.status_code == 204
        assert users.emails == {}
    finally:
        app.dependency_overrides.pop(get_admin_client, None)


def test_delete_me_reports_admin_failure(
    client: TestClient, auth_headers: dict[str, str], repos
) -> None:
    failing = FakeAdminClient(fail=True)
    app.dependency_overrides[get_admin_client] = lambda: failing
    try:
        resp = client.delete("/api/v1/me", headers=auth_headers)
        assert resp.status_code == 500
        assert "auth kaydı" in resp.json()["detail"]
    finally:
        app.dependency_overrides.pop(get_admin_client, None)
```

- [ ] **Step 2: Testleri çalıştır, başarısız olduklarını gör**

```bash
uv run pytest tests/test_account_deletion.py -v
```

Beklenen: FAIL — `ImportError: cannot import name 'get_admin_client'`

- [ ] **Step 3: `app/services/auth/admin.py` dosyasını yaz**

```python
"""Supabase Admin API istemcisi.

Yalnızca service role key ile çalışır ve bu key asla client'a gönderilmez
(bkz. docs/TECH_STACK.md §4.3). Şimdilik tek işi kullanıcı silmek.
"""

from __future__ import annotations

import httpx

_TIMEOUT = httpx.Timeout(10.0)


class SupabaseAdminClient:
    def __init__(self, supabase_url: str, service_role_key: str) -> None:
        self._base_url = supabase_url.rstrip("/")
        self._key = service_role_key

    async def delete_user(self, user_id: str) -> None:
        """auth.users kaydını kalıcı olarak siler. Hata durumunda httpx hatası fırlatır."""
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            response = await client.delete(
                f"{self._base_url}/auth/v1/admin/users/{user_id}",
                headers={
                    "apikey": self._key,
                    "Authorization": f"Bearer {self._key}",
                },
            )
            # 404, silinecek kayıt yok demek; bizim için başarı sayılır (idempotent).
            if response.status_code != httpx.codes.NOT_FOUND:
                response.raise_for_status()
```

`apps/api/app/services/auth/__init__.py`:

```python
"""Kimlik doğrulama yardımcı servisleri."""
```

- [ ] **Step 4: `get_admin_client` dependency'sini ekle**

`apps/api/app/api/dependencies.py` dosyasının sonuna ekle:

```python
def get_admin_client(settings: SettingsDep) -> SupabaseAdminClient | None:
    """Service role key yapılandırılmamışsa None — yerel geliştirmede silme yarım çalışır."""
    if not settings.supabase_url or not settings.supabase_service_role_key:
        return None
    return SupabaseAdminClient(settings.supabase_url, settings.supabase_service_role_key)


AdminClientDep = Annotated[SupabaseAdminClient | None, Depends(get_admin_client)]
```

Import bloğuna: `from app.services.auth.admin import SupabaseAdminClient`

- [ ] **Step 5: `auth.py`'daki silme endpoint'ini yaz**

`apps/api/app/api/v1/auth.py` dosyasının tamamını değiştir:

```python
from fastapi import APIRouter, HTTPException, status

from app.api.dependencies import AdminClientDep, CurrentUser, UserRepoDep
from app.schemas.user import User

router = APIRouter(tags=["auth"])


@router.get("/me", response_model=User)
def read_me(user: CurrentUser) -> User:
    return user


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
async def delete_me(user: CurrentUser, users: UserRepoDep, admin: AdminClientDep) -> None:
    # Sıra önemli: önce uygulama verisi (cascade ile üretimler ve playlist'ler), sonra
    # auth kaydı. Ters sırada auth silinip app verisi kalırsa erişilemeyen yetim veri
    # oluşur; bu sırada ise en kötü durumda kullanıcı temiz bir hesapla geri döner.
    await users.delete_user(user.id)

    if admin is None:
        # Service role key yok (yerel geliştirme): auth kaydı Supabase'de kalır.
        return None

    try:
        await admin.delete_user(user.id)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Uygulama verisi silindi ancak auth kaydı silinemedi",
        ) from exc

    return None
```

- [ ] **Step 6: Testleri çalıştır, geçtiklerini gör**

```bash
uv run pytest tests/test_account_deletion.py -v
```

Beklenen: 4 test PASS.

- [ ] **Step 7: Tüm testler + lint + typecheck**

```bash
uv run pytest -v && uv run ruff check . && uv run pyright
```

Beklenen: 28 PASS + 6 SKIP.

---

## Task 8: `/health` veritabanı durumu

**Files:**
- Modify: `apps/api/app/main.py`
- Modify: `apps/api/tests/test_health.py`

**Interfaces:**
- Consumes: `app.db.session.get_engine`
- Produces: `/health` → `{"status": str, "env": str, "db": "ok" | "down" | "memory"}`

- [ ] **Step 1: Testleri yaz**

`apps/api/tests/test_health.py` dosyasının tamamını değiştir:

```python
from fastapi.testclient import TestClient


def test_health_without_database(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["db"] == "memory"


def test_health_reports_db_down(client: TestClient, monkeypatch) -> None:
    """Yapılandırılmış ama erişilemeyen DB, 'down' olarak raporlanır."""
    from app import main

    class BrokenEngine:
        # `connect` bilinçli olarak senkron: `async with engine.connect()` ifadesinde
        # çağrı ilk sırada değerlendirilir, bu yüzden hata doğrudan propagate eder.
        def connect(self):
            raise OSError("bağlanamadı")

    monkeypatch.setattr(main, "get_engine", lambda: BrokenEngine())

    body = client.get("/health").json()
    assert body["db"] == "down"
    assert body["status"] == "degraded"
```

- [ ] **Step 2: Testleri çalıştır, başarısız olduklarını gör**

```bash
uv run pytest tests/test_health.py -v
```

Beklenen: FAIL — `KeyError: 'db'`

- [ ] **Step 3: `main.py`'daki health endpoint'ini güncelle**

`apps/api/app/main.py` içindeki `health` fonksiyonunu değiştir ve import ekle:

```python
from sqlalchemy import text

from app.db.session import get_engine
```

```python
@app.get("/health", tags=["meta"])
async def health() -> dict[str, str]:
    """Yük dengeleyici ve manuel kontrol için sağlık durumu.

    DB yapılandırılmamışsa 'memory' döner — bu bir hata değil, Faz 1'de anahtarsız
    çalışma desteklenen bir mod.
    """
    engine = get_engine()
    if engine is None:
        return {"status": "ok", "env": settings.app_env, "db": "memory"}

    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception:
        return {"status": "degraded", "env": settings.app_env, "db": "down"}

    return {"status": "ok", "env": settings.app_env, "db": "ok"}
```

- [ ] **Step 4: Testleri çalıştır, geçtiklerini gör**

```bash
uv run pytest tests/test_health.py -v
```

- [ ] **Step 5: Gerçek DB ile elle doğrula**

```bash
cd C:/Users/sedat/source/repos/theneedledrop
pnpm api:dev
# ayrı kabukta:
curl -sS localhost:8000/health
```

Beklenen: `{"status":"ok","env":"development","db":"ok"}`

- [ ] **Step 6: Tüm testler + lint + typecheck**

```bash
cd apps/api && uv run pytest -v && uv run ruff check . && uv run pyright
```

---

## Task 9: CI'a PostgreSQL ve migration doğrulaması ekle

**Files:**
- Modify: `.github/workflows/ci.yml`

**Interfaces:**
- Consumes: Task 2'nin `alembic upgrade head` / `alembic check`, Task 4'ün `TEST_DATABASE_URL` ile koşullu testleri
- Produces: CI'da gerçek Postgres'e karşı doğrulanan migration'lar

- [ ] **Step 1: `backend` job'ına postgres service ekle**

`.github/workflows/ci.yml` içindeki `backend` job'ını değiştir:

```yaml
  backend:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: apps/api
    services:
      postgres:
        image: postgres:16
        env:
          POSTGRES_USER: postgres
          POSTGRES_PASSWORD: postgres
          POSTGRES_DB: theneedledrop_test
        ports:
          - 5432:5432
        options: >-
          --health-cmd pg_isready
          --health-interval 10s
          --health-timeout 5s
          --health-retries 5
    env:
      # Migration'lar auth.users'a FK içermediği için düz PostgreSQL yeterli;
      # CI'ın Supabase'e ihtiyacı yok (bkz. spec §4).
      DATABASE_URL: postgresql+asyncpg://postgres:postgres@localhost:5432/theneedledrop_test
      TEST_DATABASE_URL: postgresql+asyncpg://postgres:postgres@localhost:5432/theneedledrop_test
      APP_ENV: test
    steps:
      - uses: actions/checkout@v4
      - name: Install uv
        uses: astral-sh/setup-uv@v5
      - name: Sync deps
        run: uv sync
      - name: Ruff
        run: uv run ruff check .
      - name: Typecheck
        run: uv run pyright
      - name: Apply migrations
        run: uv run alembic upgrade head
      - name: Verify schema matches models
        run: uv run alembic check
      - name: Tests
        run: uv run pytest
```

`postgres:16` seçiliyor: Supabase 17 kullanıyor ama migration'lar sürüme özgü hiçbir özellik kullanmıyor ve 16 GitHub Actions'ta daha hızlı çekiliyor. Uyumsuzluk riski oluşursa `postgres:17`'ye yükseltilir.

- [ ] **Step 2: Workflow'u yerelde doğrula**

`act` kurulu değil, bu yüzden adımları elle taklit et: `DATABASE_URL` ve `TEST_DATABASE_URL` Supabase dev projesine bakacak şekilde ayarlanmış halde tüm CI komut zincirini çalıştır.

```bash
cd C:/Users/sedat/source/repos/theneedledrop/apps/api
export DATABASE_URL=$(grep '^DATABASE_URL=' .env | cut -d= -f2-)
export TEST_DATABASE_URL=$DATABASE_URL
uv run ruff check . && uv run pyright && uv run alembic upgrade head && uv run alembic check && uv run pytest
```

Beklenen: tüm adımlar başarılı, 29 PASS + 6 PASS (SKIP değil, çünkü `TEST_DATABASE_URL` verildi) = 35 PASS.

- [ ] **Step 3: YAML sözdizimini doğrula**

```bash
cd C:/Users/sedat/source/repos/theneedledrop
pnpm exec js-yaml .github/workflows/ci.yml > /dev/null && echo "YAML geçerli"
```

`js-yaml` kurulu değilse: `python -c "import yaml,sys; yaml.safe_load(open('.github/workflows/ci.yml')); print('YAML geçerli')"`

---

## Task 10: Mobil Supabase istemcisi ve güvenli depolama

**Files:**
- Modify: `apps/mobile/package.json`
- Create: `apps/mobile/src/lib/secure-storage.ts`
- Create: `apps/mobile/src/lib/supabase.ts`

**Interfaces:**
- Consumes: Task 1'in `EXPO_PUBLIC_SUPABASE_URL`, `EXPO_PUBLIC_SUPABASE_ANON_KEY`
- Produces: `chunkedSecureStorage` (`getItem`, `setItem`, `removeItem` — supabase-js `auth.storage` sözleşmesi); `supabase` client örneği; `isSupabaseConfigured: boolean`

- [ ] **Step 1: Bağımlılıkları ekle**

Gerekçeler (`§15.4`):
- `@supabase/supabase-js` — resmi SDK; token yenileme ve oturum kalıcılığını kendimiz yazmaktan kurtarır
- `expo-secure-store` — `TECH_STACK §2.8` oturum token'larının SecureStore'da tutulmasını zorunlu kılıyor
- `react-native-url-polyfill` — supabase-js `URL`/`URLSearchParams`'ın tam implementasyonunu bekliyor; Hermes'te eksik
- `react-hook-form` — `TECH_STACK §2.7` formlar için bunu belirtiyor

```bash
cd C:/Users/sedat/source/repos/theneedledrop
pnpm --filter mobile add @supabase/supabase-js react-native-url-polyfill react-hook-form
pnpm --filter mobile add expo-secure-store
```

`expo-secure-store` ayrı satırda çünkü Expo SDK sürümüyle uyumlu versiyonu `expo install` mantığıyla seçilmeli. Kurulum sonrası `apps/mobile/package.json`'da `expo-secure-store` sürümünün `~15.x` (SDK 57 uyumlu) olduğunu doğrula; değilse `pnpm --filter mobile add expo-secure-store@~15.0.0`.

- [ ] **Step 2: `secure-storage.ts` dosyasını yaz**

```typescript
import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';

/**
 * supabase-js için storage adapter.
 *
 * expo-secure-store değer başına 2048 byte sınırı uyarır ve Android'de bunu aşan
 * değerlerde hata verebilir. Supabase session'ı (access token + refresh token + user
 * objesi) bu sınırı aşabildiği için değerler parçalara bölünüp parça sayısı ayrı bir
 * anahtarda tutulur.
 *
 * Parça boyutu karakter cinsinden ölçülüyor; saklanan değerler JWT ve base64 olduğu
 * için karakter ≈ byte. Web'de SecureStore yok, localStorage'a düşülür.
 */

const CHUNK_SIZE = 1800;
const chunkKey = (key: string, index: number) => `${key}__${index}`;
const countKey = (key: string) => `${key}__chunkCount`;

const isWeb = Platform.OS === 'web';

async function rawGet(key: string): Promise<string | null> {
  if (isWeb) return globalThis.localStorage?.getItem(key) ?? null;
  return SecureStore.getItemAsync(key);
}

async function rawSet(key: string, value: string): Promise<void> {
  if (isWeb) {
    globalThis.localStorage?.setItem(key, value);
    return;
  }
  await SecureStore.setItemAsync(key, value);
}

async function rawDelete(key: string): Promise<void> {
  if (isWeb) {
    globalThis.localStorage?.removeItem(key);
    return;
  }
  await SecureStore.deleteItemAsync(key);
}

async function clearAll(key: string): Promise<void> {
  const countRaw = await rawGet(countKey(key));
  if (countRaw !== null) {
    const count = Number(countRaw);
    for (let i = 0; i < count; i += 1) {
      await rawDelete(chunkKey(key, i));
    }
    await rawDelete(countKey(key));
  }
  await rawDelete(key);
}

export const chunkedSecureStorage = {
  getItem: async (key: string): Promise<string | null> => {
    const countRaw = await rawGet(countKey(key));
    if (countRaw === null) {
      return rawGet(key);
    }

    const count = Number(countRaw);
    const parts: string[] = [];
    for (let i = 0; i < count; i += 1) {
      const part = await rawGet(chunkKey(key, i));
      // Eksik parça, yarım yazılmış kayıt demek: bozuk oturumu döndürmek yerine
      // temizleyip yok say — kullanıcı yeniden giriş yapar.
      if (part === null) {
        await clearAll(key);
        return null;
      }
      parts.push(part);
    }
    return parts.join('');
  },

  setItem: async (key: string, value: string): Promise<void> => {
    await clearAll(key);
    if (value.length <= CHUNK_SIZE) {
      await rawSet(key, value);
      return;
    }
    const count = Math.ceil(value.length / CHUNK_SIZE);
    for (let i = 0; i < count; i += 1) {
      await rawSet(chunkKey(key, i), value.slice(i * CHUNK_SIZE, (i + 1) * CHUNK_SIZE));
    }
    await rawSet(countKey(key), String(count));
  },

  removeItem: async (key: string): Promise<void> => {
    await clearAll(key);
  },
};
```

- [ ] **Step 3: `supabase.ts` dosyasını yaz**

```typescript
import 'react-native-url-polyfill/auto';

import { createClient } from '@supabase/supabase-js';
import { AppState, Platform } from 'react-native';

import { chunkedSecureStorage } from './secure-storage';

const url = process.env.EXPO_PUBLIC_SUPABASE_URL;
const anonKey = process.env.EXPO_PUBLIC_SUPABASE_ANON_KEY;

export const isSupabaseConfigured = Boolean(url && anonKey);

if (!isSupabaseConfigured) {
  // Sessizce başarısız olmak yerine erken uyarı: anahtar yoksa giriş ekranı
  // hiçbir şey yapmıyormuş gibi görünür ve teşhisi zorlaşır.
  console.warn(
    'EXPO_PUBLIC_SUPABASE_URL / EXPO_PUBLIC_SUPABASE_ANON_KEY tanımlı değil. ' +
      'apps/mobile/.env dosyasını .env.example üzerinden oluştur.',
  );
}

export const supabase = createClient(url ?? 'http://localhost', anonKey ?? 'anon', {
  auth: {
    storage: chunkedSecureStorage,
    autoRefreshToken: true,
    persistSession: true,
    // Mobilde OAuth redirect URL'i yok; URL'de session aramak gereksiz iş.
    detectSessionInUrl: false,
  },
});

// Uygulama arka plandayken token yenilemeyi durdurup öne gelince yeniden başlatmak
// Supabase'in Expo için önerdiği yaşam döngüsü; aksi halde arka planda boşa istek atar.
if (Platform.OS !== 'web') {
  AppState.addEventListener('change', (state) => {
    if (state === 'active') {
      void supabase.auth.startAutoRefresh();
    } else {
      void supabase.auth.stopAutoRefresh();
    }
  });
}
```

- [ ] **Step 4: Typecheck**

```bash
cd C:/Users/sedat/source/repos/theneedledrop
pnpm --filter mobile typecheck
```

Beklenen: hata yok. `process.env.EXPO_PUBLIC_*` tipi `string | undefined` olarak çözülür; kod bunu zaten karşılıyor.

- [ ] **Step 5: Lint**

```bash
pnpm --filter mobile lint
```

---

## Task 11: Mobil oturum durumu ve giriş ekranı

**Files:**
- Modify: `apps/mobile/src/lib/auth.ts`
- Modify: `apps/mobile/src/lib/api.ts`
- Modify: `apps/mobile/src/app/_layout.tsx`
- Modify: `apps/mobile/src/app/login.tsx`
- Modify: `apps/mobile/src/app/index.tsx`

**Interfaces:**
- Consumes: Task 10'un `supabase`, `isSupabaseConfigured`
- Produces: `useAuth` store — `{ session: Session | null, isLoading: boolean, signIn(email, password), signUp(email, password), signOut() }`; `initAuth(): () => void` (abonelik başlatıcı, unsubscribe döner); `translateAuthError(error): string`

- [ ] **Step 1: `auth.ts` dosyasını yeniden yaz**

```typescript
import type { AuthError, Session } from '@supabase/supabase-js';
import { create } from 'zustand';

import { supabase } from './supabase';

/**
 * Oturum durumu. Tek doğruluk kaynağı supabase-js'tir; bu store yalnızca onun
 * yayınladığı session'ı React'e taşır (bkz. docs/TECH_STACK.md §2.5 — sunucu state'i
 * Zustand'da tutulmaz).
 *
 * Faz 1'de yalnızca e-posta + şifre destekleniyor. Google/Apple, Faz 2'de Spotify
 * OAuth için EAS development build kurulurken eklenecek.
 */

interface AuthState {
  session: Session | null;
  isLoading: boolean;
  setSession: (session: Session | null) => void;
  signIn: (email: string, password: string) => Promise<void>;
  signUp: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
}

export const useAuth = create<AuthState>((set) => ({
  session: null,
  // Başlangıçta true: SecureStore'dan oturum okunana kadar login ekranını
  // göstermemek için _layout bu bayrağı bekliyor.
  isLoading: true,
  setSession: (session) => set({ session, isLoading: false }),

  signIn: async (email, password) => {
    const { error } = await supabase.auth.signInWithPassword({ email, password });
    if (error) throw error;
  },

  signUp: async (email, password) => {
    const { error } = await supabase.auth.signUp({ email, password });
    if (error) throw error;
  },

  signOut: async () => {
    await supabase.auth.signOut();
  },
}));

/** Oturum aboneliğini başlatır. Döndürdüğü fonksiyon aboneliği kapatır. */
export function initAuth(): () => void {
  void supabase.auth.getSession().then(({ data }) => {
    useAuth.getState().setSession(data.session);
  });

  const { data } = supabase.auth.onAuthStateChange((_event, session) => {
    useAuth.getState().setSession(session);
  });

  return () => data.subscription.unsubscribe();
}

const ERROR_MESSAGES: Record<string, string> = {
  invalid_credentials: 'E-posta veya şifre hatalı.',
  email_not_confirmed: 'E-posta adresin henüz doğrulanmamış.',
  user_already_exists: 'Bu e-posta ile bir hesap zaten var. Giriş yapmayı dene.',
  weak_password: 'Şifre çok zayıf. En az 8 karakter kullan.',
  over_request_rate_limit: 'Çok fazla deneme yaptın. Biraz bekleyip tekrar dene.',
  validation_failed: 'Girdiğin bilgileri kontrol et.',
};

/** Supabase hata kodlarını kullanıcıya gösterilecek Türkçe mesaja çevirir. */
export function translateAuthError(error: unknown): string {
  const code = (error as AuthError | null)?.code;
  if (code && ERROR_MESSAGES[code]) return ERROR_MESSAGES[code];
  const message = (error as Error | null)?.message;
  return message ? `Bir hata oluştu: ${message}` : 'Bilinmeyen bir hata oluştu.';
}
```

- [ ] **Step 2: `api.ts`'i Supabase token'ı kullanacak şekilde güncelle**

`request` fonksiyonunu değiştir ve `useAuth` import'unu `supabase` ile değiştir:

```typescript
import { API_V1 } from './config';
import { supabase } from './supabase';
import type { Generation } from './types';

class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function accessToken(): Promise<string | null> {
  const { data } = await supabase.auth.getSession();
  return data.session?.access_token ?? null;
}

async function send(path: string, token: string | null, init?: RequestInit): Promise<Response> {
  return fetch(`${API_V1}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init?.headers ?? {}),
    },
  });
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res = await send(path, await accessToken(), init);

  // 401, süresi dolmuş access token olabilir. Bir kez yenilemeyi dene; yine 401
  // gelirse oturum gerçekten geçersiz, çağıran hatayı görsün.
  if (res.status === 401) {
    const { data, error } = await supabase.auth.refreshSession();
    if (!error && data.session) {
      res = await send(path, data.session.access_token, init);
    }
  }

  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = body?.detail ?? detail;
    } catch {
      // gövde JSON değil
    }
    throw new ApiError(res.status, detail);
  }

  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}
```

Dosyanın kalanı (`CreateGenerationInput`, `api` nesnesi, export'lar) değişmez.

- [ ] **Step 3: `_layout.tsx`'e oturum kapısı ekle**

```typescript
import { QueryClientProvider } from '@tanstack/react-query';
import { Stack } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { useEffect } from 'react';
import { ActivityIndicator, StyleSheet, View } from 'react-native';

import { initAuth, useAuth } from '@/lib/auth';
import { queryClient } from '@/lib/query';

export default function RootLayout() {
  const isLoading = useAuth((s) => s.isLoading);

  useEffect(() => initAuth(), []);

  // Oturum SecureStore'dan okunana kadar bekle: aksi halde her açılışta bir an
  // login ekranı görünüp ana ekrana atlıyor.
  if (isLoading) {
    return (
      <View style={styles.splash}>
        <ActivityIndicator />
      </View>
    );
  }

  return (
    <QueryClientProvider client={queryClient}>
      <StatusBar style="auto" />
      <Stack screenOptions={{ headerShown: true }}>
        <Stack.Screen name="index" options={{ title: 'theneedledrop' }} />
        <Stack.Screen name="login" options={{ title: 'Giriş' }} />
        <Stack.Screen name="result/[id]" options={{ title: 'Playlist' }} />
      </Stack>
    </QueryClientProvider>
  );
}

const styles = StyleSheet.create({
  splash: { flex: 1, justifyContent: 'center', alignItems: 'center' },
});
```

- [ ] **Step 4: `login.tsx`'i e-posta/şifre formuyla yeniden yaz**

```typescript
import { Redirect } from 'expo-router';
import { useState } from 'react';
import { Controller, useForm } from 'react-hook-form';
import {
  ActivityIndicator,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';

import { translateAuthError, useAuth } from '@/lib/auth';
import { isSupabaseConfigured } from '@/lib/supabase';

interface FormValues {
  email: string;
  password: string;
}

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export default function LoginScreen() {
  const session = useAuth((s) => s.session);
  const signIn = useAuth((s) => s.signIn);
  const signUp = useAuth((s) => s.signUp);

  const [mode, setMode] = useState<'signIn' | 'signUp'>('signIn');
  const [serverError, setServerError] = useState<string | null>(null);

  const {
    control,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({ defaultValues: { email: '', password: '' } });

  if (session) {
    return <Redirect href="/" />;
  }

  const onSubmit = async ({ email, password }: FormValues) => {
    setServerError(null);
    try {
      if (mode === 'signIn') {
        await signIn(email.trim(), password);
      } else {
        await signUp(email.trim(), password);
      }
    } catch (error) {
      setServerError(translateAuthError(error));
    }
  };

  return (
    <View style={styles.container}>
      <Text style={styles.title}>theneedledrop</Text>
      <Text style={styles.subtitle}>
        Dinlediklerini ve o anki ruh hâlini birleştiren kişisel playlistler.
      </Text>

      {!isSupabaseConfigured && (
        <Text style={styles.error}>
          Supabase yapılandırılmamış. apps/mobile/.env dosyasını oluştur.
        </Text>
      )}

      <Controller
        control={control}
        name="email"
        rules={{
          required: 'E-posta gerekli',
          pattern: { value: EMAIL_PATTERN, message: 'Geçerli bir e-posta gir' },
        }}
        render={({ field: { onChange, onBlur, value } }) => (
          <TextInput
            style={styles.input}
            placeholder="E-posta"
            placeholderTextColor="#9aa0a6"
            autoCapitalize="none"
            autoComplete="email"
            keyboardType="email-address"
            value={value}
            onChangeText={onChange}
            onBlur={onBlur}
          />
        )}
      />
      {errors.email && <Text style={styles.fieldError}>{errors.email.message}</Text>}

      <Controller
        control={control}
        name="password"
        rules={{
          required: 'Şifre gerekli',
          minLength: { value: 8, message: 'Şifre en az 8 karakter olmalı' },
        }}
        render={({ field: { onChange, onBlur, value } }) => (
          <TextInput
            style={styles.input}
            placeholder="Şifre"
            placeholderTextColor="#9aa0a6"
            autoCapitalize="none"
            autoComplete={mode === 'signIn' ? 'current-password' : 'new-password'}
            secureTextEntry
            value={value}
            onChangeText={onChange}
            onBlur={onBlur}
          />
        )}
      />
      {errors.password && <Text style={styles.fieldError}>{errors.password.message}</Text>}

      {serverError && <Text style={styles.error}>{serverError}</Text>}

      <Pressable
        style={[styles.button, isSubmitting && styles.buttonDisabled]}
        disabled={isSubmitting}
        onPress={handleSubmit(onSubmit)}
      >
        {isSubmitting ? (
          <ActivityIndicator color="#fff" />
        ) : (
          <Text style={styles.buttonText}>{mode === 'signIn' ? 'Giriş yap' : 'Hesap oluştur'}</Text>
        )}
      </Pressable>

      <Pressable
        onPress={() => {
          setServerError(null);
          setMode(mode === 'signIn' ? 'signUp' : 'signIn');
        }}
      >
        <Text style={styles.switchText}>
          {mode === 'signIn'
            ? 'Hesabın yok mu? Kayıt ol'
            : 'Hesabın var mı? Giriş yap'}
        </Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, justifyContent: 'center', padding: 24, gap: 12 },
  title: { fontSize: 32, fontWeight: '800', textAlign: 'center' },
  subtitle: { fontSize: 16, color: '#57606a', textAlign: 'center', marginBottom: 12 },
  input: {
    borderWidth: 1,
    borderColor: '#d0d7de',
    borderRadius: 12,
    padding: 14,
    fontSize: 16,
  },
  button: {
    backgroundColor: '#1f6feb',
    paddingVertical: 16,
    borderRadius: 12,
    alignItems: 'center',
    marginTop: 8,
  },
  buttonDisabled: { opacity: 0.5 },
  buttonText: { color: '#fff', fontWeight: '700', fontSize: 16 },
  switchText: { color: '#1f6feb', textAlign: 'center', marginTop: 8 },
  error: { color: '#cf222e', textAlign: 'center' },
  fieldError: { color: '#cf222e', fontSize: 13 },
});
```

- [ ] **Step 5: `index.tsx`'i yeni store'a uyarla**

`apps/mobile/src/app/index.tsx` içinde üç değişiklik:

`const token = useAuth((s) => s.token);` satırını değiştir:

```typescript
  const session = useAuth((s) => s.session);
```

`enabled: !!token,` satırını değiştir:

```typescript
    enabled: !!session,
```

`if (!token) {` satırını değiştir:

```typescript
  if (!session) {
```

`signOut` artık `Promise` döndürüyor; çağrıyı sarmala:

```typescript
      <Pressable style={styles.signOut} onPress={() => void signOut()}>
```

- [ ] **Step 6: Typecheck ve lint**

```bash
cd C:/Users/sedat/source/repos/theneedledrop
pnpm --filter mobile typecheck && pnpm --filter mobile lint
```

Beklenen: temiz.

- [ ] **Step 7: Uçtan uca elle doğrula**

Backend'i çalıştır (`pnpm api:dev`), ardından Expo'yu başlat:

```bash
pnpm mobile start
```

Web'de (`w` tuşu) veya Expo Go'da sırayla doğrula:
1. Kayıt ol modunda yeni bir e-posta + 8 karakterlik şifre gir → ana ekrana geçiyor
2. Prompt yaz, "Playlist oluştur" → sonuç ekranı açılıyor
3. Uygulamayı kapatıp yeniden aç → hâlâ girişli
4. Aynı e-postayla yeniden kayıt dene → "Bu e-posta ile bir hesap zaten var" mesajı
5. Yanlış şifreyle giriş dene → "E-posta veya şifre hatalı"
6. "Çıkış yap" → login ekranına dönüyor
7. Supabase Studio → Table Editor → `generation_requests`: satır görünüyor ve `user_id`, `auth.users`'daki kullanıcının id'siyle aynı

- [ ] **Step 8: Backend'in gerçek Supabase token'ını kabul ettiğini doğrula**

Bu, JWKS modunun (Task 5) gerçek anahtarlarla çalıştığının kanıtıdır. Adım 7 zaten bunu kapsıyor — mobil gerçek Supabase access token'ı gönderiyor ve backend `SUPABASE_URL` dolu olduğu için JWKS modunda doğruluyor. `pnpm api:dev` log'unda 401 olmadığını teyit et.

---

## Task 12: Dokümanları güncelle

**Files:**
- Modify: `README.md`
- Modify: `docs/TECH_STACK.md`

**Interfaces:**
- Consumes: Task 1-11'in ürettiği yapı
- Produces: yoktur (dokümantasyon)

- [ ] **Step 1: `README.md` monorepo ağacını düzelt**

`infra/               # migrations, scripts` satırını değiştir:

```text
├── infra/               # scripts
```

Ve `apps/api/` satırının altına migration konumunu ekle:

```text
│   ├── api/             # FastAPI (Python 3.12, uv ile yönetilir)
│   │   └── migrations/  # Alembic (env.py app.models'i import ettiği için app yanında)
```

- [ ] **Step 2: `README.md` kurulum ve geliştirme bölümlerini güncelle**

"Kurulum" bloğunun sonuna ekle:

```bash
cp apps/api/.env.example apps/api/.env        # Supabase bilgilerini doldur
cp apps/mobile/.env.example apps/mobile/.env  # aynı projenin URL + anon key'i
pnpm api:migrate                              # veritabanı şemasını kur
```

"Geliştirme" bloğuna ekle:

```bash
pnpm api:migrate              # migration'ları uygula
pnpm api:migrate:check        # şema modellerle uyumlu mu
```

- [ ] **Step 3: `README.md` servis anahtarları bölümünü güncelle**

Mevcut paragrafı değiştir:

```markdown
## Servis anahtarları

Supabase yapılandırılmıştır: PostgreSQL veritabanı ve e-posta/şifre ile Auth çalışır
durumdadır. Değerler `apps/api/.env` ve `apps/mobile/.env` içinde tutulur (ikisi de
gitignore'da; şablonlar `.env.example` dosyalarındadır).

Diğer servisler henüz yapılandırılmamıştır ve uygulama bunlar gelene kadar
**stub/fake provider** ile çalışır: Spotify (Faz 2), Last.fm (Faz 2),
OpenAI (Faz 3). MusicBrainz anahtar gerektirmez.

`DATABASE_URL` boş bırakılırsa backend bellek içi depoya düşer ve yeniden başlatmada
üretimler kaybolur — anahtarsız hızlı deneme için kasıtlı bir moddur.
```

- [ ] **Step 4: `docs/TECH_STACK.md §10` ağacını düzelt**

`├── apps/` bloğu içindeki `│   └── api/                    # FastAPI` satırını değiştir:

```text
│   └── api/                    # FastAPI
│       └── migrations/         # Alembic
```

Ve `├── infra/` bloğunu değiştir:

```text
├── infra/
│   └── scripts/
```

- [ ] **Step 5: Doküman tutarlılığını doğrula**

```bash
cd C:/Users/sedat/source/repos/theneedledrop
grep -rn "infra/migrations" README.md docs/ || echo "Artık infra/migrations referansı yok"
```

Beklenen: spec dosyası dışında referans kalmadı (spec, kararın gerekçesini anlatıyor, orada kalması doğru).

- [ ] **Step 6: Tüm doğrulama zincirini son bir kez çalıştır**

```bash
cd C:/Users/sedat/source/repos/theneedledrop/apps/api
export TEST_DATABASE_URL=$(grep '^DATABASE_URL=' .env | cut -d= -f2-)
uv run ruff check . && uv run pyright && uv run alembic check && uv run pytest -v
cd C:/Users/sedat/source/repos/theneedledrop
pnpm -r lint && pnpm -r typecheck && pnpm -r test
```

Beklenen: hepsi temiz, 35 test PASS (2 health + 7 auth + 4 generations + 11 repositories + 7 security + 4 account deletion).

---

## Kabul Kriterleri (spec §10)

Uygulama bitince tek tek doğrula:

- [ ] `pnpm exec supabase projects list` çıktısında `theneedledrop-dev` var ve `ACTIVE_HEALTHY`
- [ ] `pnpm api:migrate` dört tabloyu kuruyor, `pnpm api:migrate:check` temiz
- [ ] Mobilde yeni e-posta/şifre ile kayıt olup oturum açılabiliyor
- [ ] Uygulama kapatılıp açıldığında oturum korunuyor
- [ ] Üretilen playlist veritabanında; backend yeniden başlatıldıktan sonra geçmişte görünüyor
- [ ] `DELETE /api/v1/me` hem app verisini hem Supabase auth kaydını siliyor (Supabase Studio → Authentication → Users listesinde kullanıcı kayboluyor)
- [ ] `uv run pytest` tüm testleri geçiyor (`TEST_DATABASE_URL` verildiğinde entegrasyon testleri dahil)
- [ ] `uv run ruff check .`, `uv run pyright`, `pnpm -r lint`, `pnpm -r typecheck` temiz
