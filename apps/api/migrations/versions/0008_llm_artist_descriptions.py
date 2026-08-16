"""artist_metadata'ya LLM betimleme kolonları

Sanatçıya özgü mood/energy etiketleri (spec: llm-sanatci-betimlemesi).
`llm_attempted_at` negatif cache: model bilmediğini söylediyse de dolar ve
sanatçı bir daha sorulmaz. `llm_descriptors_json` ham çıktıyı saklar —
ontoloji büyüdüğünde LLM'e tekrar çıkmadan yeniden eşleyebilmek için
(`raw_genres_json`'ın kurduğu desen).

Revision ID: 0008
Revises: 0007
Create Date: 2026-08-16 00:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0008'
down_revision: str | None = '0007'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = 'artist_metadata'


def upgrade() -> None:
    op.add_column(_TABLE, sa.Column('llm_descriptors_json', postgresql.JSONB(), nullable=True))
    op.add_column(_TABLE, sa.Column('llm_familiarity', sa.Text(), nullable=True))
    op.add_column(
        _TABLE, sa.Column('llm_attempted_at', sa.DateTime(timezone=True), nullable=True)
    )
    # Hedef seçimi ve günlük sayaç bu kolonu filtreliyor; 22 bin satırda tarama
    # kabul edilebilir olsa da sorgu her boşta kalma turunda koşuyor.
    op.create_index(
        op.f('ix_artist_metadata_llm_attempted_at'), _TABLE, ['llm_attempted_at']
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_artist_metadata_llm_attempted_at'), table_name=_TABLE)
    op.drop_column(_TABLE, 'llm_attempted_at')
    op.drop_column(_TABLE, 'llm_familiarity')
    op.drop_column(_TABLE, 'llm_descriptors_json')
