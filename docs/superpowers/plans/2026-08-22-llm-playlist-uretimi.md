# LLM Playlist Üretimi Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Playlist'i skorlama motoru yerine tek bir LLM çağrısı üretsin; ayrıca parça kapak görselleri uçtan uca taşınsın.

**Architecture:** İstek metni + zevk profili tek LLM çağrısına gider, LLM 30 parça (ad + sanatçı) döner, mevcut `TrackResolver` bunları Spotify'da çözer, çözülen ilk 25 listeye girer. Skorlama motoru ve intent yorumlayıcısı silinmez; `PLAYLIST_ENGINE` bayrağıyla seçilir. Kapak görselleri bağımsız dikey dilim: `to_track` → `ProviderTrack` → DB → şema → mobil.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy async, Alembic, pytest, uv. Mobil: Expo / React Native, TypeScript.

**Spec:** `docs/superpowers/specs/2026-08-22-llm-playlist-uretimi-design.md`

## Global Constraints

- Kod yorumları ve belgeler **Türkçe**; commit mesajları ASCII Türkçe (aksansız), README İngilizce.
- Tip denetimi **`uv run pyright`** ile yapılır (`.venv\Scripts\python.exe -m pyright` venv'i çözemiyor, ~141 hayalet hata verir).
- Lint `uv run ruff check .`, satır uzunluğu 100.
- Test `uv run pytest`. `@requires_db` testleri `TEST_DATABASE_URL` yoksa atlanır; bu makinede atlanır, CI'da koşar.
- **Testler gerçek ağa çıkmamalı.** 2C ve 2D'de aynı sınıf hata iki kez yaşandı; yeni sağlayıcılar `conftest`'te açıkça sahtelenir.
- Zaman aşımı sabitleri **paylaşılmaz**: `_build_client` çağrısına her tüketici kendi süresini geçirir (commit 4607ae9 dersi).
- Yeni LLM çağrısı `gpt-4.1-mini` ile ölçüldü: girdi 2.459, çıktı 482 token, $1,76/1000 istek.
- Windows kabuğu: uzun heredoc'lar Git Bash'te kırılıyor; dosya yazımı için Write aracını kullan.

---

### Task 1: `ProviderTrack.album_image_url` ve normalizasyon

Kapak dilimi burada başlıyor. Bugün parça kapağı hiçbir katmanda taşınmıyor; `to_track` `album` nesnesini zaten okuyor ama `images` alanına bakmıyor.

**Files:**
- Modify: `apps/api/app/services/music/models.py` (`ProviderTrack`)
- Modify: `apps/api/app/services/spotify/normalize.py` (`to_track`)
- Test: `apps/api/tests/test_spotify_normalize.py`

**Interfaces:**
- Consumes: yok (ilk görev)
- Produces: `ProviderTrack.album_image_url: str | None` — Task 2 ve Task 7 bunu okur.

- [ ] **Step 1: Write the failing tests**

`apps/api/tests/test_spotify_normalize.py` içine ekle:

```python
def test_to_track_takes_smallest_album_image() -> None:
    """Spotify görselleri en büyükten sıralıyor; liste satırı küçük olduğu için
    en küçüğü alınıyor — `to_artist` ile aynı kural."""
    item = {
        "id": "t1",
        "name": "Tempest",
        "artists": [{"id": "a1", "name": "Ethel Cain"}],
        "album": {
            "name": "Preacher's Daughter",
            "images": [
                {"url": "https://i/640", "width": 640},
                {"url": "https://i/300", "width": 300},
                {"url": "https://i/64", "width": 64},
            ],
        },
    }

    assert to_track(item).album_image_url == "https://i/64"


def test_to_track_without_album_images_is_none() -> None:
    """`albums/{id}/tracks` sadeleştirilmiş nesne döndürüyor ve albüm alanları
    orada boş geliyor; bu yol çökmemeli."""
    item = {"id": "t2", "name": "Bobby", "artists": [], "album": {}}

    assert to_track(item).album_image_url is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd apps/api && uv run pytest tests/test_spotify_normalize.py -k album_image -v`
Expected: FAIL — `AttributeError: 'ProviderTrack' object has no attribute 'album_image_url'`

- [ ] **Step 3: Add the field**

`app/services/music/models.py`, `ProviderTrack` içinde `release_date` alanının hemen altına:

```python
    # Liste satırındaki kapak. `albums/{id}/tracks` sadeleştirilmiş nesne
    # döndürdüğü için o yoldan gelen parçalarda None kalır (kabul edilen sınır,
    # spec §6).
    album_image_url: str | None = None
```

- [ ] **Step 4: Read images in `to_track`**

`app/services/spotify/normalize.py`, `to_track` içinde `album` değişkeni zaten var:

```python
    album_images = album.get("images") or []
```

ve `ProviderTrack(...)` çağrısına ekle:

```python
        # Spotify görselleri en büyükten sıralıyor; satırda küçük gösterildiği
        # için en küçüğü alınıyor (`to_artist` ile aynı kural).
        album_image_url=album_images[-1]["url"] if album_images else None,
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd apps/api && uv run pytest tests/test_spotify_normalize.py -v`
Expected: PASS, tüm dosya yeşil

- [ ] **Step 6: Full check and commit**

```bash
cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright
git add apps/api/app/services/music/models.py apps/api/app/services/spotify/normalize.py apps/api/tests/test_spotify_normalize.py
git commit -m "feat(api): ProviderTrack albüm kapağı tasiyor"
```

---

### Task 2: Kapak görselini kalıcı kıl (migration 0010, ORM, şema)

**Files:**
- Create: `apps/api/migrations/versions/0010_playlist_item_album_image.py`
- Modify: `apps/api/app/models/generation.py` (`GeneratedPlaylistItem`)
- Modify: `apps/api/app/schemas/generation.py` (`PlaylistItem`)
- Modify: `apps/api/app/repositories/sql.py` (playlist item yazma/okuma)
- Modify: `apps/api/app/repositories/memory.py` (aynı alanı taşısın)
- Test: `apps/api/tests/test_repositories.py`

**Interfaces:**
- Consumes: Task 1'in `ProviderTrack.album_image_url`
- Produces: `PlaylistItem.album_image_url: str | None` — Task 3 (mobil) ve Task 7 (montaj) bunu kullanır.

- [ ] **Step 1: Write the failing test**

`apps/api/tests/test_repositories.py` içine, mevcut playlist yuvarlak tur testinin yanına:

```python
async def test_playlist_item_keeps_album_image_url(generations) -> None:
    """Kapak URL'si yuvarlak turda korunuyor. `duration_ms` emsali: nullable,
    eski üretimlerde None."""
    generation = _make_generation(
        items=[
            PlaylistItem(
                position=1,
                track_name="Tempest",
                artist_name="Ethel Cain",
                album_image_url="https://i/64",
            ),
            PlaylistItem(position=2, track_name="Bobby", artist_name="Alex G"),
        ]
    )

    created = await generations.create(USER_A, generation)
    fetched = await generations.get(USER_A, created.id)

    assert fetched is not None
    assert fetched.playlist is not None
    assert fetched.playlist.items[0].album_image_url == "https://i/64"
    assert fetched.playlist.items[1].album_image_url is None
```

`_make_generation` yardımcısı dosyada yoksa mevcut playlist testinin kurduğu `Generation` nesnesini birebir kopyalayıp `items` parametresi al.

- [ ] **Step 2: Run test to verify it fails**

Run: `cd apps/api && uv run pytest tests/test_repositories.py -k album_image -v`
Expected: FAIL — `PlaylistItem` `album_image_url` alanını tanımıyor (pydantic `ValidationError` ya da `TypeError`)

- [ ] **Step 3: Write the migration**

`apps/api/migrations/versions/0010_playlist_item_album_image.py`:

```python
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
```

- [ ] **Step 4: Add the ORM column**

`app/models/generation.py`, `GeneratedPlaylistItem` içinde `duration_ms` alanının hemen altına:

```python
    # Liste satırındaki kapak. Nullable: 0010'dan önce üretilmiş listelerde yok ve
    # geriye dönük doldurmak sağlayıcıya yeniden çıkmayı gerektirirdi.
    album_image_url: Mapped[str | None] = mapped_column(Text, nullable=True)
```

- [ ] **Step 5: Add the schema field**

`app/schemas/generation.py`, `PlaylistItem` içinde `duration_ms` alanının altına:

```python
    # 0010 öncesi üretimlerde None; arayüz o durumda renk karesine düşüyor.
    album_image_url: str | None = None
```

- [ ] **Step 6: Carry the field in both repositories**

`app/repositories/sql.py` içinde playlist öğesi **yazan** ve **okuyan** yerleri bul (`GeneratedPlaylistItem(` kurulumu ve `PlaylistItem(` kurulumu) ve `duration_ms`'in geçtiği her yere `album_image_url` ekle. `app/repositories/memory.py` playlist öğesini olduğu gibi sakladığı için ek değişiklik gerekmeyebilir; test bunu doğrular.

Run: `cd apps/api && grep -n "duration_ms" app/repositories/sql.py` — çıkan her satırın komşuluğuna alanı ekle.

- [ ] **Step 7: Run tests to verify they pass**

Run: `cd apps/api && uv run pytest tests/test_repositories.py -v`
Expected: PASS

- [ ] **Step 8: Verify the migration matches the models**

Run: `cd apps/api && uv run alembic check`
Expected: `No new upgrade operations detected.`

Not: bu komut geliştirme veritabanına bağlanır ve migration'ı **uygulamaz**. Uygulamak için `uv run alembic upgrade head`.

- [ ] **Step 9: Full check and commit**

```bash
cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright
git add apps/api/migrations/versions/0010_playlist_item_album_image.py apps/api/app/models/generation.py apps/api/app/schemas/generation.py apps/api/app/repositories/ apps/api/tests/test_repositories.py
git commit -m "feat(api): playlist ogesine album kapagi (migration 0010)"
```

---

### Task 3: Mobil parça satırı kapağı göstersin

**Files:**
- Modify: `apps/mobile/src/lib/types.ts` (`PlaylistItem`)
- Modify: `apps/mobile/src/components/ui/TrackRow.tsx`
- Modify: `apps/mobile/src/app/result/[id].tsx` (yeni prop'u geçir)

**Interfaces:**
- Consumes: Task 2'nin `PlaylistItem.album_image_url`
- Produces: yok (uç nokta)

- [ ] **Step 1: Add the type field**

`apps/mobile/src/lib/types.ts`, `PlaylistItem` içinde `duration_ms`'in altına:

```typescript
  /** Migration 0010 öncesi üretimlerde `null`; satır o durumda renk karesine düşer. */
  album_image_url: string | null;
```

- [ ] **Step 2: Render the artwork with a swatch fallback**

`apps/mobile/src/components/ui/TrackRow.tsx`:

`Image`'ı içe aktar ve prop'u ekle:

```typescript
import { Image, StyleSheet, Text, View } from 'react-native';

interface TrackRowProps {
  trackName: string;
  artistName: string;
  durationMs: number | null;
  albumImageUrl: string | null;
}
```

İmzayı ve kare çizimini değiştir:

```typescript
export function TrackRow({ trackName, artistName, durationMs, albumImageUrl }: TrackRowProps) {
  const { palette } = useTheme();
  const swatch = palette.swatch[swatchIndexFor(artistName, SWATCH_COUNT)];
  const duration = formatDuration(durationMs);

  return (
    <View style={styles.row}>
      {/* Kapak yoksa renk karesi kalıyor: sanatçı adından türediği için aynı
          sanatçı listede her yerde aynı rengi alır (spec: arayuz-yenileme §5). */}
      {albumImageUrl !== null ? (
        <Image source={{ uri: albumImageUrl }} style={styles.swatch} />
      ) : (
        <View style={[styles.swatch, { backgroundColor: swatch }]} />
      )}
```

Gövdenin geri kalanı ve `styles` değişmiyor — `styles.swatch` boyut/köşe verdiği için `Image`'a da uyuyor.

- [ ] **Step 3: Pass the prop from the result screen**

`apps/mobile/src/app/result/[id].tsx` içinde `<TrackRow` kullanımını bul ve ekle:

```typescript
          albumImageUrl={item.album_image_url}
```

- [ ] **Step 4: Typecheck and lint**

Run: `cd apps/mobile && pnpm typecheck && pnpm lint`
Expected: 0 hata

- [ ] **Step 5: See it in the app**

`pnpm api:dev` ve `pnpm --filter mobile start` koşarken mevcut bir listeyi aç. Eski listelerde kapak `null` olduğu için renk karesi görünmeye devam eder — bu doğru davranış. Gerçek kapak Task 7'den sonra üretilen listelerde görünür.

- [ ] **Step 6: Commit**

```bash
git add apps/mobile/src/lib/types.ts apps/mobile/src/components/ui/TrackRow.tsx apps/mobile/src/app/result/\[id\].tsx
git commit -m "feat(mobile): parca satirinda album kapagi, renk karesi yedekte"
```

---

### Task 4: Zevk profili kurucu (saf)

LLM'e verilecek profil bloğu. Ölçüldü: 123 sanatçı + 100 parça = 1.539 token.

**Files:**
- Create: `apps/api/app/services/generation/taste_profile.py`
- Test: `apps/api/tests/test_generation_taste_profile.py`

**Interfaces:**
- Consumes: `app.schemas.listening.Snapshot` (mevcut)
- Produces:
  - `build_taste_profile(snapshots: list[Snapshot], *, max_tracks: int = 100) -> TasteProfile`
  - `TasteProfile` dataclass: `artist_names: list[str]`, `tracks: list[tuple[str, str]]` (ad, sanatçı), `known_track_ids: frozenset[str]`
  - `TasteProfile.as_prompt_block() -> str`

- [ ] **Step 1: Write the failing tests**

`apps/api/tests/test_generation_taste_profile.py`:

```python
"""Zevk profili: snapshot'lardan LLM istemine giden blok.

Saf ve DB'siz — `describe.py` ile aynı ilke: pahalı kısım (LLM) ile ucuz kısım
(biçimlendirme) ayrı test edilebilsin.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.generation.taste_profile import build_taste_profile


def _item(rank: int, track_id: str, name: str, artist: str) -> SnapshotItem:
    return SnapshotItem(
        rank=rank,
        provider_track_id=track_id,
        weight=1.0,
        item_metadata={"name": name, "artist_names": [artist]},
    )


def _snapshot(items: list[SnapshotItem]) -> Snapshot:
    return Snapshot(
        snapshot_type=SnapshotType.top_tracks,
        captured_at=datetime.now(UTC),
        items=items,
    )


def test_collects_tracks_and_artists() -> None:
    profile = build_taste_profile([_snapshot([_item(1, "t1", "Tempest", "Ethel Cain")])])

    assert profile.tracks == [("Tempest", "Ethel Cain")]
    assert profile.artist_names == ["Ethel Cain"]
    assert profile.known_track_ids == frozenset({"t1"})


def test_deduplicates_across_snapshots_keeping_first() -> None:
    """Aynı parça birden çok snapshot'ta (short/medium/long term) görünüyor."""
    one = _snapshot([_item(1, "t1", "Tempest", "Ethel Cain")])
    two = _snapshot([_item(1, "t1", "Tempest", "Ethel Cain"), _item(2, "t2", "Bobby", "Alex G")])

    profile = build_taste_profile([one, two])

    assert profile.tracks == [("Tempest", "Ethel Cain"), ("Bobby", "Alex G")]


def test_respects_max_tracks_but_keeps_all_artists() -> None:
    """Parça listesi token bütçesi için kesiliyor; sanatçı adları ucuz olduğu için
    kesilmiyor (ölçüm: 123 sanatçı 630 token, 100 parça 909 token)."""
    items = [_item(i, f"t{i}", f"Sarki {i}", f"Sanatci {i}") for i in range(1, 6)]

    profile = build_taste_profile([_snapshot(items)], max_tracks=2)

    assert len(profile.tracks) == 2
    assert len(profile.artist_names) == 5


def test_skips_items_without_metadata() -> None:
    """`recently_played` sadeleştirilmiş nesne döndürebiliyor; ad yoksa satır atlanır."""
    bad = SnapshotItem(rank=1, provider_track_id="t9", weight=1.0, item_metadata={})

    profile = build_taste_profile([_snapshot([bad])])

    assert profile.tracks == []
    assert profile.known_track_ids == frozenset({"t9"})


def test_prompt_block_lists_artists_then_tracks() -> None:
    profile = build_taste_profile([_snapshot([_item(1, "t1", "Tempest", "Ethel Cain")])])

    block = profile.as_prompt_block()

    assert "Ethel Cain" in block
    assert "Tempest — Ethel Cain" in block
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd apps/api && uv run pytest tests/test_generation_taste_profile.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.generation.taste_profile'`

- [ ] **Step 3: Write the implementation**

`apps/api/app/services/generation/taste_profile.py`:

```python
"""Dinleme snapshot'larından LLM istemine giden zevk profili.

Saf: ağ yok, DB yok. `describe.py` ile aynı ilke — pahalı kısım (LLM çağrısı) ile
ucuz kısım (biçimlendirme, kesme) ayrı test edilebilsin.

Neden parça listesi de var: kullanıcı listede tanıdık parçalar istiyor
(spec §3.1). LLM hangi ŞARKILARI sevdiğini bilmeden tanıdık çapa seçemez;
sanatçı adı tek başına yetmiyor.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.schemas.listening import Snapshot

# Ölçüm (spec §3.1): 123 sanatçı 630 token, +100 parça 1.539 token, +150 parça
# 1.999. 100'de duruyoruz — 150'nin kazancı token artışını karşılamıyor.
MAX_PROFILE_TRACKS = 100


@dataclass(frozen=True)
class TasteProfile:
    artist_names: list[str]
    tracks: list[tuple[str, str]]
    # Tanıdıklık ölçümü için (spec §3.3). LLM'e sorulmuyor, sunucuda hesaplanıyor.
    known_track_ids: frozenset[str]

    def as_prompt_block(self) -> str:
        artists = "\n".join(f"- {name}" for name in self.artist_names)
        tracks = "\n".join(f"- {title} — {artist}" for title, artist in self.tracks)
        return f"Sık dinlediği sanatçılar:\n{artists}\n\nSık dinlediği parçalar:\n{tracks}"


def build_taste_profile(
    snapshots: list[Snapshot], *, max_tracks: int = MAX_PROFILE_TRACKS
) -> TasteProfile:
    """Snapshot'ları tek profile indirger. Girdi sırası korunur: snapshot'lar
    rank'e göre sıralı geldiği için ilk görülen en çok dinlenendir."""
    artist_names: list[str] = []
    seen_artists: set[str] = set()
    tracks: list[tuple[str, str]] = []
    seen_tracks: set[tuple[str, str]] = set()
    known_track_ids: set[str] = set()

    for snapshot in snapshots:
        for item in snapshot.items:
            if item.provider_track_id is not None:
                known_track_ids.add(item.provider_track_id)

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
        known_track_ids=frozenset(known_track_ids),
    )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd apps/api && uv run pytest tests/test_generation_taste_profile.py -v`
Expected: PASS, 5 test

- [ ] **Step 5: Full check and commit**

```bash
cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright
git add apps/api/app/services/generation/taste_profile.py apps/api/tests/test_generation_taste_profile.py
git commit -m "feat(api): zevk profili kurucusu - snapshot'lardan LLM istemine"
```

---

### Task 5: `llm_playlist.py` — istem ve yanıt doğrulama (saf)

**Files:**
- Create: `apps/api/app/services/generation/llm_playlist.py`
- Test: `apps/api/tests/test_llm_playlist.py`

**Interfaces:**
- Consumes: Task 4'ün `TasteProfile`
- Produces:
  - `SuggestedTrack` dataclass: `title: str`, `artist: str`
  - `playlist_json_schema() -> dict`
  - `build_messages(prompt: str, profile: TasteProfile, *, count: int) -> list[dict]`
  - `to_suggested_tracks(raw: dict) -> list[SuggestedTrack]`
  - `OVER_REQUEST = 30`, `TARGET_LENGTH = 25`

- [ ] **Step 1: Write the failing tests**

`apps/api/tests/test_llm_playlist.py`:

```python
"""LLM playlist üretiminin saf katmanı: istem kurulumu ve yanıt doğrulama.

Ağ yok. Uydurmaya karşı koruma burada değil (LLM'in verdiği her parça Spotify'da
aranacak, bulunamayan düşecek) ama BİÇİM koruması burada.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.generation.llm_playlist import (
    OVER_REQUEST,
    build_messages,
    to_suggested_tracks,
)
from app.services.generation.taste_profile import build_taste_profile


def _profile():
    item = SnapshotItem(
        rank=1,
        provider_track_id="t1",
        weight=1.0,
        item_metadata={"name": "Tempest", "artist_names": ["Ethel Cain"]},
    )
    return build_taste_profile(
        [Snapshot(snapshot_type=SnapshotType.top_tracks, captured_at=datetime.now(UTC), items=[item])]
    )


def test_messages_carry_prompt_and_profile() -> None:
    messages = build_messages("umutlu sarkilar", _profile(), count=OVER_REQUEST)

    body = "\n".join(m["content"] for m in messages)
    assert "umutlu sarkilar" in body
    assert "Ethel Cain" in body
    assert str(OVER_REQUEST) in body


def test_parses_well_formed_response() -> None:
    raw = {"tracks": [{"title": "Tempest", "artist": "Ethel Cain"}]}

    tracks = to_suggested_tracks(raw)

    assert [(t.title, t.artist) for t in tracks] == [("Tempest", "Ethel Cain")]


def test_drops_entries_missing_a_field() -> None:
    """Eksik alanlı öğe atılır, tur çökmez: 29 sağlam parça 0 parçadan iyidir."""
    raw = {"tracks": [{"title": "Tempest"}, {"artist": "Alex G"}, {"title": "Bobby", "artist": "Alex G"}]}

    assert [t.title for t in to_suggested_tracks(raw)] == ["Bobby"]


def test_deduplicates_case_insensitively() -> None:
    """LLM aynı parçayı iki kez verebiliyor; tekilleştirme 25'e saymadan ÖNCE."""
    raw = {
        "tracks": [
            {"title": "Tempest", "artist": "Ethel Cain"},
            {"title": "tempest", "artist": "ethel cain"},
        ]
    }

    assert len(to_suggested_tracks(raw)) == 1


def test_keeps_titles_containing_a_dash() -> None:
    """Kullanıcının kendi verisinde 'Brazil - Acoustic' gibi başlıklar var; bu yüzden
    çıktı yapılandırılmış JSON, ' - ' ile ayrılan string değil (spec §3.2)."""
    raw = {"tracks": [{"title": "Brazil - Acoustic", "artist": "Declan McKenna"}]}

    assert to_suggested_tracks(raw)[0].title == "Brazil - Acoustic"


def test_ignores_extra_fields() -> None:
    """Model şemada olmayan alan eklerse yok sayılır."""
    raw = {"tracks": [{"title": "Bobby", "artist": "Alex G", "reason": "uydurma"}]}

    assert to_suggested_tracks(raw)[0].artist == "Alex G"


def test_malformed_payload_yields_empty_list() -> None:
    assert to_suggested_tracks({}) == []
    assert to_suggested_tracks({"tracks": "hayir"}) == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd apps/api && uv run pytest tests/test_llm_playlist.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.generation.llm_playlist'`

- [ ] **Step 3: Write the implementation**

`apps/api/app/services/generation/llm_playlist.py`:

```python
"""LLM playlist üretiminin saf katmanı: istem kurulumu ve yanıt doğrulama.

Ağ yok, DB yok — `describe.py` ile aynı ilke.

Neden var (spec §1): skorlama motoru sanatçı düzeyi vektöre bakıyor, parçaya
değil. Ağırlıklı olarak melankolik bir sanatçının umutlu şarkısı motor için
görünmez. Seçimi LLM yapınca bu sınır kalkıyor.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.services.generation.taste_profile import TasteProfile

# Listeye 25 parça giriyor ama LLM'den 30 isteniyor: fazlalık, Spotify'da
# bulunamayan parçalar için pay (spec §5). %20 çözülmezliğe kadar liste tam kalır.
TARGET_LENGTH = 25
OVER_REQUEST = 30

_SYSTEM = """Sen bir müzik küratörüsün. Kullanıcının dinleme geçmişini ve bir isteğini alıp playlist hazırlıyorsun.

Kurallar:
- Tam {count} parça öner.
- Listede hem kullanıcının zaten dinlediği parçalardan bir bölümü, hem de onun dinlemediği yeni parçalar olsun. Tanıdık parçalar listeyi kullanıcıya bağlar, yeniler keşif sağlar.
- Parçalar Spotify'da gerçekten bulunabilecek, var olan kayıtlar olmalı. Emin olmadığın bir şey uydurma.
- Parça adını sanatçının yayımladığı haliyle yaz.
- Listeyi bir akış olarak sırala: isteğin duygusuna uygun bir açılış, ortada gelişim, sona doğru oturma.
- Yalnızca istenen JSON'u döndür."""


@dataclass(frozen=True)
class SuggestedTrack:
    title: str
    artist: str


def playlist_json_schema() -> dict:
    """Yapılandırılmış çıktı şeması.

    Gerekçe alanı yok: `explanation` hiçbir ekranda gösterilmiyor, üretmenin
    bedeli var karşılığı yok (spec §3.2).
    """
    return {
        "name": "playlist",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["tracks"],
            "properties": {
                "tracks": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["title", "artist"],
                        "properties": {
                            "title": {"type": "string"},
                            "artist": {"type": "string"},
                        },
                    },
                }
            },
        },
    }


def build_messages(prompt: str, profile: TasteProfile, *, count: int) -> list[dict]:
    return [
        {"role": "system", "content": _SYSTEM.format(count=count)},
        {
            "role": "user",
            "content": f"{profile.as_prompt_block()}\n\nİsteği: {prompt}",
        },
    ]


def to_suggested_tracks(raw: dict) -> list[SuggestedTrack]:
    """Model yanıtını doğrular ve tekilleştirir.

    Eksik alanlı öğe atılır, tur çökmez: 29 sağlam parça 0 parçadan iyidir.
    Tekilleştirme burada, çünkü 25'e saymadan ÖNCE yapılmalı (spec §5).
    """
    entries = raw.get("tracks") if isinstance(raw, dict) else None
    if not isinstance(entries, list):
        return []

    tracks: list[SuggestedTrack] = []
    seen: set[tuple[str, str]] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        title = str(entry.get("title") or "").strip()
        artist = str(entry.get("artist") or "").strip()
        if not title or not artist:
            continue
        key = (title.casefold(), artist.casefold())
        if key in seen:
            continue
        seen.add(key)
        tracks.append(SuggestedTrack(title=title, artist=artist))
    return tracks
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd apps/api && uv run pytest tests/test_llm_playlist.py -v`
Expected: PASS, 7 test

- [ ] **Step 5: Full check and commit**

```bash
cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright
git add apps/api/app/services/generation/llm_playlist.py apps/api/tests/test_llm_playlist.py
git commit -m "feat(api): LLM playlist saf katmani - istem ve yanit dogrulama"
```

---

### Task 6: `OpenAIPlaylistGenerator` — çağrı katmanı

**Files:**
- Modify: `apps/api/app/services/llm/openai.py`
- Modify: `apps/api/app/services/llm/protocols.py`
- Test: `apps/api/tests/test_llm_playlist_openai.py`

**Interfaces:**
- Consumes: Task 5'in `build_messages`, `playlist_json_schema`, `to_suggested_tracks`
- Produces:
  - `PLAYLIST_TIMEOUT_SECONDS = 40.0`
  - `OpenAIPlaylistGenerator.generate(prompt: str, profile: TasteProfile, *, count: int) -> list[SuggestedTrack]`
  - `PlaylistGenerator` Protocol (aynı imza)

**Hata politikası — kardeşlerinden farklı.** `interpret` hatada fallback intent'e,
`describe` boş listeye düşer; ikisinin de anlamlı bir düşüş yolu var. Playlist üretiminde
yok: boş playlist kullanıcı için hatadan beter, çünkü sessizce başarısız görünür. Bu yüzden
`generate` **yükseltir** ve uç nokta 502'ye çevirir.

- [ ] **Step 1: Write the failing tests**

`apps/api/tests/test_llm_playlist_openai.py`:

```python
"""OpenAI playlist üreticisi. Sahte transport: testler gerçek ağa çıkmaz."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest

from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.generation.taste_profile import build_taste_profile
from app.services.llm.errors import PlaylistGenerationFailed
from app.services.llm.openai import (
    LLM_TIMEOUT_SECONDS,
    PLAYLIST_TIMEOUT_SECONDS,
    OpenAIPlaylistGenerator,
)


def _profile():
    item = SnapshotItem(
        rank=1,
        provider_track_id="t1",
        weight=1.0,
        item_metadata={"name": "Tempest", "artist_names": ["Ethel Cain"]},
    )
    return build_taste_profile(
        [
            Snapshot(
                snapshot_type=SnapshotType.top_tracks,
                captured_at=datetime.now(UTC),
                items=[item],
            )
        ]
    )


def _ok_response(content: dict) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": json.dumps(content)}}],
            "usage": {"prompt_tokens": 2459, "completion_tokens": 482},
        },
    )


async def test_generate_returns_parsed_tracks() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return _ok_response({"tracks": [{"title": "Bobby", "artist": "Alex G"}]})

    generator = OpenAIPlaylistGenerator(
        "k", "gpt-4.1-mini", transport=httpx.MockTransport(handler)
    )

    tracks = await generator.generate("umutlu sarkilar", _profile(), count=30)

    assert [(t.title, t.artist) for t in tracks] == [("Bobby", "Alex G")]
    assert captured["body"]["model"] == "gpt-4.1-mini"
    assert "Ethel Cain" in captured["body"]["messages"][1]["content"]


async def test_network_failure_raises_instead_of_returning_empty() -> None:
    """Kardeş sınıflardan ayrıldığı yer: boş playlist sessiz başarısızlıktır."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("yok")

    generator = OpenAIPlaylistGenerator(
        "k", "gpt-4.1-mini", transport=httpx.MockTransport(handler)
    )

    with pytest.raises(PlaylistGenerationFailed):
        await generator.generate("umutlu sarkilar", _profile(), count=30)


async def test_malformed_json_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "{bozuk"}}]})

    generator = OpenAIPlaylistGenerator(
        "k", "gpt-4.1-mini", transport=httpx.MockTransport(handler)
    )

    with pytest.raises(PlaylistGenerationFailed):
        await generator.generate("umutlu sarkilar", _profile(), count=30)


def test_uses_its_own_timeout_not_the_interpreter_one() -> None:
    """Paylaşılan zaman aşımı iki farklı gecikme kısıtını taşıyamaz: yorumlayıcıda
    kullanıcı 15 sn bekliyor, üretim tek başına ~12 sn (commit 4607ae9 dersi)."""
    assert PLAYLIST_TIMEOUT_SECONDS > LLM_TIMEOUT_SECONDS
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd apps/api && uv run pytest tests/test_llm_playlist_openai.py -v`
Expected: FAIL — `ImportError: cannot import name 'OpenAIPlaylistGenerator'`

- [ ] **Step 3: Add the error and the protocol**

`app/services/llm/errors.py` sonuna:

```python
class PlaylistGenerationFailed(Exception):
    """Playlist üretilemedi. `LLMResponseInvalid`'den farkı: burada fallback YOK.

    Yorumlayıcı hatada fallback intent'e, betimleyici boş listeye düşer — ikisinin
    de anlamlı bir düşüş yolu var. Playlist üretiminde yok: boş playlist kullanıcı
    için sessiz başarısızlıktır, bu yüzden hata Protocol sınırının dışına çıkar.
    """
```

`app/services/llm/protocols.py` içine, mevcut `PromptInterpreter` protokolünün yanına:

```python
class PlaylistGenerator(Protocol):
    async def generate(
        self, prompt: str, profile: TasteProfile, *, count: int
    ) -> list[SuggestedTrack]:
        """İstek ve zevk profilinden playlist üretir.

        Başarısızlıkta `PlaylistGenerationFailed` yükseltir — bu Protocol'ün
        kardeşlerinden kasıtlı farkı (bkz. errors.py).
        """
        ...
```

İçe aktarmaları da ekle: `from app.services.generation.llm_playlist import SuggestedTrack` ve
`from app.services.generation.taste_profile import TasteProfile`.

- [ ] **Step 4: Add the timeout constant**

`app/services/llm/openai.py`, `DESCRIBE_TIMEOUT_SECONDS`'ın altına:

```python
# Playlist üretimi kullanıcı beklerken koşuyor ama 482 token çıktı üretiyor
# (~12 sn, ölçüm spec §4). `LLM_TIMEOUT_SECONDS`'ın 15 sn'si buna dar. Ayrı sabit:
# paylaşılan zaman aşımı iki farklı gecikme kısıtını taşıyamaz (commit 4607ae9).
PLAYLIST_TIMEOUT_SECONDS = 40.0
```

- [ ] **Step 5: Add the generator class**

`app/services/llm/openai.py`, `OpenAIArtistDescriber`'ın altına:

```python
class OpenAIPlaylistGenerator:
    """Playlist'i tek çağrıda üretir (spec: llm-playlist-uretimi §3).

    `OpenAIPromptInterpreter`'ın kardeşi: aynı istemci kurulumu, aynı tek-retry.
    Farkı hata politikası — düşüş yolu olmadığı için yükseltir.
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        prefer_ipv4: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._prefer_ipv4 = prefer_ipv4
        self._transport = transport

    def _body(self, prompt: str, profile: TasteProfile, count: int) -> dict:
        return {
            "model": self._model,
            "messages": build_messages(prompt, profile, count=count),
            "response_format": {
                "type": "json_schema",
                "json_schema": playlist_json_schema(),
            },
        }

    async def generate(
        self, prompt: str, profile: TasteProfile, *, count: int
    ) -> list[SuggestedTrack]:
        started = time.monotonic()
        try:
            payload = await _post_with_single_retry(
                lambda: _build_client(
                    self._api_key, self._prefer_ipv4, self._transport, PLAYLIST_TIMEOUT_SECONDS
                ),
                self._body(prompt, profile, count),
            )
            raw = json.loads(payload["choices"][0]["message"]["content"])
        except (
            httpx.HTTPError,
            KeyError,
            IndexError,
            TypeError,
            json.JSONDecodeError,
        ) as exc:
            raise PlaylistGenerationFailed(
                f"{type(exc).__name__} ({time.monotonic() - started:.1f} sn)"
            ) from exc

        tracks = to_suggested_tracks(raw)
        usage = payload.get("usage") or {}
        logger.info(
            "llm playlist: model=%s girdi=%s çıktı=%s süre=%.1fsn istenen=%d dönen=%d",
            self._model,
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
            time.monotonic() - started,
            count,
            len(tracks),
        )
        return tracks
```

Dosyanın başına içe aktarmaları ekle:

```python
from app.services.generation.llm_playlist import (
    SuggestedTrack,
    build_messages,
    playlist_json_schema,
    to_suggested_tracks,
)
from app.services.generation.taste_profile import TasteProfile
from app.services.llm.errors import LLMResponseInvalid, PlaylistGenerationFailed
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `cd apps/api && uv run pytest tests/test_llm_playlist_openai.py -v`
Expected: PASS, 4 test

- [ ] **Step 7: Full check and commit**

```bash
cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright
git add apps/api/app/services/llm/ apps/api/tests/test_llm_playlist_openai.py
git commit -m "feat(api): OpenAIPlaylistGenerator - ayri zaman asimi, hatada yukseltir"
```

---

### Task 7: Montaj — üret, çöz, playlist öğelerine dönüştür

**Files:**
- Create: `apps/api/app/services/generation/llm_pipeline.py`
- Test: `apps/api/tests/test_generation_llm_pipeline.py`

**Interfaces:**
- Consumes: Task 4 `TasteProfile`, Task 5 `SuggestedTrack`/`TARGET_LENGTH`/`OVER_REQUEST`, Task 6 `PlaylistGenerator`, mevcut `TrackResolver.resolve`, mevcut `CatalogProvider.get_tracks`
- Produces:
  - `LlmPipelineResult` dataclass: `playlist_items: list[PlaylistItem]`, `metadata: dict[str, object]`
  - `async def run_llm_pipeline(generator, resolver, catalog, *, prompt, profile, target=TARGET_LENGTH, over_request=OVER_REQUEST) -> LlmPipelineResult`

- [ ] **Step 1: Write the failing tests**

`apps/api/tests/test_generation_llm_pipeline.py`:

```python
"""LLM playlist montajı: üret -> çöz -> playlist öğesi.

Sahte üretici/çözümleyici/katalog — ağa çıkılmıyor.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.catalog.models import CatalogMatchMethod, Resolution, TrackRef
from app.services.generation.llm_pipeline import run_llm_pipeline
from app.services.generation.llm_playlist import SuggestedTrack
from app.services.generation.taste_profile import build_taste_profile
from app.services.music.models import ProviderTrack


class FakeGenerator:
    def __init__(self, tracks: list[SuggestedTrack]) -> None:
        self._tracks = tracks
        self.requested_count: int | None = None

    async def generate(self, prompt, profile, *, count):
        self.requested_count = count
        return self._tracks


class FakeResolver:
    """`resolved` = çözülecek (başlık, sanatçı) kümesi; gerisi `no_match`."""

    def __init__(self, resolved: dict[tuple[str, str], str]) -> None:
        self._resolved = resolved

    async def resolve(self, refs: list[TrackRef]) -> list[Resolution]:
        out = []
        for ref in refs:
            tid = self._resolved.get((ref.track_name, ref.artist_name))
            out.append(
                Resolution(
                    ref=ref,
                    provider_track_id=tid,
                    match_method=(
                        CatalogMatchMethod.search if tid else CatalogMatchMethod.none
                    ),
                    reason=None if tid else "no_match",
                )
            )
        return out


class FakeCatalog:
    def __init__(self, tracks: dict[str, ProviderTrack]) -> None:
        self._tracks = tracks
        self.get_tracks_calls = 0

    async def get_tracks(self, provider_ids: list[str]) -> dict[str, ProviderTrack]:
        self.get_tracks_calls += 1
        return {i: self._tracks[i] for i in provider_ids if i in self._tracks}


def _provider_track(tid: str, name: str, artist: str) -> ProviderTrack:
    return ProviderTrack(
        provider_id=tid,
        name=name,
        artist_names=[artist],
        album_name="Bir Album",
        duration_ms=200_000,
        album_image_url=f"https://i/{tid}",
    )


def _profile(known: list[tuple[str, str, str]]):
    """known = [(track_id, ad, sanatçı)] — kullanıcının dinleme geçmişi."""
    items = [
        SnapshotItem(
            rank=i,
            provider_track_id=tid,
            weight=1.0,
            item_metadata={"name": name, "artist_names": [artist]},
        )
        for i, (tid, name, artist) in enumerate(known, start=1)
    ]
    return build_taste_profile(
        [
            Snapshot(
                snapshot_type=SnapshotType.top_tracks,
                captured_at=datetime.now(UTC),
                items=items,
            )
        ]
    )


async def test_builds_items_from_catalog_truth_not_llm_text() -> None:
    """Ad/sanatçı/süre/kapak katalogtan gelir. LLM 'Bobbie' yazsa bile satırda
    sağlayıcının yazdığı 'Bobby' görünür."""
    generator = FakeGenerator([SuggestedTrack(title="Bobbie", artist="Alex G")])
    resolver = FakeResolver({("Bobbie", "Alex G"): "sp1"})
    catalog = FakeCatalog({"sp1": _provider_track("sp1", "Bobby", "Alex G")})

    result = await run_llm_pipeline(
        generator, resolver, catalog, prompt="umutlu", profile=_profile([])
    )

    item = result.playlist_items[0]
    assert item.position == 1
    assert item.track_name == "Bobby"
    assert item.album_image_url == "https://i/sp1"
    assert item.duration_ms == 200_000
    assert item.provider_track_id == "sp1"
    # Bu yolda skor yok: alan boş kalır, uydurma bir sayı yazılmaz.
    assert item.relevance_score is None


async def test_stops_at_target_even_if_more_resolve() -> None:
    suggested = [SuggestedTrack(title=f"S{i}", artist="A") for i in range(30)]
    resolved = {(f"S{i}", "A"): f"sp{i}" for i in range(30)}
    catalog = FakeCatalog({f"sp{i}": _provider_track(f"sp{i}", f"S{i}", "A") for i in range(30)})

    result = await run_llm_pipeline(
        FakeGenerator(suggested),
        FakeResolver(resolved),
        catalog,
        prompt="umutlu",
        profile=_profile([]),
        target=25,
    )

    assert len(result.playlist_items) == 25
    assert result.metadata["kisa_kaldi"] == 0
    # Tek toplu çağrı: 25 parça için 25 istek değil 1.
    assert catalog.get_tracks_calls == 1


async def test_short_list_is_reported_not_hidden() -> None:
    """2D dersi: sessizce kesilen playlist'in teşhisi zor."""
    suggested = [SuggestedTrack(title=f"S{i}", artist="A") for i in range(30)]
    resolved = {(f"S{i}", "A"): f"sp{i}" for i in range(3)}
    catalog = FakeCatalog({f"sp{i}": _provider_track(f"sp{i}", f"S{i}", "A") for i in range(3)})

    result = await run_llm_pipeline(
        FakeGenerator(suggested),
        FakeResolver(resolved),
        catalog,
        prompt="umutlu",
        profile=_profile([]),
        target=25,
    )

    assert len(result.playlist_items) == 3
    assert result.metadata["istenen"] == 30
    assert result.metadata["cozulen"] == 3
    assert result.metadata["kisa_kaldi"] == 22


async def test_counts_familiar_tracks_against_history() -> None:
    """Tanıdıklık LLM'e sorulmuyor, dinleme geçmişine karşı ölçülüyor (spec §3.3)."""
    generator = FakeGenerator(
        [
            SuggestedTrack(title="Tempest", artist="Ethel Cain"),
            SuggestedTrack(title="Bobby", artist="Alex G"),
        ]
    )
    resolver = FakeResolver({("Tempest", "Ethel Cain"): "sp1", ("Bobby", "Alex G"): "sp2"})
    catalog = FakeCatalog(
        {
            "sp1": _provider_track("sp1", "Tempest", "Ethel Cain"),
            "sp2": _provider_track("sp2", "Bobby", "Alex G"),
        }
    )

    result = await run_llm_pipeline(
        generator,
        resolver,
        catalog,
        prompt="umutlu",
        profile=_profile([("sp1", "Tempest", "Ethel Cain")]),
    )

    assert result.metadata["tanidik"] == 1
    assert result.metadata["tanidik_orani"] == 0.5


async def test_resolved_id_missing_from_catalog_is_dropped() -> None:
    """`get_tracks` eksik anahtar döndürebilir (parça kaldırılmış). Satır düşer,
    tur çökmez."""
    generator = FakeGenerator([SuggestedTrack(title="Yok", artist="A")])
    resolver = FakeResolver({("Yok", "A"): "sp9"})

    result = await run_llm_pipeline(
        generator, resolver, FakeCatalog({}), prompt="umutlu", profile=_profile([])
    )

    assert result.playlist_items == []
    assert result.metadata["cozulen"] == 0


async def test_generator_returning_nothing_yields_empty_playlist() -> None:
    result = await run_llm_pipeline(
        FakeGenerator([]), FakeResolver({}), FakeCatalog({}), prompt="x", profile=_profile([])
    )

    assert result.playlist_items == []
    assert result.metadata["donen"] == 0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd apps/api && uv run pytest tests/test_generation_llm_pipeline.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.generation.llm_pipeline'`

- [ ] **Step 3: Write the implementation**

`apps/api/app/services/generation/llm_pipeline.py`:

```python
"""LLM playlist montajı: üret -> çöz -> playlist öğesi.

Skorlama yok, MMR yok, kota yok. Sıra LLM'in verdiği sıradır (spec §3.4).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from app.schemas.generation import PlaylistItem
from app.services.catalog.models import TrackRef
from app.services.catalog.protocols import CatalogProvider
from app.services.catalog.resolver import TrackResolver
from app.services.generation.llm_playlist import OVER_REQUEST, TARGET_LENGTH
from app.services.generation.taste_profile import TasteProfile
from app.services.llm.protocols import PlaylistGenerator

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LlmPipelineResult:
    playlist_items: list[PlaylistItem]
    metadata: dict[str, object]


async def run_llm_pipeline(
    generator: PlaylistGenerator,
    resolver: TrackResolver,
    catalog: CatalogProvider,
    *,
    prompt: str,
    profile: TasteProfile,
    target: int = TARGET_LENGTH,
    over_request: int = OVER_REQUEST,
) -> LlmPipelineResult:
    suggested = await generator.generate(prompt, profile, count=over_request)

    refs = [TrackRef(track_name=t.title, artist_name=t.artist) for t in suggested]
    resolutions = await resolver.resolve(refs)

    # Sıra korunuyor: `resolve` girdi sırasını koruyor ve sıralama LLM'e ait.
    selected_ids: list[str] = []
    for resolution in resolutions:
        if resolution.provider_track_id is None:
            continue
        selected_ids.append(resolution.provider_track_id)
        if len(selected_ids) >= target:
            break

    # Tek toplu çağrı. `Resolution` yalnızca kimlik taşıyor; kapak, süre ve albüm
    # adı buradan geliyor.
    found = await catalog.get_tracks(selected_ids) if selected_ids else {}

    items: list[PlaylistItem] = []
    for provider_track_id in selected_ids:
        track = found.get(provider_track_id)
        if track is None:
            # `get_tracks` eksik anahtar döndürebilir: parça kaldırılmış olabilir.
            continue
        items.append(
            PlaylistItem(
                position=len(items) + 1,
                # Sağlayıcı doğrusu esas: LLM adı yanlış yazmış olabilir.
                track_name=track.name,
                artist_name=track.artist_names[0] if track.artist_names else "",
                album_name=track.album_name,
                provider_track_id=provider_track_id,
                duration_ms=track.duration_ms,
                album_image_url=track.album_image_url,
                # Bu yolda skor ve gerekçe yok; uydurma değer yazılmıyor.
                relevance_score=None,
                explanation=None,
            )
        )

    familiar = sum(1 for i in items if i.provider_track_id in profile.known_track_ids)
    metadata: dict[str, object] = {
        "istenen": over_request,
        "donen": len(suggested),
        "cozulen": len(items),
        "kisa_kaldi": max(0, target - len(items)),
        "tanidik": familiar,
        "tanidik_orani": round(familiar / len(items), 3) if items else 0.0,
    }
    return LlmPipelineResult(playlist_items=items, metadata=metadata)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd apps/api && uv run pytest tests/test_generation_llm_pipeline.py -v`
Expected: PASS

- [ ] **Step 5: Full check and commit**

```bash
cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright
git add apps/api/app/services/generation/llm_pipeline.py apps/api/tests/test_generation_llm_pipeline.py
git commit -m "feat(api): LLM playlist montaji - uret, coz, ogeye donustur"
```

---

### Task 8: Uç noktayı bayrakla bağla

**Files:**
- Modify: `apps/api/app/core/config.py`
- Modify: `apps/api/app/api/dependencies.py`
- Modify: `apps/api/app/api/v1/generations.py:119-236`
- Modify: `apps/api/.env.example`
- Test: `apps/api/tests/test_generations.py`

**Interfaces:**
- Consumes: Task 7'nin `run_llm_pipeline`, Task 6'nın `OpenAIPlaylistGenerator` ve
  `PlaylistGenerationFailed`
- Produces: yok (uç nokta)

- [ ] **Step 1: Write the failing tests**

`apps/api/tests/test_generations.py` içine ekle. Dosyanın mevcut `spotify_ready`
fixture'ı token yöneticisini ve kataloğu zaten sahteliyor; onu yeniden kullan.

```python
class _StubGenerator:
    """`generations` modülüne enjekte edilen sahte üretici — ağa çıkmaz."""

    def __init__(self, tracks, error: Exception | None = None) -> None:
        self._tracks = tracks
        self._error = error
        self.called = False

    async def generate(self, prompt, profile, *, count):
        self.called = True
        if self._error is not None:
            raise self._error
        return self._tracks


@pytest.fixture
def use_llm_engine(monkeypatch) -> Iterator[None]:
    """Bayrağı `llm`e alır. `scoring` varsayılanına dokunan diğer testler etkilenmez."""
    from app.api import dependencies

    monkeypatch.setattr(
        dependencies.get_settings(), "playlist_engine", "llm", raising=False
    )
    yield


def test_llm_engine_skips_the_scoring_pipeline(
    client: TestClient, spotify_ready, use_llm_engine, monkeypatch
) -> None:
    """`parsed_intent` None kalır: yorumlayıcı bu yolda hiç çağrılmıyor (spec §2)."""
    generator = _StubGenerator([SuggestedTrack(title="Bobby", artist="Alex G")])
    monkeypatch.setitem(
        app.dependency_overrides, generations_module.get_playlist_generator, lambda: generator
    )

    def _explode(*args, **kwargs):
        raise AssertionError("skorlama motoru çağrılmamalıydı")

    monkeypatch.setattr(generations_module, "run_pipeline", _explode)

    response = client.post("/api/v1/generations", json={"prompt": "umutlu sarkilar"})

    assert response.status_code == 201
    assert generator.called
    assert response.json()["parsed_intent"] is None


def test_scoring_engine_flag_keeps_the_old_path(client: TestClient, spotify_ready) -> None:
    """Geri dönüş yolu: bayrak `scoring` iken davranış birebir eski hali."""
    response = client.post("/api/v1/generations", json={"prompt": "umutlu sarkilar"})

    assert response.status_code == 201
    # Eski yol intent üretir; yeni yol üretmez. Ayrımın tek görünür işareti bu.
    assert response.json()["parsed_intent"] is not None


def test_generation_failure_becomes_502(
    client: TestClient, spotify_ready, use_llm_engine, monkeypatch
) -> None:
    """Boş playlist sessiz başarısızlık olurdu; hata kullanıcıya görünür."""
    generator = _StubGenerator([], error=PlaylistGenerationFailed("ConnectError"))
    monkeypatch.setitem(
        app.dependency_overrides, generations_module.get_playlist_generator, lambda: generator
    )

    response = client.post("/api/v1/generations", json={"prompt": "umutlu sarkilar"})

    assert response.status_code == 502
```

Gerekli içe aktarmaları dosyanın başına ekle: `SuggestedTrack`, `PlaylistGenerationFailed`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd apps/api && uv run pytest tests/test_generations.py -k engine -v`
Expected: FAIL — `Settings` `playlist_engine` alanını tanımıyor

- [ ] **Step 3: Add the setting**

`app/core/config.py`, `llm_describe_enabled`'ın yanına:

```python
    # "llm": playlist'i tek LLM çağrısı üretir (spec 2026-08-22).
    # "scoring": eski skorlama motoru. Geri dönüş yolu; motor silinmedi.
    playlist_engine: str = "llm"
```

`.env.example`'a ekle:

```
# llm | scoring
PLAYLIST_ENGINE=llm
```

- [ ] **Step 4: Add the dependency**

`app/api/dependencies.py`, `get_prompt_interpreter`'ın hemen altına:

```python
def get_playlist_generator(settings: SettingsDep) -> PlaylistGenerator | None:
    """Anahtar yoksa None; endpoint skorlama yoluna düşer (anahtarsız dev çalışır)."""
    if not settings.openai_api_key:
        return None
    return OpenAIPlaylistGenerator(
        settings.openai_api_key,
        settings.llm_model or DEFAULT_LLM_MODEL,
        prefer_ipv4=settings.prefer_ipv4_egress,
    )


PlaylistGeneratorDep = Annotated[PlaylistGenerator | None, Depends(get_playlist_generator)]
```

`create_generation` imzasına `generator: PlaylistGeneratorDep` parametresini ekle.

- [ ] **Step 5: Branch in the endpoint**

`app/api/v1/generations.py`, `create_generation` içinde. Hız sınırı kontrolünden sonra, intent parse'ından **önce** dallan:

```python
    if settings.playlist_engine == "llm" and generator is not None:
        # Intent yorumlayıcısı bu yolda çağrılmıyor: `PromptIntent`'in tek müşterisi
        # skorlamaydı (spec §2). Üretmek 3-4 sn ve bir çağrı bedeli, karşılığı yok.
        intent = None
    elif interpreter is None:
        intent = fallback_intent(payload.playlist_length)
    else:
        intent = await interpreter.interpret(...)
```

Snapshot okuma bloğu **iki yol için de** gerekli (LLM yolu profili oradan kurar), olduğu yerde kalır. `run_pipeline` çağrısının olduğu yerde:

```python
    if intent is None:
        try:
            result = await run_llm_pipeline(
                generator,
                TrackResolver(catalog, matches),
                catalog,
                prompt=payload.prompt,
                profile=build_taste_profile(stored),
            )
        except PlaylistGenerationFailed as exc:
            # Boş playlist döndürmek sessiz başarısızlık olurdu; hata görünür olmalı.
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                detail="Playlist üretilemedi, tekrar dener misin?",
            ) from exc
    else:
        result = await run_pipeline(...)   # mevcut çağrı, değişmiyor
```

Bu blok `matches: CatalogMatchRepoDep` bağımlılığını gerektiriyor — `create_generation`
imzasına ekle. `playlists.py:77` aynı bağımlılığı kullanıyor, oradaki içe aktarmayı izle.

Aşağıdaki `pipeline_result` kullanımlarını `result` olarak yeniden adlandır. Log satırı
iki yol için de koşar; `_loggable_metadata` metadata sözlüğünü olduğu gibi alır, yani
LLM yolunun `istenen`/`cozulen`/`kisa_kaldi`/`tanidik_orani` alanları da loga düşer.

`Generation(...)` kurulumunda `parsed_intent=intent` zaten `PromptIntent | None` kabul
ediyor, değişiklik gerekmiyor.

- [ ] **Step 6: Run tests to verify they pass**

Run: `cd apps/api && uv run pytest tests/test_generations.py -v`
Expected: PASS

- [ ] **Step 7: Full check**

```bash
cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright
```

- [ ] **Step 8: Measure against the spec's estimates**

`pnpm api:dev` koşarken mobilden bir üretim yap. Logdan üç sayıyı al ve spec §10 tablosuyla karşılaştır:

| Ölçüm | Tasarım tahmini | Gerçek |
|---|---|---|
| Uçtan uca gecikme | ~15-16 sn (tavan 15) | ? |
| Çözülmezlik | < %20 | ? |
| Tanıdık oranı | ölçülecek | ? |

Gecikme tavanı aşarsa spec §4'teki kaldıraçlar sırayla: `OVER_REQUEST`'i 28'e indir, `PLAYLIST_TIMEOUT_SECONDS`'ı zaten 40; kullanıcıya bakan tavanı yükselt.

- [ ] **Step 9: Commit**

```bash
git add apps/api/app/core/config.py apps/api/app/api/ apps/api/.env.example apps/api/tests/test_generations.py
git commit -m "feat(api): PLAYLIST_ENGINE bayragi - LLM yolu varsayilan"
```

---

## Self-Review Notları

**Spec kapsamı.** §2 akış → Task 5-8. §3.1 profil → Task 4. §3.2 çıktı biçimi → Task 5. §3.3 tanıdıklık ölçümü → Task 4 (`known_track_ids`) + Task 7 (sayım). §3.4 sıralama LLM'de → Task 5 istem kuralı. §4 gecikme → Task 6 zaman aşımı + Task 8 Step 8 ölçüm. §5 çözümleme ve kısa liste → Task 7. §6 kapaklar → Task 1-3. §7 mimari → modül dağılımı. §8 bayrak → Task 8. §9 test → her görevde.

**Kapsam dışı bırakılanlar** (spec §11 ile uyumlu): motoru veya yorumlayıcıyı silmek, eski listeleri kapakla doldurmak, parça düzeyi etiketleme, asenkron akış.

**İçe aktarma yönü.** `llm/` katmanı `generation/`'dan içe aktarıyor
(`protocols.py` → `llm_playlist.SuggestedTrack`, `taste_profile.TasteProfile`), ters yön
yalnızca `llm_pipeline.py` → `llm/protocols.py`. Döngü yok çünkü `llm_playlist.py` ve
`taste_profile.py` `llm/`'den hiçbir şey almıyor. **Bu ikisi `llm/`'e bağımlı hale
gelirse döngü kurulur** — saf kalmaları bu yüzden de önemli.

**Tip tutarlılığı.** Görevler arası adlar tek tek karşılaştırıldı: `album_image_url`
(Task 1→2→3→7), `TasteProfile`/`known_track_ids` (4→5,6,7), `SuggestedTrack`/`OVER_REQUEST`/
`TARGET_LENGTH` (5→6,7), `run_llm_pipeline`/`LlmPipelineResult` (7→8),
`PlaylistGenerationFailed`/`PLAYLIST_TIMEOUT_SECONDS` (6→8). Sapma bulunmadı.

**Bilinen zayıflık.** Task 8 Step 8 bir ölçüm adımı, kod değil. Spec §4'teki gecikme
tahmini tahmindir ve tavana oturuyor; plan bunu gizlemek yerine açık bir doğrulama adımı
olarak taşıyor. Ölçüm tavanı aşarsa Task 8'den sonra ayrı bir kalibrasyon işi doğar.

**Task 2 Step 6 hâlâ keşif içeriyor** (`grep duration_ms` ile yazma/okuma noktalarını
bulmak). Bunu tam kod olarak yazmadım çünkü `sql.py`'de playlist öğesinin kurulduğu yerler
dosyanın birkaç noktasına dağılmış; grep bunu güvenilir biçimde buluyor ve alan eklemek
mekanik. Uygulayan kişi grep çıktısını okumalı, körlemesine eklememeli.
