"""Veri erişim arayüzleri.

Endpoint'ler yalnızca bu Protocol'leri bilir, SQLAlchemy'yi bilmez
(bkz. docs/TECH_STACK.md §3.4). İki implementasyon vardır: memory.py ve sql.py.

Sınır tipi olarak şimdilik `app.schemas.generation.Generation` kullanılıyor. Bu, API
modeliyle domain modelini ayırma kuralına (§15.6) geçici bir istisna: Faz 1'de sahte
üretici zaten bu şekli üretiyor ve tek kullanıcısı olan bir domain modeli kopyası
çıkarmak YAGNI olurdu. Faz 4'te gerçek öneri motoru domain modelini getirdiğinde
repository imzaları o modele geçecek.
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from app.schemas.generation import Generation
from app.schemas.integration import ProviderConnection
from app.schemas.listening import Snapshot, SnapshotType
from app.services.music.models import TimeRange


class UserRepository(Protocol):
    async def ensure_user(self, user_id: str, email: str | None) -> None:
        """Kullanıcı kaydını oluşturur veya e-postasını günceller. Idempotent."""
        ...

    async def delete_user(self, user_id: str) -> bool:
        """Kullanıcıyı ve bağlı tüm verisini siler. Kayıt yoksa False döner."""
        ...


class GenerationRepository(Protocol):
    async def create(self, user_id: str, generation: Generation) -> Generation: ...

    async def get(self, user_id: str, generation_id: str) -> Generation | None: ...

    async def list_for_user(self, user_id: str) -> list[Generation]:
        """En yeniden eskiye sıralı döner."""
        ...


class StreamingConnectionRepository(Protocol):
    async def upsert(self, user_id: str, connection: ProviderConnection) -> ProviderConnection:
        """Bağlantıyı oluşturur veya günceller.

        Yeniden bağlanmada `disconnected_at` temizlenir; kullanıcı başına sağlayıcı
        başına tek satır tutulur.
        """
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


class ListeningSnapshotRepository(Protocol):
    async def replace(self, user_id: str, provider: str, snapshots: list[Snapshot]) -> None:
        """Verilen snapshot'ları yazar; aynı (tip, aralık) anahtarındaki eskileri siler.

        Tek transaction: yarım yazılmış bir profil, hiç yazılmamış olmaktan kötüdür.
        """
        ...

    async def get(
        self,
        user_id: str,
        provider: str,
        snapshot_type: SnapshotType,
        time_range: TimeRange | None,
    ) -> Snapshot | None: ...

    async def last_captured_at(self, user_id: str, provider: str) -> datetime | None:
        """Kullanıcının tüm snapshot'larındaki en büyük captured_at. Kayıt yoksa None."""
        ...
