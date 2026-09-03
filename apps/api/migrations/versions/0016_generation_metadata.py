"""generation metadata

Revision ID: 0016
Revises: 0015
Create Date: 2026-09-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Hattın teşhis sözlüğü 2026-09-03'e kadar yalnızca LOGLANIYORDU. Sebep
    # kodları işi (spec 2026-09-03 §7) onu bir sorguya bağlamak isteyince
    # kayıp olduğu görüldü: "wrong_track oranı yüksek `dolgu`lu üretimlerde mi
    # yükseliyor" sorusu grep'le cevaplanamaz.
    #
    # Nullable: geçmiş üretimler boş kalıyor, geriye dönük doldurulmuyor
    # (kaynak yalnızca loglarda ve orada yapılandırılmış hâlde değil).
    op.add_column(
        "generation_requests",
        sa.Column("metadata_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("generation_requests", "metadata_json")
