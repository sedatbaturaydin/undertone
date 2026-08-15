"""match_method check kısıtına spotify_id eklendi

Wikidata hızlı yolu (2026-08-15) `MatchMethod.spotify_id` değerini getirdi ama
0004'ün CHECK kısıtı yalnızca eski üç değeri tanıyordu; ilk canlı koşuda
`ck_artist_identities_match_method_valid` ihlaliyle yakalandı. Birim testler
bellek deposu kullandığı ve SQL entegrasyon testleri bu makinede atlandığı için
kısıt ancak gerçek PostgreSQL'de görüldü (2D'nin dersi bir kez daha).

Revision ID: 0007
Revises: 0006
Create Date: 2026-08-15 00:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = '0007'
down_revision: str | None = '0006'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CONSTRAINT = 'ck_artist_identities_match_method_valid'
_TABLE = 'artist_identities'


def upgrade() -> None:
    # op.f: ad zaten nihai; sarılmazsa konvansiyon 'ck_<tablo>_' önekini ikinci kez ekliyor.
    op.drop_constraint(op.f(_CONSTRAINT), _TABLE, type_='check')
    op.create_check_constraint(
        op.f(_CONSTRAINT),
        _TABLE,
        "match_method IN ('exact', 'scored', 'none', 'spotify_id')",
    )


def downgrade() -> None:
    # Geri alma öncesi spotify_id satırları temizlenmeli, yoksa kısıt kurulamaz.
    # Yalnızca kimlik satırları silinir: artist_metadata mbid ile paylaşılıyor ve
    # başka bir yoldan çözülmüş kimlik aynı mbid'i işaret ediyor olabilir; kimliksiz
    # kalan metadata zararsız bir cache satırıdır, kimlikler yeniden çözülür.
    op.execute("DELETE FROM artist_identities WHERE match_method = 'spotify_id'")
    op.drop_constraint(op.f(_CONSTRAINT), _TABLE, type_='check')
    op.create_check_constraint(
        op.f(_CONSTRAINT),
        _TABLE,
        "match_method IN ('exact', 'scored', 'none')",
    )
