"""SQLAlchemy tabanlı repository implementasyonu.

ORM nesneleri bu katmanın dışına çıkmaz; sınırda `app.schemas.generation` modellerine
çevrilir. Böylece endpoint'ler ve testler ORM'e bağlanmaz.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import sqlalchemy as sa
from sqlalchemy import CursorResult, delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ArtistIdentity,
    CatalogTrackMatch,
    CreditAccount,
    CreditLedgerEntry,
    EnrichmentJob,
    GeneratedPlaylist,
    GeneratedPlaylistItem,
    GenerationRequest,
    ListeningReportRow,
    ListeningSnapshot,
    ListeningSnapshotItem,
    StreamingConnection,
    User,
    UserFeedback,
    WikidataSweepState,
)
from app.models import (
    ArtistMetadata as ArtistMetadataRow,
)
from app.repositories.protocols import AccountRow, LedgerEntry, StoredReport
from app.schemas.credits import Bucket
from app.schemas.feedback import (
    FeedbackValue,
    ItemDownReason,
    PlaylistDownReason,
    PlaylistFeedback,
    PlaylistVerdict,
)
from app.schemas.generation import (
    Generation,
    GenerationStatus,
    Playlist,
    PlaylistItem,
    RetryVariant,
)
from app.schemas.integration import ProviderConnection
from app.schemas.intent import PromptIntent
from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.schemas.report import ListeningReport
from app.services.catalog.models import CatalogMatch, CatalogMatchMethod
from app.services.metadata.describe import merge_stored_llm_tags
from app.services.metadata.models import (
    ArtistMetadata,
    ArtistRef,
    CachedArtist,
    DescribeTarget,
    EnrichmentJobRecord,
    ResolvedArtist,
    SweepState,
    Tag,
    TagSource,
)
from app.services.music.models import TimeRange


def _to_uuid(value: str) -> uuid.UUID:
    return uuid.UUID(value)


def _to_playlist(row: GeneratedPlaylist) -> Playlist:
    return Playlist(
        id=str(row.id),
        title=row.title,
        description=row.description,
        provider_playlist_id=row.provider_playlist_id,
        items=[
            PlaylistItem(
                position=item.position,
                track_name=item.track_name,
                artist_name=item.artist_name,
                album_name=item.album_name,
                provider_track_id=item.provider_track_id,
                duration_ms=item.duration_ms,
                album_image_url=item.album_image_url,
                relevance_score=item.relevance_score,
                explanation=item.explanation,
            )
            for item in row.items
        ],
    )


def _to_schema(row: GenerationRequest) -> Generation:
    playlist = _to_playlist(row.playlist) if row.playlist is not None else None
    return Generation(
        id=str(row.id),
        status=GenerationStatus(row.status),
        prompt=row.raw_prompt,
        created_at=row.created_at,
        completed_at=row.completed_at,
        playlist=playlist,
        parsed_intent=(
            PromptIntent.model_validate(row.parsed_intent_json) if row.parsed_intent_json else None
        ),
        # 4B'de `stub_generator` silindi: kalıcı hale gelen her üretim gerçek hattan
        # geçiyor, yani sahte üretim artık üretilemiyor. Kolon eklemek saklanacak bir
        # değişkenlik olmadığı için gereksiz; sabit `False` bellek içi deponun
        # döndürdüğüyle aynı (bkz. tests/test_repositories.py davranış eşitliği testi).
        is_stub=False,
        retry_of=str(row.retry_of_id) if row.retry_of_id is not None else None,
        retry_variant=(RetryVariant(row.retry_variant) if row.retry_variant is not None else None),
    )


class SqlUserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def ensure_user(self, user_id: str, email: str | None) -> None:
        # Tek statement'lık upsert: token doğrulandıktan sonra her istekte çalışıyor,
        # SELECT+INSERT ikilisi gereksiz round trip ve yarış koşulu demek olurdu.
        statement = (
            insert(User)
            .values(id=_to_uuid(user_id), email=email)
            .on_conflict_do_update(
                index_elements=[User.id],
                set_={"email": email, "updated_at": func.now()},
            )
        )
        await self.session.execute(statement)
        await self.session.commit()

    async def delete_user(self, user_id: str) -> bool:
        # cast: AsyncSession.execute Result[Any] olarak tiplenmiş, DML'de dönen gerçek
        # nesne CursorResult ve `rowcount` yalnızca onda tanımlı.
        result = cast(
            "CursorResult[Any]",
            await self.session.execute(delete(User).where(User.id == _to_uuid(user_id))),
        )
        await self.session.commit()
        return result.rowcount > 0


class SqlGenerationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        user_id: str,
        generation: Generation,
        metadata: dict[str, object] | None = None,
    ) -> Generation:
        request = GenerationRequest(
            id=_to_uuid(generation.id),
            user_id=_to_uuid(user_id),
            raw_prompt=generation.prompt,
            status=generation.status.value,
            created_at=generation.created_at.astimezone(UTC),
            completed_at=generation.completed_at,
            parsed_intent_json=(
                generation.parsed_intent.model_dump(mode="json")
                if generation.parsed_intent is not None
                else None
            ),
            retry_of_id=(
                _to_uuid(generation.retry_of) if generation.retry_of is not None else None
            ),
            retry_variant=(
                generation.retry_variant.value if generation.retry_variant is not None else None
            ),
            # `_to_schema` bunu GERİ OKUMUYOR: kolon yalnızca ölçüm sorgusu için
            # var, API yanıtına girmiyor (protokol notu).
            metadata_json=dict(metadata) if metadata else None,
        )
        if generation.playlist is not None:
            request.playlist = GeneratedPlaylist(
                id=_to_uuid(generation.playlist.id),
                user_id=_to_uuid(user_id),
                title=generation.playlist.title,
                description=generation.playlist.description,
                provider_playlist_id=generation.playlist.provider_playlist_id,
                items=[
                    GeneratedPlaylistItem(
                        position=item.position,
                        track_name=item.track_name,
                        artist_name=item.artist_name,
                        album_name=item.album_name,
                        provider_track_id=item.provider_track_id,
                        duration_ms=item.duration_ms,
                        album_image_url=item.album_image_url,
                        relevance_score=item.relevance_score,
                        explanation=item.explanation,
                    )
                    for item in generation.playlist.items
                ],
            )
        self.session.add(request)
        await self.session.commit()
        await self.session.refresh(request)
        return _to_schema(request)

    async def get(self, user_id: str, generation_id: str) -> Generation | None:
        try:
            request_id = _to_uuid(generation_id)
        except ValueError:
            # Geçersiz formatlı id, 404 olarak ele alınır; 500 değil.
            return None
        result = await self.session.execute(
            select(GenerationRequest).where(
                GenerationRequest.id == request_id,
                GenerationRequest.user_id == _to_uuid(user_id),
            )
        )
        row = result.scalar_one_or_none()
        return None if row is None else _to_schema(row)

    async def list_for_user(self, user_id: str) -> list[Generation]:
        result = await self.session.execute(
            select(GenerationRequest)
            .where(GenerationRequest.user_id == _to_uuid(user_id))
            .order_by(GenerationRequest.created_at.desc())
        )
        return [_to_schema(row) for row in result.scalars().all()]

    async def delete(self, user_id: str, generation_id: str) -> bool:
        try:
            request_id = _to_uuid(generation_id)
        except ValueError:
            # Geçersiz formatlı id "yok" demektir; 500 değil (get ile aynı savunma).
            return False
        # generated_playlists ve item'lar FK ondelete=CASCADE ile gider (migration 0001).
        result = await self.session.execute(
            delete(GenerationRequest).where(
                GenerationRequest.id == request_id,
                GenerationRequest.user_id == _to_uuid(user_id),
            )
        )
        await self.session.commit()
        return cast(CursorResult[Any], result).rowcount > 0


def _to_connection_schema(row: StreamingConnection) -> ProviderConnection:
    return ProviderConnection(
        provider=row.provider,
        provider_user_id=row.provider_user_id,
        encrypted_refresh_token=row.encrypted_refresh_token,
        encrypted_access_token=row.encrypted_access_token,
        access_token_expires_at=row.access_token_expires_at,
        # Spotify scope'ları boşlukla ayrılmış tek string olarak veriyor; kolonda da
        # o biçimde duruyor, sınırda listeye çevriliyor.
        scopes=row.scopes.split() if row.scopes else [],
        scope_version=row.scope_version,
        capabilities=row.capabilities_json or {},
        connected_at=row.connected_at,
        disconnected_at=row.disconnected_at,
    )


class SqlStreamingConnectionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert(self, user_id: str, connection: ProviderConnection) -> ProviderConnection:
        values: dict[str, Any] = {
            "user_id": _to_uuid(user_id),
            "provider": connection.provider,
            "provider_user_id": connection.provider_user_id,
            "encrypted_refresh_token": connection.encrypted_refresh_token,
            "encrypted_access_token": connection.encrypted_access_token,
            "access_token_expires_at": connection.access_token_expires_at,
            "scopes": " ".join(connection.scopes),
            "scope_version": connection.scope_version,
            "capabilities_json": connection.capabilities,
            "capabilities_probed_at": datetime.now(UTC) if connection.capabilities else None,
        }
        statement = (
            insert(StreamingConnection)
            .values(**values)
            .on_conflict_do_update(
                index_elements=[StreamingConnection.user_id, StreamingConnection.provider],
                # Yeniden bağlanma aynı satırı canlandırır: disconnected_at temizlenir,
                # connected_at yeni bağlantı anına çekilir.
                set_={
                    **{k: v for k, v in values.items() if k not in ("user_id", "provider")},
                    "disconnected_at": None,
                    "connected_at": func.now(),
                    "updated_at": func.now(),
                },
            )
            .returning(StreamingConnection)
        )
        result = await self.session.execute(statement)
        row = result.scalar_one()
        await self.session.commit()
        return _to_connection_schema(row)

    async def get(self, user_id: str, provider: str) -> ProviderConnection | None:
        result = await self.session.execute(
            select(StreamingConnection).where(
                StreamingConnection.user_id == _to_uuid(user_id),
                StreamingConnection.provider == provider,
            )
        )
        row = result.scalar_one_or_none()
        return None if row is None else _to_connection_schema(row)

    async def store_access_token(
        self,
        user_id: str,
        provider: str,
        encrypted_access_token: str,
        expires_at: datetime,
    ) -> None:
        await self.session.execute(
            update(StreamingConnection)
            .where(
                StreamingConnection.user_id == _to_uuid(user_id),
                StreamingConnection.provider == provider,
            )
            .values(
                encrypted_access_token=encrypted_access_token,
                access_token_expires_at=expires_at,
                updated_at=func.now(),
            )
        )
        await self.session.commit()

    async def mark_disconnected(self, user_id: str, provider: str) -> bool:
        result = cast(
            "CursorResult[Any]",
            await self.session.execute(
                update(StreamingConnection)
                .where(
                    StreamingConnection.user_id == _to_uuid(user_id),
                    StreamingConnection.provider == provider,
                )
                .values(
                    disconnected_at=func.now(),
                    # §7.3: bağlantı kaldırıldığında token'lar silinmelidir.
                    encrypted_refresh_token=None,
                    encrypted_access_token=None,
                    access_token_expires_at=None,
                    updated_at=func.now(),
                )
            ),
        )
        await self.session.commit()
        return result.rowcount > 0


def _to_snapshot_schema(row: ListeningSnapshot) -> Snapshot:
    return Snapshot(
        snapshot_type=SnapshotType(row.snapshot_type),
        time_range=TimeRange(row.time_range) if row.time_range else None,
        captured_at=row.captured_at,
        items=[
            SnapshotItem(
                rank=item.rank,
                provider_track_id=item.provider_track_id,
                provider_artist_id=item.provider_artist_id,
                weight=item.weight,
                played_at=item.played_at,
                item_metadata=item.metadata_json,
            )
            for item in row.items
        ],
    )


class SqlListeningSnapshotRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def replace(self, user_id: str, provider: str, snapshots: list[Snapshot]) -> None:
        # Sil-sonra-ekle: on_conflict_do_update öğeleri de eşleştirmek zorunda kalırdı,
        # oysa snapshot'ın öğe listesi bütünüyle değişiyor. Tek transaction'da.
        for snapshot in snapshots:
            time_range = snapshot.time_range.value if snapshot.time_range else None
            await self.session.execute(
                delete(ListeningSnapshot).where(
                    ListeningSnapshot.user_id == _to_uuid(user_id),
                    ListeningSnapshot.provider == provider,
                    ListeningSnapshot.snapshot_type == snapshot.snapshot_type.value,
                    ListeningSnapshot.time_range.is_(None)
                    if time_range is None
                    else ListeningSnapshot.time_range == time_range,
                )
            )
            self.session.add(
                ListeningSnapshot(
                    user_id=_to_uuid(user_id),
                    provider=provider,
                    snapshot_type=snapshot.snapshot_type.value,
                    time_range=time_range,
                    captured_at=snapshot.captured_at.astimezone(UTC),
                    items=[
                        ListeningSnapshotItem(
                            rank=item.rank,
                            provider_track_id=item.provider_track_id,
                            provider_artist_id=item.provider_artist_id,
                            weight=item.weight,
                            played_at=item.played_at,
                            metadata_json=item.item_metadata,
                        )
                        for item in snapshot.items
                    ],
                )
            )
        await self.session.commit()

    async def get(
        self,
        user_id: str,
        provider: str,
        snapshot_type: SnapshotType,
        time_range: TimeRange | None,
    ) -> Snapshot | None:
        result = await self.session.execute(
            select(ListeningSnapshot).where(
                ListeningSnapshot.user_id == _to_uuid(user_id),
                ListeningSnapshot.provider == provider,
                ListeningSnapshot.snapshot_type == snapshot_type.value,
                ListeningSnapshot.time_range.is_(None)
                if time_range is None
                else ListeningSnapshot.time_range == time_range.value,
            )
        )
        row = result.scalar_one_or_none()
        return None if row is None else _to_snapshot_schema(row)

    async def last_captured_at(self, user_id: str, provider: str) -> datetime | None:
        result = await self.session.execute(
            select(func.max(ListeningSnapshot.captured_at)).where(
                ListeningSnapshot.user_id == _to_uuid(user_id),
                ListeningSnapshot.provider == provider,
            )
        )
        return result.scalar_one_or_none()


def _to_tag(raw: dict[str, Any]) -> Tag:
    return Tag(value=raw["value"], weight=float(raw["weight"]), source=TagSource(raw["source"]))


def _to_metadata_schema(row: ArtistMetadataRow) -> ArtistMetadata:
    return ArtistMetadata(
        mbid=str(row.mbid),
        name=row.name,
        tags=[_to_tag(t) for t in row.tags_json],
        raw_genres=list(row.raw_genres_json),
        confidence=row.confidence,
        sources=list(row.sources),
        mapping_version=row.mapping_version,
    )


class SqlArtistMetadataRepository:
    """Sanatçı kimliği ve metadata cache'i.

    Kullanıcı kapsamlı değil: hiçbir sorgu `user_id` filtrelemiyor ve tablolar `users`'a
    referans vermiyor (spec §5).
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def known_provider_ids(self, provider: str, provider_artist_ids: list[str]) -> set[str]:
        if not provider_artist_ids:
            return set()
        result = await self.session.execute(
            select(ArtistIdentity.provider_artist_id).where(
                ArtistIdentity.provider == provider,
                ArtistIdentity.provider_artist_id.in_(provider_artist_ids),
            )
        )
        return set(result.scalars().all())

    async def save_identity(self, ref: ArtistRef, resolved: ResolvedArtist) -> None:
        statement = insert(ArtistIdentity).values(
            provider=ref.provider,
            provider_artist_id=ref.provider_artist_id,
            name_at_lookup=ref.name,
            mbid=_to_uuid(resolved.mbid) if resolved.mbid else None,
            match_method=resolved.match_method.value,
            confidence=resolved.confidence,
            resolved_at=datetime.now(UTC),
        )
        await self.session.execute(
            statement.on_conflict_do_update(
                index_elements=[ArtistIdentity.provider, ArtistIdentity.provider_artist_id],
                set_={
                    "name_at_lookup": statement.excluded.name_at_lookup,
                    "mbid": statement.excluded.mbid,
                    "match_method": statement.excluded.match_method,
                    "confidence": statement.excluded.confidence,
                    "resolved_at": statement.excluded.resolved_at,
                },
            )
        )
        await self.session.commit()

    async def save_identities(self, resolutions: list[tuple[ArtistRef, ResolvedArtist]]) -> None:
        if not resolutions:
            return
        now = datetime.now(UTC)
        # Aynı sanatçı listede iki kez varsa son kazanır: çoklu-VALUES upsert'te aynı
        # anahtara iki satır "cannot affect row a second time" hatası verir.
        rows: dict[tuple[str, str], dict] = {}
        for ref, resolved in resolutions:
            rows[(ref.provider, ref.provider_artist_id)] = {
                "provider": ref.provider,
                "provider_artist_id": ref.provider_artist_id,
                "name_at_lookup": ref.name,
                "mbid": _to_uuid(resolved.mbid) if resolved.mbid else None,
                "match_method": resolved.match_method.value,
                "confidence": resolved.confidence,
                "resolved_at": now,
            }
        statement = insert(ArtistIdentity).values(list(rows.values()))
        await self.session.execute(
            statement.on_conflict_do_update(
                index_elements=[ArtistIdentity.provider, ArtistIdentity.provider_artist_id],
                set_={
                    "name_at_lookup": statement.excluded.name_at_lookup,
                    "mbid": statement.excluded.mbid,
                    "match_method": statement.excluded.match_method,
                    "confidence": statement.excluded.confidence,
                    "resolved_at": statement.excluded.resolved_at,
                },
            )
        )
        await self.session.commit()

    async def _stored_llm_descriptors(self, mbids: list[str]) -> dict[str, dict]:
        """Satırda duran ham LLM yanıtlarını getirir.

        Süpürme ile betimleyici aynı satıra yazıyor ama birbirlerinden habersizler;
        `tags_json` tek alan olduğu için son yazan kazanıyordu. Betimleyici verisi
        ayrı kolonda hayatta kaldığından yazma anında yeniden birleştirmek yeterli.
        """
        if not mbids:
            return {}
        rows = (
            await self.session.execute(
                select(
                    ArtistMetadataRow.mbid,
                    ArtistMetadataRow.llm_descriptors_json,
                ).where(ArtistMetadataRow.mbid.in_([_to_uuid(m) for m in mbids]))
            )
        ).all()
        return {str(mbid): descriptors for mbid, descriptors in rows if descriptors}

    async def save_metadata_bulk(self, items: list[ArtistMetadata]) -> None:
        if not items:
            return
        now = datetime.now(UTC)
        stored = await self._stored_llm_descriptors([m.mbid for m in items])
        rows: dict[str, dict] = {}
        for metadata in items:
            tags = merge_stored_llm_tags(
                list(metadata.tags),
                mbid=metadata.mbid,
                name=metadata.name,
                descriptors=stored.get(metadata.mbid),
            )
            rows[metadata.mbid] = {
                "mbid": _to_uuid(metadata.mbid),
                "name": metadata.name,
                "tags_json": [
                    {"value": t.value, "weight": t.weight, "source": t.source.value} for t in tags
                ],
                "raw_genres_json": list(metadata.raw_genres),
                "confidence": metadata.confidence,
                "sources": list(metadata.sources),
                "mapping_version": metadata.mapping_version,
                "fetched_at": now,
            }
        statement = insert(ArtistMetadataRow).values(list(rows.values()))
        await self.session.execute(
            statement.on_conflict_do_update(
                index_elements=[ArtistMetadataRow.mbid],
                set_={
                    "name": statement.excluded.name,
                    "tags_json": statement.excluded.tags_json,
                    "raw_genres_json": statement.excluded.raw_genres_json,
                    "confidence": statement.excluded.confidence,
                    "sources": statement.excluded.sources,
                    "mapping_version": statement.excluded.mapping_version,
                    "fetched_at": statement.excluded.fetched_at,
                },
            )
        )
        await self.session.commit()

    async def save_metadata(self, metadata: ArtistMetadata) -> None:
        stored = await self._stored_llm_descriptors([metadata.mbid])
        tags = merge_stored_llm_tags(
            list(metadata.tags),
            mbid=metadata.mbid,
            name=metadata.name,
            descriptors=stored.get(metadata.mbid),
        )
        statement = insert(ArtistMetadataRow).values(
            mbid=_to_uuid(metadata.mbid),
            name=metadata.name,
            tags_json=[
                {"value": t.value, "weight": t.weight, "source": t.source.value} for t in tags
            ],
            raw_genres_json=list(metadata.raw_genres),
            confidence=metadata.confidence,
            sources=list(metadata.sources),
            mapping_version=metadata.mapping_version,
            fetched_at=datetime.now(UTC),
        )
        await self.session.execute(
            statement.on_conflict_do_update(
                index_elements=[ArtistMetadataRow.mbid],
                set_={
                    "name": statement.excluded.name,
                    "tags_json": statement.excluded.tags_json,
                    "raw_genres_json": statement.excluded.raw_genres_json,
                    "confidence": statement.excluded.confidence,
                    "sources": statement.excluded.sources,
                    "mapping_version": statement.excluded.mapping_version,
                    "fetched_at": statement.excluded.fetched_at,
                },
            )
        )
        await self.session.commit()

    async def get_metadata(self, mbid: str) -> ArtistMetadata | None:
        result = await self.session.execute(
            select(ArtistMetadataRow).where(ArtistMetadataRow.mbid == _to_uuid(mbid))
        )
        row = result.scalar_one_or_none()
        return None if row is None else _to_metadata_schema(row)

    async def tags_by_provider_id(
        self, provider: str, provider_artist_ids: list[str]
    ) -> dict[str, list[Tag]]:
        if not provider_artist_ids:
            return {}
        # Tek join: kimlik ve metadata ayrı sorgularla çekilse N+1 olurdu ve bu metot her
        # `GET /listening` çağrısında onlarca sanatçı için çalışıyor.
        result = await self.session.execute(
            select(ArtistIdentity.provider_artist_id, ArtistMetadataRow.tags_json)
            .join(ArtistMetadataRow, ArtistMetadataRow.mbid == ArtistIdentity.mbid)
            .where(
                ArtistIdentity.provider == provider,
                ArtistIdentity.provider_artist_id.in_(provider_artist_ids),
            )
        )
        return {row[0]: [_to_tag(t) for t in row[1]] for row in result.all()}

    async def raw_genres_by_provider_id(
        self, provider: str, provider_artist_ids: list[str]
    ) -> dict[str, list[str]]:
        if not provider_artist_ids:
            return {}
        # `tags_by_provider_id` ile birebir aynı join, yalnızca seçilen kolon farklı.
        result = await self.session.execute(
            select(ArtistIdentity.provider_artist_id, ArtistMetadataRow.raw_genres_json)
            .join(ArtistMetadataRow, ArtistMetadataRow.mbid == ArtistIdentity.mbid)
            .where(
                ArtistIdentity.provider == provider,
                ArtistIdentity.provider_artist_id.in_(provider_artist_ids),
            )
        )
        return {row[0]: list(row[1] or []) for row in result.all()}

    async def artists_matching_tags(
        self, provider: str, tags: list[str], *, limit: int
    ) -> list[CachedArtist]:
        if not tags:
            return []
        # tags_json bir {value, weight, source} dizisi; jsonb_array_elements ile
        # "en az bir etiket kesişiyor" süzgeci veritabanında uygulanır — 20 bin+
        # satırlık cache'i Python'a taşımak her üretimde gereksiz yük olurdu.
        result = await self.session.execute(
            select(
                ArtistIdentity.provider_artist_id,
                ArtistIdentity.name_at_lookup,
                ArtistMetadataRow.tags_json,
            )
            .join(ArtistMetadataRow, ArtistMetadataRow.mbid == ArtistIdentity.mbid)
            .where(
                ArtistIdentity.provider == provider,
                text(
                    "EXISTS (SELECT 1 FROM jsonb_array_elements(artist_metadata.tags_json) e "
                    "WHERE e->>'value' = ANY(:wanted))"
                ).bindparams(wanted=list(tags)),
            )
            # confidence DESC: cache'te ün sinyali yok (Spotify popularity kaldırıldı);
            # zengin/temiz eşlenmiş metadata en iyi eldeki vekil. Salt id sırası, tavan
            # kesmesini alfabetik-rastgele bir alt kümeye çeviriyordu. Gerçek ün vekili
            # (Wikidata sitelink sayısı) Faz 6 süpürme genişletmesine kayıtlı.
            .order_by(ArtistMetadataRow.confidence.desc(), ArtistIdentity.provider_artist_id)
            .limit(limit)
        )
        rows: list[CachedArtist] = []
        for provider_artist_id, name, tags_json in result.all():
            rows.append(
                CachedArtist(
                    provider_artist_id=provider_artist_id,
                    name=name,
                    tags={t["value"]: t["weight"] for t in (tags_json or [])},
                )
            )
        return rows

    async def cached_artists_by_name(
        self, provider: str, names: list[str]
    ) -> dict[str, CachedArtist]:
        if not names:
            return {}
        lowered = {name.lower(): name for name in names}
        result = await self.session.execute(
            select(
                ArtistIdentity.provider_artist_id,
                ArtistIdentity.name_at_lookup,
                ArtistMetadataRow.tags_json,
            )
            .join(ArtistMetadataRow, ArtistMetadataRow.mbid == ArtistIdentity.mbid)
            .where(
                ArtistIdentity.provider == provider,
                func.lower(ArtistIdentity.name_at_lookup).in_(list(lowered)),
            )
            # Aynı ada birden çok kimlik satırı olabilir; küçük id deterministik kazanır.
            .order_by(ArtistIdentity.provider_artist_id)
        )
        found: dict[str, CachedArtist] = {}
        for provider_artist_id, name, tags_json in result.all():
            requested = lowered.get(name.lower())
            if requested is None or requested in found or not tags_json:
                continue
            found[requested] = CachedArtist(
                provider_artist_id=provider_artist_id,
                name=name,
                tags={t["value"]: t["weight"] for t in tags_json},
            )
        return found

    async def confidence_by_provider_id(
        self, provider: str, provider_artist_ids: list[str]
    ) -> dict[str, float]:
        if not provider_artist_ids:
            return {}
        # `tags_by_provider_id` ile birebir aynı join, yalnızca seçilen kolon farklı.
        result = await self.session.execute(
            select(ArtistIdentity.provider_artist_id, ArtistMetadataRow.confidence)
            .join(ArtistMetadataRow, ArtistMetadataRow.mbid == ArtistIdentity.mbid)
            .where(
                ArtistIdentity.provider == provider,
                ArtistIdentity.provider_artist_id.in_(provider_artist_ids),
            )
        )
        return {row[0]: row[1] for row in result.all()}

    async def low_resolution_artists(
        self, *, limit: int, min_distinct: int
    ) -> list[DescribeTarget]:
        # Ayırt edici = source != 'derived'. Sayım SQL'de yapılıyor: 22 bin satırı
        # Python'a çekip filtrelemek her boşta kalma turunda gereksiz trafik olurdu.
        statement = (
            select(ArtistMetadataRow)
            .where(ArtistMetadataRow.llm_attempted_at.is_(None))
            .where(
                sa.func.coalesce(
                    sa.select(sa.func.count())
                    .select_from(
                        sa.func.jsonb_array_elements(ArtistMetadataRow.tags_json).alias("t")
                    )
                    .where(sa.text("t->>'source' <> 'derived'"))
                    .scalar_subquery(),
                    0,
                )
                < min_distinct
            )
            .order_by(ArtistMetadataRow.mbid)
            .limit(limit)
        )
        rows = (await self.session.execute(statement)).scalars().all()
        return [
            DescribeTarget(
                mbid=str(row.mbid),
                name=row.name,
                tags=[
                    Tag(
                        value=t["value"],
                        weight=float(t["weight"]),
                        source=TagSource(t["source"]),
                    )
                    for t in (row.tags_json or [])
                ],
            )
            for row in rows
        ]

    async def save_llm_description(
        self, mbid: str, *, tags: list[Tag], descriptors: dict, familiarity: str
    ) -> None:
        values: dict = {
            "llm_descriptors_json": descriptors or None,
            "llm_familiarity": familiarity,
            "llm_attempted_at": datetime.now(UTC),
        }
        # Etiket yazılmayan durumda (low/unknown) tags_json'a DOKUNULMAZ: elde
        # daha iyisi yokken mevcut vektörü bozmak gerileme olurdu.
        if tags:
            values["tags_json"] = [
                {"value": t.value, "weight": t.weight, "source": t.source.value} for t in tags
            ]
        await self.session.execute(
            update(ArtistMetadataRow)
            .where(ArtistMetadataRow.mbid == _to_uuid(mbid))
            .values(**values)
        )
        await self.session.commit()

    async def llm_attempts_since(self, moment: datetime) -> int:
        return int(
            (
                await self.session.execute(
                    select(sa.func.count())
                    .select_from(ArtistMetadataRow)
                    .where(ArtistMetadataRow.llm_attempted_at >= moment)
                )
            ).scalar_one()
        )


class SqlEnrichmentJobRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def enqueue(self, refs: list[ArtistRef]) -> int:
        if not refs:
            return 0
        written = 0
        for ref in refs:
            statement = insert(EnrichmentJob).values(
                id=uuid.uuid4(),
                entity_type="artist",
                provider=ref.provider,
                provider_entity_id=ref.provider_artist_id,
                name_hint=ref.name,
                genres_hint=list(ref.provider_genres),
                status="pending",
                scheduled_at=datetime.now(UTC),
            )
            # Kısmi UNIQUE index'e çarpanlar sessizce atlanıyor: aynı sanatçı için ikinci
            # bir bekleyen iş oluşturmanın anlamı yok. `index_where` olmadan PostgreSQL
            # hangi kısmi index'in hedeflendiğini bilemez.
            #
            # Yüklem `text()` ile **literal** yazılıyor. `status.in_([...])` kullanılırsa
            # SQLAlchemy ilk derlemede literal üretiyor ama cache'lenmiş sonraki
            # çalıştırmalarda bağlı parametreye düşüyor; PostgreSQL ise kısmi index'i
            # bağlı parametreli bir yüklemle eşleştiremiyor ve
            # "no unique or exclusion constraint matching" hatası veriyor. Tek ref ile
            # çağrıldığında görünmüyor, çoklu ref ile patlıyor.
            result = await self.session.execute(
                statement.on_conflict_do_nothing(
                    index_elements=[
                        EnrichmentJob.entity_type,
                        EnrichmentJob.provider,
                        EnrichmentJob.provider_entity_id,
                    ],
                    index_where=text("status IN ('pending', 'running')"),
                )
            )
            written += cast(CursorResult[Any], result).rowcount
        await self.session.commit()
        return written

    async def claim(self, limit: int, *, now: datetime | None = None) -> list[EnrichmentJobRecord]:
        moment = now or datetime.now(UTC)
        # SKIP LOCKED: birden fazla uvicorn süreci aynı işi almasın. Alt sorgu ile
        # UPDATE ... RETURNING birleşiyor, tek round-trip.
        claimable = (
            select(EnrichmentJob.id)
            .where(
                EnrichmentJob.status == "pending",
                EnrichmentJob.scheduled_at <= moment,
            )
            .order_by(EnrichmentJob.scheduled_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
            .scalar_subquery()
        )
        result = await self.session.execute(
            update(EnrichmentJob)
            .where(EnrichmentJob.id.in_(claimable))
            .values(status="running", claimed_at=moment)
            .returning(
                EnrichmentJob.id,
                EnrichmentJob.provider,
                EnrichmentJob.provider_entity_id,
                EnrichmentJob.name_hint,
                EnrichmentJob.attempts,
                EnrichmentJob.genres_hint,
            )
        )
        rows = result.all()
        await self.session.commit()
        return [
            EnrichmentJobRecord(
                id=str(row[0]),
                provider=row[1],
                provider_entity_id=row[2],
                name_hint=row[3],
                attempts=row[4],
                provider_genres=list(row[5] or []),
            )
            for row in rows
        ]

    async def complete(self, job_id: str) -> None:
        await self.session.execute(
            update(EnrichmentJob)
            .where(EnrichmentJob.id == _to_uuid(job_id))
            .values(status="done", completed_at=datetime.now(UTC), claimed_at=None)
        )
        await self.session.commit()

    async def reschedule(self, job_id: str, *, delay_seconds: float, error: str) -> None:
        await self.session.execute(
            update(EnrichmentJob)
            .where(EnrichmentJob.id == _to_uuid(job_id))
            .values(
                status="pending",
                attempts=EnrichmentJob.attempts + 1,
                last_error=error,
                claimed_at=None,
                scheduled_at=datetime.now(UTC) + timedelta(seconds=delay_seconds),
            )
        )
        await self.session.commit()

    async def fail(self, job_id: str, error: str) -> None:
        await self.session.execute(
            update(EnrichmentJob)
            .where(EnrichmentJob.id == _to_uuid(job_id))
            .values(
                status="failed",
                attempts=EnrichmentJob.attempts + 1,
                last_error=error,
                claimed_at=None,
                completed_at=datetime.now(UTC),
            )
        )
        await self.session.commit()

    async def recover_stale(self, *, older_than_seconds: float, now: datetime | None = None) -> int:
        moment = now or datetime.now(UTC)
        cutoff = moment - timedelta(seconds=older_than_seconds)
        result = await self.session.execute(
            update(EnrichmentJob)
            .where(
                EnrichmentJob.status == "running",
                EnrichmentJob.claimed_at.is_not(None),
                EnrichmentJob.claimed_at <= cutoff,
            )
            # `scheduled_at`'e dokunulmuyor: iş zaten vadesi gelmişti, geri koymak onu
            # yeniden ertelemek olurdu.
            .values(status="pending", claimed_at=None)
        )
        await self.session.commit()
        return cast(CursorResult[Any], result).rowcount

    async def status_counts(self, provider: str, provider_entity_ids: list[str]) -> dict[str, int]:
        if not provider_entity_ids:
            return {}
        result = await self.session.execute(
            select(EnrichmentJob.status, func.count())
            .where(
                EnrichmentJob.provider == provider,
                EnrichmentJob.provider_entity_id.in_(provider_entity_ids),
            )
            .group_by(EnrichmentJob.status)
        )
        return {row[0]: row[1] for row in result.all()}


class SqlPlaylistRepository:
    """Playlist erişimi ve export durumu.

    `save_resolutions` ve `set_provider_playlist_id` `user_id` almıyor: sahiplik
    endpoint'te `get` ile doğrulanıyor ve playlist kimliği tahmin edilemez bir UUID.
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, user_id: str, playlist_id: str) -> Playlist | None:
        try:
            wanted = _to_uuid(playlist_id)
        except ValueError:
            # Geçersiz formatlı id, 404 olarak ele alınır; 500 değil
            # (`SqlGenerationRepository.get` ile aynı davranış).
            return None
        result = await self.session.execute(
            select(GeneratedPlaylist).where(
                GeneratedPlaylist.id == wanted,
                GeneratedPlaylist.user_id == _to_uuid(user_id),
            )
        )
        row = result.scalar_one_or_none()
        return None if row is None else _to_playlist(row)

    async def save_resolutions(self, playlist_id: str, resolutions: dict[int, str]) -> None:
        if not resolutions:
            return
        for position, provider_track_id in resolutions.items():
            await self.session.execute(
                update(GeneratedPlaylistItem)
                .where(
                    GeneratedPlaylistItem.playlist_id == _to_uuid(playlist_id),
                    GeneratedPlaylistItem.position == position,
                )
                .values(provider_track_id=provider_track_id)
            )
        await self.session.commit()

    async def set_provider_playlist_id(self, playlist_id: str, provider_playlist_id: str) -> None:
        await self.session.execute(
            update(GeneratedPlaylist)
            .where(GeneratedPlaylist.id == _to_uuid(playlist_id))
            .values(provider_playlist_id=provider_playlist_id)
        )
        await self.session.commit()


class SqlFeedbackRepository:
    """Playlist ve parça geri bildirimi.

    Parça `position` ile adresleniyor ama satır item'ın UUID'sine bağlanıyor: adres
    API'nin kararlı doğal anahtarı (`uq_playlist_position`), referans bütünlüğü ise
    FK'nin işi -- hesap silindiğinde CASCADE de onun üzerinden çalışıyor.
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_for_playlist(self, user_id: str, playlist_id: str) -> PlaylistFeedback:
        result = await self.session.execute(
            select(
                UserFeedback.feedback_type,
                UserFeedback.reason,
                GeneratedPlaylistItem.position,
            )
            .outerjoin(
                GeneratedPlaylistItem,
                GeneratedPlaylistItem.id == UserFeedback.playlist_item_id,
            )
            .where(
                UserFeedback.user_id == _to_uuid(user_id),
                UserFeedback.playlist_id == _to_uuid(playlist_id),
            )
        )
        playlist: PlaylistVerdict | None = None
        playlist_reason: PlaylistDownReason | None = None
        items: dict[int, FeedbackValue] = {}
        item_reasons: dict[int, ItemDownReason] = {}
        for feedback_type, reason, position in result:
            if position is None:
                playlist = cast(PlaylistVerdict, feedback_type)
                if reason is not None:
                    playlist_reason = cast(PlaylistDownReason, reason)
            else:
                items[position] = cast(FeedbackValue, feedback_type)
                if reason is not None:
                    item_reasons[position] = cast(ItemDownReason, reason)
        return PlaylistFeedback(
            playlist=playlist,
            playlist_reason=playlist_reason,
            items=items,
            item_reasons=item_reasons,
        )

    async def set_playlist(
        self,
        user_id: str,
        playlist_id: str,
        value: PlaylistVerdict | None,
        reason: PlaylistDownReason | None = None,
    ) -> None:
        await self.session.execute(
            delete(UserFeedback).where(
                UserFeedback.user_id == _to_uuid(user_id),
                UserFeedback.playlist_id == _to_uuid(playlist_id),
                UserFeedback.playlist_item_id.is_(None),
            )
        )
        if value is not None:
            self.session.add(
                UserFeedback(
                    user_id=_to_uuid(user_id),
                    playlist_id=_to_uuid(playlist_id),
                    feedback_type=value,
                    # `value != "down"` iken None: `reason_only_for_down` CHECK'i
                    # aksi hâlde yazmayı reddeder ve şema hatası kullanıcıya 500
                    # olarak dönerdi. Şema doğrulaması (`_check_reason`) bunu
                    # zaten 422'de tutuyor; bu ikinci kemer.
                    reason=reason if value == "down" else None,
                )
            )
        await self.session.commit()

    async def set_item(
        self,
        user_id: str,
        playlist_id: str,
        position: int,
        value: FeedbackValue | None,
        artist: tuple[str, str] | None,
        reason: ItemDownReason | None = None,
    ) -> None:
        item_id = await self.session.scalar(
            select(GeneratedPlaylistItem.id).where(
                GeneratedPlaylistItem.playlist_id == _to_uuid(playlist_id),
                GeneratedPlaylistItem.position == position,
            )
        )
        if item_id is None:
            # Olmayan sıra sessizce yok sayılıyor; uç bunu 404'e çeviriyor.
            return
        # Sil + ekle, `ON CONFLICT DO UPDATE` yerine: iki farklı kısmi tekil indeks
        # var ve `on_conflict_do_update` tek bir hedef indeks istiyor. Silme,
        # `less_artist` -> `down` geçişinde bayat `artist_key`i de götürüyor (CHECK
        # aksi hâlde yazmayı reddederdi). İkisi aynı transaction'da: ara durum
        # kimseye görünmüyor.
        await self.session.execute(
            delete(UserFeedback).where(
                UserFeedback.user_id == _to_uuid(user_id),
                UserFeedback.playlist_item_id == item_id,
            )
        )
        if value is not None:
            self.session.add(
                UserFeedback(
                    user_id=_to_uuid(user_id),
                    playlist_id=_to_uuid(playlist_id),
                    playlist_item_id=item_id,
                    feedback_type=value,
                    artist_key=artist[0] if value == "less_artist" and artist else None,
                    artist_name=artist[1] if value == "less_artist" and artist else None,
                    # `artist_key` ile aynı gerekçe: `value != "down"` iken None,
                    # yoksa `reason_only_for_down` CHECK'i yazmayı reddeder.
                    reason=reason if value == "down" else None,
                )
            )
        await self.session.commit()

    async def avoided_artists(self, user_id: str, limit: int = 50) -> list[str]:
        """Join YOK: gösterim adı satırın kendisinde (spec §3.3). İlk yazımında
        item tablosuna join'liyordu ve bellek içi repo yazılan değeri döndürdüğü
        için ikisi ayrışabiliyordu -- SQL testi bunu yakaladı."""
        # DISTINCT ON: aynı sanatçının birden çok işareti tek ada iniyor. Dış sorgu
        # en yeniyi başa alıyor: `limit`e takılınca DÜŞEN en eski işaret olmalı.
        deduped = (
            select(UserFeedback.artist_key, UserFeedback.artist_name, UserFeedback.created_at)
            .where(
                UserFeedback.user_id == _to_uuid(user_id),
                UserFeedback.feedback_type == "less_artist",
            )
            .distinct(UserFeedback.artist_key)
            .order_by(UserFeedback.artist_key, UserFeedback.created_at.desc())
            .subquery()
        )
        result = await self.session.execute(
            select(deduped.c.artist_name).order_by(deduped.c.created_at.desc()).limit(limit)
        )
        return list(result.scalars())


class SqlCatalogMatchRepository:
    """Katalog çözümleme cache'i.

    Kullanıcı kapsamlı değil: hiçbir sorgu `user_id` filtrelemiyor ve tablo `users`'a
    referans vermiyor (spec §3.3).
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_many(self, provider: str, lookup_keys: list[str]) -> dict[str, CatalogMatch]:
        if not lookup_keys:
            return {}
        result = await self.session.execute(
            select(CatalogTrackMatch).where(
                CatalogTrackMatch.provider == provider,
                CatalogTrackMatch.lookup_key.in_(lookup_keys),
            )
        )
        return {row.lookup_key: _to_catalog_match(row) for row in result.scalars().all()}

    async def save(self, provider: str, matches: list[CatalogMatch]) -> None:
        if not matches:
            return
        now = datetime.now(UTC)
        statement = insert(CatalogTrackMatch).values(
            [
                {
                    "provider": provider,
                    "lookup_key": m.lookup_key,
                    "provider_track_id": m.provider_track_id,
                    "isrc": m.isrc,
                    "match_method": m.match_method.value,
                    "confidence": m.confidence,
                    "duration_ms": m.duration_ms,
                    "track_name": m.track_name,
                    "artist_name": m.artist_name,
                    "resolved_at": now,
                }
                for m in matches
            ]
        )
        await self.session.execute(
            statement.on_conflict_do_update(
                index_elements=[CatalogTrackMatch.provider, CatalogTrackMatch.lookup_key],
                set_={
                    "provider_track_id": statement.excluded.provider_track_id,
                    "isrc": statement.excluded.isrc,
                    "match_method": statement.excluded.match_method,
                    "confidence": statement.excluded.confidence,
                    "duration_ms": statement.excluded.duration_ms,
                    "track_name": statement.excluded.track_name,
                    "artist_name": statement.excluded.artist_name,
                    "resolved_at": statement.excluded.resolved_at,
                },
            )
        )
        await self.session.commit()


class SqlSweepStateRepository:
    """Wikidata süpürmesinin tek satırlık ilerleme durumu (id=1)."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self) -> SweepState:
        # Satır yoksa varsayılan değerlerle oluşturulur; çakışırsa dokunulmaz.
        await self.session.execute(
            insert(WikidataSweepState)
            .values(id=1, last_completed_at=None, current_slice=None, rows_upserted=0)
            .on_conflict_do_nothing(index_elements=[WikidataSweepState.id])
        )
        await self.session.commit()
        result = await self.session.execute(
            select(WikidataSweepState).where(WikidataSweepState.id == 1)
        )
        row = result.scalar_one()
        return SweepState(
            last_completed_at=row.last_completed_at,
            current_slice=row.current_slice,
            rows_upserted=row.rows_upserted,
        )

    async def save(self, state: SweepState) -> None:
        await self.session.execute(
            update(WikidataSweepState)
            .where(WikidataSweepState.id == 1)
            .values(
                last_completed_at=state.last_completed_at,
                current_slice=state.current_slice,
                rows_upserted=state.rows_upserted,
            )
        )
        await self.session.commit()


class SqlCreditRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def lock_account(self, user_id: str) -> AccountRow | None:
        # `with_for_update()` bu tasarımın kilit taşı: bakiye kontrolü ile düşüm
        # arasında kilit olmadan 1 kredili kullanıcı N paralel istekle N üretim alır.
        statement = (
            select(CreditAccount)
            .where(CreditAccount.user_id == _to_uuid(user_id))
            .with_for_update()
        )
        row = (await self.session.execute(statement)).scalar_one_or_none()
        if row is None:
            return None
        return AccountRow(
            user_id=str(row.user_id),
            free_balance=row.free_balance,
            paid_balance=row.paid_balance,
            period_key=row.period_key,
        )

    async def create_account(self, user_id: str, period_key: str) -> AccountRow:
        statement = (
            insert(CreditAccount)
            .values(
                user_id=_to_uuid(user_id), free_balance=0, paid_balance=0, period_key=period_key
            )
            .on_conflict_do_nothing(index_elements=[CreditAccount.user_id])
        )
        await self.session.execute(statement)
        locked = await self.lock_account(user_id)
        if locked is None:
            # `assert` DEĞİL: `python -O` altında assert'ler tamamen atılır ve bu
            # para yolunda kalan tek şey birkaç satır sonra patlayacak bir
            # `AttributeError` olurdu. Satır az önce yazıldı ya da zaten vardı;
            # buraya düşmek şema/replica seviyesinde bir sorun demektir.
            # `LookupError`: `update_balances`/`set_period` ile aynı aile.
            raise LookupError(f"credit account not found right after insert: {user_id}")
        return locked

    async def insert_entry(self, entry: LedgerEntry) -> bool:
        # `index_elements` verilmiyor: dört kısmi UNIQUE index'ten hangisine
        # çarpacağı `entry.kind`e göre değişiyor, tek bir hedef gösterilemez.
        # Hedefsiz `ON CONFLICT DO NOTHING` PostgreSQL'de bunların hepsini yakalar.
        statement = (
            insert(CreditLedgerEntry)
            .values(
                id=uuid.uuid4(),
                user_id=_to_uuid(entry.user_id),
                delta=entry.delta,
                bucket=entry.bucket.value,
                kind=entry.kind.value,
                generation_id=_to_uuid(entry.generation_id) if entry.generation_id else None,
                period_key=entry.period_key,
                idempotency_key=entry.idempotency_key,
                reason=entry.reason,
            )
            .on_conflict_do_nothing()
        )
        result = cast("CursorResult[Any]", await self.session.execute(statement))
        return result.rowcount > 0

    async def update_balances(self, user_id: str, *, free: int, paid: int) -> None:
        # Negatifi CHECK constraint de yakalar (son savunma hattı) ama burada ÖNCE
        # kontrol ediyoruz: `IntegrityError` para yolunda `ValueError`den daha zor
        # ayıklanan, SQLAlchemy'e özgü bir hata -- bellek implementasyonuyla aynı
        # istisna tipini üretmek çağıranı DB'ye bağlamaz.
        if free < 0 or paid < 0:
            raise ValueError("negatif bakiye")
        result = cast(
            "CursorResult[Any]",
            await self.session.execute(
                update(CreditAccount)
                .where(CreditAccount.user_id == _to_uuid(user_id))
                .values(free_balance=free, paid_balance=paid)
            ),
        )
        if result.rowcount == 0:
            # Sessizce sıfır satır güncellemek para yolunda kayıp anlamına gelir;
            # bellek tarafı zaten `dict` erişiminde `KeyError` (bir `LookupError`)
            # fırlatıyor, burada da aynı aile.
            raise LookupError(f"credit account not found: {user_id}")

    async def set_period(self, user_id: str, period_key: str) -> None:
        result = cast(
            "CursorResult[Any]",
            await self.session.execute(
                update(CreditAccount)
                .where(CreditAccount.user_id == _to_uuid(user_id))
                .values(period_key=period_key)
            ),
        )
        if result.rowcount == 0:
            raise LookupError(f"credit account not found: {user_id}")

    async def stale_spends(self, user_id: str, *, older_than: datetime) -> list[tuple[str, Bucket]]:
        # `user_id` filtresi alt sorguda da ŞART. İki gerekçe: (1) filtresiz hâli
        # her hesap dokunuşunda -- `GET /credits` dahil -- BÜTÜN ledger'ı tarar,
        # yani tablo büyüdükçe her istek yavaşlar; (2) doğruluğu, hiçbir yerde
        # yazılmamış bir varsayıma ("generation_id küresel olarak tekil") bağlar.
        # Şema bunu garanti etmiyor: unique index'ler `(generation_id, kind)`
        # üzerinde, `user_id` dahil değil. Bellek implementasyonu (`memory.py`)
        # aynı filtreyi taşıyor; ikisinin ayrışması bu dalda birkaç tur maliyet
        # çıkardı.
        closed = select(CreditLedgerEntry.generation_id).where(
            CreditLedgerEntry.user_id == _to_uuid(user_id),
            CreditLedgerEntry.kind.in_(("settle", "refund")),
            CreditLedgerEntry.generation_id.is_not(None),
        )
        statement = select(CreditLedgerEntry.generation_id, CreditLedgerEntry.bucket).where(
            CreditLedgerEntry.user_id == _to_uuid(user_id),
            CreditLedgerEntry.kind == "spend",
            CreditLedgerEntry.generation_id.is_not(None),
            CreditLedgerEntry.created_at < older_than,
            CreditLedgerEntry.generation_id.not_in(closed),
        )
        rows = (await self.session.execute(statement)).all()
        return [(str(gid), Bucket(bucket)) for gid, bucket in rows]

    async def spend_bucket(self, user_id: str, generation_id: str) -> Bucket | None:
        statement = select(CreditLedgerEntry.bucket).where(
            CreditLedgerEntry.user_id == _to_uuid(user_id),
            CreditLedgerEntry.kind == "spend",
            CreditLedgerEntry.generation_id == _to_uuid(generation_id),
        )
        bucket = (await self.session.execute(statement)).scalar_one_or_none()
        return Bucket(bucket) if bucket is not None else None

    async def generation_id_for_idempotency_key(
        self, user_id: str, idempotency_key: str
    ) -> str | None:
        statement = select(CreditLedgerEntry.generation_id).where(
            CreditLedgerEntry.user_id == _to_uuid(user_id),
            CreditLedgerEntry.kind == "spend",
            CreditLedgerEntry.idempotency_key == idempotency_key,
        )
        generation_id = (await self.session.execute(statement)).scalar_one_or_none()
        return str(generation_id) if generation_id is not None else None

    async def spend_was_refunded(self, user_id: str, generation_id: str) -> bool:
        statement = (
            select(CreditLedgerEntry.id)
            .where(
                CreditLedgerEntry.user_id == _to_uuid(user_id),
                CreditLedgerEntry.kind == "refund",
                CreditLedgerEntry.generation_id == _to_uuid(generation_id),
            )
            .limit(1)
        )
        return (await self.session.execute(statement)).first() is not None

    async def ledger_totals(self, user_id: str) -> tuple[int, int]:
        statement = (
            select(CreditLedgerEntry.bucket, func.coalesce(func.sum(CreditLedgerEntry.delta), 0))
            .where(CreditLedgerEntry.user_id == _to_uuid(user_id))
            .group_by(CreditLedgerEntry.bucket)
        )
        totals = {bucket: total for bucket, total in (await self.session.execute(statement)).all()}
        return int(totals.get("free", 0)), int(totals.get("paid", 0))

    async def commit(self) -> None:
        await self.session.commit()

    async def rollback(self) -> None:
        await self.session.rollback()


def _to_catalog_match(row: CatalogTrackMatch) -> CatalogMatch:
    return CatalogMatch(
        lookup_key=row.lookup_key,
        provider_track_id=row.provider_track_id,
        match_method=CatalogMatchMethod(row.match_method),
        confidence=row.confidence,
        isrc=row.isrc,
        duration_ms=row.duration_ms,
        track_name=row.track_name,
        artist_name=row.artist_name,
    )


class SqlListeningReportRepository:
    """Aylık rapor deposu (spec 2026-08-30 §5). Kullanıcı başına tek satır."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, user_id: str) -> StoredReport | None:
        row = await self.session.get(ListeningReportRow, uuid.UUID(user_id))
        if row is None:
            return None
        return StoredReport(
            fingerprint=row.period_fingerprint,
            report=ListeningReport.model_validate(row.payload_json),
        )

    async def save(self, user_id: str, fingerprint: str, report: ListeningReport) -> None:
        # Upsert: kullanıcı başına tek satır. `ON CONFLICT` olmadan iki eşzamanlı
        # istek ikinci satırı yazmaya çalışıp PK ihlaliyle düşerdi -- ve bu yol
        # kullanıcının ekranı, hata görmesi için hiçbir sebep yok.
        statement = insert(ListeningReportRow).values(
            user_id=uuid.UUID(user_id),
            period_fingerprint=fingerprint,
            payload_json=report.model_dump(mode="json"),
            source_captured_at=report.source_captured_at,
            generated_at=report.generated_at or datetime.now(UTC),
        )
        await self.session.execute(
            statement.on_conflict_do_update(
                index_elements=[ListeningReportRow.user_id],
                set_={
                    "period_fingerprint": statement.excluded.period_fingerprint,
                    "payload_json": statement.excluded.payload_json,
                    "source_captured_at": statement.excluded.source_captured_at,
                    "generated_at": statement.excluded.generated_at,
                },
            )
        )
        await self.session.commit()
