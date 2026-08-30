"""Dinleme anlık görüntüsü ORM modelleri.

Kullanıcı başına sağlayıcı/tip/aralık kombinasyonu için **tek satır** tutulur; her
senkron mevcut satırı değiştirir. Snapshot geçmişi saklanmıyor çünkü skorlama modeli
onu kullanmıyor: docs/DESIGN_NOTES.md §1.4'teki recency karşılaştırması yakın dönemi
short_term, all-time'ı long_term ile yapıyor.

CHECK'ler kodda değil şemada: "recently_played'in zaman aralığı olmaz, top listelerin
olmak zorundadır" veritabanının uygulayabileceği bir kural.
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
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class ListeningSnapshot(Base):
    __tablename__ = "listening_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    snapshot_type: Mapped[str] = mapped_column(String(20), nullable=False)
    time_range: Mapped[str | None] = mapped_column(String(20), nullable=True)
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    items: Mapped[list[ListeningSnapshotItem]] = relationship(
        back_populates="snapshot",
        cascade="all, delete-orphan",
        order_by="ListeningSnapshotItem.rank",
        # Async session'da lazy load implicit IO hatası veriyor; snapshot ve öğeleri
        # zaten her zaman birlikte okunuyor (models/generation.py ile aynı gerekçe).
        lazy="selectin",
    )

    __table_args__ = (
        CheckConstraint("provider IN ('spotify')", name="provider_valid"),
        CheckConstraint(
            "snapshot_type IN ('top_tracks', 'top_artists', 'recently_played')",
            name="snapshot_type_valid",
        ),
        CheckConstraint(
            "time_range IS NULL OR time_range IN ('short_term', 'medium_term', 'long_term')",
            name="time_range_valid",
        ),
        CheckConstraint(
            "(snapshot_type = 'recently_played') = (time_range IS NULL)",
            name="time_range_matches_type",
        ),
        UniqueConstraint(
            "user_id",
            "provider",
            "snapshot_type",
            "time_range",
            name="uq_listening_snapshots_user_type_range",
        ),
        # PostgreSQL'de NULL'lar unique constraint'te eşit sayılmadığı için yukarıdaki
        # kısıt recently_played satırlarını tekilleştirmiyor; partial index onu kapatır.
        Index(
            "uq_listening_snapshots_user_recent",
            "user_id",
            "provider",
            "snapshot_type",
            unique=True,
            postgresql_where=text("time_range IS NULL"),
        ),
    )


class ListeningSnapshotItem(Base):
    __tablename__ = "listening_snapshot_items"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("listening_snapshots.id", ondelete="CASCADE"), nullable=False
    )
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    provider_track_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    provider_artist_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Rank'ten türeyen taban ağırlık. Zaman sönümü burada uygulanmıyor: hesaplandığı
    # ana çakılı kalırdı, Faz 4 skorlama anında played_at'ten hesaplar.
    weight: Mapped[float] = mapped_column(Float, nullable=False)
    played_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    snapshot: Mapped[ListeningSnapshot] = relationship(back_populates="items")

    __table_args__ = (
        UniqueConstraint("snapshot_id", "rank", name="uq_snapshot_rank"),
        CheckConstraint(
            "provider_track_id IS NOT NULL OR provider_artist_id IS NOT NULL",
            name="has_provider_id",
        ),
    )


class ListeningReportRow(Base):
    """Aylık dinleme raporu — kullanıcı başına TEK satır (spec 2026-08-30 §5).

    `user_id` birincil anahtar: geçmiş rapor tutulmuyor. Bu, kayan pencere
    kararının (§1) doğrudan sonucu — arşiv olmayan bir veriden "Temmuz raporu"
    üretilemez, dolayısıyla satır biriktirmenin okuyucusu olmaz.

    `payload_json` çizime hazır raporun kendisi (`schemas/report.ListeningReport`).
    Olguları kolonlara açmak, ekran her değiştiğinde migration gerektirirdi ve bu
    veri sorgulanmıyor: tek okuyucusu aynı kullanıcının ekranı.
    """

    __tablename__ = "listening_reports"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    period_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    source_captured_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
