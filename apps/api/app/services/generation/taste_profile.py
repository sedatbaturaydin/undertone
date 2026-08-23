"""Dinleme snapshot'larından LLM istemine giden zevk profili.

Saf: ağ yok, DB yok. `describe.py` ile aynı ilke — pahalı kısım (LLM çağrısı) ile
ucuz kısım (biçimlendirme, kesme) ayrı test edilebilsin.

Neden parça listesi de var: kullanıcı listede tanıdık parçalar istiyor
(spec §3.1). LLM hangi ŞARKILARI sevdiğini bilmeden tanıdık çapa seçemez;
sanatçı adı tek başına yetmiyor.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.schemas.listening import Snapshot, SnapshotType
from app.services.generation.familiarity import KnownSet, build_known_set

# Ölçüm (spec §3.1): 123 sanatçı 630 token, +100 parça 1.539 token, +150 parça
# 1.999. 100'de duruyoruz — 150'nin kazancı token artışını karşılamıyor.
MAX_PROFILE_TRACKS = 100


@dataclass(frozen=True)
class TasteProfile:
    artist_names: list[str]
    tracks: list[tuple[str, str]]
    # Tanıdıklık ölçümü için (spec §3.3, V2 spec §5). LLM'e sorulmuyor, sunucuda
    # hesaplanıyor. Kesilmez: parça listesi token bütçesi için kırpılsa da ölçüm
    # tam kümeye bakar, yoksa keşif oranı olduğundan yüksek görünür.
    known: KnownSet

    def as_prompt_block(self) -> str:
        artists = "\n".join(f"- {name}" for name in self.artist_names)
        tracks = "\n".join(f"- {title} — {artist}" for title, artist in self.tracks)
        return f"Sık dinlediği sanatçılar:\n{artists}\n\nSık dinlediği parçalar:\n{tracks}"


def build_taste_profile(
    snapshots: list[Snapshot], *, max_tracks: int = MAX_PROFILE_TRACKS
) -> TasteProfile:
    """Snapshot'ları tek profile indirger. Girdi sırası korunur: snapshot'lar
    rank'e göre sıralı geldiği için ilk görülen en çok dinlenendir.

    Çağıran sıra varsayımı: `generations.py::_PROFILE_SNAPSHOTS` `top_artists`'i
    (short/medium/long) `top_tracks`'ten ÖNCE veriyor. "İlk görülen kazanır"
    tekilleştirmesi bu sırayla anlamlı — bir sanatçı hem `top_artists`'te hem bir
    parçanın sanatçısı olarak geçiyorsa, `top_artists`'teki (daha güvenilir, doğrudan
    sıralanmış) ad kazanır. Sıra tersine dönerse bu garanti kaybolur.
    """
    artist_names: list[str] = []
    seen_artists: set[str] = set()
    tracks: list[tuple[str, str]] = []
    seen_tracks: set[tuple[str, str]] = set()

    for snapshot in snapshots:
        for item in snapshot.items:
            if snapshot.snapshot_type is SnapshotType.top_artists:
                # `sync.py::_artist_metadata` yalnızca `name`/`genres`/`popularity`/
                # `image_url` yazar — `artist_names` YOK. Bu satırlar `title`/`artist`
                # akışına hiç girmez, yalnızca sanatçı katkısı verir (Bulgu 2).
                artist = item.item_metadata.get("name")
                if artist and artist not in seen_artists:
                    seen_artists.add(artist)
                    artist_names.append(artist)
                continue

            title = item.item_metadata.get("name")
            names = item.item_metadata.get("artist_names") or []
            artist = names[0] if names else None
            if not title or not artist:
                continue

            if artist not in seen_artists:
                seen_artists.add(artist)
                artist_names.append(artist)

            key = (title, artist)
            if key not in seen_tracks:
                seen_tracks.add(key)
                tracks.append(key)

    return TasteProfile(
        artist_names=artist_names,
        # Sanatçı adları kesilmiyor: ucuzlar ve profili asıl anlatan onlar.
        tracks=tracks[:max_tracks],
        known=build_known_set(snapshots),
    )
