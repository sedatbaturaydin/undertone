"""generated_playlist_items'a albüm kapağı

Arayüz parça satırında sanatçı adından türeyen renk karesi gösteriyordu
(spec: arayuz-yenileme §5). Gerçek kapak sağlayıcıdan alınabiliyor ama playlist
öğesine hiç yazılmıyordu.

Nullable ve veri taşıma yok: eski listelerde kapak yok, doldurmak için Spotify'a
yeniden çıkmak gerekirdi. Arayüz `null` durumunda renk karesine düşüyor.

Revision ID: 0010
Revises: 0009
Create Date: 2026-08-22 00:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0010'
down_revision: str | None = '0009'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = 'generated_playlist_items'


def upgrade() -> None:
    op.add_column(_TABLE, sa.Column('album_image_url', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column(_TABLE, 'album_image_url')
