# Faz 2A — Spotify Bağlantısı ve Token Yönetimi Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Kullanıcı Spotify hesabını uygulamaya bağlayabilsin; refresh token backend'de şifreli saklansın, access token gerektiğinde yenilensin ve bağlantı kaldırılabilsin.

**Architecture:** Authorization Code with PKCE. Mobil `expo-auth-session` ile `code_verifier` üretir ve authorization code'u alır; `client_secret`'ın bulunduğu token exchange FastAPI'de yapılır. Token'lar `Fernet` ile şifrelenip `streaming_connections` tablosunda saklanır. Veri erişimi Faz 1'deki gibi `Protocol` arkasındadır (SQL + bellek içi). Anahtarlar yoksa uygulama boot etmeye devam eder, yalnızca Spotify endpoint'leri 503 döner.

**Tech Stack:** Python 3.12 / FastAPI / SQLAlchemy 2.x async / Alembic / httpx / `cryptography.fernet` / pytest. Expo SDK 57 / React Native 0.86 / TypeScript / expo-auth-session / expo-web-browser / TanStack Query. EAS Build (Android development profile).

**Referans spec:** `docs/superpowers/specs/2026-08-02-faz2a-spotify-baglanti-design.md`

## Global Constraints

- Python `>=3.12`; ruff `line-length = 100`, `select = ["E", "F", "I", "UP", "B", "ASYNC"]`; pyright `typeCheckingMode = "basic"`; pytest `asyncio_mode = "auto"`, `testpaths = ["tests"]`.
- TypeScript `strict: true`; path alias `@/*` → `./src/*`.
- Kod yorumları **Türkçe** ve **ne yapıldığını değil neden yapıldığını** açıklar (`TECH_STACK §15.16`). Mevcut dosyaların yorum yoğunluğunu ve üslubunu taklit et.
- **Yeni Python bağımlılığı eklenmez.** `cryptography` `pyjwt[crypto]` üzerinden zaten kurulu, `httpx` zaten var. `pyproject.toml`'a dokunma.
- Yeni mobil bağımlılıklar yalnızca Task 8'de eklenir: `expo-auth-session`, `expo-web-browser`, `expo-crypto`. Gerekçe `TECH_STACK §2.2`'de öngörülmüş olmaları ve PKCE üretimi için gerekmeleri (`§15.4`).
- Secret değerler asla commit'lenen dosyaya yazılmaz (`§15.12`). Yalnızca `apps/api/.env` (gitignore'da, `.gitignore:24`).
- **Token'lar loglanmaz** (`§7.3`). Ne access, ne refresh, ne de authorization code.
- Spotify `Audio Features`, `Audio Analysis`, `Recommendations`, `Related Artists` endpointleri kullanılmaz ve **prob bile edilmez** (`§15.21`).
- Her dış servis çağrısında timeout ve retry tanımlıdır (`§15.10`); `prefer_ipv4_egress` ayarı her yeni httpx istemcisine geçirilir (`ROADMAP.md:186`).
- Tüm dosya yolları repo kökü (`C:\Users\sedat\source\repos\theneedledrop`) baz alınarak verilmiştir.
- Ortam değişkenleri `apps/api/.env` içinde **zaten yazılıdır** (`SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, `SPOTIFY_REDIRECT_URIS`, `TOKEN_ENCRYPTION_KEY`). Yeniden üretme.
- Expo projesi **zaten bağlıdır**: `@sedatbaturaydin/theneedledrop`, `projectId` `bfaf6083-00b0-4024-9992-9b28b2ad11f0`, `apps/mobile/app.json:42-48`. `eas init` tekrar çalıştırma.
- **Commit'ler:** repo'da henüz hiç commit yok. Task 1 Step 0 mevcut Faz 1 ağacını ilk commit olarak kaydeder; sonraki her task kendi commit'iyle biter.

---

## Dosya Yapısı

**Backend — oluşturulacak:**

| Dosya | Sorumluluk |
|---|---|
| `apps/api/app/core/crypto.py` | Fernet ile token şifreleme/çözme; anahtar yoksa `None` |
| `apps/api/app/models/streaming.py` | `StreamingConnection` ORM modeli |
| `apps/api/migrations/versions/0002_faz2a_streaming_connections.py` | Tablo migration'ı |
| `apps/api/app/schemas/integration.py` | `ProviderConnection` (repository sınır tipi) + API request/response modelleri |
| `apps/api/app/services/spotify/__init__.py` | Paket |
| `apps/api/app/services/spotify/errors.py` | Servis katmanı hata tipleri |
| `apps/api/app/services/spotify/oauth.py` | Authorize sabitleri, code exchange, refresh |
| `apps/api/app/services/spotify/client.py` | Yetkili Spotify Web API istemcisi |
| `apps/api/app/services/spotify/capabilities.py` | İzinli endpoint probu |
| `apps/api/app/services/spotify/tokens.py` | Geçerli access token üretimi (yenileme dahil) |
| `apps/api/app/api/v1/integrations.py` | Dört endpoint |
| `apps/api/tests/test_crypto.py` | Şifreleme testleri |
| `apps/api/tests/test_spotify_oauth.py` | OAuth istemcisi testleri |
| `apps/api/tests/test_spotify_capabilities.py` | Probe testleri |
| `apps/api/tests/test_spotify_tokens.py` | Token yöneticisi testleri |
| `apps/api/tests/test_integrations.py` | Endpoint testleri |

**Backend — değiştirilecek:**

| Dosya | Değişiklik |
|---|---|
| `apps/api/app/core/config.py:33-36,53-55` | `spotify_redirect_uris`, `has_spotify`, `has_token_encryption` |
| `apps/api/.env.example` | `SPOTIFY_REDIRECT_URI` → `SPOTIFY_REDIRECT_URIS` |
| `apps/api/app/models/__init__.py` | `StreamingConnection` export'u |
| `apps/api/app/repositories/protocols.py` | `StreamingConnectionRepository` |
| `apps/api/app/repositories/memory.py` | `InMemoryStreamingConnectionRepository` + cascade bağlama |
| `apps/api/app/repositories/sql.py` | `SqlStreamingConnectionRepository` |
| `apps/api/app/api/dependencies.py` | Yeni dependency'ler |
| `apps/api/app/api/v1/router.py` | `integrations` router'ı |
| `apps/api/tests/conftest.py` | Test şifreleme anahtarı, bağlantı deposu override'ı |
| `apps/api/tests/test_repositories.py` | Bağlantı deposu testleri |
| `apps/api/tests/test_account_deletion.py` | Cascade doğrulaması |

**Mobil — oluşturulacak / değiştirilecek:**

| Dosya | Değişiklik |
|---|---|
| `apps/mobile/src/lib/spotify.ts` | (yeni) PKCE auth request, redirect URI |
| `apps/mobile/src/app/spotify-callback.tsx` | (yeni) Web popup'ının auth oturumunu kapatması |
| `apps/mobile/src/app/settings/integrations.tsx` | (yeni) Bağlantı ekranı |
| `apps/mobile/src/lib/types.ts` | Spotify tipleri |
| `apps/mobile/src/lib/api.ts` | Üç yeni çağrı |
| `apps/mobile/src/app/_layout.tsx` | Yeni route kayıtları |
| `apps/mobile/src/app/index.tsx` | Bağlantı durumu satırı |
| `apps/mobile/app.json` | `android.package`, `expo-web-browser` plugin |
| `apps/mobile/eas.json` | (yeni) `development` build profili |
| `apps/mobile/package.json` | Üç Expo paketi |

---

## Task 1: Config ve token şifreleme

**Files:**
- Create: `apps/api/app/core/crypto.py`
- Modify: `apps/api/app/core/config.py:33-36`, `apps/api/app/core/config.py:53-55`
- Modify: `apps/api/.env.example`
- Test: `apps/api/tests/test_crypto.py`

**Interfaces:**
- Consumes: `app.core.config.Settings`
- Produces:
  - `app.core.crypto.TokenCipher` — `.encrypt(str) -> str`, `.decrypt(str) -> str`
  - `app.core.crypto.TokenDecryptionError(RuntimeError)`
  - `app.core.crypto.build_token_cipher(settings: Settings) -> TokenCipher | None`
  - `Settings.spotify_redirect_uris: list[str]`
  - `Settings.has_spotify -> bool`, `Settings.has_token_encryption -> bool`

- [ ] **Step 0: Repo'nun ilk commit'ini at (yalnızca hiç commit yoksa)**

```bash
git -C . rev-parse HEAD 2>/dev/null || (git add -A && git commit -m "chore: Faz 1 temel altyapı")
```

- [ ] **Step 1: Failing test yaz**

`apps/api/tests/test_crypto.py`:

```python
"""Token şifreleme testleri.

Refresh token'ın veritabanına düz metin yazılmaması bir güvenlik gereği
(docs/TECH_STACK.md §7.3), o yüzden round-trip ve anahtarsız davranış ayrı ayrı
doğrulanıyor.
"""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet

from app.core.config import Settings
from app.core.crypto import TokenDecryptionError, build_token_cipher

TEST_KEY = Fernet.generate_key().decode()


def _settings(key: str | None) -> Settings:
    return Settings(_env_file=None, token_encryption_key=key)  # type: ignore[call-arg]


def test_encrypt_decrypt_round_trip() -> None:
    cipher = build_token_cipher(_settings(TEST_KEY))
    assert cipher is not None

    ciphertext = cipher.encrypt("AQD-refresh-token")

    assert ciphertext != "AQD-refresh-token"
    assert cipher.decrypt(ciphertext) == "AQD-refresh-token"


def test_same_plaintext_encrypts_differently() -> None:
    """Fernet her şifrelemede yeni IV kullanır; aynı çıktı, eşleşme sızdırırdı."""
    cipher = build_token_cipher(_settings(TEST_KEY))
    assert cipher is not None

    assert cipher.encrypt("aynı") != cipher.encrypt("aynı")


def test_no_key_returns_none() -> None:
    assert build_token_cipher(_settings(None)) is None


def test_corrupted_ciphertext_raises() -> None:
    cipher = build_token_cipher(_settings(TEST_KEY))
    assert cipher is not None

    with pytest.raises(TokenDecryptionError):
        cipher.decrypt("bozuk-veri")


def test_wrong_key_raises() -> None:
    """Anahtar rotasyonu yok; anahtar değişirse eski token'lar sessizce geçmemeli."""
    first = build_token_cipher(_settings(TEST_KEY))
    second = build_token_cipher(_settings(Fernet.generate_key().decode()))
    assert first is not None and second is not None

    with pytest.raises(TokenDecryptionError):
        second.decrypt(first.encrypt("gizli"))
```

- [ ] **Step 2: Testin başarısız olduğunu doğrula**

Run: `cd apps/api && uv run pytest tests/test_crypto.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.core.crypto'`

- [ ] **Step 3: `app/core/crypto.py` yaz**

```python
"""Sağlayıcı token'larının şifrelenmesi.

Refresh ve access token'lar veritabanına düz metin yazılmaz (docs/TECH_STACK.md §7.3).
Fernet seçildi çünkü `cryptography` PyJWT'nin ES256 doğrulaması için zaten kurulu —
yeni bağımlılık gerekmiyor — ve authenticated, versiyonlu bir token formatı veriyor.

Anahtar yoksa `build_token_cipher` None döner ve çağıran endpoint 503 ile yanıtlar:
şifrelenemeyen bir token'ı düz saklamaktansa akışı reddetmek tercih edildi.
"""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import Settings


class TokenDecryptionError(RuntimeError):
    """Şifreli token çözülemedi — anahtar değişmiş veya veri bozulmuş olabilir."""


class TokenCipher:
    def __init__(self, key: str) -> None:
        self._fernet = Fernet(key.encode())

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode()).decode()

    def decrypt(self, ciphertext: str) -> str:
        try:
            return self._fernet.decrypt(ciphertext.encode()).decode()
        except InvalidToken as exc:
            # Mesaja ciphertext konmuyor: hata metinleri loglara düşüyor ve orada
            # token parçası görünmemeli.
            raise TokenDecryptionError("Şifreli token çözülemedi") from exc


def build_token_cipher(settings: Settings) -> TokenCipher | None:
    if not settings.token_encryption_key:
        return None
    return TokenCipher(settings.token_encryption_key)
```

- [ ] **Step 4: Testin geçtiğini doğrula**

Run: `cd apps/api && uv run pytest tests/test_crypto.py -v`
Expected: PASS (5 test)

- [ ] **Step 5: `config.py`'yi güncelle**

`apps/api/app/core/config.py:33-36` bloğunu şununla değiştir:

```python
    # --- Spotify (opsiyonel; Faz 2) ---
    spotify_client_id: str | None = None
    spotify_client_secret: str | None = None
    # Mobil, platformuna göre farklı redirect_uri kullanıyor (web'de loopback adresi,
    # native'de custom scheme). Backend, callback'te gelen değeri bu listeye karşı
    # doğrular — code'un başka bir istemciye yönlendirilmesine karşı ikinci savunma.
    spotify_redirect_uris: list[str] = Field(default_factory=list)
```

`app_env` ile `database_url` arasındaki property bloğuna (`config.py:61` civarı, `has_database`'in hemen ardına) ekle:

```python
    @property
    def has_spotify(self) -> bool:
        return bool(
            self.spotify_client_id and self.spotify_client_secret and self.spotify_redirect_uris
        )

    @property
    def has_token_encryption(self) -> bool:
        return bool(self.token_encryption_key)
```

- [ ] **Step 6: `.env.example`'ı güncelle**

`apps/api/.env.example` içindeki Spotify bloğunu şununla değiştir:

```text
# --- Spotify (Faz 2) ---
# Redirect URI'ler JSON dizisi olarak verilir (pydantic-settings karmaşık tipleri JSON
# olarak çözer). Mobil platforma göre birini kullanır; ikisi de Spotify Developer
# app'inde kayıtlı olmalıdır. localhost kabul edilmiyor, açıkça 127.0.0.1 gerekiyor.
SPOTIFY_CLIENT_ID=
SPOTIFY_CLIENT_SECRET=
SPOTIFY_REDIRECT_URIS=["http://127.0.0.1:8081/spotify-callback","theneedledrop://spotify-callback"]
```

`TOKEN_ENCRYPTION_KEY=` satırının üstüne ekle:

```text
# Fernet.generate_key() çıktısı (url-safe base64, 32 byte). Boşsa Spotify endpoint'leri
# 503 döner; token'ı şifrelemeden saklamaktansa akış reddedilir.
```

- [ ] **Step 7: Tüm testleri ve lint'i çalıştır**

Run: `pnpm api:test && pnpm api:lint && uv run --project apps/api pyright`
Expected: Faz 1'in 36 testi + 5 yeni test geçer; lint ve typecheck temiz

- [ ] **Step 8: Commit**

```bash
git add apps/api/app/core/crypto.py apps/api/app/core/config.py apps/api/.env.example apps/api/tests/test_crypto.py
git commit -m "feat(api): token şifreleme ve Spotify yapılandırma alanları"
```

---

## Task 2: `streaming_connections` modeli ve migration

**Files:**
- Create: `apps/api/app/models/streaming.py`
- Create: `apps/api/migrations/versions/0002_faz2a_streaming_connections.py`
- Modify: `apps/api/app/models/__init__.py`

**Interfaces:**
- Consumes: `app.db.base.Base`
- Produces: `app.models.StreamingConnection` — kolonlar: `id`, `user_id`, `provider`, `provider_user_id`, `encrypted_refresh_token`, `encrypted_access_token`, `access_token_expires_at`, `scopes`, `scope_version`, `capabilities_json`, `capabilities_probed_at`, `connected_at`, `disconnected_at`, `updated_at`

- [ ] **Step 1: ORM modelini yaz**

`apps/api/app/models/streaming.py`:

```python
"""Streaming sağlayıcı bağlantısı ORM modeli.

`provider` native enum yerine TEXT + CHECK: `models/generation.py`'deki `status` ile
aynı gerekçe — CHECK constraint'i değiştirmek `ALTER TYPE`'tan ucuz.

Kullanıcı başına sağlayıcı başına tek satır tutulur; yeniden bağlanma aynı satırı
günceller. Kopmada satır silinmez, `disconnected_at` yazılır ve token kolonları
NULL'lanır (docs/TECH_STACK.md §7.3 token'ların silinmesini zorunlu tutuyor,
docs/MVP.md §9 ise `disconnected_at` alanını tanımlıyor).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class StreamingConnection(Base):
    __tablename__ = "streaming_connections"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    provider_user_id: Mapped[str] = mapped_column(String(64), nullable=False)
    encrypted_refresh_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    encrypted_access_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    access_token_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Spotify'ın gerçekte verdiği scope listesi (boşlukla ayrılmış, Spotify'ın kendi
    # biçimi). İstediğimiz liste değil: kullanıcı onay ekranında bir izni reddedebilir
    # ve 2B/2D'nin "bu veriyi çekebilir miyim" sorusunun doğru cevabı budur.
    scopes: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    # İstediğimiz scope kümesinin sürümü. İleride scope eklenirse eski bağlantılar
    # scope_version < N ile bulunup yeniden yetkilendirmeye yönlendirilir (§7.3).
    scope_version: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="1")
    capabilities_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    capabilities_probed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    connected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    disconnected_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint("provider IN ('spotify')", name="provider_valid"),
        UniqueConstraint("user_id", "provider", name="uq_streaming_connections_user_provider"),
    )
```

- [ ] **Step 2: `models/__init__.py`'yi güncelle**

```python
from app.models.generation import (
    GeneratedPlaylist,
    GeneratedPlaylistItem,
    GenerationRequest,
)
from app.models.streaming import StreamingConnection
from app.models.user import User

__all__ = [
    "GeneratedPlaylist",
    "GeneratedPlaylistItem",
    "GenerationRequest",
    "StreamingConnection",
    "User",
]
```

- [ ] **Step 3: Migration'ı üret**

Run: `uv run --project apps/api alembic revision --autogenerate -m "faz2a streaming connections"`

Üretilen dosyayı `apps/api/migrations/versions/0002_faz2a_streaming_connections.py` olarak yeniden adlandır ve içindeki `revision` satırını `revision: str = '0002'`, `down_revision` satırını `down_revision: str | None = '0001'` yap.

- [ ] **Step 4: Migration içeriğini doğrula**

Dosya şu tabloyu oluşturmalı (autogenerate çıktısı bu şekilde olmalı; değilse elle düzelt):

```python
def upgrade() -> None:
    op.create_table('streaming_connections',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('provider', sa.String(length=20), nullable=False),
    sa.Column('provider_user_id', sa.String(length=64), nullable=False),
    sa.Column('encrypted_refresh_token', sa.Text(), nullable=True),
    sa.Column('encrypted_access_token', sa.Text(), nullable=True),
    sa.Column('access_token_expires_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('scopes', sa.Text(), server_default='', nullable=False),
    sa.Column('scope_version', sa.SmallInteger(), server_default='1', nullable=False),
    sa.Column('capabilities_json', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('capabilities_probed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('connected_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('disconnected_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("provider IN ('spotify')", name=op.f('ck_streaming_connections_provider_valid')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_streaming_connections_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_streaming_connections')),
    sa.UniqueConstraint('user_id', 'provider', name='uq_streaming_connections_user_provider')
    )


def downgrade() -> None:
    op.drop_table('streaming_connections')
```

- [ ] **Step 5: Migration'ın şemayla eşleştiğini doğrula**

Run: `pnpm api:migrate && pnpm api:migrate:check`
Expected: `alembic check` → "No new upgrade operations detected."

- [ ] **Step 6: Lint ve typecheck**

Run: `pnpm api:lint && uv run --project apps/api pyright`
Expected: temiz

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/models/streaming.py apps/api/app/models/__init__.py apps/api/migrations/versions/0002_faz2a_streaming_connections.py
git commit -m "feat(api): streaming_connections tablosu"
```

---

## Task 3: Bağlantı repository'si (Protocol + bellek içi + SQL)

**Files:**
- Create: `apps/api/app/schemas/integration.py`
- Modify: `apps/api/app/repositories/protocols.py`
- Modify: `apps/api/app/repositories/memory.py`
- Modify: `apps/api/app/repositories/sql.py`
- Test: `apps/api/tests/test_repositories.py` (genişletme)

**Interfaces:**
- Consumes: `app.models.StreamingConnection`
- Produces:
  - `app.schemas.integration.ProviderConnection` — pydantic modeli, alanlar: `provider: str`, `provider_user_id: str`, `encrypted_refresh_token: str | None`, `encrypted_access_token: str | None`, `access_token_expires_at: datetime | None`, `scopes: list[str]`, `scope_version: int`, `capabilities: dict[str, Any]`, `connected_at: datetime`, `disconnected_at: datetime | None`; property `is_active -> bool`
  - `app.repositories.protocols.StreamingConnectionRepository` — `upsert`, `get`, `store_access_token`, `mark_disconnected`
  - `app.repositories.memory.InMemoryStreamingConnectionRepository`
  - `app.repositories.sql.SqlStreamingConnectionRepository`
  - `InMemoryUserRepository.bind_connections(repo)` ve `.drop_user(user_id)` bağlantı deposunda

- [ ] **Step 1: Sınır tipini yaz**

`apps/api/app/schemas/integration.py`:

```python
"""Sağlayıcı entegrasyonu modelleri.

`ProviderConnection` repository sınırındaki tiptir: ORM nesnesi bu katmanın dışına
çıkmaz (app/repositories/sql.py'nin Faz 1'deki yaklaşımıyla aynı). API request/response
modelleri de burada; ikisi de küçük ve birlikte değişiyor.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class ProviderConnection(BaseModel):
    provider: str
    provider_user_id: str
    encrypted_refresh_token: str | None = None
    encrypted_access_token: str | None = None
    access_token_expires_at: datetime | None = None
    scopes: list[str] = Field(default_factory=list)
    scope_version: int = 1
    capabilities: dict[str, Any] = Field(default_factory=dict)
    connected_at: datetime
    disconnected_at: datetime | None = None

    @property
    def is_active(self) -> bool:
        return self.disconnected_at is None
```

- [ ] **Step 2: Protocol'ü ekle**

`apps/api/app/repositories/protocols.py` dosyasının sonuna ekle (import satırına
`from app.schemas.integration import ProviderConnection` de ekle):

```python
class StreamingConnectionRepository(Protocol):
    async def upsert(self, user_id: str, connection: ProviderConnection) -> ProviderConnection:
        """Bağlantıyı oluşturur veya günceller. Yeniden bağlanmada `disconnected_at`
        temizlenir; kullanıcı başına sağlayıcı başına tek satır tutulur."""
        ...

    async def get(self, user_id: str, provider: str) -> ProviderConnection | None:
        """Kopmuş bağlantılar da döner; çağıran `is_active`'e bakar."""
        ...

    async def store_access_token(
        self,
        user_id: str,
        provider: str,
        encrypted_access_token: str,
        expires_at: datetime,
    ) -> None:
        """Yenilenen access token'ı yazar. Refresh token'a dokunmaz."""
        ...

    async def mark_disconnected(self, user_id: str, provider: str) -> bool:
        """`disconnected_at` yazar ve iki token kolonunu da NULL'lar. Kayıt yoksa False."""
        ...
```

`protocols.py`'nin başındaki `from datetime import datetime` import'unu da ekle.

- [ ] **Step 3: Failing test yaz**

`apps/api/tests/test_repositories.py` içine, "Bellek içi implementasyon" bölümünün
sonuna (`test_delete_user_removes_generations`'ın ardına) ekle:

```python
# --- Bağlantı deposu -------------------------------------------------------------


def make_connection(
    provider_user_id: str = "spotify-user-1",
    disconnected: bool = False,
) -> ProviderConnection:
    now = datetime(2026, 8, 2, 12, 0, tzinfo=UTC)
    return ProviderConnection(
        provider="spotify",
        provider_user_id=provider_user_id,
        encrypted_refresh_token="gAAAAA-sifreli-refresh",
        encrypted_access_token="gAAAAA-sifreli-access",
        access_token_expires_at=now + timedelta(hours=1),
        scopes=["user-read-email", "user-top-read"],
        scope_version=1,
        capabilities={"top_artists": {"allowed": True, "status": 200}},
        connected_at=now,
        disconnected_at=now if disconnected else None,
    )


@pytest.fixture
def connections(repos) -> InMemoryStreamingConnectionRepository:
    users, _ = repos
    store = InMemoryStreamingConnectionRepository()
    users.bind_connections(store)
    return store


async def test_upsert_then_get(connections) -> None:
    await connections.upsert(USER_A, make_connection())

    fetched = await connections.get(USER_A, "spotify")
    assert fetched is not None
    assert fetched.provider_user_id == "spotify-user-1"
    assert fetched.scopes == ["user-read-email", "user-top-read"]
    assert fetched.is_active is True


async def test_get_is_scoped_to_user(connections) -> None:
    await connections.upsert(USER_A, make_connection())

    assert await connections.get(USER_B, "spotify") is None


async def test_upsert_replaces_existing(connections) -> None:
    """Yeniden bağlanma yeni satır açmaz, mevcut satırı günceller."""
    await connections.upsert(USER_A, make_connection("eski"))
    await connections.upsert(USER_A, make_connection("yeni"))

    fetched = await connections.get(USER_A, "spotify")
    assert fetched is not None
    assert fetched.provider_user_id == "yeni"


async def test_store_access_token_keeps_refresh_token(connections) -> None:
    await connections.upsert(USER_A, make_connection())
    later = datetime(2026, 8, 2, 14, 0, tzinfo=UTC)

    await connections.store_access_token(USER_A, "spotify", "gAAAAA-yeni-access", later)

    fetched = await connections.get(USER_A, "spotify")
    assert fetched is not None
    assert fetched.encrypted_access_token == "gAAAAA-yeni-access"
    assert fetched.access_token_expires_at == later
    assert fetched.encrypted_refresh_token == "gAAAAA-sifreli-refresh"


async def test_mark_disconnected_clears_tokens(connections) -> None:
    await connections.upsert(USER_A, make_connection())

    assert await connections.mark_disconnected(USER_A, "spotify") is True

    fetched = await connections.get(USER_A, "spotify")
    assert fetched is not None
    assert fetched.is_active is False
    assert fetched.encrypted_refresh_token is None
    assert fetched.encrypted_access_token is None


async def test_mark_disconnected_without_record(connections) -> None:
    assert await connections.mark_disconnected(USER_A, "spotify") is False


async def test_reconnect_after_disconnect_clears_disconnected_at(connections) -> None:
    await connections.upsert(USER_A, make_connection())
    await connections.mark_disconnected(USER_A, "spotify")

    await connections.upsert(USER_A, make_connection("yeniden"))

    fetched = await connections.get(USER_A, "spotify")
    assert fetched is not None
    assert fetched.is_active is True


async def test_delete_user_removes_connection(repos, connections) -> None:
    users, _ = repos
    await users.ensure_user(USER_A, "a@example.com")
    await connections.upsert(USER_A, make_connection())

    await users.delete_user(USER_A)

    assert await connections.get(USER_A, "spotify") is None
```

Dosyanın başındaki import'lara ekle:

```python
from datetime import UTC, datetime, timedelta

from app.repositories.memory import (
    InMemoryGenerationRepository,
    InMemoryStreamingConnectionRepository,
    InMemoryUserRepository,
)
from app.repositories.sql import (
    SqlGenerationRepository,
    SqlStreamingConnectionRepository,
    SqlUserRepository,
)
from app.schemas.integration import ProviderConnection
```

- [ ] **Step 4: Testin başarısız olduğunu doğrula**

Run: `cd apps/api && uv run pytest tests/test_repositories.py -v`
Expected: FAIL — `ImportError: cannot import name 'InMemoryStreamingConnectionRepository'`

- [ ] **Step 5: Bellek içi implementasyonu yaz**

`apps/api/app/repositories/memory.py`'ye ekle (dosya başındaki import'lara
`from datetime import UTC, datetime` ve `from app.schemas.integration import ProviderConnection`):

```python
class InMemoryStreamingConnectionRepository:
    def __init__(self) -> None:
        # (user_id, provider) → bağlantı
        self._store: dict[tuple[str, str], ProviderConnection] = {}

    async def upsert(self, user_id: str, connection: ProviderConnection) -> ProviderConnection:
        self._store[(user_id, connection.provider)] = connection
        return connection

    async def get(self, user_id: str, provider: str) -> ProviderConnection | None:
        return self._store.get((user_id, provider))

    async def store_access_token(
        self,
        user_id: str,
        provider: str,
        encrypted_access_token: str,
        expires_at: datetime,
    ) -> None:
        existing = self._store.get((user_id, provider))
        if existing is None:
            return
        self._store[(user_id, provider)] = existing.model_copy(
            update={
                "encrypted_access_token": encrypted_access_token,
                "access_token_expires_at": expires_at,
            }
        )

    async def mark_disconnected(self, user_id: str, provider: str) -> bool:
        existing = self._store.get((user_id, provider))
        if existing is None:
            return False
        self._store[(user_id, provider)] = existing.model_copy(
            update={
                "disconnected_at": datetime.now(UTC),
                "encrypted_refresh_token": None,
                "encrypted_access_token": None,
                "access_token_expires_at": None,
            }
        )
        return True

    def drop_user(self, user_id: str) -> None:
        for key in [k for k in self._store if k[0] == user_id]:
            del self._store[key]
```

`InMemoryUserRepository`'yi güncelle: `__init__`'e `self._connections: InMemoryStreamingConnectionRepository | None = None` ekle, ardından:

```python
    def bind_connections(self, connections: InMemoryStreamingConnectionRepository) -> None:
        """Silme sırasında veritabanı cascade'ini taklit edebilmek için bağlanır."""
        self._connections = connections
```

ve `delete_user` gövdesine `_generations` bloğunun ardına:

```python
        if self._connections is not None:
            self._connections.drop_user(user_id)
```

- [ ] **Step 6: SQL implementasyonunu yaz**

`apps/api/app/repositories/sql.py`'ye ekle (import'lara `from datetime import UTC, datetime`,
`from app.models import StreamingConnection`, `from app.schemas.integration import ProviderConnection`;
mevcut `from datetime import UTC` satırını genişlet):

```python
def _to_connection_schema(row: StreamingConnection) -> ProviderConnection:
    return ProviderConnection(
        provider=row.provider,
        provider_user_id=row.provider_user_id,
        encrypted_refresh_token=row.encrypted_refresh_token,
        encrypted_access_token=row.encrypted_access_token,
        access_token_expires_at=row.access_token_expires_at,
        # Spotify scope'ları boşlukla ayrılmış tek string olarak veriyor; kolonda da
        # o biçimde duruyor, sınırda listeye çevriliyor.
        scopes=row.scopes.split() if row.scopes else [],
        scope_version=row.scope_version,
        capabilities=row.capabilities_json or {},
        connected_at=row.connected_at,
        disconnected_at=row.disconnected_at,
    )


class SqlStreamingConnectionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert(self, user_id: str, connection: ProviderConnection) -> ProviderConnection:
        values = {
            "user_id": _to_uuid(user_id),
            "provider": connection.provider,
            "provider_user_id": connection.provider_user_id,
            "encrypted_refresh_token": connection.encrypted_refresh_token,
            "encrypted_access_token": connection.encrypted_access_token,
            "access_token_expires_at": connection.access_token_expires_at,
            "scopes": " ".join(connection.scopes),
            "scope_version": connection.scope_version,
            "capabilities_json": connection.capabilities,
            "capabilities_probed_at": datetime.now(UTC) if connection.capabilities else None,
        }
        statement = (
            insert(StreamingConnection)
            .values(**values)
            .on_conflict_do_update(
                index_elements=[StreamingConnection.user_id, StreamingConnection.provider],
                # Yeniden bağlanma aynı satırı canlandırır: disconnected_at temizlenir,
                # connected_at yeni bağlantı anına çekilir.
                set_={
                    **{k: v for k, v in values.items() if k not in ("user_id", "provider")},
                    "disconnected_at": None,
                    "connected_at": func.now(),
                    "updated_at": func.now(),
                },
            )
            .returning(StreamingConnection)
        )
        result = await self.session.execute(statement)
        row = result.scalar_one()
        await self.session.commit()
        return _to_connection_schema(row)

    async def get(self, user_id: str, provider: str) -> ProviderConnection | None:
        result = await self.session.execute(
            select(StreamingConnection).where(
                StreamingConnection.user_id == _to_uuid(user_id),
                StreamingConnection.provider == provider,
            )
        )
        row = result.scalar_one_or_none()
        return None if row is None else _to_connection_schema(row)

    async def store_access_token(
        self,
        user_id: str,
        provider: str,
        encrypted_access_token: str,
        expires_at: datetime,
    ) -> None:
        await self.session.execute(
            update(StreamingConnection)
            .where(
                StreamingConnection.user_id == _to_uuid(user_id),
                StreamingConnection.provider == provider,
            )
            .values(
                encrypted_access_token=encrypted_access_token,
                access_token_expires_at=expires_at,
                updated_at=func.now(),
            )
        )
        await self.session.commit()

    async def mark_disconnected(self, user_id: str, provider: str) -> bool:
        result = cast(
            "CursorResult[Any]",
            await self.session.execute(
                update(StreamingConnection)
                .where(
                    StreamingConnection.user_id == _to_uuid(user_id),
                    StreamingConnection.provider == provider,
                )
                .values(
                    disconnected_at=func.now(),
                    # §7.3: bağlantı kaldırıldığında token'lar silinmelidir.
                    encrypted_refresh_token=None,
                    encrypted_access_token=None,
                    access_token_expires_at=None,
                    updated_at=func.now(),
                )
            ),
        )
        await self.session.commit()
        return result.rowcount > 0
```

`sql.py`'nin `from sqlalchemy import ...` satırına `update` ekle.

- [ ] **Step 7: Bellek içi testlerin geçtiğini doğrula**

Run: `cd apps/api && uv run pytest tests/test_repositories.py -v`
Expected: PASS — 8 yeni bellek içi test dahil

- [ ] **Step 8: SQL testlerini ekle**

`apps/api/tests/test_repositories.py`'nin sonuna ekle:

```python
@pytest.fixture
async def sql_connections(
    _migrated_database: str,
) -> AsyncIterator[tuple[SqlUserRepository, SqlStreamingConnectionRepository]]:
    engine = create_async_engine(_migrated_database, poolclass=NullPool)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        await session.execute(text("TRUNCATE TABLE users CASCADE"))
        await session.commit()
        yield SqlUserRepository(session), SqlStreamingConnectionRepository(session)
    await engine.dispose()


@requires_db
async def test_sql_upsert_then_get(sql_connections) -> None:
    users, connections = sql_connections
    await users.ensure_user(USER_A, "a@example.com")

    await connections.upsert(USER_A, make_connection())

    fetched = await connections.get(USER_A, "spotify")
    assert fetched is not None
    assert fetched.provider_user_id == "spotify-user-1"
    assert fetched.scopes == ["user-read-email", "user-top-read"]
    assert fetched.capabilities == {"top_artists": {"allowed": True, "status": 200}}


@requires_db
async def test_sql_upsert_keeps_single_row(sql_connections) -> None:
    users, connections = sql_connections
    await users.ensure_user(USER_A, None)

    await connections.upsert(USER_A, make_connection("eski"))
    await connections.upsert(USER_A, make_connection("yeni"))

    result = await connections.session.execute(select(StreamingConnection))
    rows = result.scalars().all()
    assert len(rows) == 1
    assert rows[0].provider_user_id == "yeni"


@requires_db
async def test_sql_mark_disconnected_clears_tokens(sql_connections) -> None:
    users, connections = sql_connections
    await users.ensure_user(USER_A, None)
    await connections.upsert(USER_A, make_connection())

    assert await connections.mark_disconnected(USER_A, "spotify") is True

    fetched = await connections.get(USER_A, "spotify")
    assert fetched is not None
    assert fetched.is_active is False
    assert fetched.encrypted_refresh_token is None


@requires_db
async def test_sql_delete_user_cascades_to_connection(sql_connections) -> None:
    users, connections = sql_connections
    await users.ensure_user(USER_A, None)
    await connections.upsert(USER_A, make_connection())

    await users.delete_user(USER_A)

    assert await connections.get(USER_A, "spotify") is None
```

Dosya başındaki `from app.models import User` satırını `from app.models import StreamingConnection, User` yap.

- [ ] **Step 9: SQL testlerini çalıştır**

Run (PowerShell): `$env:TEST_DATABASE_URL="<atılabilir postgres URL>"; cd apps/api && uv run pytest tests/test_repositories.py -v`
Expected: PASS — SQL testleri artık atlanmıyor

`TEST_DATABASE_URL` yoksa testler atlanır; bu kabul edilebilir, CI çalıştıracak.

- [ ] **Step 10: Tüm testler, lint, typecheck**

Run: `pnpm api:test && pnpm api:lint && uv run --project apps/api pyright`
Expected: temiz

- [ ] **Step 11: Commit**

```bash
git add apps/api/app/schemas/integration.py apps/api/app/repositories apps/api/tests/test_repositories.py
git commit -m "feat(api): streaming bağlantı repository'si"
```

---

## Task 4: Spotify OAuth istemcisi

**Files:**
- Create: `apps/api/app/services/spotify/__init__.py`
- Create: `apps/api/app/services/spotify/errors.py`
- Create: `apps/api/app/services/spotify/oauth.py`
- Test: `apps/api/tests/test_spotify_oauth.py`

**Interfaces:**
- Consumes: yok (saf HTTP)
- Produces:
  - `app.services.spotify.errors.SpotifyAuthError` — geçersiz code/redirect (→ 400)
  - `app.services.spotify.errors.SpotifyReauthRequired` — refresh token reddedildi
  - `app.services.spotify.errors.SpotifyUnavailable` — 5xx/timeout (→ 502)
  - `app.services.spotify.errors.SpotifyNotConnected` — bağlantı yok/kopmuş
  - `app.services.spotify.oauth.AUTHORIZE_ENDPOINT: str`, `SCOPES: list[str]`, `SCOPE_VERSION: int`
  - `app.services.spotify.oauth.SpotifyTokens` — dataclass: `access_token: str`, `refresh_token: str | None`, `expires_in: int`, `scopes: list[str]`
  - `app.services.spotify.oauth.SpotifyOAuthClient(client_id, client_secret, *, prefer_ipv4=False, transport=None)` — `.exchange_code(code, code_verifier, redirect_uri) -> SpotifyTokens`, `.refresh(refresh_token) -> SpotifyTokens`

- [ ] **Step 1: Failing test yaz**

`apps/api/tests/test_spotify_oauth.py`:

```python
"""Spotify OAuth istemcisi testleri.

Gerçek ağa çıkılmıyor: httpx.MockTransport ile sahte yanıtlar veriliyor. Böylece
yeni bir test bağımlılığı eklemeden hata yollarını da deterministik test edebiliyoruz.
"""

from __future__ import annotations

import httpx
import pytest

from app.services.spotify.errors import (
    SpotifyAuthError,
    SpotifyReauthRequired,
    SpotifyUnavailable,
)
from app.services.spotify.oauth import SpotifyOAuthClient


def make_client(handler) -> SpotifyOAuthClient:
    return SpotifyOAuthClient(
        client_id="test-id",
        client_secret="test-secret",
        transport=httpx.MockTransport(handler),
    )


async def test_exchange_code_returns_tokens() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(httpx.QueryParams(request.content.decode())))
        return httpx.Response(
            200,
            json={
                "access_token": "BQA-access",
                "refresh_token": "AQD-refresh",
                "expires_in": 3600,
                "scope": "user-read-email user-top-read",
                "token_type": "Bearer",
            },
        )

    tokens = await make_client(handler).exchange_code(
        code="kod", code_verifier="verifier", redirect_uri="theneedledrop://spotify-callback"
    )

    assert tokens.access_token == "BQA-access"
    assert tokens.refresh_token == "AQD-refresh"
    assert tokens.expires_in == 3600
    assert tokens.scopes == ["user-read-email", "user-top-read"]
    assert captured["grant_type"] == "authorization_code"
    assert captured["code_verifier"] == "verifier"
    assert captured["redirect_uri"] == "theneedledrop://spotify-callback"


async def test_exchange_code_rejects_used_code() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "invalid_grant"})

    with pytest.raises(SpotifyAuthError):
        await make_client(handler).exchange_code(
            code="kullanilmis", code_verifier="v", redirect_uri="x"
        )


async def test_refresh_returns_new_access_token() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"access_token": "BQA-yeni", "expires_in": 3600, "scope": "user-top-read"},
        )

    tokens = await make_client(handler).refresh("AQD-refresh")

    assert tokens.access_token == "BQA-yeni"
    # Spotify refresh yanıtında yeni refresh token vermeyebilir; eskisi korunmalı.
    assert tokens.refresh_token is None


async def test_refresh_raises_reauth_when_revoked() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "invalid_grant"})

    with pytest.raises(SpotifyReauthRequired):
        await make_client(handler).refresh("iptal-edilmis")


async def test_retries_once_on_rate_limit() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json={"access_token": "BQA", "expires_in": 3600, "scope": ""})

    tokens = await make_client(handler).refresh("AQD-refresh")

    assert tokens.access_token == "BQA"
    assert len(calls) == 2


async def test_gives_up_after_second_rate_limit() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "0"})

    with pytest.raises(SpotifyUnavailable):
        await make_client(handler).refresh("AQD-refresh")


async def test_server_error_is_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    with pytest.raises(SpotifyUnavailable):
        await make_client(handler).exchange_code(code="k", code_verifier="v", redirect_uri="x")


async def test_timeout_is_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("zaman aşımı")

    with pytest.raises(SpotifyUnavailable):
        await make_client(handler).exchange_code(code="k", code_verifier="v", redirect_uri="x")
```

- [ ] **Step 2: Testin başarısız olduğunu doğrula**

Run: `cd apps/api && uv run pytest tests/test_spotify_oauth.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.spotify'`

- [ ] **Step 3: Hata tiplerini yaz**

`apps/api/app/services/spotify/__init__.py`: boş dosya.

`apps/api/app/services/spotify/errors.py`:

```python
"""Spotify servis katmanı hataları.

Servis katmanı HTTPException fırlatmaz: endpoint'ler bu tipleri kendi durum
koduna çevirir. Böylece servisler FastAPI'den bağımsız kalır ve doğrudan
unit test edilebilir (docs/TECH_STACK.md §5.3'ün öneri motoru için koyduğu
ilkenin aynısı).
"""

from __future__ import annotations


class SpotifyError(Exception):
    """Tüm Spotify servis hatalarının ortak atası."""


class SpotifyAuthError(SpotifyError):
    """Authorization code geçersiz, kullanılmış ya da redirect_uri eşleşmiyor. → 400"""


class SpotifyReauthRequired(SpotifyError):
    """Refresh token reddedildi; kullanıcı yeniden yetkilendirmeli. → 409"""


class SpotifyUnavailable(SpotifyError):
    """Spotify 5xx döndü, zaman aşımına uğradı veya rate limit'te ısrar etti. → 502"""


class SpotifyNotConnected(SpotifyError):
    """Kullanıcının aktif Spotify bağlantısı yok. → 409"""
```

- [ ] **Step 4: OAuth istemcisini yaz**

`apps/api/app/services/spotify/oauth.py`:

```python
"""Spotify OAuth token uçları.

Bu modül veritabanını ve FastAPI'yi bilmez; yalnızca HTTP konuşur. Authorization
Code with PKCE akışında code'u mobil alır, exchange burada yapılır — client_secret
cihaza inmesin diye (docs/TECH_STACK.md §7.2).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

import httpx

from app.services.spotify.errors import (
    SpotifyAuthError,
    SpotifyReauthRequired,
    SpotifyUnavailable,
)

AUTHORIZE_ENDPOINT = "https://accounts.spotify.com/authorize"
TOKEN_ENDPOINT = "https://accounts.spotify.com/api/token"

# Tek onay ekranında isteniyor: Spotify artımlı onayı iyi desteklemiyor ve ikinci kez
# sormak kullanıcıyı akışa geri sokar. Her scope'un hangi faz için olduğu
# docs/superpowers/specs/2026-08-02-faz2a-spotify-baglanti-design.md §5'te.
SCOPES = [
    "user-read-email",
    "user-top-read",
    "user-read-recently-played",
    "user-library-read",
    "playlist-modify-public",
    "playlist-modify-private",
]
SCOPE_VERSION = 1

# 20 sn: yavaş DNS çözümlemesi olan geliştirme makinelerinde 10 sn yetmiyordu
# (bkz. Settings.prefer_ipv4_egress ve app/services/auth/admin.py).
_TIMEOUT = httpx.Timeout(20.0)

# Rate limit'te tek yeniden deneme. Daha fazlası kullanıcıyı bekletir; token exchange
# kullanıcı akışının ortasında duruyor.
_MAX_RETRY_AFTER_SECONDS = 10.0


@dataclass(frozen=True)
class SpotifyTokens:
    access_token: str
    expires_in: int
    # Refresh akışında Spotify yeni bir refresh token vermeyebilir; o durumda eskisi
    # korunur, bu yüzden None olabilir.
    refresh_token: str | None = None
    scopes: list[str] = field(default_factory=list)


class SpotifyOAuthClient:
    def __init__(
        self,
        client_id: str,
        client_secret: str,
        *,
        prefer_ipv4: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._prefer_ipv4 = prefer_ipv4
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        if self._transport is not None:
            return httpx.AsyncClient(timeout=_TIMEOUT, transport=self._transport)
        if not self._prefer_ipv4:
            return httpx.AsyncClient(timeout=_TIMEOUT)
        # Yerel adresi IPv4'e bağlamak çözümlemeyi AF_INET'e indirger ve AAAA
        # sorgusunun zaman aşımını beklemekten kurtarır.
        return httpx.AsyncClient(
            timeout=_TIMEOUT,
            transport=httpx.AsyncHTTPTransport(local_address="0.0.0.0"),
        )

    async def exchange_code(
        self, code: str, code_verifier: str, redirect_uri: str
    ) -> SpotifyTokens:
        return await self._post_token(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "code_verifier": code_verifier,
            },
            on_rejected=SpotifyAuthError("Yetkilendirme kodu geçersiz veya süresi dolmuş"),
        )

    async def refresh(self, refresh_token: str) -> SpotifyTokens:
        return await self._post_token(
            {"grant_type": "refresh_token", "refresh_token": refresh_token},
            on_rejected=SpotifyReauthRequired("Spotify bağlantısı yeniden kurulmalı"),
        )

    async def _post_token(
        self, data: dict[str, str], *, on_rejected: Exception
    ) -> SpotifyTokens:
        response = await self._post_with_retry(data)

        if response.status_code == httpx.codes.BAD_REQUEST:
            # Spotify'ın error_description'ı yanıta konmaz; kullanıcıya faydası yok ve
            # code parçası içerebilir (§7.3 token loglama yasağının ruhu).
            raise on_rejected
        if response.status_code >= httpx.codes.INTERNAL_SERVER_ERROR:
            raise SpotifyUnavailable("Spotify şu anda yanıt vermiyor")
        if response.status_code != httpx.codes.OK:
            raise on_rejected

        payload = response.json()
        scope = payload.get("scope") or ""
        return SpotifyTokens(
            access_token=payload["access_token"],
            expires_in=int(payload.get("expires_in", 3600)),
            refresh_token=payload.get("refresh_token"),
            scopes=scope.split(),
        )

    async def _post_with_retry(self, data: dict[str, str]) -> httpx.Response:
        attempt = 0
        while True:
            try:
                async with self._client() as client:
                    response = await client.post(
                        TOKEN_ENDPOINT,
                        data=data,
                        # Client credentials gövdede değil Basic auth başlığında:
                        # Spotify'ın önerdiği biçim ve secret query string'e sızmaz.
                        auth=(self._client_id, self._client_secret),
                        headers={"Content-Type": "application/x-www-form-urlencoded"},
                    )
            except httpx.HTTPError as exc:
                raise SpotifyUnavailable("Spotify'a bağlanılamadı") from exc

            if response.status_code != httpx.codes.TOO_MANY_REQUESTS or attempt >= 1:
                if response.status_code == httpx.codes.TOO_MANY_REQUESTS:
                    raise SpotifyUnavailable("Spotify istek sınırına takıldı")
                return response

            attempt += 1
            await asyncio.sleep(_retry_after_seconds(response))


def _retry_after_seconds(response: httpx.Response) -> float:
    """Retry-After başlığını saniyeye çevirir; makul olmayan değerleri kırpar."""
    raw = response.headers.get("Retry-After", "1")
    try:
        seconds = float(raw)
    except ValueError:
        seconds = 1.0
    return min(max(seconds, 0.0), _MAX_RETRY_AFTER_SECONDS)
```

- [ ] **Step 5: Testlerin geçtiğini doğrula**

Run: `cd apps/api && uv run pytest tests/test_spotify_oauth.py -v`
Expected: PASS (8 test)

- [ ] **Step 6: Lint ve typecheck**

Run: `pnpm api:lint && uv run --project apps/api pyright`
Expected: temiz

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/services/spotify apps/api/tests/test_spotify_oauth.py
git commit -m "feat(api): Spotify OAuth token istemcisi"
```

---

## Task 5: Spotify API istemcisi ve capability probe

**Files:**
- Create: `apps/api/app/services/spotify/client.py`
- Create: `apps/api/app/services/spotify/capabilities.py`
- Test: `apps/api/tests/test_spotify_capabilities.py`

**Interfaces:**
- Consumes: `app.services.spotify.errors`
- Produces:
  - `app.services.spotify.client.SpotifyUser` — dataclass: `id: str`, `display_name: str | None`
  - `app.services.spotify.client.SpotifyClient(access_token, *, prefer_ipv4=False, transport=None)` — `.get_current_user() -> SpotifyUser`, `.probe(path: str, params: dict[str, str | int]) -> int`
  - `app.services.spotify.capabilities.PROBES: dict[str, tuple[str, dict[str, str | int]]]`
  - `app.services.spotify.capabilities.probe_capabilities(client) -> dict[str, dict[str, object]]`

- [ ] **Step 1: Failing test yaz**

`apps/api/tests/test_spotify_capabilities.py`:

```python
"""Capability probe testleri.

MVP.md §8.3 bağlantı sonrası kullanılabilir endpoint'lerin kaydedilmesini istiyor.
MVP.md §8.10 ise erişim değişikliğinin akışı kırmamasını: probe hatası bağlantıyı
düşürmemeli.
"""

from __future__ import annotations

import httpx

from app.services.spotify.capabilities import PROBES, probe_capabilities
from app.services.spotify.client import SpotifyClient

FORBIDDEN_PATHS = (
    "audio-features",
    "audio-analysis",
    "recommendations",
    "related-artists",
)


def make_client(handler) -> SpotifyClient:
    return SpotifyClient(access_token="BQA-access", transport=httpx.MockTransport(handler))


def test_forbidden_endpoints_are_never_probed() -> None:
    """TECH_STACK §15.21: bu endpoint'lere bağımlılık eklenmez, probe da eklenmez."""
    probed = " ".join(path for path, _ in PROBES.values())

    for forbidden in FORBIDDEN_PATHS:
        assert forbidden not in probed


async def test_all_allowed_reports_true() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    result = await probe_capabilities(make_client(handler))

    assert set(result) == set(PROBES)
    assert all(entry["allowed"] is True for entry in result.values())


async def test_forbidden_endpoint_reports_false() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "top" in request.url.path:
            return httpx.Response(403, json={})
        return httpx.Response(200, json={})

    result = await probe_capabilities(make_client(handler))

    assert result["top_artists"] == {"allowed": False, "status": 403}
    assert result["search"]["allowed"] is True


async def test_network_failure_reports_status_zero() -> None:
    """Ağ hatası bağlantıyı düşürmemeli; yetenek 'bilinmiyor' olarak işaretlenir."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("zaman aşımı")

    result = await probe_capabilities(make_client(handler))

    assert all(entry == {"allowed": False, "status": 0} for entry in result.values())


async def test_get_current_user_returns_identity() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer BQA-access"
        return httpx.Response(200, json={"id": "spotify-user-1", "display_name": "Sedat"})

    user = await make_client(handler).get_current_user()

    assert user.id == "spotify-user-1"
    assert user.display_name == "Sedat"
```

- [ ] **Step 2: Testin başarısız olduğunu doğrula**

Run: `cd apps/api && uv run pytest tests/test_spotify_capabilities.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.spotify.client'`

- [ ] **Step 3: `client.py`'yi yaz**

```python
"""Yetkili Spotify Web API istemcisi.

Faz 2A'da yalnızca kimlik okuma ve capability probe var. Dinleme verisi metotları
2B'de eklenecek ve `MusicProvider` Protocol'ü o zaman bu sınıftan çıkarılacak —
bugün tek metotlu spekülatif bir arayüz olurdu (docs/TECH_STACK.md §15.3).
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from app.services.spotify.errors import SpotifyUnavailable

API_BASE_URL = "https://api.spotify.com"

_TIMEOUT = httpx.Timeout(20.0)


@dataclass(frozen=True)
class SpotifyUser:
    id: str
    display_name: str | None


class SpotifyClient:
    def __init__(
        self,
        access_token: str,
        *,
        prefer_ipv4: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._access_token = access_token
        self._prefer_ipv4 = prefer_ipv4
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        headers = {"Authorization": f"Bearer {self._access_token}"}
        if self._transport is not None:
            return httpx.AsyncClient(
                timeout=_TIMEOUT, transport=self._transport, headers=headers
            )
        if not self._prefer_ipv4:
            return httpx.AsyncClient(timeout=_TIMEOUT, headers=headers)
        return httpx.AsyncClient(
            timeout=_TIMEOUT,
            headers=headers,
            transport=httpx.AsyncHTTPTransport(local_address="0.0.0.0"),
        )

    async def get_current_user(self) -> SpotifyUser:
        try:
            async with self._client() as client:
                response = await client.get(f"{API_BASE_URL}/v1/me")
        except httpx.HTTPError as exc:
            raise SpotifyUnavailable("Spotify'a bağlanılamadı") from exc

        if response.status_code != httpx.codes.OK:
            raise SpotifyUnavailable("Spotify kullanıcı bilgisi alınamadı")

        payload = response.json()
        return SpotifyUser(id=payload["id"], display_name=payload.get("display_name"))

    async def probe(self, path: str, params: dict[str, str | int]) -> int:
        """Endpoint'in durum kodunu döndürür; ağ hatasında 0.

        Hata fırlatmıyor çünkü tek çağıranı capability probe'u ve orada her sonuç
        (erişilemedi dahil) kaydedilecek bir bilgi.
        """
        try:
            async with self._client() as client:
                response = await client.get(f"{API_BASE_URL}{path}", params=params)
        except httpx.HTTPError:
            return 0
        return response.status_code
```

- [ ] **Step 4: `capabilities.py`'yi yaz**

```python
"""Spotify capability probe'u.

MVP.md §8.3: bağlantı kurulduğunda kullanılabilir endpoint'ler kaydedilmeli, böylece
Spotify tarafındaki erişim daralması öneri motorunu sessizce kırmasın.

Yalnızca gerçekten kullandığımız endpoint'ler problanır. Audio Features, Audio
Analysis, Recommendations ve Related Artists bilinçli olarak listede yok
(docs/TECH_STACK.md §15.21) — onlara bağımlılık kurmuyoruz, varlıklarını
sorgulamamıza da gerek yok.

Probe'lar paralel çalışıyor: bu geliştirme makinesinde her dış çağrı yavaş DNS
nedeniyle gecikiyor ve sıralı üç istek bağlantı akışını kabul edilemez biçimde
uzatırdı (bkz. docs/ROADMAP.md "Ortam notu").
"""

from __future__ import annotations

import asyncio

from app.services.spotify.client import SpotifyClient

PROBES: dict[str, tuple[str, dict[str, str | int]]] = {
    "top_artists": ("/v1/me/top/artists", {"limit": 1}),
    "recently_played": ("/v1/me/player/recently-played", {"limit": 1}),
    "search": ("/v1/search", {"q": "a", "type": "track", "limit": 1}),
}


async def probe_capabilities(client: SpotifyClient) -> dict[str, dict[str, object]]:
    names = list(PROBES)
    statuses = await asyncio.gather(
        *(client.probe(path, params) for path, params in PROBES.values())
    )
    return {
        name: {"allowed": status == 200, "status": status}
        for name, status in zip(names, statuses, strict=True)
    }
```

- [ ] **Step 5: Testlerin geçtiğini doğrula**

Run: `cd apps/api && uv run pytest tests/test_spotify_capabilities.py -v`
Expected: PASS (5 test)

- [ ] **Step 6: Lint ve typecheck**

Run: `pnpm api:lint && uv run --project apps/api pyright`
Expected: temiz

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/services/spotify/client.py apps/api/app/services/spotify/capabilities.py apps/api/tests/test_spotify_capabilities.py
git commit -m "feat(api): Spotify API istemcisi ve capability probe"
```

---

## Task 6: Token yöneticisi

**Files:**
- Create: `apps/api/app/services/spotify/tokens.py`
- Test: `apps/api/tests/test_spotify_tokens.py`

**Interfaces:**
- Consumes: `StreamingConnectionRepository`, `TokenCipher`, `SpotifyOAuthClient`, `app.services.spotify.errors`
- Produces: `app.services.spotify.tokens.SpotifyTokenManager(connections, cipher, oauth)` — `.get_access_token(user_id: str) -> str`

**Not:** Bu modülün 2A'da HTTP çağıranı yoktur; ilk kullanıcısı 2B'dir (spec §2 "Kasıtlı sapmalar"). Bugün yazılmasının nedeni, token yenileme mantığının `SpotifyClient`'ın içine sızmasını engellemek.

- [ ] **Step 1: Failing test yaz**

`apps/api/tests/test_spotify_tokens.py`:

```python
"""Access token yenileme testleri.

Bu modülün 2A'da HTTP çağıranı yok — ilk kullanıcısı 2B. Davranışı burada doğrudan
unit test ediliyor ki o zaman güvenilir bir temel üzerine inşa edilsin.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.fernet import Fernet

from app.core.crypto import TokenCipher
from app.repositories.memory import InMemoryStreamingConnectionRepository
from app.schemas.integration import ProviderConnection
from app.services.spotify.errors import SpotifyNotConnected, SpotifyReauthRequired
from app.services.spotify.oauth import SpotifyTokens
from app.services.spotify.tokens import SpotifyTokenManager

USER = str(uuid.uuid4())
CIPHER = TokenCipher(Fernet.generate_key().decode())


class FakeOAuth:
    """Yalnızca refresh çağrılıyor mu, kaç kez çağrılıyor onu ölçer."""

    def __init__(self, tokens: SpotifyTokens | None = None, error: Exception | None = None) -> None:
        self.tokens = tokens
        self.error = error
        self.calls = 0

    async def refresh(self, refresh_token: str) -> SpotifyTokens:
        self.calls += 1
        if self.error is not None:
            raise self.error
        assert self.tokens is not None
        return self.tokens


def make_connection(expires_in_minutes: int) -> ProviderConnection:
    now = datetime.now(UTC)
    return ProviderConnection(
        provider="spotify",
        provider_user_id="spotify-user-1",
        encrypted_refresh_token=CIPHER.encrypt("AQD-refresh"),
        encrypted_access_token=CIPHER.encrypt("BQA-mevcut"),
        access_token_expires_at=now + timedelta(minutes=expires_in_minutes),
        scopes=["user-top-read"],
        connected_at=now,
    )


@pytest.fixture
def connections() -> InMemoryStreamingConnectionRepository:
    return InMemoryStreamingConnectionRepository()


async def test_valid_token_is_returned_without_refresh(connections) -> None:
    await connections.upsert(USER, make_connection(expires_in_minutes=30))
    oauth = FakeOAuth()

    token = await SpotifyTokenManager(connections, CIPHER, oauth).get_access_token(USER)

    assert token == "BQA-mevcut"
    assert oauth.calls == 0


async def test_expired_token_is_refreshed_and_stored(connections) -> None:
    await connections.upsert(USER, make_connection(expires_in_minutes=-5))
    oauth = FakeOAuth(SpotifyTokens(access_token="BQA-yeni", expires_in=3600))

    token = await SpotifyTokenManager(connections, CIPHER, oauth).get_access_token(USER)

    assert token == "BQA-yeni"
    assert oauth.calls == 1

    stored = await connections.get(USER, "spotify")
    assert stored is not None
    assert stored.encrypted_access_token is not None
    assert CIPHER.decrypt(stored.encrypted_access_token) == "BQA-yeni"
    assert stored.access_token_expires_at is not None
    assert stored.access_token_expires_at > datetime.now(UTC)


async def test_token_expiring_within_skew_is_refreshed(connections) -> None:
    """Süresine 30 sn kalan token yenilenir; aksi halde istek yolda ölürdü."""
    await connections.upsert(USER, make_connection(expires_in_minutes=0))
    oauth = FakeOAuth(SpotifyTokens(access_token="BQA-yeni", expires_in=3600))

    assert await SpotifyTokenManager(connections, CIPHER, oauth).get_access_token(USER) == "BQA-yeni"


async def test_missing_connection_raises_not_connected(connections) -> None:
    with pytest.raises(SpotifyNotConnected):
        await SpotifyTokenManager(connections, CIPHER, FakeOAuth()).get_access_token(USER)


async def test_disconnected_connection_raises_not_connected(connections) -> None:
    await connections.upsert(USER, make_connection(expires_in_minutes=30))
    await connections.mark_disconnected(USER, "spotify")

    with pytest.raises(SpotifyNotConnected):
        await SpotifyTokenManager(connections, CIPHER, FakeOAuth()).get_access_token(USER)


async def test_revoked_refresh_token_disconnects(connections) -> None:
    """Kullanıcı yetkiyi Spotify tarafından iptal ettiyse bağlantı kapatılır."""
    await connections.upsert(USER, make_connection(expires_in_minutes=-5))
    oauth = FakeOAuth(error=SpotifyReauthRequired("iptal"))

    with pytest.raises(SpotifyReauthRequired):
        await SpotifyTokenManager(connections, CIPHER, oauth).get_access_token(USER)

    stored = await connections.get(USER, "spotify")
    assert stored is not None
    assert stored.is_active is False
    assert stored.encrypted_refresh_token is None
```

- [ ] **Step 2: Testin başarısız olduğunu doğrula**

Run: `cd apps/api && uv run pytest tests/test_spotify_tokens.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.spotify.tokens'`

- [ ] **Step 3: `tokens.py`'yi yaz**

```python
"""Geçerli Spotify access token'ının tek kaynağı.

Her Spotify çağrısı token'ı buradan alır; yenileme mantığı istemcilere dağılmaz.
2A'da HTTP çağıranı yok — ilk kullanıcısı 2B'nin dinleme verisi senkronizasyonu.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Protocol

from app.core.crypto import TokenCipher
from app.repositories.protocols import StreamingConnectionRepository
from app.services.spotify.errors import SpotifyNotConnected, SpotifyReauthRequired
from app.services.spotify.oauth import SpotifyTokens

PROVIDER = "spotify"

# Süresine bu kadar kalan token yenilenir: istek yola çıktıktan sonra sona ermesin.
_EXPIRY_SKEW = timedelta(seconds=60)


class _Refresher(Protocol):
    async def refresh(self, refresh_token: str) -> SpotifyTokens: ...


class SpotifyTokenManager:
    def __init__(
        self,
        connections: StreamingConnectionRepository,
        cipher: TokenCipher,
        oauth: _Refresher,
    ) -> None:
        self._connections = connections
        self._cipher = cipher
        self._oauth = oauth

    async def get_access_token(self, user_id: str) -> str:
        connection = await self._connections.get(user_id, PROVIDER)
        if connection is None or not connection.is_active:
            raise SpotifyNotConnected("Spotify hesabı bağlı değil")
        if connection.encrypted_refresh_token is None:
            raise SpotifyNotConnected("Spotify hesabı bağlı değil")

        if (
            connection.encrypted_access_token is not None
            and connection.access_token_expires_at is not None
            and connection.access_token_expires_at - _EXPIRY_SKEW > datetime.now(UTC)
        ):
            return self._cipher.decrypt(connection.encrypted_access_token)

        refresh_token = self._cipher.decrypt(connection.encrypted_refresh_token)
        try:
            tokens = await self._oauth.refresh(refresh_token)
        except SpotifyReauthRequired:
            # Refresh token artık geçersiz; saklamaya devam etmenin faydası yok ve
            # kullanıcıya "yeniden bağlan" diyebilmemiz için durumu kaydetmeliyiz.
            await self._connections.mark_disconnected(user_id, PROVIDER)
            raise

        expires_at = datetime.now(UTC) + timedelta(seconds=tokens.expires_in)
        await self._connections.store_access_token(
            user_id, PROVIDER, self._cipher.encrypt(tokens.access_token), expires_at
        )
        return tokens.access_token
```

- [ ] **Step 4: Testlerin geçtiğini doğrula**

Run: `cd apps/api && uv run pytest tests/test_spotify_tokens.py -v`
Expected: PASS (6 test)

- [ ] **Step 5: Lint ve typecheck**

Run: `pnpm api:lint && uv run --project apps/api pyright`
Expected: temiz

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/services/spotify/tokens.py apps/api/tests/test_spotify_tokens.py
git commit -m "feat(api): Spotify access token yenileme yöneticisi"
```

---

## Task 7: Entegrasyon endpoint'leri

**Files:**
- Create: `apps/api/app/api/v1/integrations.py`
- Modify: `apps/api/app/schemas/integration.py` (API modelleri eklenir)
- Modify: `apps/api/app/api/dependencies.py`
- Modify: `apps/api/app/api/v1/router.py`
- Modify: `apps/api/tests/conftest.py`
- Modify: `apps/api/tests/test_account_deletion.py`
- Test: `apps/api/tests/test_integrations.py`

**Interfaces:**
- Consumes: Task 1-6'nın tamamı
- Produces:
  - `SpotifyConnectConfig` — `client_id: str`, `scopes: list[str]`, `scope_version: int`, `authorize_endpoint: str`
  - `SpotifyCallbackRequest` — `code: str`, `code_verifier: str`, `redirect_uri: str`
  - `SpotifyStatus` — `configured: bool`, `connected: bool`, `provider_user_id: str | None`, `scopes: list[str]`, `scope_version: int | None`, `connected_at: datetime | None`, `capabilities: dict[str, Any]`
  - `app.api.dependencies.StreamingConnectionRepoDep`, `TokenCipherDep`, `SpotifyOAuthDep`

- [ ] **Step 1: API modellerini ekle**

`apps/api/app/schemas/integration.py`'nin sonuna:

```python
class SpotifyConnectConfig(BaseModel):
    """Mobilin PKCE isteğini kurabilmesi için gereken yapılandırma.

    Authorize URL'i backend üretmiyor: code_verifier mobilde üretiliyor ve orada
    kalıyor. Scope listesini yine de sunucu veriyor ki mobil güncellemesi olmadan
    değiştirilebilsin (docs/TECH_STACK.md §7.3 scope versiyonlama).
    """

    client_id: str
    scopes: list[str]
    scope_version: int
    authorize_endpoint: str


class SpotifyCallbackRequest(BaseModel):
    code: str = Field(min_length=1, max_length=1024)
    code_verifier: str = Field(min_length=43, max_length=128)
    redirect_uri: str = Field(min_length=1, max_length=512)


class SpotifyStatus(BaseModel):
    # configured: sunucuda anahtar var mı. connected: kullanıcı bağlamış mı.
    # Mobil ikisine farklı ekran gösteriyor, o yüzden ayrı alanlar.
    configured: bool
    connected: bool
    provider_user_id: str | None = None
    scopes: list[str] = Field(default_factory=list)
    scope_version: int | None = None
    connected_at: datetime | None = None
    capabilities: dict[str, Any] = Field(default_factory=dict)
```

- [ ] **Step 2: Dependency'leri ekle**

`apps/api/app/api/dependencies.py`'ye ekle (import'lara `TokenCipher`, `build_token_cipher`,
`InMemoryStreamingConnectionRepository`, `SqlStreamingConnectionRepository`,
`StreamingConnectionRepository`, `SpotifyOAuthClient`):

```python
_memory_connections = InMemoryStreamingConnectionRepository()
_memory_users.bind_connections(_memory_connections)


async def get_streaming_repository(
    settings: SettingsDep,
) -> AsyncIterator[StreamingConnectionRepository]:
    if not settings.has_database:
        yield _memory_connections
        return
    maker = get_sessionmaker()
    assert maker is not None
    async with maker() as session:
        yield SqlStreamingConnectionRepository(session)


StreamingConnectionRepoDep = Annotated[
    StreamingConnectionRepository, Depends(get_streaming_repository)
]


def get_token_cipher(settings: SettingsDep) -> TokenCipher | None:
    """Anahtar yoksa None; çağıran endpoint 503 döner."""
    return build_token_cipher(settings)


TokenCipherDep = Annotated[TokenCipher | None, Depends(get_token_cipher)]


def get_spotify_oauth(settings: SettingsDep) -> SpotifyOAuthClient | None:
    """Spotify yapılandırılmamışsa None; çağıran endpoint 503 döner."""
    if not settings.has_spotify:
        return None
    assert settings.spotify_client_id is not None
    assert settings.spotify_client_secret is not None
    return SpotifyOAuthClient(
        settings.spotify_client_id,
        settings.spotify_client_secret,
        prefer_ipv4=settings.prefer_ipv4_egress,
    )


SpotifyOAuthDep = Annotated[SpotifyOAuthClient | None, Depends(get_spotify_oauth)]
```

`_memory_connections` satırını `_memory_users.bind_generations(_memory_generations)`
satırının hemen altına koy.

- [ ] **Step 3: Failing test yaz**

`apps/api/tests/test_integrations.py`:

```python
"""Spotify entegrasyon endpoint'leri.

Dış ağa çıkılmıyor: OAuth istemcisi ve Spotify API istemcisi dependency override ile
sahteleniyor. Anahtarsız mod (503) ayrıca test ediliyor çünkü Faz 1'in "anahtarsız
çalışmaya devam et" pattern'i korunmak zorunda.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.api.dependencies import (
    get_spotify_oauth,
    get_streaming_repository,
    get_token_cipher,
)
from app.api.v1 import integrations
from app.core.crypto import TokenCipher
from app.main import app
from app.repositories.memory import InMemoryStreamingConnectionRepository
from app.services.spotify.client import SpotifyUser
from app.services.spotify.errors import SpotifyAuthError, SpotifyUnavailable
from app.services.spotify.oauth import SpotifyTokens
from tests.conftest import TEST_USER_ID

REDIRECT_URI = "theneedledrop://spotify-callback"
CIPHER = TokenCipher(Fernet.generate_key().decode())


class FakeOAuth:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    async def exchange_code(
        self, code: str, code_verifier: str, redirect_uri: str
    ) -> SpotifyTokens:
        if self.error is not None:
            raise self.error
        return SpotifyTokens(
            access_token="BQA-access",
            expires_in=3600,
            refresh_token="AQD-refresh",
            scopes=["user-read-email", "user-top-read"],
        )

    async def refresh(self, refresh_token: str) -> SpotifyTokens:  # pragma: no cover
        raise AssertionError("callback akışında refresh çağrılmamalı")


@pytest.fixture
def connections() -> Iterator[InMemoryStreamingConnectionRepository]:
    store = InMemoryStreamingConnectionRepository()
    app.dependency_overrides[get_streaming_repository] = lambda: store
    app.dependency_overrides[get_token_cipher] = lambda: CIPHER
    yield store
    app.dependency_overrides.pop(get_streaming_repository, None)
    app.dependency_overrides.pop(get_token_cipher, None)


@pytest.fixture
def spotify(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeOAuth]:
    """OAuth istemcisini ve /v1/me çağrısını sahteler."""
    oauth = FakeOAuth()
    app.dependency_overrides[get_spotify_oauth] = lambda: oauth

    async def fake_identity(access_token: str, prefer_ipv4: bool) -> SpotifyUser:
        return SpotifyUser(id="spotify-user-1", display_name="Sedat")

    async def fake_probe(access_token: str, prefer_ipv4: bool) -> dict[str, dict[str, object]]:
        return {"top_artists": {"allowed": True, "status": 200}}

    monkeypatch.setattr(integrations, "_fetch_identity", fake_identity)
    monkeypatch.setattr(integrations, "_probe_capabilities", fake_probe)
    yield oauth
    app.dependency_overrides.pop(get_spotify_oauth, None)


def callback_body() -> dict[str, str]:
    return {
        "code": "yetki-kodu",
        "code_verifier": "v" * 64,
        "redirect_uri": REDIRECT_URI,
    }


# --- Yapılandırma yokken ---------------------------------------------------------


def test_connect_returns_503_when_unconfigured(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    resp = client.get("/api/v1/integrations/spotify/connect", headers=auth_headers)

    assert resp.status_code == 503
    assert "yapılandırılmamış" in resp.json()["detail"]


def test_status_returns_200_when_unconfigured(
    client: TestClient, auth_headers: dict[str, str], connections
) -> None:
    """Anahtar yokken de status çalışır; mobil 'yapılandırılmamış' ekranı gösterir."""
    resp = client.get("/api/v1/integrations/spotify/status", headers=auth_headers)

    assert resp.status_code == 200
    assert resp.json() == {
        "configured": False,
        "connected": False,
        "provider_user_id": None,
        "scopes": [],
        "scope_version": None,
        "connected_at": None,
        "capabilities": {},
    }


def test_endpoints_require_auth(client: TestClient) -> None:
    assert client.get("/api/v1/integrations/spotify/status").status_code == 401
    assert client.delete("/api/v1/integrations/spotify").status_code == 401


# --- Yapılandırma varken ---------------------------------------------------------


@pytest.fixture
def configured(client: TestClient) -> Iterator[TestClient]:
    from app.api.dependencies import get_settings
    from app.core.config import Settings

    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        app_env="development",
        spotify_client_id="test-client-id",
        spotify_client_secret="test-secret",
        spotify_redirect_uris=[REDIRECT_URI],
    )
    app.dependency_overrides[get_settings] = lambda: settings
    yield client
    app.dependency_overrides[get_settings] = lambda: Settings(  # type: ignore[call-arg]
        _env_file=None, app_env="development"
    )


def test_connect_returns_config(configured: TestClient, auth_headers: dict[str, str]) -> None:
    resp = configured.get("/api/v1/integrations/spotify/connect", headers=auth_headers)

    assert resp.status_code == 200
    body = resp.json()
    assert body["client_id"] == "test-client-id"
    assert "user-top-read" in body["scopes"]
    assert body["scope_version"] == 1
    assert body["authorize_endpoint"] == "https://accounts.spotify.com/authorize"


def test_callback_stores_encrypted_tokens(
    configured: TestClient, auth_headers: dict[str, str], connections, spotify
) -> None:
    resp = configured.post(
        "/api/v1/integrations/spotify/callback", headers=auth_headers, json=callback_body()
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["connected"] is True
    assert body["provider_user_id"] == "spotify-user-1"
    assert body["capabilities"] == {"top_artists": {"allowed": True, "status": 200}}

    stored = connections._store[(TEST_USER_ID, "spotify")]
    assert stored.encrypted_refresh_token is not None
    # Düz metin saklanmıyor: §7.3
    assert "AQD-refresh" not in stored.encrypted_refresh_token
    assert CIPHER.decrypt(stored.encrypted_refresh_token) == "AQD-refresh"


def test_callback_rejects_unknown_redirect_uri(
    configured: TestClient, auth_headers: dict[str, str], connections, spotify
) -> None:
    body = callback_body() | {"redirect_uri": "https://kotu.example.com/callback"}

    resp = configured.post(
        "/api/v1/integrations/spotify/callback", headers=auth_headers, json=body
    )

    assert resp.status_code == 400
    assert "redirect_uri" in resp.json()["detail"]


def test_callback_maps_invalid_code_to_400(
    configured: TestClient, auth_headers: dict[str, str], connections, spotify
) -> None:
    spotify.error = SpotifyAuthError("kod geçersiz")

    resp = configured.post(
        "/api/v1/integrations/spotify/callback", headers=auth_headers, json=callback_body()
    )

    assert resp.status_code == 400


def test_callback_maps_outage_to_502(
    configured: TestClient, auth_headers: dict[str, str], connections, spotify
) -> None:
    spotify.error = SpotifyUnavailable("kapalı")

    resp = configured.post(
        "/api/v1/integrations/spotify/callback", headers=auth_headers, json=callback_body()
    )

    assert resp.status_code == 502


def test_status_reports_connected_after_callback(
    configured: TestClient, auth_headers: dict[str, str], connections, spotify
) -> None:
    configured.post(
        "/api/v1/integrations/spotify/callback", headers=auth_headers, json=callback_body()
    )

    resp = configured.get("/api/v1/integrations/spotify/status", headers=auth_headers)

    body = resp.json()
    assert body["configured"] is True
    assert body["connected"] is True
    assert body["scopes"] == ["user-read-email", "user-top-read"]


def test_disconnect_clears_tokens(
    configured: TestClient, auth_headers: dict[str, str], connections, spotify
) -> None:
    configured.post(
        "/api/v1/integrations/spotify/callback", headers=auth_headers, json=callback_body()
    )

    resp = configured.delete("/api/v1/integrations/spotify", headers=auth_headers)

    assert resp.status_code == 204
    stored = connections._store[(TEST_USER_ID, "spotify")]
    assert stored.encrypted_refresh_token is None
    assert stored.encrypted_access_token is None
    assert stored.is_active is False


def test_disconnect_is_idempotent(
    configured: TestClient, auth_headers: dict[str, str], connections, spotify
) -> None:
    assert configured.delete("/api/v1/integrations/spotify", headers=auth_headers).status_code == 204
    assert configured.delete("/api/v1/integrations/spotify", headers=auth_headers).status_code == 204


def test_callback_returns_503_without_encryption_key(
    configured: TestClient, auth_headers: dict[str, str], spotify
) -> None:
    store = InMemoryStreamingConnectionRepository()
    app.dependency_overrides[get_streaming_repository] = lambda: store
    app.dependency_overrides[get_token_cipher] = lambda: None
    try:
        resp = configured.post(
            "/api/v1/integrations/spotify/callback", headers=auth_headers, json=callback_body()
        )
        assert resp.status_code == 503
        assert "şifreleme" in resp.json()["detail"].lower()
    finally:
        app.dependency_overrides.pop(get_streaming_repository, None)
        app.dependency_overrides.pop(get_token_cipher, None)
```

- [ ] **Step 4: Testin başarısız olduğunu doğrula**

Run: `cd apps/api && uv run pytest tests/test_integrations.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.api.v1.integrations'`

- [ ] **Step 5: Endpoint'leri yaz**

`apps/api/app/api/v1/integrations.py`:

```python
"""Streaming sağlayıcı entegrasyonu endpoint'leri.

Akış: mobil PKCE code'unu alır, buraya POST eder, client_secret'ın bulunduğu token
exchange burada yapılır (docs/TECH_STACK.md §7.2 — secret cihaza inmez).

`_fetch_identity` ve `_probe_capabilities` modül seviyesinde ayrı fonksiyonlar:
`SpotifyClient` access token ile kuruluyor, yani dependency olarak enjekte
edilemiyor; testler bu iki fonksiyonu monkeypatch ile değiştiriyor.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, status

from app.api.dependencies import (
    CurrentUser,
    SettingsDep,
    SpotifyOAuthDep,
    StreamingConnectionRepoDep,
    TokenCipherDep,
)
from app.schemas.integration import (
    ProviderConnection,
    SpotifyCallbackRequest,
    SpotifyConnectConfig,
    SpotifyStatus,
)
from app.services.spotify.capabilities import probe_capabilities
from app.services.spotify.client import SpotifyClient, SpotifyUser
from app.services.spotify.errors import SpotifyAuthError, SpotifyUnavailable
from app.services.spotify.oauth import AUTHORIZE_ENDPOINT, SCOPE_VERSION, SCOPES

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/integrations/spotify", tags=["integrations"])

PROVIDER = "spotify"

_NOT_CONFIGURED = "Spotify entegrasyonu yapılandırılmamış"
_NO_CIPHER = "Token şifreleme anahtarı yapılandırılmamış"


async def _fetch_identity(access_token: str, prefer_ipv4: bool) -> SpotifyUser:
    return await SpotifyClient(access_token, prefer_ipv4=prefer_ipv4).get_current_user()


async def _probe_capabilities(access_token: str, prefer_ipv4: bool) -> dict[str, dict[str, object]]:
    return await probe_capabilities(SpotifyClient(access_token, prefer_ipv4=prefer_ipv4))


@router.get("/connect", response_model=SpotifyConnectConfig)
def connect(user: CurrentUser, settings: SettingsDep) -> SpotifyConnectConfig:
    if not settings.has_spotify:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=_NOT_CONFIGURED)
    assert settings.spotify_client_id is not None
    return SpotifyConnectConfig(
        client_id=settings.spotify_client_id,
        scopes=SCOPES,
        scope_version=SCOPE_VERSION,
        authorize_endpoint=AUTHORIZE_ENDPOINT,
    )


@router.post("/callback", response_model=SpotifyStatus)
async def callback(
    payload: SpotifyCallbackRequest,
    user: CurrentUser,
    settings: SettingsDep,
    oauth: SpotifyOAuthDep,
    cipher: TokenCipherDep,
    connections: StreamingConnectionRepoDep,
) -> SpotifyStatus:
    if oauth is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=_NOT_CONFIGURED)
    if cipher is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=_NO_CIPHER)
    if payload.redirect_uri not in settings.spotify_redirect_uris:
        # Spotify kendi allowlist'ini zaten uyguluyor; bu ikinci savunma hattı,
        # yapılandırma yanlışlıkla genişlerse code'un başka istemciye gitmesini önler.
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="Tanınmayan redirect_uri"
        )

    try:
        tokens = await oauth.exchange_code(
            code=payload.code,
            code_verifier=payload.code_verifier,
            redirect_uri=payload.redirect_uri,
        )
        identity = await _fetch_identity(tokens.access_token, settings.prefer_ipv4_egress)
    except SpotifyAuthError as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="Spotify yetkilendirme kodu geçersiz veya süresi dolmuş",
        ) from exc
    except SpotifyUnavailable as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, detail="Spotify şu anda yanıt vermiyor"
        ) from exc

    # Probe hatası bağlantıyı düşürmemeli (docs/MVP.md §8.10): capability bilgisi
    # eksik kalır, bağlantı yine kurulur.
    try:
        capabilities = await _probe_capabilities(tokens.access_token, settings.prefer_ipv4_egress)
    except SpotifyUnavailable:
        logger.warning("Spotify capability probe başarısız: user_id=%s", user.id)
        capabilities = {}

    if tokens.refresh_token is None:
        # Authorization code akışında Spotify her zaman refresh token verir; gelmediyse
        # akış yanlış kurulmuş demektir ve yarım bağlantı saklamanın anlamı yok.
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, detail="Spotify refresh token döndürmedi"
        )

    now = datetime.now(UTC)
    connection = await connections.upsert(
        user.id,
        ProviderConnection(
            provider=PROVIDER,
            provider_user_id=identity.id,
            encrypted_refresh_token=cipher.encrypt(tokens.refresh_token),
            encrypted_access_token=cipher.encrypt(tokens.access_token),
            access_token_expires_at=now + timedelta(seconds=tokens.expires_in),
            scopes=tokens.scopes,
            scope_version=SCOPE_VERSION,
            capabilities=capabilities,
            connected_at=now,
        ),
    )
    return _to_status(connection, configured=True)


@router.get("/status", response_model=SpotifyStatus)
async def read_status(
    user: CurrentUser, settings: SettingsDep, connections: StreamingConnectionRepoDep
) -> SpotifyStatus:
    connection = await connections.get(user.id, PROVIDER)
    if connection is None or not connection.is_active:
        return SpotifyStatus(configured=settings.has_spotify, connected=False)
    return _to_status(connection, configured=settings.has_spotify)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect(user: CurrentUser, connections: StreamingConnectionRepoDep) -> None:
    # Kayıt yoksa da 204: silme idempotent olmalı, istemci tekrar deneyebilir.
    await connections.mark_disconnected(user.id, PROVIDER)
    return None


def _to_status(connection: ProviderConnection, *, configured: bool) -> SpotifyStatus:
    return SpotifyStatus(
        configured=configured,
        connected=connection.is_active,
        provider_user_id=connection.provider_user_id,
        scopes=connection.scopes,
        scope_version=connection.scope_version,
        connected_at=connection.connected_at,
        capabilities=connection.capabilities,
    )
```

`SpotifyReauthRequired` bu dosyada kullanılmıyor (token yenileme 2B'de HTTP'ye
bağlanacak), o yüzden import edilmiyor.

- [ ] **Step 6: Router'a bağla**

`apps/api/app/api/v1/router.py`:

```python
from fastapi import APIRouter

from app.api.v1 import auth, generations, integrations

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(generations.router)
api_router.include_router(integrations.router)
```

- [ ] **Step 7: `conftest.py`'yi güncelle**

`apps/api/tests/conftest.py` içindeki `client` fixture'ına bağlantı deposu override'ı ekle:

```python
@pytest.fixture
def repos() -> tuple[
    InMemoryUserRepository, InMemoryGenerationRepository, InMemoryStreamingConnectionRepository
]:
    """Her test için taze bellek içi depo — testler arası veri sızıntısı olmaz."""
    users = InMemoryUserRepository()
    generations = InMemoryGenerationRepository()
    connections = InMemoryStreamingConnectionRepository()
    users.bind_generations(generations)
    users.bind_connections(connections)
    return users, generations, connections
```

`client` fixture'ını da güncelle:

```python
@pytest.fixture
def client(repos) -> Iterator[TestClient]:
    users, generations, connections = repos
    test_settings = Settings(_env_file=None, app_env="development")  # type: ignore[call-arg]
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_user_repository] = lambda: users
    app.dependency_overrides[get_generation_repository] = lambda: generations
    app.dependency_overrides[get_streaming_repository] = lambda: connections
    yield TestClient(app)
    app.dependency_overrides.clear()
```

import'lara `get_streaming_repository` ve `InMemoryStreamingConnectionRepository` ekle.

**Dikkat:** conftest'in `repos` fixture'ı artık **üç** öğe döndürüyor.

- `tests/test_account_deletion.py` bu fixture'ı kullanıyor: satır 39 ve 60'taki
  `users, _ = repos` ifadelerini `users, _, _ = repos` yap.
- `tests/test_repositories.py` **etkilenmez**: kendi yerel `repos` fixture'ını
  tanımlıyor (satır 70-77) ve o conftest'inkini gölgeliyor. Orayı değiştirme.

- [ ] **Step 8: Hesap silme testini genişlet**

`apps/api/tests/test_account_deletion.py`'ye ekle:

```python
def test_delete_me_removes_spotify_connection(
    client: TestClient, auth_headers: dict[str, str], repos, admin: FakeAdminClient
) -> None:
    """Hesap silindiğinde streaming bağlantısı da gider (DB'de cascade, bellekte bind)."""
    _, _, connections = repos
    # Depoya doğrudan yazılıyor: bu test senkron TestClient içinde koşuyor ve async
    # `upsert`'i çağırmak ayrı bir event loop yönetimi gerektirirdi.
    connections._store[(TEST_USER_ID, "spotify")] = ProviderConnection(
        provider="spotify",
        provider_user_id="spotify-user-1",
        encrypted_refresh_token="gAAAAA",
        connected_at=datetime(2026, 8, 2, 12, 0, tzinfo=UTC),
    )

    resp = client.delete("/api/v1/me", headers=auth_headers)

    assert resp.status_code == 204
    assert connections._store == {}
```

Import'lara `from datetime import UTC, datetime` ve
`from app.schemas.integration import ProviderConnection` ekle.

- [ ] **Step 9: Testleri çalıştır**

Run: `cd apps/api && uv run pytest tests/test_integrations.py -v`
Expected: PASS (12 test)

- [ ] **Step 10: Tüm testler, lint, typecheck**

Run: `pnpm api:test && pnpm api:lint && uv run --project apps/api pyright && pnpm api:migrate:check`
Expected: hepsi temiz; Faz 1'in 36 testi hâlâ geçiyor

- [ ] **Step 11: OpenAPI şemasının üretildiğini doğrula**

Run: `pnpm api:dev` (ayrı terminalde) ve tarayıcıda `http://127.0.0.1:8000/docs`
Expected: `integrations` etiketi altında dört endpoint görünüyor

- [ ] **Step 12: Commit**

```bash
git add apps/api/app/api apps/api/app/schemas/integration.py apps/api/tests
git commit -m "feat(api): Spotify bağlantı endpoint'leri"
```

---

## Task 8: Mobil — API istemcisi, tipler ve PKCE akışı

**Files:**
- Create: `apps/mobile/src/lib/spotify.ts`
- Create: `apps/mobile/src/app/spotify-callback.tsx`
- Modify: `apps/mobile/src/lib/types.ts`
- Modify: `apps/mobile/src/lib/api.ts`
- Modify: `apps/mobile/package.json`
- Modify: `apps/mobile/app.json`

**Interfaces:**
- Consumes: Task 7'nin endpoint'leri
- Produces:
  - `types.ts`: `SpotifyConnectConfig`, `SpotifyStatus`, `SpotifyCallbackInput`
  - `api.ts`: `api.spotifyConnectConfig()`, `api.spotifyCallback(input)`, `api.spotifyStatus()`, `api.spotifyDisconnect()`
  - `spotify.ts`: `spotifyRedirectUri(): string`, `connectSpotify(): Promise<SpotifyStatus>`, `SpotifyCancelledError`

- [ ] **Step 1: Bağımlılıkları kur**

Run: `pnpm --filter mobile exec npx expo install expo-auth-session expo-web-browser expo-crypto`

`expo install` sürümleri SDK 57 ile uyumlu seçer; `pnpm add` doğrudan kullanılmaz.

- [ ] **Step 2: Tipleri ekle**

`apps/mobile/src/lib/types.ts`'nin sonuna:

```ts
export interface SpotifyConnectConfig {
  client_id: string;
  scopes: string[];
  scope_version: number;
  authorize_endpoint: string;
}

export interface SpotifyCapability {
  allowed: boolean;
  status: number;
}

export interface SpotifyStatus {
  configured: boolean;
  connected: boolean;
  provider_user_id: string | null;
  scopes: string[];
  scope_version: number | null;
  connected_at: string | null;
  capabilities: Record<string, SpotifyCapability>;
}

export interface SpotifyCallbackInput {
  code: string;
  code_verifier: string;
  redirect_uri: string;
}
```

- [ ] **Step 3: API çağrılarını ekle**

`apps/mobile/src/lib/api.ts` içindeki `api` nesnesine ekle ve import satırını genişlet
(`import type { Generation, SpotifyCallbackInput, SpotifyConnectConfig, SpotifyStatus } from './types';`):

```ts
  spotifyConnectConfig: () =>
    request<SpotifyConnectConfig>('/integrations/spotify/connect'),
  spotifyCallback: (input: SpotifyCallbackInput) =>
    request<SpotifyStatus>('/integrations/spotify/callback', {
      method: 'POST',
      body: JSON.stringify(input),
    }),
  spotifyStatus: () => request<SpotifyStatus>('/integrations/spotify/status'),
  spotifyDisconnect: () =>
    request<void>('/integrations/spotify', { method: 'DELETE' }),
```

- [ ] **Step 4: `spotify.ts`'yi yaz**

```ts
import * as AuthSession from 'expo-auth-session';

import { api } from './api';
import type { SpotifyStatus } from './types';

// Backend allowlist'iyle birebir eşleşmeli (apps/api/.env SPOTIFY_REDIRECT_URIS).
// Web'de makeRedirectUri origin + path döndürür, native'de scheme + path.
const CALLBACK_PATH = 'spotify-callback';

/** Kullanıcı Spotify onay ekranını kapattığında atılır; hata olarak gösterilmemeli. */
export class SpotifyCancelledError extends Error {
  constructor() {
    super('Spotify bağlantısı iptal edildi');
  }
}

export function spotifyRedirectUri(): string {
  return AuthSession.makeRedirectUri({ scheme: 'theneedledrop', path: CALLBACK_PATH });
}

/**
 * PKCE akışı: code_verifier burada üretilir ve cihazdan çıkmaz; yalnızca alınan
 * authorization code ile birlikte kendi backend'imize gider. client_secret hiçbir
 * zaman istemcide bulunmaz (TECH_STACK §7.2).
 */
export async function connectSpotify(): Promise<SpotifyStatus> {
  const config = await api.spotifyConnectConfig();
  const redirectUri = spotifyRedirectUri();

  const request = new AuthSession.AuthRequest({
    clientId: config.client_id,
    scopes: config.scopes,
    redirectUri,
    responseType: AuthSession.ResponseType.Code,
    usePKCE: true,
  });

  const result = await request.promptAsync({
    authorizationEndpoint: config.authorize_endpoint,
  });

  if (result.type !== 'success') {
    throw new SpotifyCancelledError();
  }
  if (!request.codeVerifier) {
    throw new Error('PKCE verifier üretilemedi');
  }

  return api.spotifyCallback({
    code: result.params.code,
    code_verifier: request.codeVerifier,
    redirect_uri: redirectUri,
  });
}
```

- [ ] **Step 5: Web callback route'unu ekle**

`apps/mobile/src/app/spotify-callback.tsx`:

```tsx
import * as WebBrowser from 'expo-web-browser';
import { ActivityIndicator, StyleSheet, View } from 'react-native';

// Web'de promptAsync bir popup açıyor ve popup bu route'a düşüyor; maybeCompleteAuthSession
// sonucu açan pencereye geri gönderip popup'ı kapatır. Native'de deep link'i
// openAuthSessionAsync yakaladığı için bu ekran hiç görünmez.
WebBrowser.maybeCompleteAuthSession();

export default function SpotifyCallbackScreen() {
  return (
    <View style={styles.container}>
      <ActivityIndicator />
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, justifyContent: 'center', alignItems: 'center' },
});
```

- [ ] **Step 6: `app.json`'a Android paket adını ve plugin'i ekle**

`android` bloğuna `"package": "com.sedatbaturaydin.theneedledrop"` ekle
(EAS Android build'i zorunlu tutuyor) ve `plugins` dizisine `"expo-web-browser"` ekle:

```json
    "android": {
      "package": "com.sedatbaturaydin.theneedledrop",
      "adaptiveIcon": {
        "backgroundColor": "#E6F4FE",
        "foregroundImage": "./assets/images/android-icon-foreground.png",
        "backgroundImage": "./assets/images/android-icon-background.png",
        "monochromeImage": "./assets/images/android-icon-monochrome.png"
      },
      "predictiveBackGestureEnabled": false
    },
```

```json
    "plugins": [
      "expo-router",
      [
        "expo-splash-screen",
        {
          "backgroundColor": "#208AEF",
          "image": "./assets/images/splash-icon.png",
          "imageWidth": 76
        }
      ],
      "expo-secure-store",
      "expo-web-browser"
    ],
```

- [ ] **Step 7: Typecheck ve lint**

Run: `pnpm --filter mobile typecheck && pnpm --filter mobile lint`
Expected: temiz

- [ ] **Step 8: Commit**

```bash
git add apps/mobile/src/lib apps/mobile/src/app/spotify-callback.tsx apps/mobile/app.json apps/mobile/package.json pnpm-lock.yaml
git commit -m "feat(mobile): Spotify PKCE akışı ve API istemcisi"
```

---

## Task 9: Mobil — bağlantı ekranı

**Files:**
- Create: `apps/mobile/src/app/settings/integrations.tsx`
- Modify: `apps/mobile/src/app/_layout.tsx`
- Modify: `apps/mobile/src/app/index.tsx`

**Interfaces:**
- Consumes: `api.spotifyStatus`, `api.spotifyDisconnect`, `connectSpotify`, `SpotifyCancelledError`
- Produces: `/settings/integrations` route'u

- [ ] **Step 1: Bağlantı ekranını yaz**

`apps/mobile/src/app/settings/integrations.tsx`:

```tsx
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ActivityIndicator, Linking, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';

import { api } from '@/lib/api';
import { connectSpotify, SpotifyCancelledError } from '@/lib/spotify';

// MVP.md §6.3: kullanıcı hangi verilere erişildiğini görmeli. Scope adları teknik,
// bu yüzden her biri Türkçe bir cümleye eşleniyor.
const SCOPE_LABELS: Record<string, string> = {
  'user-read-email': 'Spotify hesabının e-posta adresi',
  'user-top-read': 'En çok dinlediğin şarkı ve sanatçılar',
  'user-read-recently-played': 'Son dinlediklerin',
  'user-library-read': 'Kaydettiğin şarkılar',
  'playlist-modify-public': 'Senin adına herkese açık playlist oluşturma',
  'playlist-modify-private': 'Senin adına gizli playlist oluşturma',
};

const SPOTIFY_APPS_URL = 'https://www.spotify.com/account/apps/';

export default function IntegrationsScreen() {
  const queryClient = useQueryClient();

  const status = useQuery({ queryKey: ['spotify-status'], queryFn: api.spotifyStatus });

  const connect = useMutation({
    mutationFn: connectSpotify,
    onSuccess: (next) => queryClient.setQueryData(['spotify-status'], next),
  });

  const disconnect = useMutation({
    mutationFn: api.spotifyDisconnect,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['spotify-status'] }),
  });

  if (status.isLoading) {
    return (
      <View style={styles.center}>
        <ActivityIndicator />
      </View>
    );
  }

  if (status.data && !status.data.configured) {
    return (
      <View style={styles.center}>
        <Text style={styles.muted}>
          Spotify entegrasyonu bu sunucuda yapılandırılmamış.
        </Text>
      </View>
    );
  }

  const connected = status.data?.connected ?? false;

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.heading}>Spotify</Text>

      {connected ? (
        <>
          <Text style={styles.connected}>Bağlı — {status.data?.provider_user_id}</Text>
          <Text style={styles.muted}>
            Uygulamanın Spotify yetkisini tamamen kaldırmak için Spotify hesap ayarlarını
            da kullanabilirsin.
          </Text>
          <Pressable onPress={() => void Linking.openURL(SPOTIFY_APPS_URL)}>
            <Text style={styles.link}>Spotify hesap ayarlarını aç</Text>
          </Pressable>
          <Pressable
            style={[styles.button, styles.danger, disconnect.isPending && styles.buttonDisabled]}
            disabled={disconnect.isPending}
            onPress={() => disconnect.mutate()}
          >
            <Text style={styles.buttonText}>Bağlantıyı kaldır</Text>
          </Pressable>
        </>
      ) : (
        <>
          <Text style={styles.muted}>
            Playlist üretebilmek için Spotify hesabını bağlaman gerekiyor. Uygulama şu
            izinleri isteyecek:
          </Text>
          <View style={styles.scopes}>
            {Object.values(SCOPE_LABELS).map((label) => (
              <Text key={label} style={styles.scopeText}>
                • {label}
              </Text>
            ))}
          </View>
          <Pressable
            style={[styles.button, connect.isPending && styles.buttonDisabled]}
            disabled={connect.isPending}
            onPress={() => connect.mutate()}
          >
            {connect.isPending ? (
              <ActivityIndicator color="#fff" />
            ) : (
              <Text style={styles.buttonText}>Spotify hesabını bağla</Text>
            )}
          </Pressable>
        </>
      )}

      {connect.isError && !(connect.error instanceof SpotifyCancelledError) && (
        <Text style={styles.error}>Bağlanamadı: {String(connect.error)}</Text>
      )}
      {disconnect.isError && (
        <Text style={styles.error}>Kaldırılamadı: {String(disconnect.error)}</Text>
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 20, gap: 16 },
  center: { flex: 1, justifyContent: 'center', alignItems: 'center', padding: 20 },
  heading: { fontSize: 22, fontWeight: '700' },
  connected: { fontSize: 16, fontWeight: '600', color: '#1a7f37' },
  scopes: { gap: 6 },
  scopeText: { color: '#57606a', fontSize: 14 },
  button: {
    backgroundColor: '#1f6feb',
    paddingVertical: 14,
    borderRadius: 12,
    alignItems: 'center',
  },
  danger: { backgroundColor: '#cf222e' },
  buttonDisabled: { opacity: 0.5 },
  buttonText: { color: '#fff', fontWeight: '700', fontSize: 16 },
  muted: { color: '#8b949e' },
  link: { color: '#1f6feb' },
  error: { color: '#cf222e' },
});
```

- [ ] **Step 2: Route'ları kaydet**

`apps/mobile/src/app/_layout.tsx` içindeki `Stack`'e ekle:

```tsx
        <Stack.Screen name="result/[id]" options={{ title: 'Playlist' }} />
        <Stack.Screen name="settings/integrations" options={{ title: 'Bağlantılar' }} />
        <Stack.Screen name="spotify-callback" options={{ headerShown: false }} />
```

- [ ] **Step 3: Ana ekrana bağlantı durumu ekle**

`apps/mobile/src/app/index.tsx`'e (`MVP.md §6.2` "Spotify bağlantı durumu"):

import satırlarına ekle:

```tsx
import type { Generation, SpotifyStatus } from '@/lib/types';
```

`history` query'sinin altına ekle:

```tsx
  const spotify = useQuery({
    queryKey: ['spotify-status'],
    queryFn: api.spotifyStatus,
    enabled: !!session,
  });
```

Başlığın (`styles.heading` olan `Text`) hemen altına ekle:

```tsx
      <Pressable style={styles.spotifyRow} onPress={() => router.push('/settings/integrations')}>
        <Text style={styles.muted}>
          Spotify: {spotifyLabel(spotify.data)}
        </Text>
        <Text style={styles.link}>Yönet</Text>
      </Pressable>
```

Dosyanın sonundaki `styles` nesnesine ekle:

```tsx
  spotifyRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  link: { color: '#1f6feb' },
```

Ve `HomeScreen`'in üstüne (component dışına) yardımcıyı ekle:

```tsx
function spotifyLabel(status: SpotifyStatus | undefined): string {
  if (!status) return 'kontrol ediliyor…';
  if (!status.configured) return 'yapılandırılmamış';
  return status.connected ? 'bağlı' : 'bağlı değil';
}
```

- [ ] **Step 4: Typecheck ve lint**

Run: `pnpm --filter mobile typecheck && pnpm --filter mobile lint`
Expected: temiz

- [ ] **Step 5: Commit**

```bash
git add apps/mobile/src/app
git commit -m "feat(mobile): Spotify bağlantı ekranı"
```

---

## Task 10: Web üzerinde uçtan uca doğrulama

**Files:** yok (doğrulama task'ı)

**Interfaces:**
- Consumes: Task 1-9'un tamamı

- [ ] **Step 1: Dış adım (kullanıcı) — Spotify Developer app'ini doğrula**

developer.spotify.com/dashboard → uygulama → **Settings**:
- Redirect URIs listesinde **ikisi de** var mı:
  - `http://127.0.0.1:8081/spotify-callback`
  - `theneedledrop://spotify-callback`
- **User Management**'ta kendi Spotify hesabının e-postası ekli mi

Bu adım tamamlanmadan onay ekranı hata verir (Development Mode allowlist'i).

- [ ] **Step 2: Backend'i başlat**

Run: `pnpm api:dev`
Expected: `http://127.0.0.1:8000/health` → `{"status":"ok",...,"db":"ok"}`

- [ ] **Step 3: Migration'ın uygulandığını doğrula**

Run: `pnpm api:migrate && pnpm api:migrate:check`
Expected: `streaming_connections` tablosu var, "No new upgrade operations detected."

- [ ] **Step 4: Expo Web'i başlat**

Run: `pnpm --filter mobile start --web`

Tarayıcıda **`http://127.0.0.1:8081`** adresini aç — `localhost` **değil**. Spotify
loopback redirect'lerde açık IPv4 adresi istiyor ve `makeRedirectUri` mevcut origin'i
kullanıyor; `localhost`'tan açarsan üretilen redirect_uri allowlist'e uymaz.

- [ ] **Step 5: Bağlantı akışını çalıştır**

1. Giriş yap (Faz 1 e-posta/şifre)
2. Ana ekranda "Spotify: bağlı değil" → **Yönet**
3. İzin listesinin altı satır göründüğünü doğrula
4. **Spotify hesabını bağla** → popup → Spotify onay ekranı → **Agree**
5. Ekran "Bağlı — \<spotify kullanıcı id\>" göstermeli

- [ ] **Step 6: Kalıcılığı doğrula**

Backend'i durdur ve `pnpm api:dev` ile yeniden başlat, sayfayı yenile.
Expected: hâlâ "Bağlı" görünüyor (token veritabanından okunuyor)

- [ ] **Step 7: Token'ın şifreli saklandığını doğrula**

Run:

```bash
uv run --project apps/api python -c "import asyncio,os;from sqlalchemy import text;from sqlalchemy.ext.asyncio import create_async_engine;from app.core.config import get_settings;s=get_settings();e=create_async_engine(s.database_url);
async def m():
    async with e.connect() as c:
        r=await c.execute(text('select provider_user_id, left(encrypted_refresh_token,12), scopes from streaming_connections'))
        print(r.fetchall())
asyncio.run(m())"
```

Expected: `encrypted_refresh_token` `gAAAAA` ile başlıyor (Fernet öneki), Spotify'ın
`AQ...` refresh token biçiminde **değil**.

- [ ] **Step 8: Kaldırma akışını doğrula**

Bağlantılar ekranında **Bağlantıyı kaldır** → "bağlı değil" durumuna dönmeli.
Step 7'deki sorguyu tekrarla: `encrypted_refresh_token` artık `NULL` olmalı.

- [ ] **Step 9: Hesap silmenin bağlantıyı da sildiğini doğrula**

Tekrar bağlan, sonra `DELETE /api/v1/me` çağır (Faz 1'de ekranı yoksa curl ile).
Expected: `select count(*) from streaming_connections` → 0

- [ ] **Step 10: Commit (varsa düzeltmeler)**

Doğrulama sırasında bulunan hataları düzelt ve commit et:

```bash
git add -A
git commit -m "fix(faz2a): web doğrulamasında bulunan düzeltmeler"
```

Hata bulunmadıysa bu adımı atla.

---

## Task 11: EAS Android development build ve deep link doğrulaması

**Files:**
- Create: `apps/mobile/eas.json`
- Modify: `apps/mobile/package.json` (`expo-dev-client`)

**Interfaces:**
- Consumes: Task 8'in `android.package` değeri ve `theneedledrop://spotify-callback` redirect'i

- [ ] **Step 1: `expo-dev-client`'ı kur**

Run: `pnpm --filter mobile exec npx expo install expo-dev-client`

- [ ] **Step 2: Yerel ağ IP'sini bul**

Run (PowerShell): `(Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.PrefixOrigin -eq 'Dhcp' }).IPAddress`

Çıkan adresi (`192.168.x.x`) bir sonraki adımda kullan. Gerçek cihaz `localhost`'a
ulaşamaz; backend'i LAN IP'siyle görmesi gerekiyor.

- [ ] **Step 3: `eas.json`'ı yaz**

`apps/mobile/eas.json` (`<LAN-IP>` yerine Step 2'nin çıktısını koy):

```json
{
  "cli": {
    "version": ">= 16.0.0",
    "appVersionSource": "remote"
  },
  "build": {
    "development": {
      "developmentClient": true,
      "distribution": "internal",
      "android": {
        "buildType": "apk"
      },
      "env": {
        "EXPO_PUBLIC_API_URL": "http://<LAN-IP>:8000"
      }
    },
    "preview": {
      "distribution": "internal",
      "android": {
        "buildType": "apk"
      }
    },
    "production": {
      "autoIncrement": true
    }
  },
  "submit": {
    "production": {}
  }
}
```

`buildType: "apk"` bilinçli: varsayılan `.aab` yalnızca Play Store yüklemesi için,
cihaza doğrudan kurulamaz.

- [ ] **Step 4: Build'i başlat**

Run (PowerShell):

```powershell
$env:EXPO_TOKEN = (Get-Content "$env:TEMP\claude\C--Users-sedat-source-repos-theneedledrop\198c866c-8895-4080-bfc9-cfe1114d54b9\scratchpad\expo-token.txt" -Raw).Trim()
Set-Location apps\mobile
npx --yes eas-cli@latest build --profile development --platform android --non-interactive
```

Keystore sorulursa EAS'in üretmesine izin ver (`--non-interactive` modunda otomatik üretir).
Build ücretsiz katmanda kuyruğa girer; ~15-30 dk sürebilir.

- [ ] **Step 5: APK'yı cihaza kur**

Build bitince çıkan URL'den `.apk`'yı indir ve Android cihaza kur (bilinmeyen kaynaklara
izin vermek gerekebilir).

- [ ] **Step 6: Backend'i LAN'a aç**

Run: `uv run --project apps/api uvicorn app.main:app --reload --host 0.0.0.0 --port 8000`

Varsayılan `127.0.0.1` binding'i cihazdan erişilemez.

- [ ] **Step 7: Deep link akışını doğrula**

Cihazda uygulamayı aç → giriş yap → Bağlantılar → **Spotify hesabını bağla**.
Expected:
- Sistem tarayıcısı Spotify onay ekranını açar
- Onay sonrası uygulamaya geri döner (`theneedledrop://spotify-callback` deep link'i)
- Ekran "Bağlı — \<spotify kullanıcı id\>" gösterir

Geri dönmezse: Spotify Developer app'inde `theneedledrop://spotify-callback`
kayıtlı mı ve `app.json`'daki `scheme` `theneedledrop` mi kontrol et.

- [ ] **Step 8: Kaldırma akışını cihazda doğrula**

**Bağlantıyı kaldır** → "bağlı değil" durumuna dönmeli.

- [ ] **Step 9: Tüm doğrulama komutlarını son kez çalıştır**

Run:

```bash
pnpm api:test && pnpm api:lint && uv run --project apps/api pyright && pnpm api:migrate:check && pnpm -r typecheck && pnpm -r lint
```

Expected: hepsi geçiyor

- [ ] **Step 10: `ROADMAP.md`'yi güncelle**

`docs/ROADMAP.md`:
- Özet tablosunda Faz 2 satırını `Kısmen — 2A tamamlandı` yap
- "Şu an neredeyiz" bloğunu 2B'ye kaydır
- Faz 2 bölümüne 2A'nın kanıtlarını ekle (dosya yolları ve test komutları),
  2B/2C/2D'nin sıradaki iş olduğunu yaz

- [ ] **Step 11: Commit**

```bash
git add apps/mobile/eas.json apps/mobile/package.json pnpm-lock.yaml docs/ROADMAP.md
git commit -m "feat(mobile): EAS Android development build profili"
```

---

## Doğrulama Komutları Özeti

| Komut | Ne doğrular |
|---|---|
| `pnpm api:test` | Backend testleri (Faz 1'in 36'sı + 2A'nın ~36'sı) |
| `pnpm api:lint` | ruff |
| `uv run --project apps/api pyright` | Tip kontrolü |
| `pnpm api:migrate:check` | Migration'ların modellerle eşleşmesi |
| `pnpm -r typecheck` | Mobil TypeScript |
| `pnpm -r lint` | Mobil ESLint |

SQL entegrasyon testleri `TEST_DATABASE_URL` gerektirir ve şemayı sıfırlar — yalnızca
atılabilir bir veritabanına yöneltin.
