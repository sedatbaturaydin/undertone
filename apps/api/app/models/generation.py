"""Playlist üretimi ORM modelleri.

`status` native PostgreSQL enum yerine TEXT + CHECK constraint olarak tutulur: enum'a
değer eklemek ayrı bir ALTER TYPE gerektirir ve transaction içinde kısıtlıdır, CHECK
constraint'i değiştirmek ise düz bir işlem.

İlişkiler `lazy="selectin"` ile yüklenir çünkü async session'da lazy load implicit IO
hatası verir; playlist ve item'lar da her zaman birlikte okunuyor.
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


class GenerationRequest(Base):
    __tablename__ = "generation_requests"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    raw_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    # Faz 3'te LLM intent'i buraya yazılacak; o zamana kadar boş.
    parsed_intent_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # Hattın teşhis sözlüğü (`tanidiklik`, `dolgu`, `sanatci_baskin`, kota
    # merdiveni sayaçları...). 2026-09-03'e kadar YALNIZCA loglanıyordu ve
    # sebep kodları işi onu bir sorguya bağlamak isteyince kayıp olduğu görüldü:
    # "wrong_track oranı yüksek dolgulu üretimlerde mi yükseliyor" sorusu
    # grep'le cevaplanamaz. Kolon nullable — geçmiş üretimler boş kalıyor.
    #
    # API yanıtına GİRMİYOR: `Generation` şemasında karşılığı yok, repo'ya ayrı
    # parametreyle veriliyor. Motorun iç sayaçları istemcinin sözleşmesi değil.
    # `none_as_null=True` ŞART: varsayılan davranışta SQLAlchemy Python `None`'ı
    # SQL NULL değil JSON `null` olarak yazıyor, yani `metadata_json IS NULL`
    # sorgusu metadata'sız satırları BULMUYOR (gerçek Postgres'te ölçüldü).
    # Ölçüm scripti "bu turun koşulları kaydedilmedi" ayrımını buna dayandırıyor.
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Yeniden üretme (spec 2026-08-29 §7, migration 0013).
    #
    # `ON DELETE SET NULL`, CASCADE DEĞİL: kaynak üretim silinince yeniden üretim
    # ölmemeli — o da kullanıcının gerçek bir playlist'i ve kaynağıyla birlikte
    # sessizce yok olması veri kaybı olurdu.
    retry_of_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("generation_requests.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Kaynak silinse bile KALIYOR: "bu bir yeniden üretimdi" bilgisi kaynağın
    # ömrüne bağlı değil ve MVP §11'in "yeniden üretme oranı" metriği onu sayıyor.
    retry_variant: Mapped[str | None] = mapped_column(String(20), nullable=True)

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
        CheckConstraint(
            "retry_variant IS NULL OR retry_variant IN "
            "('familiar', 'discovery', 'energetic', 'darker')",
            name="retry_variant_valid",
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
    # Sağlayıcıdan gelen parça süresi. Nullable: 0009'dan önce üretilmiş listelerde
    # yok ve geriye dönük doldurmak için sağlayıcıya yeniden çıkmak gerekirdi.
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Liste satırındaki kapak. Nullable: 0010'dan önce üretilmiş listelerde yok ve
    # geriye dönük doldurmak sağlayıcıya yeniden çıkmayı gerektirirdi.
    album_image_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    relevance_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    diversity_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    transition_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)

    playlist: Mapped[GeneratedPlaylist] = relationship(back_populates="items")

    __table_args__ = (UniqueConstraint("playlist_id", "position", name="uq_playlist_position"),)
