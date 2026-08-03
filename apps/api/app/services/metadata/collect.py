"""Dinleme snapshot'larından sanatçı çıkarma ve zevk profili özeti.

İki tüketicisi var: senkron sonrası kuyruğa alma (`POST /sync`) ve dinleme özeti
(`GET /listening`). İkisi de aynı çıkarma mantığına ihtiyaç duyuyor.

Saf fonksiyonlar: veritabanı ve ağ yok, girdi snapshot'lar.
"""

from __future__ import annotations

from collections.abc import Iterable

from app.schemas.listening import Snapshot, SnapshotType
from app.schemas.metadata import TasteTag
from app.services.metadata.models import ArtistRef, Tag


def collect_artist_refs(
    snapshots: Iterable[Snapshot | None], provider: str
) -> list[ArtistRef]:
    """Üç snapshot tipindeki farklı sanatçıları toplar.

    Kimlik nereden geliyor:

    * `top_artists` → `provider_artist_id` kolonu, ayrıca Spotify `genres` alanı
    * `top_tracks` ve `recently_played` → `metadata_json.artist_provider_ids`

    `recently_played`'in de dahil olması, 2B'de bulunan ISRC boşluğunun 2C'yi neden
    etkilemediğini gösteriyor: o uçta parça nesnesi sadeleştirilmiş olsa da sanatçı
    kimliği geliyor ve 2C'nin ihtiyacı olan tek şey o.

    Sıra korunuyor (üst sıradaki sanatçı önce), böylece kuyruk kullanıcının en çok
    dinlediği sanatçıdan başlıyor.
    """
    refs: dict[str, ArtistRef] = {}

    for snapshot in snapshots:
        if snapshot is None:
            continue
        for item in snapshot.items:
            for ref in _refs_from_item(snapshot.snapshot_type, item, provider):
                existing = refs.get(ref.provider_artist_id)
                # Genre taşıyan kayıt kazanıyor: aynı sanatçı hem parçadan hem
                # top_artists'ten gelebiliyor ve çapraz kontrol (spec §6) sırf
                # snapshot sırasına bağlı olarak kaybolmamalı.
                if existing is None or (ref.provider_genres and not existing.provider_genres):
                    refs[ref.provider_artist_id] = ref

    return list(refs.values())


def _refs_from_item(
    snapshot_type: SnapshotType, item, provider: str
) -> list[ArtistRef]:
    if snapshot_type is SnapshotType.top_artists:
        name = str(item.item_metadata.get("name") or "")
        if not item.provider_artist_id or not name:
            # Ad olmadan MusicBrainz'de arama yapılamaz; iş oluşturmanın anlamı yok.
            return []
        genres = item.item_metadata.get("genres") or []
        return [
            ArtistRef(
                provider=provider,
                provider_artist_id=item.provider_artist_id,
                name=name,
                provider_genres=[str(g) for g in genres],
            )
        ]

    ids = item.item_metadata.get("artist_provider_ids") or []
    names = item.item_metadata.get("artist_names") or []
    refs: list[ArtistRef] = []
    # `zip` kullanılıyor: sağlayıcı iki listeyi farklı uzunlukta döndürürse kimlik/ad
    # eşleşmesinin kayması, yanlış sanatçıyı aramaktan daha kötü olurdu.
    for provider_artist_id, name in zip(ids, names, strict=False):
        if not provider_artist_id or not name:
            continue
        refs.append(
            ArtistRef(
                provider=provider,
                provider_artist_id=str(provider_artist_id),
                name=str(name),
                provider_genres=[],
            )
        )
    return refs


def taste_tags(
    snapshot: Snapshot | None,
    tags_by_provider_id: dict[str, list[Tag]],
    *,
    limit: int,
) -> list[TasteTag]:
    """Kullanıcının en sık ontology etiketlerini `[0, 1]` aralığında döndürür.

    **Yalnızca gösterim amaçlı.** Faz 4'ün `user_taste_vector`'ü değil: o zaman sönümü,
    kimlik confidence ağırlığı ve vektör normalizasyonu içerecek
    (`DESIGN_NOTES §1.1`). Buradaki hesap snapshot `weight`'i ile etiket ağırlığının
    çarpımının etiket bazında toplamı, sonra en büyük değere bölme.

    Zenginleştirilmemiş sanatçılar sessizce atlanıyor: kısmen zenginleşmiş bir profil
    hiç profil olmamasından iyidir.
    """
    if snapshot is None:
        return []

    totals: dict[str, float] = {}
    for item in snapshot.items:
        if not item.provider_artist_id:
            continue
        for tag in tags_by_provider_id.get(item.provider_artist_id, []):
            totals[tag.value] = totals.get(tag.value, 0.0) + item.weight * tag.weight

    if not totals:
        return []

    largest = max(totals.values())
    if largest <= 0:
        return []

    ranked = sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))
    return [TasteTag(value=value, weight=weight / largest) for value, weight in ranked[:limit]]
