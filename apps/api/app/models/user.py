"""Kullanıcı ORM modeli.

`id`, Supabase `auth.users.id` ile aynı UUID'yi taşır ama foreign key konmaz: FK,
migration'ları Supabase'e bağımlı hale getirir ve `auth` şeması olmayan düz bir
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
