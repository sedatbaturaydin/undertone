# LLM Playlist V2 — Faz 0-1 Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** V1'in ölçülmemiş tabanını ölçülebilir hâle getirmek ve zevk profili +
sistem istemini V2 kurallarına geçirmek — gecikmeye tek milisaniye eklemeden.

**Architecture:** Üç ayrı saf katman. `familiarity.py` (yeni) tanıdıklık ölçümünü
sahiplenir: snapshot'lardan tam kümeler kurar, çözülmüş parçayı üç anahtarın
birleşimiyle eşler. `taste_profile.py` yalnızca istem bloğunu sahiplenir ve bölümlü
hâle gelir (CORE ARTISTS / CURRENT ROTATION / CORE TRACKS / RECENT TRACKS).
`llm_pipeline.py` ölçümleri toplar ve metadata'ya yazar. Hiçbiri ağa çıkmaz, hiçbiri
DB görmez.

**Tech Stack:** Python 3.12, FastAPI, pydantic v2, pytest, uv. `gpt-4.1-mini`
(`LLM_MODEL`), OpenAI chat completions + json_schema structured output.

**Spec:** `docs/superpowers/specs/2026-08-23-llm-playlist-v2-design.md`
(öncesi: `docs/superpowers/specs/2026-08-22-llm-playlist-uretimi-design.md`)

## Global Constraints

- **Gecikme nötr.** Bu fazda hiçbir görev LLM çağrı sayısını veya çıktı token
  sayısını artırmaz. `OVER_REQUEST` 30'da kalır (40'a çıkması Faz 2'nin işi).
- **Testler ağa çıkmaz.** Sahte üretici/çözümleyici/katalog kullanılır; 2C ve 2D'de
  aynı sınıf hata iki kez yaşandı (`MUSICBRAINZ_CONTACT_EMAIL`, `_build_catalog`).
- **Ölçüm kümeleri kesilmez.** İstem bloğu bölüm limitleriyle kısalır; `KnownSet`
  her zaman tüm snapshot'lardan tam kurulur (spec §4).
- **Log beyaz listesi korunur.** `generations.py::_LOGGED_METADATA_KEYS` dışına
  hiçbir alan loglanmaz; eklenen her alan sayısal olmalı, kullanıcı metni asla.
- **Saf katman ağ/DB görmez.** `familiarity.py` ve `taste_profile.py` yalnızca
  `app.schemas.listening` ve `app.services.music.models` import eder.
- **LLM yolu skorlama motoruna bağlanmaz.** `app.services.recommendation.*`'tan
  import edilmez; gerekirse küçük yardımcı kopyalanır ve gerekçesi yorumla yazılır
  (V1 spec §2: motor bayrakla kapatılıyor, ileride silinebilir).
- Komutlar `apps/api` dizininden koşar: `cd apps/api && uv run pytest -q`.

---

### Task 1: Üretim metadata'sı — süre kırılımı ve çeşitlilik sayaçları

Spec §3. Faz 0'ın ölçüm turu bu alanlar olmadan yapılamaz: bugün log yalnızca
`istenen/donen/cozulen/kisa_kaldi/tanidik/tanidik_orani` yazıyor, yani gecikmenin
hangi katmanda geçtiği ve listenin ne kadar çeşitli olduğu görünmüyor.

**Files:**
- Modify: `apps/api/app/services/generation/llm_pipeline.py`
- Modify: `apps/api/app/api/v1/generations.py:64-95` (`_LOGGED_METADATA_KEYS`)
- Test: `apps/api/tests/test_generation_llm_pipeline.py`

**Interfaces:**
- Consumes: mevcut `run_llm_pipeline(generator, resolver, catalog, *, prompt, profile, target, over_request) -> LlmPipelineResult`
- Produces: `LlmPipelineResult.metadata` sözlüğünde yedi yeni anahtar:
  `uretim_ms: int`, `cozumleme_ms: int`, `katalog_ms: int`, `tekil_sanatci: int`,
  `tekil_album: int` (Task 2 ikisini daha ekleyecek). İmza değişmiyor.

- [ ] **Step 1: Write the failing test**

Önce mevcut `_provider_track` yardımcısını albüm adı alacak şekilde genişlet
(`tests/test_generation_llm_pipeline.py:60`). Varsayılan korunuyor, yani mevcut
çağrıların hiçbiri değişmiyor:

```python
def _provider_track(
    tid: str, name: str, artist: str, album: str = "Bir Album"
) -> ProviderTrack:
    return ProviderTrack(
        provider_id=tid,
        name=name,
        artist_names=[artist],
        album_name=album,
        duration_ms=200_000,
        album_image_url=f"https://i/{tid}",
    )
```

Sonra dosya sonuna ekle. Testler `async def` — `pyproject.toml`'da
`asyncio_mode = "auto"`, yani sarmalayıcı yok, doğrudan `await` edilir:

```python
async def test_metadata_carries_timing_breakdown() -> None:
    """Gecikmenin hangi katmanda geçtiği görünmezse ölçüm turu kör (spec §3)."""
    generator = FakeGenerator([SuggestedTrack(title="Tempest", artist="Ethel Cain")])
    resolver = FakeResolver({("Tempest", "Ethel Cain"): "s1"})
    catalog = FakeCatalog({"s1": _provider_track("s1", "Tempest", "Ethel Cain")})

    result = await run_llm_pipeline(
        generator, resolver, catalog, prompt="p", profile=_profile([])
    )

    for key in ("uretim_ms", "cozumleme_ms", "katalog_ms"):
        assert key in result.metadata
        assert isinstance(result.metadata[key], int)
        assert result.metadata[key] >= 0


async def test_metadata_counts_unique_artists_and_albums() -> None:
    """Çeşitlilik kotaları Faz 2'de geliyor; ölçüm turu tabanı şimdi kaydediyor."""
    generator = FakeGenerator(
        [
            SuggestedTrack(title="Tempest", artist="Ethel Cain"),
            SuggestedTrack(title="Thoroughfare", artist="Ethel Cain"),
            SuggestedTrack(title="Bobby", artist="Alex G"),
        ]
    )
    resolver = FakeResolver(
        {
            ("Tempest", "Ethel Cain"): "s1",
            ("Thoroughfare", "Ethel Cain"): "s2",
            ("Bobby", "Alex G"): "s3",
        }
    )
    catalog = FakeCatalog(
        {
            "s1": _provider_track("s1", "Tempest", "Ethel Cain", "Preacher's Daughter"),
            "s2": _provider_track(
                "s2", "Thoroughfare", "Ethel Cain", "Preacher's Daughter"
            ),
            "s3": _provider_track("s3", "Bobby", "Alex G", "Rocket"),
        }
    )

    result = await run_llm_pipeline(
        generator, resolver, catalog, prompt="p", profile=_profile([])
    )

    assert result.metadata["tekil_sanatci"] == 2
    assert result.metadata["tekil_album"] == 2
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd apps/api && uv run pytest tests/test_generation_llm_pipeline.py -k "timing_breakdown or unique_artists" -v
```

Beklenen: FAIL — `KeyError: 'uretim_ms'` / `KeyError: 'tekil_sanatci'`.

- [ ] **Step 3: Write minimal implementation**

`llm_pipeline.py` başına `import time` ekle (mevcut `import logging`'in altına,
alfabetik sıra: `logging`, `time`). Üç çağrıyı ölç ve iki sayaç ekle:

```python
    started = time.monotonic()
    suggested = await generator.generate(prompt, profile, count=over_request)
    uretim_ms = int((time.monotonic() - started) * 1000)

    refs = [TrackRef(track_name=t.title, artist_name=t.artist) for t in suggested]
    started = time.monotonic()
    resolutions = await resolver.resolve(refs)
    cozumleme_ms = int((time.monotonic() - started) * 1000)
```

`get_tracks` çağrısını da sar:

```python
    started = time.monotonic()
    found = await catalog.get_tracks(selected_ids) if selected_ids else {}
    katalog_ms = int((time.monotonic() - started) * 1000)
```

`metadata` sözlüğüne ekle:

```python
    # Çeşitlilik tabanı: Faz 2'nin kotaları bu sayıların bugünkü hâline göre
    # kalibre edilecek (spec §13). `album_name` None gelebilir (`albums/{id}/tracks`
    # sadeleştirilmiş nesne döndürüyor), o satır sayılmaz.
    tekil_sanatci = len({i.artist_name.casefold() for i in items if i.artist_name})
    tekil_album = len({i.album_name.casefold() for i in items if i.album_name})

    metadata: dict[str, object] = {
        "istenen": over_request,
        "donen": len(suggested),
        "cozulen": len(items),
        "kisa_kaldi": max(0, target - len(items)),
        "tanidik": familiar,
        "tanidik_orani": round(familiar / len(items), 3) if items else 0.0,
        "tekil_sanatci": tekil_sanatci,
        "tekil_album": tekil_album,
        # Gecikme kırılımı (spec §3). Toplam yerine kırılım: V1'in tahmini
        # (~12 sn LLM + ~2-3 sn çözümleme) doğrulanmadan Faz 2'nin fan-out
        # kararı ölçüye oturmaz.
        "uretim_ms": uretim_ms,
        "cozumleme_ms": cozumleme_ms,
        "katalog_ms": katalog_ms,
    }
```

- [ ] **Step 4: Run test to verify it passes**

```bash
cd apps/api && uv run pytest tests/test_generation_llm_pipeline.py -v
```

Beklenen: PASS (yeni iki test dahil, mevcut testler kırılmadan).

- [ ] **Step 5: Beyaz listeye ekle**

`generations.py` içindeki `_LOGGED_METADATA_KEYS` demetinde LLM yolu bloğunun
sonuna ekle (mevcut `"tanidik_orani"` satırından sonra):

```python
    # Faz 0 ölçüm turu (V2 spec §3): çeşitlilik tabanı ve gecikme kırılımı.
    # Hepsi sayısal; beyaz listenin gizlilik amacı korunuyor.
    "tekil_sanatci",
    "tekil_album",
    "uretim_ms",
    "cozumleme_ms",
    "katalog_ms",
```

- [ ] **Step 6: Beyaz liste testini yaz ve koştur**

`apps/api/tests/test_generations.py` içindeki LLM yolu testlerinin yanına ekle:

```python
def test_llm_metadata_keys_are_whitelisted() -> None:
    """Hat bir alan üretip beyaz listeye eklenmezse ölçüm turu sessizce kör kalır."""
    from app.api.v1.generations import _LOGGED_METADATA_KEYS

    for key in (
        "tekil_sanatci",
        "tekil_album",
        "uretim_ms",
        "cozumleme_ms",
        "katalog_ms",
    ):
        assert key in _LOGGED_METADATA_KEYS
```

```bash
cd apps/api && uv run pytest tests/test_generations.py -k whitelisted -v && uv run ruff check . && uv run pyright
```

Beklenen: PASS, lint ve tip temiz.

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/services/generation/llm_pipeline.py apps/api/app/api/v1/generations.py apps/api/tests/test_generation_llm_pipeline.py apps/api/tests/test_generations.py
git commit -m "feat(playlist-llm): gecikme kirilimi ve cesitlilik sayaclari"
```

---

### Task 2: Tanıdıklık ölçümü — `KnownSet`, ISRC/ad eşleşmesi, tanıdık sanatçı

Spec §5. İki hata düzeltiliyor: (1) `known_track` yalnızca `provider_track_id`'ye
bakıyor, aynı kaydın albüm/single sürümü "yeni keşif" sayılıyor; (2) `known_artist`
hiç ölçülmüyor, oysa gerekli veri (`artist_provider_ids`) snapshot'ta zaten var.

**Files:**
- Create: `apps/api/app/services/generation/familiarity.py`
- Modify: `apps/api/app/services/generation/taste_profile.py`
- Modify: `apps/api/app/services/generation/llm_pipeline.py`
- Modify: `apps/api/app/api/v1/generations.py` (`_LOGGED_METADATA_KEYS`)
- Test: `apps/api/tests/test_generation_familiarity.py` (yeni)
- Test: `apps/api/tests/test_generation_taste_profile.py`,
  `apps/api/tests/test_generation_llm_pipeline.py` (alan adı değişikliği)

**Interfaces:**
- Produces:
  - `KnownSet(track_ids: frozenset[str], isrcs: frozenset[str], track_names: frozenset[tuple[str, str]], artist_ids: frozenset[str])` — donmuş dataclass, hepsi varsayılan `frozenset()`
  - `build_known_set(snapshots: list[Snapshot]) -> KnownSet`
  - `is_known_track(track: ProviderTrack, known: KnownSet) -> bool`
  - `is_known_artist(track: ProviderTrack, known: KnownSet) -> bool`
  - `TasteProfile.known: KnownSet` — `known_track_ids: frozenset[str]` alanının
    **yerine** geçer (Task 4 bu dataclass'ı yeniden şekillendirecek, `known` orada
    da aynı adla kalır)
- Consumes: `app.schemas.listening.Snapshot/SnapshotItem/SnapshotType`,
  `app.services.music.models.ProviderTrack`

- [ ] **Step 1: Write the failing test**

`apps/api/tests/test_generation_familiarity.py` oluştur:

```python
"""Tanıdıklık ölçümü: çözülmüş parça kullanıcının geçmişinde var mı (V2 spec §5).

Saf ve DB'siz. LLM'e sorulmuyor, sunucuda ölçülüyor — modelin kendi beyanından
güvenilir ve bedava (V1 spec §3.2).
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.generation.familiarity import (
    build_known_set,
    is_known_artist,
    is_known_track,
)
from app.services.music.models import ProviderTrack


def _track_snapshot(items: list[SnapshotItem]) -> Snapshot:
    return Snapshot(
        snapshot_type=SnapshotType.top_tracks,
        captured_at=datetime.now(UTC),
        items=items,
    )


def _track_item(track_id: str, name: str, artist: str, artist_id: str, isrc: str | None):
    return SnapshotItem(
        rank=1,
        provider_track_id=track_id,
        weight=1.0,
        item_metadata={
            "name": name,
            "artist_names": [artist],
            "artist_provider_ids": [artist_id],
            "isrc": isrc,
        },
    )


def _resolved(pid: str, name: str, artist: str, artist_id: str, isrc: str | None):
    return ProviderTrack(
        provider_id=pid,
        name=name,
        artist_names=[artist],
        artist_provider_ids=[artist_id],
        isrc=isrc,
    )


def test_matches_by_provider_track_id() -> None:
    known = build_known_set(
        [_track_snapshot([_track_item("t1", "Tempest", "Ethel Cain", "a1", "USX1")])]
    )

    assert is_known_track(_resolved("t1", "Farkli Ad", "Farkli", "a9", None), known)


def test_matches_by_isrc_when_id_differs() -> None:
    """Aynı kaydın single ve albüm sürümü farklı ID taşıyor; ISRC aynı kalıyor.
    Yalnızca kimliğe bakan ölçüm dinlenmiş parçayı 'yeni keşif' sayardı."""
    known = build_known_set(
        [_track_snapshot([_track_item("t1", "Tempest", "Ethel Cain", "a1", "USX1")])]
    )

    assert is_known_track(_resolved("t2", "Tempest", "Ethel Cain", "a1", "usx1"), known)


def test_matches_by_name_and_artist_when_isrc_missing() -> None:
    """`recently_played` sadeleştirilmiş nesnede ISRC gelmiyor (2B bulgusu)."""
    known = build_known_set(
        [_track_snapshot([_track_item("t1", "Tempest", "Ethel Cain", "a1", None)])]
    )

    assert is_known_track(_resolved("t2", "TEMPEST", "ethel cain", "a1", None), known)


def test_unknown_track_stays_unknown() -> None:
    known = build_known_set(
        [_track_snapshot([_track_item("t1", "Tempest", "Ethel Cain", "a1", "USX1")])]
    )

    assert not is_known_track(_resolved("t9", "Pristine", "Snail Mail", "a9", "USZ9"), known)


def test_known_artist_matches_by_id_not_name() -> None:
    """Ad eşleşmesi aynı adlı farklı sanatçıları birleştirir; kimlik birleştirmez."""
    known = build_known_set(
        [_track_snapshot([_track_item("t1", "Tempest", "Ethel Cain", "a1", None)])]
    )

    assert is_known_artist(_resolved("t9", "Thoroughfare", "Ethel Cain", "a1", None), known)
    assert not is_known_artist(_resolved("t9", "Baska", "Ethel Cain", "a-baska", None), known)


def test_top_artists_snapshot_contributes_artist_ids() -> None:
    """`top_artists` öğelerinde `artist_provider_ids` yok; kimlik kolonda
    (`provider_artist_id`) — `sync.py::_to_items` böyle yazıyor."""
    snapshot = Snapshot(
        snapshot_type=SnapshotType.top_artists,
        captured_at=datetime.now(UTC),
        items=[
            SnapshotItem(
                rank=1,
                provider_artist_id="a1",
                weight=1.0,
                item_metadata={"name": "Ethel Cain", "genres": [], "popularity": 50},
            )
        ],
    )

    known = build_known_set([snapshot])

    assert known.artist_ids == frozenset({"a1"})
    assert known.track_names == frozenset()


def test_known_sets_are_not_truncated() -> None:
    """Bölüm limitleri istem bloğunu kısaltır; ölçüm kümeleri tam kalmalı
    (spec §4). Aksi hâlde tanıdıklık oranı kendi ölçüm aracını yanıltır."""
    items = [
        _track_item(f"t{i}", f"Sarki {i}", f"Sanatci {i}", f"a{i}", None)
        for i in range(200)
    ]

    known = build_known_set([_track_snapshot(items)])

    assert len(known.track_ids) == 200
    assert len(known.artist_ids) == 200
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd apps/api && uv run pytest tests/test_generation_familiarity.py -v
```

Beklenen: FAIL — `ModuleNotFoundError: app.services.generation.familiarity`.

- [ ] **Step 3: Write minimal implementation**

`apps/api/app/services/generation/familiarity.py` oluştur:

```python
"""Tanıdıklık ölçümü: çözülmüş bir parça kullanıcının geçmişinde var mı (V2 spec §5).

Saf: ağ yok, DB yok. LLM'e sorulmuyor — bir parçanın tanıdık olup olmadığı
sunucuda hesaplanır, hem bedava hem modelin kendi beyanından güvenilir
(V1 spec §3.2, `familiar` alanı bu gerekçeyle şemadan çıkarıldı).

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
    eşleştiği için yanlış pozitif riski düşük: aynı adlı başka bir parça ancak
    aynı sanatçıya aitse tanıdık sayılır.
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
                # yazar; parça anahtarı yok.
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
    """Üç anahtarın birleşimi. Sıra ucuzdan pahalıya değil, güvenilirden zayıfa:
    kimlik kesin, ISRC kesin, ad eşleşmesi yaklaşık ve yalnızca birleşimi genişletir.
    """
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
```

- [ ] **Step 4: Run test to verify it passes**

```bash
cd apps/api && uv run pytest tests/test_generation_familiarity.py -v
```

Beklenen: PASS (7 test).

- [ ] **Step 5: `TasteProfile`'ı `KnownSet`'e geçir**

`taste_profile.py` içinde:

```python
from app.services.generation.familiarity import KnownSet, build_known_set
```

`TasteProfile` alanını değiştir:

```python
@dataclass(frozen=True)
class TasteProfile:
    artist_names: list[str]
    tracks: list[tuple[str, str]]
    # Tanıdıklık ölçümü için (spec §5). LLM'e sorulmuyor, sunucuda hesaplanıyor.
    # Kesilmez: bölüm limitleri yalnızca istem bloğunu etkiler.
    known: KnownSet
```

`build_taste_profile` içindeki `known_track_ids` toplama döngüsünü sil (satır
`known_track_ids: set[str] = set()` ve `known_track_ids.add(...)`), dönüşü
değiştir:

```python
    return TasteProfile(
        artist_names=artist_names,
        # Sanatçı adları kesilmiyor: ucuzlar ve profili asıl anlatan onlar.
        tracks=tracks[:max_tracks],
        known=build_known_set(snapshots),
    )
```

- [ ] **Step 6: `llm_pipeline`'ı tanıdık sanatçı ölçümüne geçir**

`llm_pipeline.py` import ekle:

```python
from app.services.generation.familiarity import is_known_artist, is_known_track
```

Öğe kurma döngüsünde seçilen `ProviderTrack`'leri de topla (tanıdıklık `PlaylistItem`
üzerinden ölçülemez: `isrc` ve `artist_provider_ids` orada yok):

```python
    items: list[PlaylistItem] = []
    chosen: list[ProviderTrack] = []
    for provider_track_id in selected_ids:
        track = found.get(provider_track_id)
        if track is None:
            # `get_tracks` eksik anahtar döndürebilir: parça kaldırılmış olabilir.
            continue
        chosen.append(track)
        items.append(
            PlaylistItem(
                ...  # mevcut gövde değişmiyor
            )
        )
```

Sayımı değiştir:

```python
    familiar = sum(1 for t in chosen if is_known_track(t, profile.known))
    familiar_artist = sum(1 for t in chosen if is_known_artist(t, profile.known))
```

`metadata` sözlüğüne ekle:

```python
        "tanidik_sanatci": familiar_artist,
        "tanidik_sanatci_orani": (
            round(familiar_artist / len(items), 3) if items else 0.0
        ),
```

`ProviderTrack` zaten import edilmiş durumda (`app.services.music.models`); değilse
ekle.

- [ ] **Step 7: Beyaz listeye ekle**

`generations.py::_LOGGED_METADATA_KEYS`, Task 1'de eklenen bloğun yanına:

```python
    "tanidik_sanatci",
    "tanidik_sanatci_orani",
```

Task 1 Step 6'daki `test_llm_metadata_keys_are_whitelisted` testinin demetine de
bu iki anahtarı ekle.

- [ ] **Step 8: Etkilenen testleri güncelle**

`tests/test_generation_taste_profile.py` iki yerde `profile.known_track_ids`
kullanıyor (`test_collects_tracks_and_artists`, `test_skips_items_without_metadata`).
İkisini de `profile.known.track_ids` yap:

```python
    assert profile.known.track_ids == frozenset({"t1"})
```

```python
    assert profile.known.track_ids == frozenset({"t9"})
```

`tests/test_generation_llm_pipeline.py` içinde tanıdıklık iddiası varsa aynı
şekilde `profile.known` üzerinden okunur. `tests/test_generations.py:539`'daki
sahte üretici `TasteProfile`'ı yalnızca tip olarak alıyor, değişiklik gerekmez.

Sonra tanıdık sanatçı ölçümü için `test_generation_llm_pipeline.py`'ye test ekle.
Bunun geçmesi için iki yardımcı sanatçı kimliği taşımalı — bugün ikisi de
taşımıyor. `_profile` (satır 71) snapshot metadata'sına `artist_provider_ids`
eklesin; imza ve mevcut çağrılar değişmiyor:

```python
def _profile(known: list[tuple[str, str, str]]):
    """known = [(track_id, ad, sanatçı)] — kullanıcının dinleme geçmişi."""
    items = [
        SnapshotItem(
            rank=i,
            provider_track_id=tid,
            weight=1.0,
            item_metadata={
                "name": name,
                "artist_names": [artist],
                # `sync.py::_track_metadata` bu alanı yazıyor; tanıdık SANATÇI
                # ölçümü buna dayanıyor (spec §5).
                "artist_provider_ids": [f"a-{artist}"],
            },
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
```

`_provider_track` de aynı kimliği üretsin (Task 1'de `album` eklenmişti, üstüne
`artist_provider_ids` geliyor):

```python
def _provider_track(
    tid: str, name: str, artist: str, album: str = "Bir Album"
) -> ProviderTrack:
    return ProviderTrack(
        provider_id=tid,
        name=name,
        artist_names=[artist],
        artist_provider_ids=[f"a-{artist}"],
        album_name=album,
        duration_ms=200_000,
        album_image_url=f"https://i/{tid}",
    )
```

```python
async def test_metadata_counts_familiar_artists() -> None:
    """Tanıdık PARÇA yok ama tanıdık SANATÇI var: bilinen sanatçının bilinmeyen
    şarkısı keşif değil, komşuluk. İkisi ayrı ölçülmezse ayırt edilemez."""
    generator = FakeGenerator([SuggestedTrack(title="Thoroughfare", artist="Ethel Cain")])
    resolver = FakeResolver({("Thoroughfare", "Ethel Cain"): "s2"})
    catalog = FakeCatalog({"s2": _provider_track("s2", "Thoroughfare", "Ethel Cain")})

    result = await run_llm_pipeline(
        generator,
        resolver,
        catalog,
        prompt="p",
        profile=_profile([("t1", "Tempest", "Ethel Cain")]),
    )

    assert result.metadata["tanidik"] == 0
    assert result.metadata["tanidik_sanatci"] == 1
    assert result.metadata["tanidik_sanatci_orani"] == 1.0
```

**Dikkat:** mevcut `test_measures_familiarity_against_history` (varsa) `_profile`
üzerinden tanıdık parça sayıyor; `artist_provider_ids` eklemek onu etkilemez ama
`_provider_track`'e kimlik eklemek `tanidik_sanatci`'yı 0'dan yukarı çekebilir.
Kırılan iddia varsa beklenen değer güncellenir, iddia zayıflatılmaz.

- [ ] **Step 9: Tam kontrol**

```bash
cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright
```

Beklenen: hepsi PASS/temiz.

- [ ] **Step 10: Commit**

```bash
git add apps/api/app/services/generation/familiarity.py apps/api/app/services/generation/taste_profile.py apps/api/app/services/generation/llm_pipeline.py apps/api/app/api/v1/generations.py apps/api/tests/
git commit -m "feat(playlist-llm): tanidiklik olcumu - ISRC/ad eslesmesi ve tanidik sanatci"
```

---

### Task 3: Ölçüm turu A — V1 tabanı

Spec §3, §13. **Kod yok; bu bir ölçüm görevi ve atlanamaz.** Faz 1'in profil/istem
değişikliği bu turdan ÖNCE yapılırsa taban kaybolur ve V2'nin bütün sabitleri
yine tahmin kalır (spec §1: V1 planının Task 8 Step 8'i tam bu yüzden hâlâ
işaretsiz).

**Files:**
- Modify: `docs/superpowers/specs/2026-08-23-llm-playlist-v2-design.md` (§13 tablosu)

- [ ] **Step 1: Ortamı doğrula**

```bash
cd apps/api && uv run python -c "from app.core.config import get_settings; s = get_settings(); print(s.playlist_engine, s.llm_model, bool(s.openai_api_key))"
```

Beklenen: `llm gpt-4.1-mini True`. `False` gelirse `.env`'de `OPENAI_API_KEY` yok
ve LLM yolu sessizce skorlamaya düşer (V1 final inceleme Bulgu 4) — tur geçersiz.

- [ ] **Step 2: API'yi ayağa kaldır ve logu izle**

```bash
pnpm api:dev
```

- [ ] **Step 3: Yedi promptu sırayla koştur**

Mobilden (ya da `POST /api/v1/generations`) sırayla, **aynı hesapla**:

```text
1. Clairo sis temali bir playlist.
2. BCNR gibi ama daha sakin ve sicak.
3. Son zamanlarda dinlediklerime yakin ama cogu yeni olsun.
4. Gece yururken dinlenecek, basta hafif sonlara dogru yogunlasan.
5. Melankolik ama dramatik olmayan bir sey.
6. Hic bilmedigim seyler kesfetmek istiyorum.
7. Genel muzik zevkime gore 25 sarki sec.
```

Rate limit 5 istek/dakika (`_limiter`): 5. istekten sonra bir dakika bekle.

- [ ] **Step 4: Sayıları topla**

Her üretim için logdaki `Üretim tamamlandı: generation_id=... metadata={...}`
satırından şu alanları bir tabloya al: `donen`, `cozulen`, `kisa_kaldi`,
`tanidik`, `tanidik_orani`, `tanidik_sanatci_orani`, `tekil_sanatci`,
`tekil_album`, `uretim_ms`, `cozumleme_ms`, `katalog_ms`.

Ayrıca `llm playlist: model=... süre=...sn` satırından LLM süresini ve token
sayılarını al.

- [ ] **Step 5: Yedi playlist'i dinle ve tek satır not yaz**

Her biri için tek satır: hangi prompt, hitap etti mi, en belirgin kusur. Sayısal
tablo Faz 2'nin sabitlerini kalibre edecek; bu notlar asıl ölçüt (spec §13).

- [ ] **Step 6: Spec §13 tablosunun "V1 taban" kolonunu doldur**

`docs/superpowers/specs/2026-08-23-llm-playlist-v2-design.md` §13'teki tabloda
`V1 taban` kolonundaki `?` işaretlerini yedi turun **medyanıyla** değiştir.
Tablonun altına yedi satırlık dinleme notunu ekle.

- [ ] **Step 7: Commit**

```bash
git add docs/superpowers/specs/2026-08-23-llm-playlist-v2-design.md
git commit -m "docs(playlist-llm): V1 tabani olcum turu sonuclari"
```

---

### Task 4: Bölümlü zevk profili

Spec §4. Bugün `build_taste_profile` altı snapshot'ı düzleştirip zaman aralığı
bilgisini atıyor: modelin elinde "bu sanatçıyı yıllardır dinliyor" ile "bunu bu
hafta keşfetti" arasında hiçbir ayrım yok. Snapshot'lar zaten ayrı geliyor
(`_PROFILE_SNAPSHOTS`), yani bölümleme yeni veri gerektirmiyor.

**Files:**
- Modify: `apps/api/app/services/generation/taste_profile.py`
- Test: `apps/api/tests/test_generation_taste_profile.py`
- Test: `apps/api/tests/test_llm_playlist.py` (istem bloğu iddiası)

**Interfaces:**
- Produces: `TasteProfile(core_artists: list[str], current_artists: list[str], core_tracks: list[tuple[str, str]], recent_tracks: list[tuple[str, str]], known: KnownSet)` —
  `artist_names` ve `tracks` alanları KALKAR. `as_prompt_block() -> str` kalır.
  Sabitler: `MAX_CORE_ARTISTS = 30`, `MAX_CURRENT_ARTISTS = 20`,
  `MAX_CORE_TRACKS = 30`, `MAX_RECENT_TRACKS = 30`. `MAX_PROFILE_TRACKS` kalkar.
- Consumes: `build_known_set` (Task 2)

- [ ] **Step 1: Write the failing test**

`tests/test_generation_taste_profile.py`'yi bölümlü profile göre yeniden yaz.
Mevcut `_item`/`_snapshot` yardımcılarını zaman aralığı alacak şekilde genişlet:

```python
def _tracks_snapshot(items: list[SnapshotItem], time_range: TimeRange) -> Snapshot:
    return Snapshot(
        snapshot_type=SnapshotType.top_tracks,
        time_range=time_range,
        captured_at=datetime.now(UTC),
        items=items,
    )


def _artists_snapshot(names: list[str], time_range: TimeRange) -> Snapshot:
    """`sync.py::_artist_metadata` yalnızca `name`/`genres`/`popularity`/`image_url`
    yazar — `artist_names` YOK."""
    return Snapshot(
        snapshot_type=SnapshotType.top_artists,
        time_range=time_range,
        captured_at=datetime.now(UTC),
        items=[
            SnapshotItem(
                rank=i + 1,
                provider_artist_id=f"a{i + 1}",
                weight=1.0,
                item_metadata={"name": name, "genres": [], "popularity": 50},
            )
            for i, name in enumerate(names)
        ],
    )
```

`from app.services.music.models import TimeRange` import et. Yeni testler:

```python
def test_splits_artists_into_core_and_current() -> None:
    profile = build_taste_profile(
        [
            _artists_snapshot(["Ethel Cain"], TimeRange.long_term),
            _artists_snapshot(["Snail Mail"], TimeRange.short_term),
        ]
    )

    assert profile.core_artists == ["Ethel Cain"]
    assert profile.current_artists == ["Snail Mail"]


def test_current_excludes_artists_already_in_core() -> None:
    """Çekirdekte olan sanatçıyı ikinci kez listelemek token harcar, yeni bilgi
    vermez. CURRENT ROTATION'ın taşıdığı sinyal 'şu ana özgü olan'."""
    profile = build_taste_profile(
        [
            _artists_snapshot(["Ethel Cain"], TimeRange.long_term),
            _artists_snapshot(["Ethel Cain", "Snail Mail"], TimeRange.short_term),
        ]
    )

    assert profile.core_artists == ["Ethel Cain"]
    assert profile.current_artists == ["Snail Mail"]


def test_splits_tracks_into_core_and_recent() -> None:
    core = _tracks_snapshot(
        [_item(1, "t1", "Tempest", "Ethel Cain")], TimeRange.long_term
    )
    recent = _tracks_snapshot(
        [_item(1, "t2", "Pristine", "Snail Mail")], TimeRange.short_term
    )

    profile = build_taste_profile([core, recent])

    assert profile.core_tracks == [("Tempest", "Ethel Cain")]
    assert profile.recent_tracks == [("Pristine", "Snail Mail")]


def test_recently_played_feeds_recent_tracks() -> None:
    played = Snapshot(
        snapshot_type=SnapshotType.recently_played,
        captured_at=datetime.now(UTC),
        items=[_item(1, "t3", "Bobby", "Alex G")],
    )

    profile = build_taste_profile([played])

    assert profile.recent_tracks == [("Bobby", "Alex G")]
    assert profile.core_tracks == []


def test_section_limits_are_independent() -> None:
    core_items = [_item(i, f"c{i}", f"Core {i}", f"Sanatci {i}") for i in range(1, 40)]
    recent_items = [_item(i, f"r{i}", f"Recent {i}", f"Baska {i}") for i in range(1, 40)]

    profile = build_taste_profile(
        [
            _tracks_snapshot(core_items, TimeRange.long_term),
            _tracks_snapshot(recent_items, TimeRange.short_term),
        ]
    )

    assert len(profile.core_tracks) == 30
    assert len(profile.recent_tracks) == 30


def test_known_sets_stay_full_when_sections_truncate() -> None:
    """Spec §4'ün kritik kısıtı: kesme yalnızca istem bloğunu etkiler."""
    items = [_item(i, f"t{i}", f"Sarki {i}", f"Sanatci {i}") for i in range(1, 60)]

    profile = build_taste_profile([_tracks_snapshot(items, TimeRange.long_term)])

    assert len(profile.core_tracks) == 30
    assert len(profile.known.track_ids) == 59


def test_falls_back_to_track_artists_when_no_artist_snapshots() -> None:
    """Taze hesapta `top_artists` senkronu eksik olabilir; sanatçı bölümü boş
    kalırsa profil sanatçısız gider ve model zevki yalnızca 30 parçadan okur."""
    profile = build_taste_profile(
        [_tracks_snapshot([_item(1, "t1", "Tempest", "Ethel Cain")], TimeRange.long_term)]
    )

    assert profile.core_artists == ["Ethel Cain"]


def test_prompt_block_labels_all_four_sections() -> None:
    profile = build_taste_profile(
        [
            _artists_snapshot(["Ethel Cain"], TimeRange.long_term),
            _artists_snapshot(["Snail Mail"], TimeRange.short_term),
            _tracks_snapshot(
                [_item(1, "t1", "Tempest", "Ethel Cain")], TimeRange.long_term
            ),
            _tracks_snapshot(
                [_item(1, "t2", "Pristine", "Snail Mail")], TimeRange.short_term
            ),
        ]
    )

    block = profile.as_prompt_block()

    assert "CEKIRDEK SANATCILAR" in block
    assert "SU ARALIK DINLEDIKLERI" in block
    assert "CEKIRDEK PARCALAR" in block
    assert "SON DINLEDIGI PARCALAR" in block
    assert "Tempest — Ethel Cain" in block


def test_empty_sections_are_omitted_from_prompt_block() -> None:
    """Boş başlık modele 'burada veri yok' değil 'bu boyut önemsiz' diye okunuyor;
    satır da bedava değil."""
    profile = build_taste_profile(
        [_artists_snapshot(["Ethel Cain"], TimeRange.long_term)]
    )

    block = profile.as_prompt_block()

    assert "CEKIRDEK SANATCILAR" in block
    assert "SON DINLEDIGI PARCALAR" not in block
```

Mevcut testlerden `test_collects_tracks_and_artists`,
`test_deduplicates_across_snapshots_keeping_first`,
`test_respects_max_tracks_but_keeps_all_artists`,
`test_prompt_block_lists_artists_then_tracks`,
`test_top_artists_snapshot_contributes_artist_names`,
`test_top_artists_snapshot_dedupes_with_track_snapshots` yeni şemaya taşınır
(yukarıdaki testler bunların yerine geçiyor). `test_skips_items_without_metadata`
kalır, yalnızca `profile.tracks` → `profile.core_tracks` olur ve snapshot'a
`time_range=TimeRange.long_term` eklenir.

- [ ] **Step 2: Run test to verify it fails**

```bash
cd apps/api && uv run pytest tests/test_generation_taste_profile.py -v
```

Beklenen: FAIL — `AttributeError: 'TasteProfile' object has no attribute 'core_artists'`.

- [ ] **Step 3: Write minimal implementation**

`taste_profile.py`'yi yeniden yaz:

```python
"""Dinleme snapshot'larından LLM istemine giden bölümlü zevk profili.

Saf: ağ yok, DB yok. `describe.py` ile aynı ilke — pahalı kısım (LLM çağrısı) ile
ucuz kısım (biçimlendirme, kesme) ayrı test edilebilsin.

Neden bölümlü (V2 spec §4): V1 altı snapshot'ı tek listeye düzleştiriyordu ve zaman
aralığı bilgisi kayboluyordu. Modelin elinde "yıllardır dinliyor" ile "bu hafta
keşfetti" arasında ayrım yoktu. Amaç daha fazla token değil, daha yüksek
sinyal/gürültü oranı: V1 profili 1.539 token, bu profil ~900.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.schemas.listening import Snapshot, SnapshotType
from app.services.generation.familiarity import KnownSet, build_known_set
from app.services.music.models import TimeRange

# Bölüm limitleri (spec §4). Bağımsız: bir bölümün taşması diğerini kısmıyor.
MAX_CORE_ARTISTS = 30
MAX_CURRENT_ARTISTS = 20
MAX_CORE_TRACKS = 30
MAX_RECENT_TRACKS = 30

_CORE_RANGES = (TimeRange.long_term, TimeRange.medium_term)


@dataclass(frozen=True)
class TasteProfile:
    core_artists: list[str]
    current_artists: list[str]
    core_tracks: list[tuple[str, str]]
    recent_tracks: list[tuple[str, str]]
    # Tanıdıklık ölçümü (spec §5). Bölüm limitlerinden ETKİLENMEZ: kesme yalnızca
    # istem bloğunu küçültür, ölçüm tam kümeye bakar.
    known: KnownSet

    def as_prompt_block(self) -> str:
        sections = (
            ("CEKIRDEK SANATCILAR", _lines(self.core_artists)),
            ("SU ARALIK DINLEDIKLERI", _lines(self.current_artists)),
            ("CEKIRDEK PARCALAR", _track_lines(self.core_tracks)),
            ("SON DINLEDIGI PARCALAR", _track_lines(self.recent_tracks)),
        )
        # Boş bölüm atlanıyor: başlık altında hiçbir şey olmaması modele "bu boyut
        # önemsiz" diye okunuyor, satır da bedava değil.
        return "\n\n".join(f"{title}:\n{body}" for title, body in sections if body)


def _lines(names: list[str]) -> str:
    return "\n".join(f"- {name}" for name in names)


def _track_lines(tracks: list[tuple[str, str]]) -> str:
    return "\n".join(f"- {title} — {artist}" for title, artist in tracks)


def build_taste_profile(snapshots: list[Snapshot]) -> TasteProfile:
    """Snapshot'ları dört bölüme ayırır. Girdi sırası korunur: snapshot'lar rank'e
    göre sıralı geldiği için ilk görülen en çok dinlenendir.

    Bölüm eşlemesi (spec §4): `top_artists` long+medium -> çekirdek sanatçılar,
    short -> şu aralık; `top_tracks` long+medium -> çekirdek parçalar, short +
    `recently_played` -> son dinlenenler.
    """
    core_artists: list[str] = []
    current_artists: list[str] = []
    core_tracks: list[tuple[str, str]] = []
    recent_tracks: list[tuple[str, str]] = []
    seen_artists: set[str] = set()
    seen_tracks: set[tuple[str, str]] = set()

    for snapshot in snapshots:
        is_core = snapshot.time_range in _CORE_RANGES

        for item in snapshot.items:
            if snapshot.snapshot_type is SnapshotType.top_artists:
                # `_artist_metadata` yalnızca `name`/`genres`/`popularity`/`image_url`
                # yazar — `artist_names` YOK (V1 Bulgu 2).
                name = item.item_metadata.get("name")
                if not name or name in seen_artists:
                    continue
                seen_artists.add(name)
                bucket = core_artists if is_core else current_artists
                bucket.append(name)
                continue

            title = item.item_metadata.get("name")
            names = item.item_metadata.get("artist_names") or []
            artist = names[0] if names else None
            if not title or not artist:
                # `recently_played` sadeleştirilmiş nesne döndürebiliyor.
                continue
            key = (title, artist)
            if key in seen_tracks:
                continue
            seen_tracks.add(key)
            (core_tracks if is_core else recent_tracks).append(key)

    if not core_artists and not current_artists:
        # Taze hesapta `top_artists` senkronu eksik olabilir. Sanatçı bölümü boş
        # kalırsa model zevki yalnızca parça listesinden okumak zorunda kalır;
        # parçaların sanatçıları sıra korunarak devreye giriyor.
        for _title, artist in core_tracks + recent_tracks:
            if artist not in seen_artists:
                seen_artists.add(artist)
                core_artists.append(artist)

    return TasteProfile(
        core_artists=core_artists[:MAX_CORE_ARTISTS],
        current_artists=current_artists[:MAX_CURRENT_ARTISTS],
        core_tracks=core_tracks[:MAX_CORE_TRACKS],
        recent_tracks=recent_tracks[:MAX_RECENT_TRACKS],
        known=build_known_set(snapshots),
    )
```

`recently_played` snapshot'ının `time_range` alanı `None`, yani `is_core` False
olur ve doğru bölüme (son dinlenenler) düşer — ek dallanma gerekmiyor.

- [ ] **Step 4: Run test to verify it passes**

```bash
cd apps/api && uv run pytest tests/test_generation_taste_profile.py -v
```

Beklenen: PASS.

- [ ] **Step 5: Çağıranları ve kalan testleri onar**

`build_taste_profile` çağrıları: `generations.py:224` (`build_taste_profile(stored)`)
imza değişmediği için dokunulmuyor; `max_tracks` parametresi kalktığı için onu
geçen test çağrıları güncellenir.

`tests/test_llm_playlist.py` ve `tests/test_llm_playlist_openai.py` içindeki
`_profile()` yardımcıları snapshot'a `time_range=TimeRange.long_term` ekler.
`tests/test_llm_playlist.py::test_messages_carry_prompt_and_profile`'ın
`"Ethel Cain" in body` iddiası bölümlü blokta da geçerli kalır.

```bash
cd apps/api && uv run pytest -q
```

Beklenen: hepsi PASS. Kırılan varsa alan adı (`artist_names`/`tracks` →
`core_artists`/`core_tracks`) ya da eksik `time_range` sebebidir.

- [ ] **Step 6: Tam kontrol**

```bash
cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright
```

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/services/generation/taste_profile.py apps/api/tests/
git commit -m "feat(playlist-llm): bolumlu zevk profili - cekirdek/guncel ayrimi"
```

---

### Task 5: Sistem istemi V2

Spec §6. Girdi dokümanı §3, §7 ve §11'in kuralları. Mevcut istem üç şey söylemiyor:
geçmişin tekrar listesi olmadığını, keşfin varsayılan olduğunu, referans sanatçının
estetik çapa olduğunu. Kurallar Türkçe yazılır — tek istemde iki dil karıştırmak
modelin çıktı dilini de oynatıyor.

**Files:**
- Modify: `apps/api/app/services/generation/llm_playlist.py:22-38` (`_SYSTEM`)
- Test: `apps/api/tests/test_llm_playlist.py`

**Interfaces:**
- Consumes: `TasteProfile.as_prompt_block()` (Task 4)
- Produces: değişiklik yok — `build_messages(prompt, profile, *, count) -> list[dict]`
  ve `playlist_json_schema()` aynı kalır. Yalnızca `_SYSTEM` metni değişir.

- [ ] **Step 1: Write the failing test**

`tests/test_llm_playlist.py` sonuna ekle:

```python
def test_system_prompt_states_history_is_context_not_a_repeat_list() -> None:
    """V2'nin birinci kuralı (spec §6). Bu cümle olmadan model profili
    'tekrar edilecek liste' gibi okuyor ve tanıdık oranı kontrolsüz çıkıyor."""
    system = build_messages("p", _profile(), count=OVER_REQUEST)[0]["content"]

    assert "bağlam" in system
    assert "tekrar" in system


def test_system_prompt_defines_reference_artist_as_anchor() -> None:
    """spec §6 kural 3: 'Clairo sis temalı' isteği Clairo şarkılarıyla
    dolmamalı."""
    system = build_messages("p", _profile(), count=OVER_REQUEST)[0]["content"]

    assert "çapa" in system
    assert "zorunda değil" in system


def test_system_prompt_prefers_discovery_by_default() -> None:
    system = build_messages("p", _profile(), count=OVER_REQUEST)[0]["content"]

    assert "keşif" in system
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd apps/api && uv run pytest tests/test_llm_playlist.py -k system_prompt -v
```

Beklenen: FAIL — `assert "bağlam" in system`.

- [ ] **Step 3: Write minimal implementation**

`llm_playlist.py` içindeki `_SYSTEM`'i değiştir:

```python
_SYSTEM = """Sen bir müzik küratörüsün. Kullanıcının dinleme profilini ve bir isteğini
alıp playlist hazırlıyorsun.

Dinleme profilini nasıl kullanacaksın:
- Profil kullanıcının zevkini anlamak için bir BAĞLAMDIR; tekrar edilecek bir parça
  listesi değildir.
- Kullanıcı açıkça bildiği şeyleri istemedikçe keşfi tanıdık parçalara tercih et.
  Tanıdık parçalar listeyi kullanıcıya bağlayan çapalardır, listenin çoğunluğu değil.
- Kullanıcının en çok dinlediği sanatçıları aşırı kullanma.
- "SU ARALIK DINLEDIKLERI" ve "SON DINLEDIGI PARCALAR" bölümleri şu anki ruh hâlini,
  "CEKIRDEK" bölümleri kalıcı zevkini anlatır.

İstekte bir sanatçı ya da sahne referansı geçiyorsa:
- Onu estetik bir ÇAPA olarak al; o sanatçının kendi şarkılarıyla listeyi doldurma.
- Referansla isteğin birleşiminden en anlamlı ses ve duygu niteliklerini çıkar.
- Referans sanatçının listede görünme zorunluluğu yok.

Seçim ölçütleri:
- Tür komşuluğuna göre sanatçı sıralamak yeterli değil; isteğin duygusuna,
  atmosferine ve dokusuna uyan parçaları ara.
- Genel tür eşleşmelerinden ve popülerlikten çok anlamlı estetik bağları tercih et.
- Tek tek makul şarkıların listesini değil, bütün olarak tutarlı bir playlist kur.

Biçim kuralları:
- Tam {count} parça öner.
- Parçalar Spotify'da gerçekten bulunabilecek, var olan kayıtlar olmalı. Emin
  olmadığın bir şey uydurma.
- Parça adını sanatçının yayımladığı haliyle yaz.
- Listeyi bir akış olarak sırala: isteğin duygusuna uygun bir açılış, ortada
  gelişim, sona doğru oturma.
- Yalnızca istenen JSON'u döndür."""
```

- [ ] **Step 4: Run test to verify it passes**

```bash
cd apps/api && uv run pytest tests/test_llm_playlist.py -v && uv run ruff check . && uv run pyright
```

Beklenen: PASS. `test_messages_carry_prompt_and_profile`'ın `str(OVER_REQUEST) in body`
iddiası korunuyor (`{count}` hâlâ istemde).

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/generation/llm_playlist.py apps/api/tests/test_llm_playlist.py
git commit -m "feat(playlist-llm): istem V2 - baglam, kesif ve estetik capa kurallari"
```

---

### Task 6: Ölçüm turu B ve karşılaştırma

Spec §3, §13. Faz 1'in kazancı ölçülmezse Faz 2'nin fan-out kararı yine tahmine
dayanır.

**Files:**
- Modify: `docs/superpowers/specs/2026-08-23-llm-playlist-v2-design.md` (§13 tablosu)

- [ ] **Step 1: Aynı yedi promptu aynı hesapla tekrar koştur**

Task 3 Step 2-4'ün aynısı. Prompt metinleri **birebir aynı** olmalı.

- [ ] **Step 2: Karşılaştırmayı yaz, tuzağı hatırla**

Spec §13 tablosunun `Faz 1` kolonunu doldur. **`cozumleme_ms` turlar arası
kıyaslanamaz**: `catalog_matches` cache'i ilk turda ısındı (spec §3). Gecikme
karşılaştırması yalnızca `uretim_ms` üzerinden yapılır — bu turda profil ~600
token küçüldüğü için `uretim_ms`'in bir miktar DÜŞMESİ beklenir.

Beklentiler ve sapma hâlinde ne yapılacağı:

| Ölçüm | Beklenti | Sapmada |
|---|---|---|
| `tanidik_orani` | düşer | Yükseldiyse istem kuralı tutmuyor; §6 kural 1-2 güçlendirilir |
| `tanidik_sanatci_orani` | az düşer | Değişmediyse normal: sanatçı komşuluğu istenen davranış |
| `uretim_ms` | hafif düşer | Yükseldiyse profil kısalması işe yaramadı, not düşülür |
| `cozulen` | değişmez | Düştüyse istem modeli daha belirsiz parçalara itiyor |
| `tekil_sanatci` | artar | Artmadıysa Faz 2'nin kotaları zorunlu, opsiyonel değil |

- [ ] **Step 3: Yedi playlist'i dinle ve kör karşılaştırma yap**

Task 3 Step 5'in notlarıyla yan yana koy. Prompt başına tek karar: A mı B mi daha
iyi + tek satır sebep (spec §13). `surprise_without_randomness` sebep satırında
aranır.

- [ ] **Step 4: Faz 2 kararını yaz**

Spec §13 tablosunun altına üç satır: (1) Faz 1 tek başına yeterli mi, (2) Faz 2'nin
kotaları için ölçülen `tekil_sanatci`/`tekil_album` tabanı ne, (3) ölçülen çözülme
oranına göre `MIN_RESOLVED_FOR_CURATOR` kaç olmalı (spec §9 bu sayıyı bu tura
bırakıyor).

- [ ] **Step 5: Commit**

```bash
git add docs/superpowers/specs/2026-08-23-llm-playlist-v2-design.md
git commit -m "docs(playlist-llm): Faz 1 olcum turu ve Faz 2 kararlari"
```

---

## Self-Review Notları

**Spec kapsamı.** §3 (Faz 0 ölçüm alanları) → Task 1 + Task 2 + Task 3. §4 (bölümlü
profil, kesme kısıtı) → Task 4. §5 (tanıdıklık, üç anahtar, kimlikle sanatçı) →
Task 2. §6 (istem V2 kuralları, dil) → Task 5. §13 (başarı ölçütü tablosu) →
Task 3 + Task 6.

**Bu planın KAPSAMADIĞI spec bölümleri, bilinçli:** §7 (fan-out), §8 (kotalar ve
gevşeme merdiveni), §9 (kürator), §11 (`llm_v2` bayrağı) ve §6'nın
`playlist_plan`/`familiarity_target` kısmı. Hepsi Faz 2-3'e ait ve **sabitleri
Task 3/Task 6'nın ölçümüne bağlı**: `MIN_RESOLVED_FOR_CURATOR`, kota tavanları ve
familiarity hedefi bugün yazılırsa ölçmeden kalibrasyon olur — spec §1'in tam
olarak eleştirdiği hata. İkinci plan (`2026-08-23-llm-playlist-v2-faz2.md`) Task 6
bittikten sonra yazılır.

**Tip tutarlılığı.** `KnownSet` alan adları Task 2'de tanımlanıp Task 4'te
(`profile.known.track_ids`) ve Task 2 Step 6'da (`profile.known`) aynı adlarla
kullanılıyor. `TasteProfile` Task 2'de `known` alanını kazanıyor, Task 4'te
bölümlere ayrılıyor ve `known` adı korunuyor. `is_known_track`/`is_known_artist`
imzaları `(ProviderTrack, KnownSet) -> bool` olarak tek yerde tanımlı.
`build_taste_profile(snapshots)` imzası Task 4'te `max_tracks` parametresini
kaybediyor; tek üretim çağrısı (`generations.py:224`) bu parametreyi geçmiyor,
yalnızca testler geçiyor ve Task 4 Step 5 onları onarıyor.

**Bilinen zayıflık.** Task 3 ve Task 6 kod değil ölçüm görevi; atlanabilirler ve
atlanırlarsa plan "yeşil" görünür ama V2'nin amacı kaybolur — V1 planının Task 8
Step 8'i tam bu şekilde işaretsiz kaldı. İkisi de spec dosyasına commit üretiyor;
o commit yoksa faz bitmemiştir.
