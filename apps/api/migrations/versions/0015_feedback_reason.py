"""feedback reason

Revision ID: 0015
Revises: 0014
Create Date: 2026-09-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# `app.schemas.feedback.ALL_REASONS` ile AYNI liste. Migration'lar uygulama
# kodundan import ETMİYOR: uygulanmış bir migration'ın anlamı, kod sonradan
# değişse bile sabit kalmalı. Kayma `test_migration_kod_setiyle_AYNI` ile
# yakalanıyor.
_REASONS = ("wrong_stance", "wrong_track", "too_familiar", "too_random", "not_for_me")


def upgrade() -> None:
    # Nullable: mevcut satırlar sebepsiz kalıyor. Geçmiş `down` işaretleri
    # geriye dönük etiketlenmiyor (spec §9) -- yeni veri baştan toplanacak.
    op.add_column("user_feedback", sa.Column("reason", sa.Text(), nullable=True))
    op.create_check_constraint(
        "reason_valid",
        "user_feedback",
        "reason IS NULL OR reason IN (" + ", ".join(f"'{r}'" for r in _REASONS) + ")",
    )
    # `artist_key_only_for_less_artist`in aynadaki eşi: `down` -> `up`
    # geçişinde bayat sebep kalmasın.
    op.create_check_constraint(
        "reason_only_for_down",
        "user_feedback",
        "reason IS NULL OR feedback_type = 'down'",
    )


def downgrade() -> None:
    op.drop_constraint("reason_only_for_down", "user_feedback", type_="check")
    op.drop_constraint("reason_valid", "user_feedback", type_="check")
    op.drop_column("user_feedback", "reason")
