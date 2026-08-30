"""Raporun deterministik omurgası (spec 2026-08-30 §3).

Ağ yok, DB yok, LLM yok: anlık görüntüler ve etiket sözlükleri girer,
`ReportFacts` çıkar. Raporun doğruluk iddiasının tamamı bu dosyada — LLM
katmanı bunun üstüne yazıyor, yerine değil.
"""

from __future__ import annotations

import hashlib

from app.schemas.listening import Snapshot
from app.schemas.report import ReportArtist, ReportFacts, ReportTag, ReportTrack
from app.services.metadata.describe import describable_tags
from app.services.metadata.models import Tag

# Ekranda gösterilen sanatçı/şarkı sayısı.
TOP_LIMIT = 5

# Her etiket listesinden gösterilecek en çok geçen etiket sayısı.
TAG_LIMIT = 8

# Parmak izinin baktığı sanatçı sayısı. Kuyruk gürültüsünü dışarıda bırakıyor:
# 21. sıradaki bir değişim raporu yeniden ürettirmemeli.
FINGERPRINT_DEPTH = 20

_SPOTIFY = "spotify"
_WIKIDATA = "wikidata"
_LLM = "llm"


def normalize_tag(raw: str) -> str:
    """Etiketi karşılaştırılabilir hâle indirger.

    Sondaki `" music"` atılıyor (`pop music` -> `pop`): Wikidata'nın taksonomi
    gürültüsü, kullanıcının dili değil. `music` TEK BAŞINA korunuyor — orada
    "music" ek değil etiketin kendisi.
    """
    value = raw.strip().casefold()
    if value.endswith(" music"):
        value = value[: -len(" music")].strip()
    return value


def _counted(counts: dict[str, set[str]], sources: dict[str, set[str]]) -> list[ReportTag]:
    """Sayımı `ReportTag` listesine çevirir: çok geçenden aza, eşitlikte alfabetik.

    Sıra deterministik OLMAK ZORUNDA: parmak izi aynı kaldığı hâlde farklı
    sıralanmış bir rapor, kullanıcıya aynı veriden iki farklı sayfa gösterirdi.
    """
    ordered = sorted(counts.items(), key=lambda pair: (-len(pair[1]), pair[0]))
    return [
        ReportTag(
            value=value,
            artist_count=len(artist_ids),
            sources=sorted(sources.get(value, set())),
        )
        for value, artist_ids in ordered[:TAG_LIMIT]
    ]


def build_report_facts(
    artists: Snapshot | None,
    tracks: Snapshot | None,
    *,
    genres_by_id: dict[str, list[str]],
    tags_by_id: dict[str, list[Tag]],
) -> ReportFacts:
    """Anlık görüntüler + etiket sözlükleri -> rapor olguları.

    `genres_by_id` Wikidata ham türleri (`artist_metadata.raw_genres_json`),
    `tags_by_id` LLM ruh hâli etiketleri. Spotify türleri ayrı bir sözlükte
    DEĞİL, anlık görüntünün kendi `metadata_json.genres` alanında — üç kaynağın
    üçü de gerekli (spec §2): Spotify spesifik ama üçte birinde boş, Wikidata
    tam kapsıyor ama künt, LLM tek duygusal eksen.

    **Sayım birimi sanatçı**: küme kullanılıyor, sayaç değil — aynı sanatçının
    aynı etiketi iki kaynaktan taşıması sayıyı ikiye katlamamalı.
    """
    genre_ids: dict[str, set[str]] = {}
    genre_sources: dict[str, set[str]] = {}
    mood_ids: dict[str, set[str]] = {}
    mood_sources: dict[str, set[str]] = {}

    def add(
        bucket: dict[str, set[str]],
        src: dict[str, set[str]],
        value: str,
        artist_id: str,
        source: str,
    ) -> None:
        normalized = normalize_tag(value)
        if not normalized:
            return
        bucket.setdefault(normalized, set()).add(artist_id)
        src.setdefault(normalized, set()).add(source)

    artist_items = artists.items if artists else []
    for item in artist_items:
        artist_id = item.provider_artist_id
        if not artist_id:
            continue
        for genre in item.item_metadata.get("genres") or []:
            add(genre_ids, genre_sources, str(genre), artist_id, _SPOTIFY)
        for genre in genres_by_id.get(artist_id, []):
            add(genre_ids, genre_sources, genre, artist_id, _WIKIDATA)
        for tag in tags_by_id.get(artist_id, []):
            # Ruh hâli listesi ontolojinin mood+energy boyutlarıyla SINIRLI.
            # `tags_json` yalnızca ruh hâli taşımıyor: Wikidata türlerinden
            # eşlenmiş etiketler de orada. Canlı ölçümde (2026-08-30) `indie_rock`
            # "ruh hâli" başlığı altında 15 sanatçıyla üçüncü sırada çıktı — tür,
            # ruh hâli olarak sunuluyordu. `describable_tags` zaten "LLM'in
            # betimleyebileceği şey" olarak tanımlı küme, doğru süzgeç o.
            #
            # Tür tarafında böyle bir süzgeç YOK ve olmamalı: oranın istediği şey
            # spesifik ad (`bedroom pop`), ontolojinin künt karşılığı değil.
            if tag.value not in describable_tags():
                continue
            add(mood_ids, mood_sources, tag.value, artist_id, _LLM)

    top_artists = [
        ReportArtist(
            name=str(item.item_metadata.get("name") or "").strip(),
            rank=item.rank,
            image_url=item.item_metadata.get("image_url"),
        )
        for item in artist_items[:TOP_LIMIT]
    ]

    top_tracks: list[ReportTrack] = []
    for item in (tracks.items if tracks else [])[:TOP_LIMIT]:
        names = item.item_metadata.get("artist_names") or []
        top_tracks.append(
            ReportTrack(
                name=str(item.item_metadata.get("name") or "").strip(),
                rank=item.rank,
                artist_name=str(names[0]) if names else None,
            )
        )

    return ReportFacts(
        top_artists=top_artists,
        top_tracks=top_tracks,
        genre_tags=_counted(genre_ids, genre_sources),
        mood_tags=_counted(mood_ids, mood_sources),
    )


def period_fingerprint(artists: Snapshot | None) -> str:
    """Dinleme penceresinin izi: ilk 20 sanatçı kimliğinin KÜMESİ.

    Sıra değil küme, çünkü `short_term` sıralaması her gün oynuyor — sıraya
    bakan bir iz raporu her gün yeniden ürettirir, yani her gün bir LLM çağrısı
    ödetirdi.

    Veri yokken boş dize: saklanan hiçbir izle eşleşmemeli.
    """
    if artists is None or not artists.items:
        return ""
    ids = sorted(
        {
            item.provider_artist_id
            for item in artists.items[:FINGERPRINT_DEPTH]
            if item.provider_artist_id
        }
    )
    if not ids:
        return ""
    return hashlib.sha256("|".join(ids).encode()).hexdigest()
