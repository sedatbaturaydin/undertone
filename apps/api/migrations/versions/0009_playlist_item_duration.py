"""generated_playlist_items'a parça süresi

Arayüz playlist meta satırında "25 şarkı · 1 sa 34 dk" ve satır sonunda "3:44"
gösteriyor (spec: arayuz-yenileme §4.3). Süre sağlayıcıdan alınıp öneri motoruna
kadar taşınıyordu ama playlist öğesine yazılmıyordu.

Nullable ve veri taşıma yok: eski listelerde süre yok, doldurmak için Spotify'a
yeniden çıkmak gerekirdi. Arayüz `null` durumunda süreyi gizliyor.

Revision ID: 0009
Revises: 0008
Create Date: 2026-08-20 00:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0009'
down_revision: str | None = '0008'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = 'generated_playlist_items'


def upgrade() -> None:
    op.add_column(_TABLE, sa.Column('duration_ms', sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column(_TABLE, 'duration_ms')
