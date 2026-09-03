"""Kullanıcı geri bildirimi ORM modeli.

Hedef başına TEK satır tutuluyor (kısmi tekil indeksler): saklanan şey "kullanıcı
şu an ne düşünüyor", bir olay defteri değil. `credit_ledger`'ın append-only kuralı
buraya geçmiyor — arayüz verdiği geri bildirimi satırda görmek zorunda ve "en son
satırı bul" karmaşıklığının bugün hiçbir tüketicisi yok (spec §3.2).

`feedback_type` native enum yerine TEXT + CHECK: `app/models/generation.py`'nin
`status` kolonuyla aynı gerekçe, CHECK değiştirmek düz bir işlem.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.schemas.feedback import ALL_REASONS


class UserFeedback(Base):
    __tablename__ = "user_feedback"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # Parça satırlarında da dolu, item'dan türetilebilir olmasına rağmen: "bu listenin
    # bütün geri bildirimi" sorgusu tek indeksten dönüyor, item tablosuna join gerekmiyor.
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
    # İkisi de yalnızca `less_artist` satırlarında dolu (spec §3.3).
    # `artist_key`: `normalize()` çıktısı, tekilleştirme ve eşleştirme için --
    # motor okuma anında normalizasyon yapmasın.
    # `artist_name`: istem bloğuna yazılacak gösterim adı. Item satırından JOIN'le
    # okunabilirdi ama o zaman bellek içi repo (item tablosu yok) başka bir
    # kaynaktan beslenirdi ve iki implementasyon sessizce ayrışırdı.
    artist_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    artist_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    # `down` satırlarının sebebi (spec 2026-09-03). NULL = kullanıcı sebep
    # belirtmedi; sebep OPSİYONEL ve atlama oranının kendisi de veri.
    #
    # Kod listesi `schemas/feedback.ALL_REASONS`ten geliyor: CHECK metnini elle
    # yazmak, kod seti değişirse sessizce eskiyen ikinci bir liste olurdu.
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "feedback_type IN ('up', 'down', 'less_artist')",
            name="feedback_type_valid",
        ),
        # `less_artist` bir SANATÇIYA ait: parçasız ve anahtarsız yazılamaz.
        CheckConstraint(
            "feedback_type <> 'less_artist' OR (playlist_item_id IS NOT NULL"
            " AND artist_key IS NOT NULL AND artist_name IS NOT NULL)",
            name="less_artist_needs_item",
        ),
        # Ters yön: `less_artist` -> `down` geçişinde bayat sanatçı kalmasın.
        CheckConstraint(
            "feedback_type = 'less_artist' OR (artist_key IS NULL AND artist_name IS NULL)",
            name="artist_key_only_for_less_artist",
        ),
        # `feedback_type`in TEXT + CHECK deseni: native enum yerine bu, CHECK
        # değiştirmek düz bir işlem (modül notu).
        CheckConstraint(
            "reason IS NULL OR reason IN (" + ", ".join(f"'{r}'" for r in ALL_REASONS) + ")",
            name="reason_valid",
        ),
        # `artist_key_only_for_less_artist`in aynadaki eşi: `down` -> `up`
        # geçişinde bayat sebep kalmasın. Repo silip yeniden yazıyor, ama bu
        # garanti repoda bir hata olsa bile duruyor.
        CheckConstraint(
            "reason IS NULL OR feedback_type = 'down'",
            name="reason_only_for_down",
        ),
        # Kısmi olmak ZORUNDA: tekil indekste NULL'lar birbirine eşit sayılmaz, yani
        # üç kolonluk düz bir indeks playlist düzeyinde sınırsız satır yazdırırdı.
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
