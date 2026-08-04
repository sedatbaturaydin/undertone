"""Katalog çözümleme cache'inin ORM modeli.

Kullanıcıya bağlı **değil**: hiçbir kolon `users`'a referans vermiyor. İçinde kişisel
veri yok ve kullanıcılar arasında amortize ediyor, o yüzden kullanıcı silinince
silinmemesi gerekiyor — 2C'nin `artist_identities` kararının aynısı.

Bileşik birincil anahtar `(provider, lookup_key)`: vekil bir `id` kolonu tek işi
`UNIQUE`'i tekrarlamak olurdu (`artist_identities` de böyle).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class CatalogTrackMatch(Base):
    __tablename__ = "catalog_track_matches"

    provider: Mapped[str] = mapped_column(String(20), primary_key=True)
    # Üç biçim: `id:<track_id>`, `isrc:<ISRC>`, `name:<artist>|<title>`. Önekli olması
    # kasıtlı — hangi merdiven adımının cache'lendiği satıra bakınca anlaşılıyor.
    lookup_key: Mapped[str] = mapped_column(Text, primary_key=True)
    # NULL = negatif cache: "arandı, katalogda bulunamadı".
    provider_track_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    isrc: Mapped[str | None] = mapped_column(String(20), nullable=True)
    match_method: Mapped[str] = mapped_column(String(12), nullable=False)
    # Ulaşılan en iyi puan. `match_method='none'` satırlarında bu **reddedilen** puan;
    # eşik kalibrasyonu Faz 4'te bu değerlerle yapılacak.
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    track_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    artist_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint("provider IN ('spotify')", name="provider_valid"),
        CheckConstraint(
            "match_method IN ('provider_id', 'isrc', 'search', 'none')",
            name="match_method_valid",
        ),
        # Negatif cache ile yöntem birbirini doğruluyor: `none` ise kimlik yok, kimlik
        # yoksa `none`. Tutarsız satır yazılması sessiz bir hata olurdu.
        CheckConstraint(
            "(match_method = 'none') = (provider_track_id IS NULL)",
            name="track_id_matches_method",
        ),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="confidence_range",
        ),
    )
