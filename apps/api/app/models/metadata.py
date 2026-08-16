"""Metadata cache ve zenginleştirme kuyruğu ORM modelleri.

**`artist_identities` ve `artist_metadata` kullanıcıya bağlı değildir.** `users`'a
foreign key taşımazlar ve kullanıcı silinince silinmezler: sanatçı metadata'sı kişisel
veri değil, kullanıcılar arasında paylaşılan bir cache. 500. kullanıcının sanatçılarının
çoğu zaten sıcak olur ve MusicBrainz'in 1 istek/sn bütçesi yeniden harcanmaz.

`enrichment_jobs` docs/DESIGN_NOTES.md §2.4'te tanımlanan kuyruk; Redis olmadan
dayanıklılık sağlıyor, süreç yeniden başlarsa kaldığı yerden devam eder.

`provider` ve `status` native enum yerine TEXT + CHECK: `models/streaming.py` ile aynı
gerekçe — CHECK'i değiştirmek `ALTER TYPE`'tan ucuz.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ArtistIdentity(Base):
    """Sağlayıcı sanatçı kimliği → kanonik MusicBrainz MBID.

    `mbid` NULL olabilir ve bu bir eksiklik değil, **negatif cache**: "arandı,
    bulunamadı" bilgisi saklanmazsa her senkron aynı sanatçıyı yeniden arar ve
    MusicBrainz'in 1 istek/sn bütçesini boşa yakar.
    """

    __tablename__ = "artist_identities"

    provider: Mapped[str] = mapped_column(String(20), primary_key=True)
    provider_artist_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # Hangi adla arandığı denetim için saklanıyor: eşleşme yanlışsa sorgunun kendisi
    # görülmeden teşhis edilemez.
    name_at_lookup: Mapped[str] = mapped_column(Text, nullable=False)
    mbid: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    match_method: Mapped[str] = mapped_column(String(10), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    resolved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint("provider IN ('spotify')", name="provider_valid"),
        CheckConstraint(
            "match_method IN ('exact', 'scored', 'none', 'spotify_id')",
            name="match_method_valid",
        ),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence_range"),
        # Eşleşme yoksa MBID de olmamalı, varsa olmalı: iki alan birlikte anlam taşıyor.
        CheckConstraint(
            "(match_method = 'none') = (mbid IS NULL)", name="mbid_matches_method"
        ),
        Index(
            "ix_artist_identities_mbid",
            "mbid",
            postgresql_where=text("mbid IS NOT NULL"),
        ),
    )


class ArtistMetadata(Base):
    """MBID anahtarlı semantik metadata cache.

    `raw_genres_json` ve `mapping_version` birlikte duruyor: eşleme tabloları
    iyileştirildiğinde ağa hiç çıkmadan yeniden eşleme yapılabilir. Pahalı olan kısım
    (network) korunur, ucuz olan kısım (eşleme) yeniden çalıştırılır. Küratörlü bir
    tabloyla çalışırken bu şart — tablo birkaç tur revize edilecek.
    """

    __tablename__ = "artist_metadata"

    mbid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    # [{value, weight, source}] — şekli docs/MVP.md §8.4'teki örnekle birebir aynı.
    tags_json: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    raw_genres_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    sources: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    mapping_version: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # LLM betimlemesi (spec: llm-sanatci-betimlemesi §6). `llm_attempted_at` dolu ama
    # `llm_descriptors_json` boş olabilir: model "bilmiyorum" dediyse denendi sayılır.
    llm_descriptors_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    llm_familiarity: Mapped[str | None] = mapped_column(Text, nullable=True)
    llm_attempted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )

    __table_args__ = (
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence_range"),
    )


class EnrichmentJob(Base):
    """Zenginleştirme kuyruğu (docs/DESIGN_NOTES.md §2.4).

    `entity_type` şimdilik yalnızca 'artist' değerini alıyor ama kolon duruyor:
    DESIGN_NOTES 'recording'i de öngörüyor ve ileride parça düzeyi eklenirse tablo
    değişmez.
    """

    __tablename__ = "enrichment_jobs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    entity_type: Mapped[str] = mapped_column(String(20), nullable=False)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    provider_entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    # Sağlayıcıdaki ad; işçi MusicBrainz'de bununla arıyor, tekrar snapshot okumuyor.
    name_hint: Mapped[str] = mapped_column(Text, nullable=False)
    # Sağlayıcının genre listesi (Spotify `artist.genres`). Confidence çapraz kontrolü
    # buna dayanıyor: Wikidata ile örtüşme, aynı adlı yanlış sanatçıyı yakalayan tek
    # sinyalimiz. İşin içinde taşınıyor çünkü işçi snapshot tablolarına dönmüyor ve
    # sanatçı cache'i kullanıcı kapsamlı değil — hangi kullanıcının snapshot'ından
    # geldiğini bilmesi de gerekmiyor.
    genres_hint: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    status: Mapped[str] = mapped_column(String(10), nullable=False, server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    scheduled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Süreç tur ortasında ölürse iş 'running'de kilitli kalmasın: bu damgadan eski
    # olanlar yeniden 'pending'e döner.
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("entity_type IN ('artist')", name="entity_type_valid"),
        CheckConstraint("provider IN ('spotify')", name="provider_valid"),
        CheckConstraint(
            "status IN ('pending', 'running', 'done', 'failed')", name="status_valid"
        ),
        # Aynı sanatçı için ikinci bir bekleyen iş oluşmasın. `done`/`failed` satırlar
        # kısıtın dışında kaldığı için geçmiş korunuyor ve yeniden zenginleştirme
        # mümkün kalıyor.
        Index(
            "uq_enrichment_jobs_active",
            "entity_type",
            "provider",
            "provider_entity_id",
            unique=True,
            postgresql_where=text("status IN ('pending', 'running')"),
        ),
        Index("ix_enrichment_jobs_claimable", "status", "scheduled_at"),
    )


class WikidataSweepState(Base):
    """Süpürme ilerlemesi; tek satır (id=1). Yarım kalan tur current_slice'tan sürer."""

    __tablename__ = "wikidata_sweep_state"

    id: Mapped[int] = mapped_column(primary_key=True)
    last_completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    current_slice: Mapped[int | None] = mapped_column(nullable=True)
    rows_upserted: Mapped[int] = mapped_column(nullable=False, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
