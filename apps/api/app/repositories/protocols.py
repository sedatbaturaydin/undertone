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
    async def create(self, user_id: str, generation: Generation) -> Generation: ...

    async def get(self, user_id: str, generation_id: str) -> Generation | None: ...

    async def list_for_user(self, user_id: str) -> list[Generation]:
        """En yeniden eskiye sıralı döner."""
        ...
