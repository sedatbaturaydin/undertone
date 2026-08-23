"""Tanıdıklık ölçümü: çözülmüş bir parça kullanıcının geçmişinde var mı (V2 spec §5).

Saf: ağ yok, DB yok. LLM'e sorulmuyor — bir parçanın tanıdık olup olmadığı sunucuda
hesaplanır, hem bedava hem modelin kendi beyanından güvenilir (V1 spec §3.2,
`familiar` alanı tam bu gerekçeyle şemadan çıkarıldı).

Neden üç anahtar: aynı kaydın single sürümü ile albüm sürümü farklı
`provider_track_id` taşıyor. Yalnızca kimliğe bakan ölçüm, kullanıcının yüz kez
dinlediği parçayı "yeni keşif" sayar ve keşif oranını olduğundan yüksek gösterir.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.music.models import ProviderTrack


@dataclass(frozen=True)
class KnownSet:
    """Kullanıcının dinleme geçmişinden türeyen eşleşme kümeleri.

    `track_names` anahtarı `(casefold ad, casefold ilk sanatçı)`. Sanatçı da
    eşleştiği için yanlış pozitif riski düşük: aynı adlı başka bir parça ancak aynı
    sanatçıya aitse tanıdık sayılır.
    """

    track_ids: frozenset[str] = frozenset()
    isrcs: frozenset[str] = frozenset()
    track_names: frozenset[tuple[str, str]] = frozenset()
    artist_ids: frozenset[str] = frozenset()


def _artist_ids(item: SnapshotItem, snapshot_type: SnapshotType) -> list[str]:
    """Öğenin sanatçı kimlikleri. `top_artists`'te kolonda, diğerlerinde metadata'da
    (`sync.py::_to_items` ve `_track_metadata`).

    `recommendation/profile.py`'de aynı isimde bir kardeşi var ve bilinçli
    KOPYALANDI: LLM yolu, bayrakla kapatılan ve ileride silinebilecek skorlama
    motoruna bağlanmamalı (V1 spec §2, §7).
    """
    if snapshot_type is SnapshotType.top_artists:
        return [item.provider_artist_id] if item.provider_artist_id else []
    raw = item.item_metadata.get("artist_provider_ids") or []
    return [str(value) for value in raw if value]


def build_known_set(snapshots: list[Snapshot]) -> KnownSet:
    """Tüm snapshot'lardan tam kümeleri kurar.

    **Kesme yok** (spec §4): istem bloğu bölüm limitleriyle kısalıyor ama ölçüm
    kümeleri tam kalmalı. Aksi hâlde `known_artist` oranı profile giren ilk 50
    sanatçıya bakar ve keşfi olduğundan yüksek gösterir — kendi ölçüm aracını
    yanıltan bir hedef.
    """
    track_ids: set[str] = set()
    isrcs: set[str] = set()
    names: set[tuple[str, str]] = set()
    artist_ids: set[str] = set()

    for snapshot in snapshots:
        for item in snapshot.items:
            if item.provider_track_id:
                track_ids.add(item.provider_track_id)
            artist_ids.update(_artist_ids(item, snapshot.snapshot_type))

            if snapshot.snapshot_type is SnapshotType.top_artists:
                # `_artist_metadata` yalnızca `name`/`genres`/`popularity`/`image_url`
                # yazar; `name` sanatçı adı, parça adı DEĞİL. Parça anahtarlarına
                # girerse "Ethel Cain" adlı bir parça tanıdık sayılır.
                continue

            isrc = item.item_metadata.get("isrc")
            if isrc:
                isrcs.add(str(isrc).casefold())

            title = item.item_metadata.get("name")
            artist_names = item.item_metadata.get("artist_names") or []
            if title and artist_names:
                names.add((str(title).casefold(), str(artist_names[0]).casefold()))

    return KnownSet(
        track_ids=frozenset(track_ids),
        isrcs=frozenset(isrcs),
        track_names=frozenset(names),
        artist_ids=frozenset(artist_ids),
    )


def is_known_track(track: ProviderTrack, known: KnownSet) -> bool:
    """Üç anahtarın birleşimi. Sıra güvenilirden zayıfa: kimlik kesin, ISRC kesin,
    ad eşleşmesi yaklaşık ve yalnızca birleşimi genişletir."""
    if track.provider_id in known.track_ids:
        return True
    if track.isrc and track.isrc.casefold() in known.isrcs:
        return True
    if track.artist_names:
        key = (track.name.casefold(), track.artist_names[0].casefold())
        if key in known.track_names:
            return True
    return False


def is_known_artist(track: ProviderTrack, known: KnownSet) -> bool:
    """Kimlikle eşleştirir, adla değil: ad eşleşmesi aynı adlı farklı sanatçıları
    birleştirir ve gerekli kimlik zaten snapshot metadata'sında var."""
    return any(artist_id in known.artist_ids for artist_id in track.artist_provider_ids)
