"""listening report

Revision ID: 0014
Revises: 0013
Create Date: 2026-08-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0014'
down_revision: str | None = '0013'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Kullanıcı başına TEK satır: `user_id` birincil anahtar. Geçmiş rapor
    # tutulmuyor (spec §1, §5) -- kayan pencereden arşiv üretilemez.
    op.create_table(
        'listening_reports',
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('period_fingerprint', sa.String(length=64), nullable=False),
        sa.Column('payload_json', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('source_captured_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            'generated_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ['user_id'],
            ['users.id'],
            name=op.f('fk_listening_reports_user_id_users'),
            ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('user_id', name=op.f('pk_listening_reports')),
    )


def downgrade() -> None:
    op.drop_table('listening_reports')
