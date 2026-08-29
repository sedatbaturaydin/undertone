"""generation retry

Yeniden üretme seçenekleri (spec 2026-08-29 §7). İki kolon da NULL: 0013 öncesi
bütün satırlar normal üretim ve öyle okunuyor.

Revision ID: 0013
Revises: 0012
Create Date: 2026-08-29
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0013'
down_revision: str | None = '0012'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'generation_requests',
        sa.Column('retry_of_id', sa.UUID(), nullable=True),
    )
    op.add_column(
        'generation_requests',
        sa.Column('retry_variant', sa.String(length=20), nullable=True),
    )
    # ON DELETE SET NULL, CASCADE DEĞİL: kaynak silinince yeniden üretim ölmemeli
    # -- o da kullanıcının gerçek bir playlist'i (spec §7).
    op.create_foreign_key(
        op.f('fk_generation_requests_retry_of_id_generation_requests'),
        'generation_requests',
        'generation_requests',
        ['retry_of_id'],
        ['id'],
        ondelete='SET NULL',
    )
    op.create_check_constraint(
        op.f('ck_generation_requests_retry_variant_valid'),
        'generation_requests',
        "retry_variant IS NULL OR retry_variant IN "
        "('familiar', 'discovery', 'energetic', 'darker')",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f('ck_generation_requests_retry_variant_valid'),
        'generation_requests',
        type_='check',
    )
    op.drop_constraint(
        op.f('fk_generation_requests_retry_of_id_generation_requests'),
        'generation_requests',
        type_='foreignkey',
    )
    op.drop_column('generation_requests', 'retry_variant')
    op.drop_column('generation_requests', 'retry_of_id')
