"""Tüm ORM modellerini tek noktadan açar.

Alembic autogenerate ve `create_all`, yalnızca import edilmiş modelleri `Base.metadata`
içinde görebilir; bu modül o import'u garanti eder.
"""

from app.models.catalog import CatalogTrackMatch
from app.models.credits import CreditAccount, CreditLedgerEntry
from app.models.feedback import UserFeedback
from app.models.generation import (
    GeneratedPlaylist,
    GeneratedPlaylistItem,
    GenerationRequest,
)
from app.models.listening import ListeningReportRow, ListeningSnapshot, ListeningSnapshotItem
from app.models.metadata import (
    ArtistIdentity,
    ArtistMetadata,
    EnrichmentJob,
    WikidataSweepState,
)
from app.models.streaming import StreamingConnection
from app.models.user import User

__all__ = [
    "ArtistIdentity",
    "ArtistMetadata",
    "CatalogTrackMatch",
    "CreditAccount",
    "CreditLedgerEntry",
    "EnrichmentJob",
    "GeneratedPlaylist",
    "GeneratedPlaylistItem",
    "GenerationRequest",
    "ListeningReportRow",
    "ListeningSnapshot",
    "ListeningSnapshotItem",
    "StreamingConnection",
    "User",
    "UserFeedback",
    "WikidataSweepState",
]
