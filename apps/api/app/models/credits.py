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
