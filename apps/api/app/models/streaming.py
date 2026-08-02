"""Streaming sağlayıcı bağlantısı ORM modeli.

`provider` native enum yerine TEXT + CHECK: `models/generation.py`'deki `status` ile
aynı gerekçe — CHECK constraint'i değiştirmek `ALTER TYPE`'tan ucuz.

Kullanıcı başına sağlayıcı başına tek satır tutulur; yeniden bağlanma aynı satırı
günceller. Kopmada satır silinmez, `disconnected_at` yazılır ve token kolonları
NULL'lanır: docs/TECH_STACK.md §7.3 token'ların silinmesini zorunlu tutuyor,
docs/MVP.md §9 ise `disconnected_at` alanını tanımlıyor.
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
    disconnected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint("provider IN ('spotify')", name="provider_valid"),
        UniqueConstraint("user_id", "provider", name="uq_streaming_connections_user_provider"),
    )
