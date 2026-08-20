"""Üretim hattı: snapshot'tan playlist'e.

Ağ ve orkestrasyon burada; kalite mantığının tamamı saf katmanlarda
(`recommendation/`). Bu ayrım kasıtlı — hattın karar verme kısmı ağsız test edilebilir.

Sıra: profil → aday toplama → parça düzeyi vektör → motor → PlaylistItem.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.repositories.protocols import ArtistMetadataRepository
from app.schemas.generation import PlaylistItem
from app.schemas.intent import PromptIntent
from app.schemas.listening import Snapshot
from app.services.catalog.matching import extract_version_signals
from app.services.generation.budget import source_budget
from app.services.generation.candidates import (
    CallBudget,
    CatalogReader,
    candidate_config,
    collect,
    select_similar_seeds,
    select_wildcard_seeds,
)
from app.services.generation.errors import NoListeningData
from app.services.metadata.jit import jit_enrich
from app.services.metadata.models import ArtistRef, CachedArtist, Tag
from app.services.metadata.protocols import SpotifyLookupProvider
from app.services.music.models import ProviderTrack
from app.services.recommendation.engine import generate_playlist
from app.services.recommendation.models import (
    CandidateTrack,
    RecommendationRequest,
    ScoredTrack,
)
from app.services.recommendation.profile import build_profile
from app.services.recommendation.track_semantics import (
    apply_version_modifiers,
    confidence_penalty,
)

# Açıklamada gösterilecek bileşen sayısı. Dördünün tamamı kullanıcıya gürültü;
# en güçlü ikisi "neden bu parça" sorusunu cevaplıyor.
EXPLANATION_COMPONENTS = 2

_COMPONENT_LABELS = {
    "taste_fit": "zevkine yakın",
    "prompt_fit": "isteğine uygun",
    "novelty_fit": "keşif dengesine uygun",
    "reference_fit": "referansına benzer",
}


@dataclass(frozen=True)
class PipelineResult:
    playlist_items: list[PlaylistItem] = field(default_factory=list)
    metadata: dict[str, object] = field(default_factory=dict)


def _to_candidate(
    track: ProviderTrack,
    tags_by_artist: dict[str, list[Tag]],
    confidence_by_artist: dict[str, float],
    source_by_track_id: dict[str, str],
) -> CandidateTrack:
    """Sağlayıcı parçasını motorun aday tipine çevirir; parça düzeyi düzeltmeyi uygular."""
    artist_id = track.artist_provider_ids[0] if track.artist_provider_ids else ""
    artist_name = track.artist_names[0] if track.artist_names else ""

    artist_tags = {tag.value: tag.weight for tag in tags_by_artist.get(artist_id, [])}
    signals = extract_version_signals(track.name, track.album_name)

    return CandidateTrack(
        provider_track_id=track.provider_id,
        name=track.name,
        artist_id=artist_id,
        artist_name=artist_name,
        album_name=track.album_name,
        duration_ms=track.duration_ms,
        isrc=track.isrc,
        source_type=source_by_track_id.get(track.provider_id, "unknown"),
        tags=apply_version_modifiers(artist_tags, signals),
        tag_confidence=(
            confidence_by_artist.get(artist_id, 0.0) * confidence_penalty(signals)
        ),
    )


def _explain(scored: ScoredTrack) -> str:
    """Skorun en güçlü iki bileşeninden Türkçe açıklama.

    Süzme dilimlemeden ÖNCE yapılır: `uncertainty_penalty` gibi açıklanamayan ama
    büyük olabilen bir bileşen, dilim filtreden önce alınırsa gerçek bir etiketin
    yerini gasp edip açıklamayı sessizce eksiltebilir.
    """
    ranked = sorted(scored.components.items(), key=lambda kv: (-kv[1], kv[0]))
    labeled = [
        (name, value) for name, value in ranked if value > 0.0 and name in _COMPONENT_LABELS
    ]
    labels = [_COMPONENT_LABELS[name] for name, _ in labeled[:EXPLANATION_COMPONENTS]]
    return ", ".join(labels).capitalize() if labels else "Havuzdaki en uygun aday"


async def run(
    catalog: CatalogReader,
    snapshots: list[Snapshot],
    tags_by_artist: dict[str, list[Tag]],
    confidence_by_artist: dict[str, float],
    intent: PromptIntent,
    *,
    artists: ArtistMetadataRepository | None = None,
    lookup: SpotifyLookupProvider | None = None,
    provider: str = "spotify",
) -> PipelineResult:
    """Uçtan uca üretim.

    Yalnızca `NoListeningData` fırlatır: kullanıcının düzeltebileceği tek durum bu.
    Diğer her şey sonuç + `metadata` sebep kodu (4A'nın motor ilkesinin hat düzeyindeki
    karşılığı).
    """
    if not snapshots:
        raise NoListeningData("Dinleme verisi yok: önce Spotify senkronu yapılmalı")

    profile = build_profile(snapshots, tags_by_artist, confidence_by_artist)

    # Referans sanatçılar (V2 spec §15): "BCNR gibi" diyen kullanıcının referansı üç
    # yerde iş görür — (1) bağımsız reference_fit skoru, (2) benzer-sanatçı
    # tohumlarının çapası, (3) profildeyse kataloğu bütçe kesmesine kurban gitmez.
    # Vektör prompt'a KARIŞMAZ: eski %80 merge hem "X gibi ama sakin" isteğini tek
    # eksene indiriyor hem de strong-intent eşiğini yanlışlıkla tetikliyordu (§2.3).
    config = candidate_config()
    reference_vector: dict[str, float] = {}
    reference_ids: list[str] = []
    if artists is not None and intent.reference_artists:
        references = await artists.cached_artists_by_name(provider, intent.reference_artists)
        if references:
            reference_ids = sorted({a.provider_artist_id for a in references.values()})
            for artist in references.values():
                for tag, weight in artist.tags.items():
                    reference_vector[tag] = max(reference_vector.get(tag, 0.0), weight)

    # Tahsis (V2 spec §9): tohum limiti buna bağlı olduğundan seçim bloğunun ÜSTÜNDE
    # hesaplanıyor — sabit bir tohum sayısı yerine discovery_ratio'ya göre kaynak
    # başına çağrı sayısı.
    allocations = source_budget(
        intent.discovery_ratio, reference_count=len(reference_ids), config=config
    )

    # Üç tohum listesi (V2 spec §8): referans-komşu (çapa=referans), wildcard
    # (zevke en uzak) ve zevk-komşu (çapa=zevk). Listeler ayrık — aynı sanatçı iki
    # kaynaktan aranıp çağrı israf etmesin. Seçim sırası ref → wildcard → taste:
    # wildcard havuzun UZAK ucundan, taste YAKIN ucundan seçer; küçük havuzda
    # taste önce seçseydi tüm havuzu yutup wildcard'ı aç bırakırdı (politikanın
    # yeni kaldıracı wildcard — kıt olan o korunur). Referansın kendisi hiçbir
    # tohum listesine giremez (kendi kataloğu zaten rezervli): küresel cache'te
    # kendi etiket vektörüyle de kayıtlı olabilir (süpürme onu da işlemiş olabilir),
    # kendine kosinüsü 1.0 olduğundan dışlanmazsa reference_seeds'in tepesine
    # oturur ve hem kendi kataloğunu hem de kendi adına yapılan bir arama çağrısını
    # (yanlışlıkla `reference_neighbor` etiketiyle) israf eder (final inceleme Fix 2).
    reference_seeds: list[CachedArtist] = []
    taste_seeds: list[CachedArtist] = []
    wildcard_seeds: list[CachedArtist] = []
    if artists is not None:
        filter_tags = list(
            dict.fromkeys(
                [*reference_vector, *intent.semantic_tags, *intent.preferred_genres]
            )
        )
        if not filter_tags:
            ranked_taste = sorted(profile.taste_vector.items(), key=lambda kv: (-kv[1], kv[0]))
            filter_tags = [tag for tag, _ in ranked_taste[:5]]
        if filter_tags:
            cached = await artists.artists_matching_tags(
                provider, filter_tags, limit=int(config.get("similar_candidate_pool", 1000))
            )
            taken: set[str] = set(reference_ids)
            # Etiketsiz referansta (reference_vector boş) reference_neighbor payı boş
            # kalır ve harcanmaz — `from_reference_neighbor=0` ile teşhis edilebilir;
            # kalibrasyonda vektör-farkındalıklı bölüşüm düşünülebilir.
            if reference_vector:
                reference_seeds = select_similar_seeds(
                    [a for a in cached if a.provider_artist_id not in taken],
                    profile,
                    limit=int(allocations["reference_neighbor"]),
                    anchor=reference_vector,
                )
            taken |= {a.provider_artist_id for a in reference_seeds}
            wildcard_seeds = select_wildcard_seeds(
                cached, profile,
                limit=int(allocations["wildcard"]),
                exclude_ids=frozenset(taken),
            )
            taken |= {a.provider_artist_id for a in wildcard_seeds}
            taste_seeds = select_similar_seeds(
                [a for a in cached if a.provider_artist_id not in taken],
                profile,
                limit=int(allocations["taste_neighbor"]),
            )

    budget = CallBudget(int(config["max_spotify_calls"]))
    collection = await collect(
        catalog,
        profile,
        intent,
        budget=budget,
        allocations=allocations,
        taste_seeds=taste_seeds,
        reference_seeds=reference_seeds,
        wildcard_seeds=wildcard_seeds,
        reference_artist_ids=reference_ids or None,
    )

    # Profil dışı aday sanatçıların etiketleri küresel cache'te olabilir (süpürme +
    # geçmiş zenginleştirmeler). Çağıranın verdiği sözlükler yalnızca profil
    # sanatçılarını kapsıyor; bakılmazsa arama kaynağının getirdiği her aday
    # etiketsiz (taste=0, prompt=nötr) kalıp ilk N'e hiç giremiyordu — canlı A/B
    # testinde iki zıt prompt bu yüzden aynı listeyi üretti (2026-08-15).
    if artists is not None:
        candidate_artist_ids = {
            track.artist_provider_ids[0]
            for track in collection.tracks
            if track.artist_provider_ids
        }
        missing = sorted(candidate_artist_ids - set(tags_by_artist))
        if missing:
            tags_by_artist = {
                **tags_by_artist,
                **await artists.tags_by_provider_id(provider, missing),
            }
            confidence_by_artist = {
                **confidence_by_artist,
                **await artists.confidence_by_provider_id(provider, missing),
            }

        # Cache'te de olmayanlar (aramadan gelen yeni sanatçılar) canlı JIT'le
        # etiketlenir: etiketsiz aday hem nötr prompt puanı hem MMR "çeşitlilik"
        # primi alıp listeyi kirletiyordu (canlı bulgu, 2026-08-15). Best-effort:
        # bütçe ve hata yutma jit_enrich'te.
        still_missing = sorted(candidate_artist_ids - set(tags_by_artist))
        if lookup is not None and still_missing:
            names = {
                track.artist_provider_ids[0]: track.artist_names[0]
                for track in collection.tracks
                if track.artist_provider_ids and track.artist_names
            }
            refs = [
                ArtistRef(provider=provider, provider_artist_id=artist_id,
                          name=names.get(artist_id, ""))
                for artist_id in still_missing
                if names.get(artist_id)
            ]
            resolved = await jit_enrich(refs, artists, lookup=lookup)
            if resolved:
                ids = sorted(resolved)
                tags_by_artist = {
                    **tags_by_artist,
                    **await artists.tags_by_provider_id(provider, ids),
                }
                confidence_by_artist = {
                    **confidence_by_artist,
                    **await artists.confidence_by_provider_id(provider, ids),
                }

    candidates = [
        _to_candidate(track, tags_by_artist, confidence_by_artist, collection.source_by_track_id)
        for track in collection.tracks
    ]

    result = generate_playlist(
        RecommendationRequest(
            user_profile=profile,
            prompt_intent=intent,
            candidates=candidates,
            # 4A notu: motorun uzunluğu ile intent'inki eşitlenmeli.
            playlist_length=intent.playlist_length,
            reference_vector=reference_vector,
        )
    )

    items = [
        PlaylistItem(
            position=index + 1,
            track_name=scored.track.name,
            artist_name=scored.track.artist_name,
            album_name=scored.track.album_name,
            provider_track_id=scored.track.provider_track_id,
            duration_ms=scored.track.duration_ms,
            relevance_score=round(scored.score, 4),
            explanation=_explain(scored),
        )
        for index, scored in enumerate(result.tracks)
    ]

    metadata: dict[str, object] = dict(result.metadata)
    metadata.update(collection.stats)
    if candidates:
        tagged = sum(1 for c in candidates if c.tags)
        # Prompt'un skora tek dokunma noktası etiketler; bu oran düşükken "prompt
        # önemsenmiyor" şikâyeti kaçınılmaz (2026-08-15 teşhisi). Loglanabilir olsun.
        metadata["tagged_candidate_ratio"] = round(tagged / len(candidates), 3)
    metadata["allocations"] = dict(allocations)
    distribution: dict[str, int] = {}
    for scored in result.tracks:
        distribution[scored.track.source_type] = distribution.get(scored.track.source_type, 0) + 1
    # Deterministik okunabilirlik: anahtarlar sıralı.
    metadata["final_source_distribution"] = dict(sorted(distribution.items()))
    return PipelineResult(playlist_items=items, metadata=metadata)
