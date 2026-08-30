# Aylık dinleme raporu — uygulama planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Kullanıcının son dört haftalık dinleme penceresini tek sayfalık bir rapora çevirmek: ilk beş sanatçı ve şarkı, sayılmış etiket dökümü, ve o dökümün üstüne LLM'in yazdığı 3-5 serbest ifade.

**Architecture:** Üç katman. (1) **Deterministik toplama** — anlık görüntüler + etiket sözlükleri → `ReportFacts`; saf fonksiyon, ağ/DB/LLM yok, testlerin ana yükü burada. (2) **LLM katmanı** — modele yalnızca `ReportFacts` gidiyor, dönen her ifade `basis` alanıyla doğrulanıyor, doğrulanamayan ifade atılıyor. (3) **Saklama** — kullanıcı başına tek satır; dinleme penceresi değişmediyse (parmak izi aynıysa) LLM'e **hiç çıkılmıyor**.

**Tech Stack:** FastAPI + SQLAlchemy (async) + Alembic, pydantic şemaları, `gpt-4.1-mini` (mevcut `app/services/llm/openai.py` adaptör deseni), React Native + expo-router + TanStack Query.

**Spec:** `docs/superpowers/specs/2026-08-30-aylik-rapor-design.md` — plan spec'ten argüman kuruyor, ikisi birlikte okunur.

## Global Constraints

- **Pencere Spotify'ın `short_term`'ü** (kayan ~4 hafta). Geçmişe dönük rapor üretilemez ve üretilmeyecek; arşiv yok, aylar arası karşılaştırma yok.
- **Arayüzde "bu ay" değil "son dört hafta"** denir. Kayan pencereye "ay" demek yanlış bir söz vermek olur (spec §10).
- **Sayım birimi sanatçı**: bir sanatçı bir etiketi bir kez sayar, sıra ağırlığı yok.
- **Tür etiketleri ve ruh hâli etiketleri ayrı sayılır, ayrı taşınır.** Karıştırmak `indie rock` ile `melancholic`'i aynı ölçekte yarıştırırdı.
- **Kesme: her listeden en çok geçen 8 etiket, eşitlikte alfabetik.** Sıralama deterministik olmalı — yoksa aynı veriden iki farklı parmak izi çıkar.
- **LLM ifadesinin `basis`i doğrulanır**; `ReportFacts`'te olmayan bir dayanak yazan ifade atılır (tur düşmez, o ifade düşer).
- **LLM istemleri İngilizce** (2026-08-24 kararı, commit `eb0d091`). Spec §4'ün JSON örneğinde alan adı `dayanak` yazıyor; bu planda **`basis`** kullanılıyor — İngilizce istem kararıyla tutarlılık için bilinçli sapma.
- **Etiket metinleri kaynaktaki hâlinde (İngilizce) kalır** — `shoegaze`'in Türkçesi yok. Türkçe kabuk arayüzde.
- **Şarkı kapağı yok** (`top_tracks` öğelerinin `metadata_json`'ı albüm görseli taşımıyor); şarkı satırları metin.
- **Kredi akışına dokunulmuyor**, `Idempotency-Key` kabul edilmiyor, yeni rate limit kovası yok.
- **Mobilde test yok** (proje kararı): elle doğrulama. Saf mantık `src/lib/format.ts`'e.
- **Ekran ve bileşen dosyalarında hex yok** — bütün renkler `src/theme/tokens.ts`'ten. Casing `upperTr` üzerinden (CSS `uppercase` Türkçe "i"yi bozuyor).
- Sağlayıcı sabiti her yerde `PROVIDER = "spotify"`.

## Dosya yapısı

| Dosya | Sorumluluk |
|---|---|
| `apps/api/app/schemas/report.py` | **Yeni.** Rapor pydantic modelleri: `ReportTag`, `ReportArtist`, `ReportTrack`, `ReportPhrase`, `ReportFacts`, `ListeningReport`. Hem `payload_json`'ın hem API cevabının şekli — ikisi aynı olduğu için ayrı dönüşüm katmanı yok. |
| `apps/api/app/services/report/facts.py` | **Yeni.** Saf toplama: normalizasyon, sayım, kesme, ilk beşler, parmak izi. |
| `apps/api/app/services/report/phrases.py` | **Yeni.** LLM katmanının saf tarafı: şema, istem, `basis` doğrulaması. |
| `apps/api/app/services/report/service.py` | **Yeni.** Birleştirici: parmak izi kontrolü → sakla/yeniden üret. Depoları enjekte alıyor, sahte depolarla test ediliyor. |
| `apps/api/app/models/listening.py` | `ListeningReportRow` eklenir (mevcut dinleme tabloları burada). |
| `apps/api/migrations/versions/0014_listening_report.py` | **Yeni.** Tablo migration'ı. |
| `apps/api/app/repositories/protocols.py` | `ArtistMetadataRepository.raw_genres_by_provider_id` + yeni `ListeningReportRepository`. |
| `apps/api/app/repositories/sql.py` / `memory.py` | İki protokolün gerçek ve bellek uygulamaları. |
| `apps/api/app/services/llm/protocols.py` / `openai.py` | `ReportWriter` protokolü + `OpenAIReportWriter`. |
| `apps/api/app/api/dependencies.py` | `ListeningReportRepoDep`, `ReportWriterDep`. |
| `apps/api/app/api/v1/listening.py` | `GET /listening/report`. |
| `apps/mobile/src/app/report.tsx` | **Yeni.** Ekran. |
| `apps/mobile/src/lib/types.ts` / `api.ts` | Rapor tipleri + `listeningReport()`. |
| `apps/mobile/src/app/index.tsx` | Başlık satırına üçüncü ikon. |

---

### Task 1: Toplama katmanı ve parmak izi (saf)

Raporun omurgası. Ağ yok, DB yok, LLM yok — bu yüzden davranışın tamamı birim testiyle sabitlenebiliyor.

**Files:**
- Create: `apps/api/app/schemas/report.py`
- Create: `apps/api/app/services/report/__init__.py` (boş)
- Create: `apps/api/app/services/report/facts.py`
- Test: `apps/api/tests/test_report_facts.py`

**Interfaces:**
- Consumes: `app.schemas.listening.Snapshot`, `SnapshotItem`; `app.services.metadata.models.Tag`
- Produces:
  - `build_report_facts(artists: Snapshot | None, tracks: Snapshot | None, *, genres_by_id: dict[str, list[str]], tags_by_id: dict[str, list[Tag]]) -> ReportFacts`
  - `period_fingerprint(artists: Snapshot | None) -> str`
  - `normalize_tag(raw: str) -> str`
  - Sabitler: `TOP_LIMIT = 5`, `TAG_LIMIT = 8`, `FINGERPRINT_DEPTH = 20`
  - Şemalar: `ReportTag(value, artist_count, sources)`, `ReportArtist(name, image_url, rank)`, `ReportTrack(name, artist_name, rank)`, `ReportPhrase(text, basis)`, `ReportFacts(top_artists, top_tracks, genre_tags, mood_tags)`, `ListeningReport(has_data, facts, phrases, source_captured_at, generated_at)`

- [ ] **Step 1: Şemaları yaz**

`apps/api/app/schemas/report.py`:

```python
"""Aylık dinleme raporunun şekli (spec 2026-08-30).

Bu modeller HEM `listening_reports.payload_json`ın hem de API cevabının şekli.
Ayrı bir depolama tipi YOK: rapor çizime hazır saklanıyor, iki tip arasında
dönüşüm yazmak aynı veriyi iki kez tarif etmek olurdu.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class ReportTag(BaseModel):
    """Sayılmış bir etiket.

    `artist_count` ekranda birebir yazılıyor ("slowcore — 5 sanatçı"); ağırlıklı
    bir skor yazılamazdı, kullanıcının okuyamadığı sayı raporda işe yaramaz.

    `sources` ekranda GÖSTERİLMİYOR: LLM istemine ve teşhise giriyor. Bir
    etiketin Spotify'dan mı Wikidata'dan mı geldiğini bilmek, tür listesi künt
    çıktığında (`pop music` gibi) nedenini söyleyen tek sinyal.
    """

    value: str
    artist_count: int
    sources: list[str] = Field(default_factory=list)


class ReportArtist(BaseModel):
    name: str
    rank: int
    image_url: str | None = None


class ReportTrack(BaseModel):
    """Kapak YOK: `top_tracks` öğelerinin metadata'sı albüm görseli taşımıyor
    (spec §2). Kapak koymak üretim başına ek Spotify çağrısı demekti."""

    name: str
    rank: int
    artist_name: str | None = None


class ReportPhrase(BaseModel):
    """LLM'in yazdığı serbest ifade ve dayandığı etiketler.

    `basis` boş olamaz ve her öğesi `ReportFacts`teki bir etiket olmak zorunda;
    doğrulama `services/report/phrases.py`de. Havada iddia riskini kapatan tek
    mekanizma bu.
    """

    text: str
    basis: list[str]


class ReportFacts(BaseModel):
    top_artists: list[ReportArtist] = Field(default_factory=list)
    top_tracks: list[ReportTrack] = Field(default_factory=list)
    genre_tags: list[ReportTag] = Field(default_factory=list)
    mood_tags: list[ReportTag] = Field(default_factory=list)


class ListeningReport(BaseModel):
    """`has_data=False` HATA DEĞİL: anlık görüntü henüz yok demek.

    Boş bir rapor gövdesi döndürmek "bu ay hiçbir şey dinlemedin" gibi okunurdu;
    bayrak, ekranın o durumu kendi cümlesiyle anlatmasına izin veriyor.
    """

    has_data: bool = False
    facts: ReportFacts = Field(default_factory=ReportFacts)
    phrases: list[ReportPhrase] = Field(default_factory=list)
    source_captured_at: datetime | None = None
    generated_at: datetime | None = None
```

- [ ] **Step 2: Düşen testleri yaz**

`apps/api/tests/test_report_facts.py`:

```python
"""Raporun deterministik omurgası (spec 2026-08-30 §3).

Saf katman: anlık görüntü + etiket sözlükleri girer, `ReportFacts` çıkar.
Buradaki testler raporun DOĞRULUK iddiasının tamamı — LLM katmanı süs, sayım
omurga.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.metadata.models import Tag, TagSource
from app.services.music.models import TimeRange
from app.services.report.facts import (
    FINGERPRINT_DEPTH,
    TAG_LIMIT,
    build_report_facts,
    normalize_tag,
    period_fingerprint,
)


def _artists(*names: str, genres: dict[str, list[str]] | None = None) -> Snapshot:
    """`top_artists/short_term` anlık görüntüsü; sanatçı adı ve türler metadata'da."""
    return Snapshot(
        snapshot_type=SnapshotType.top_artists,
        time_range=TimeRange.short_term,
        captured_at=datetime(2026, 8, 29, 12, 0, tzinfo=UTC),
        items=[
            SnapshotItem(
                rank=index,
                provider_artist_id=f"a{index}",
                weight=1.0,
                item_metadata={
                    "name": name,
                    "image_url": f"https://i/{name}",
                    "genres": (genres or {}).get(name, []),
                },
            )
            for index, name in enumerate(names, start=1)
        ],
    )


def _tracks(*pairs: tuple[str, str]) -> Snapshot:
    return Snapshot(
        snapshot_type=SnapshotType.top_tracks,
        time_range=TimeRange.short_term,
        captured_at=datetime(2026, 8, 29, 12, 0, tzinfo=UTC),
        items=[
            SnapshotItem(
                rank=index,
                provider_track_id=f"t{index}",
                weight=1.0,
                item_metadata={"name": name, "artist_names": [artist]},
            )
            for index, (name, artist) in enumerate(pairs, start=1)
        ],
    )


def _tag(value: str) -> Tag:
    return Tag(value=value, weight=1.0, source=TagSource.llm)


def test_ayni_etiket_iki_kaynaktan_gelse_BIR_kez_sayiliyor() -> None:
    """Sanatçı birimi: Spotify da Wikidata da `shoegaze` diyorsa sanatçı 1 sayılır.

    Bu test olmadan iki kaynaklı sanatçılar sayımı şişirir ve tablodaki sayı
    "kaç sanatçı" değil "kaç kayıt" olurdu."""
    artists = _artists("Duster", genres={"Duster": ["shoegaze"]})
    facts = build_report_facts(
        artists,
        None,
        genres_by_id={"a1": ["Shoegaze"]},
        tags_by_id={},
    )

    assert [(t.value, t.artist_count) for t in facts.genre_tags] == [("shoegaze", 1)]
    assert set(facts.genre_tags[0].sources) == {"spotify", "wikidata"}


def test_iki_sanatci_ayni_etiketi_tasiyorsa_iki_sayiliyor() -> None:
    artists = _artists(
        "Duster", "Bedhead", genres={"Duster": ["slowcore"], "Bedhead": ["slowcore"]}
    )
    facts = build_report_facts(artists, None, genres_by_id={}, tags_by_id={})

    assert facts.genre_tags[0].value == "slowcore"
    assert facts.genre_tags[0].artist_count == 2


def test_music_eki_atiliyor() -> None:
    """Wikidata'nın taksonomi gürültüsü kullanıcı diline ait değil."""
    assert normalize_tag("pop music") == "pop"
    assert normalize_tag("rock music") == "rock"
    assert normalize_tag("  Shoegaze ") == "shoegaze"
    # "music" TEK BAŞINA eki değil kendisidir; boş dizeye indirgenmemeli.
    assert normalize_tag("music") == "music"


def test_tur_ve_ruh_hali_AYRI_listeler() -> None:
    """`indie rock` ile `melancholic` aynı ölçekte yarışmamalı: farklı sorular."""
    artists = _artists("Duster", genres={"Duster": ["slowcore"]})
    facts = build_report_facts(
        artists, None, genres_by_id={}, tags_by_id={"a1": [_tag("melancholic")]}
    )

    assert [t.value for t in facts.genre_tags] == ["slowcore"]
    assert [t.value for t in facts.mood_tags] == ["melancholic"]


def test_etiketler_sayiya_gore_sonra_alfabetik_siralaniyor() -> None:
    """Eşitlikte alfabetik: deterministik olmayan sıra aynı veriden iki farklı
    parmak izi çıkarırdı."""
    artists = _artists(
        "A", "B", "C",
        genres={"A": ["zeta", "alpha"], "B": ["zeta", "alpha"], "C": ["zeta"]},
    )
    facts = build_report_facts(artists, None, genres_by_id={}, tags_by_id={})

    assert [(t.value, t.artist_count) for t in facts.genre_tags] == [
        ("zeta", 3),
        ("alpha", 2),
    ]


def test_etiket_listesi_sekizde_kesiliyor() -> None:
    genres = {f"S{i}": [f"tur{i}"] for i in range(12)}
    artists = _artists(*genres.keys(), genres=genres)
    facts = build_report_facts(artists, None, genres_by_id={}, tags_by_id={})

    assert len(facts.genre_tags) == TAG_LIMIT


def test_ilk_bes_sanatci_ve_sarki() -> None:
    artists = _artists("A", "B", "C", "D", "E", "F")
    tracks = _tracks(("s1", "A"), ("s2", "B"), ("s3", "C"), ("s4", "D"), ("s5", "E"), ("s6", "F"))
    facts = build_report_facts(artists, tracks, genres_by_id={}, tags_by_id={})

    assert [a.name for a in facts.top_artists] == ["A", "B", "C", "D", "E"]
    assert facts.top_artists[0].image_url == "https://i/A"
    assert [t.name for t in facts.top_tracks] == ["s1", "s2", "s3", "s4", "s5"]
    assert facts.top_tracks[0].artist_name == "A"


def test_anlik_goruntu_yoksa_bos_facts() -> None:
    """Çökmüyor: veri yokluğu ayrı bir bayrakla anlatılıyor (`ListeningReport`)."""
    facts = build_report_facts(None, None, genres_by_id={}, tags_by_id={})

    assert facts.top_artists == []
    assert facts.genre_tags == []


def test_parmak_izi_SIRAYA_degil_kumeye_bakiyor() -> None:
    """`short_term` sıralaması her gün oynuyor; sıraya bakan iz her gün yeniden
    üretim tetiklerdi — yani her gün bir LLM çağrısı."""
    once = _artists("A", "B", "C")
    sonra = _artists("C", "A", "B")

    assert period_fingerprint(once) == period_fingerprint(sonra)


def test_sanatci_degisince_iz_degisiyor() -> None:
    assert period_fingerprint(_artists("A", "B")) != period_fingerprint(_artists("A", "C"))


def test_iz_ilk_yirmiye_bakiyor() -> None:
    """Kuyruk gürültüsü izin dışında: 21. sıradaki değişim yeniden üretim
    tetiklememeli."""
    ilk = _artists(*[f"S{i}" for i in range(FINGERPRINT_DEPTH + 5)])
    kuyrugu_degisik = _artists(
        *[f"S{i}" for i in range(FINGERPRINT_DEPTH)],
        *[f"X{i}" for i in range(5)],
    )

    assert period_fingerprint(ilk) == period_fingerprint(kuyrugu_degisik)


def test_veri_yokken_iz_bos_dize() -> None:
    """Boş iz saklanan izle asla eşleşmemeli; `""` bunu açıkça söylüyor."""
    assert period_fingerprint(None) == ""
```

- [ ] **Step 3: Testleri koş, kırmızı olduklarını gör**

Run: `cd apps/api && .venv/Scripts/python.exe -m pytest tests/test_report_facts.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.report'`

- [ ] **Step 4: Toplama katmanını yaz**

`apps/api/app/services/report/facts.py`:

```python
"""Raporun deterministik omurgası (spec 2026-08-30 §3).

Ağ yok, DB yok, LLM yok: anlık görüntüler ve etiket sözlükleri girer,
`ReportFacts` çıkar. Raporun doğruluk iddiasının tamamı bu dosyada — LLM
katmanı bunun üstüne yazıyor, yerine değil.
"""

from __future__ import annotations

import hashlib

from app.schemas.listening import Snapshot
from app.schemas.report import ReportArtist, ReportFacts, ReportTag, ReportTrack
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


def _artist_name(item_metadata: dict) -> str:
    return str(item_metadata.get("name") or "").strip()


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

    def add(bucket: dict[str, set[str]], src: dict[str, set[str]],
            value: str, artist_id: str, source: str) -> None:
        normalized = normalize_tag(value)
        if not normalized:
            return
        bucket.setdefault(normalized, set()).add(artist_id)
        src.setdefault(normalized, set()).add(source)

    for item in (artists.items if artists else []):
        artist_id = item.provider_artist_id
        if not artist_id:
            continue
        for genre in item.item_metadata.get("genres") or []:
            add(genre_ids, genre_sources, str(genre), artist_id, _SPOTIFY)
        for genre in genres_by_id.get(artist_id, []):
            add(genre_ids, genre_sources, genre, artist_id, _WIKIDATA)
        for tag in tags_by_id.get(artist_id, []):
            add(mood_ids, mood_sources, tag.value, artist_id, _LLM)

    top_artists = [
        ReportArtist(
            name=_artist_name(item.item_metadata),
            rank=item.rank,
            image_url=item.item_metadata.get("image_url"),
        )
        for item in (artists.items if artists else [])[:TOP_LIMIT]
    ]

    top_tracks = []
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
        {item.provider_artist_id for item in artists.items[:FINGERPRINT_DEPTH]
         if item.provider_artist_id}
    )
    if not ids:
        return ""
    return hashlib.sha256("|".join(ids).encode()).hexdigest()
```

- [ ] **Step 5: Testleri koş, yeşil olduklarını gör**

Run: `cd apps/api && .venv/Scripts/python.exe -m pytest tests/test_report_facts.py -q`
Expected: PASS (12 test)

- [ ] **Step 6: Lint ve tam takım**

Run: `.venv/Scripts/python.exe -m ruff check app tests --output-format=concise | tail -2 && .venv/Scripts/python.exe -m pytest -q | tail -2`
Expected: yeni lint hatası yok, tam takım yeşil

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/schemas/report.py apps/api/app/services/report apps/api/tests/test_report_facts.py
git commit -m "feat(rapor): deterministik toplama katmani ve parmak izi"
```

---

### Task 2: Wikidata ham türleri için depo metodu

`tags_by_provider_id` yalnızca **eşlenmiş** ontoloji etiketlerini döndürüyor (`grindcore` -> `metal`); spesifik tür adları o yoldan gelmiyor. Rapor için ham türler gerekiyor.

**Files:**
- Modify: `apps/api/app/repositories/protocols.py` (`ArtistMetadataRepository`)
- Modify: `apps/api/app/repositories/sql.py` (`SqlArtistMetadataRepository`, `tags_by_provider_id`'nin hemen altına)
- Modify: `apps/api/app/repositories/memory.py` (`InMemoryArtistMetadataRepository`)
- Test: `apps/api/tests/test_metadata_repositories.py` (mevcut dosyaya ekleme)

**Interfaces:**
- Produces: `ArtistMetadataRepository.raw_genres_by_provider_id(provider: str, provider_artist_ids: list[str]) -> dict[str, list[str]]`

- [ ] **Step 1: Düşen testi yaz**

`apps/api/tests/test_metadata_repositories.py` dosyasının sonuna:

```python
async def test_raw_genres_by_provider_id_esleNMEMIS_turleri_donduruyor() -> None:
    """`tags_by_provider_id` ontoloji etiketini veriyor (`grindcore` -> `metal`);
    rapor spesifik tür adını istiyor, o yalnızca `raw_genres_json`da."""
    repo = InMemoryArtistMetadataRepository()
    await repo.save_identity(
        ArtistRef(provider="spotify", provider_artist_id="a1", name="Duster"),
        ResolvedArtist(mbid="mb-1", name="Duster", confidence=0.9, sources=["wikidata"]),
    )
    await repo.save_metadata(
        ArtistMetadata(
            mbid="mb-1",
            name="Duster",
            tags=[Tag(value="melancholic", weight=1.0, source=TagSource.llm)],
            raw_genres=["slowcore", "indie rock"],
            confidence=0.9,
            sources=["wikidata"],
            mapping_version=1,
        )
    )

    result = await repo.raw_genres_by_provider_id("spotify", ["a1", "yok"])

    assert result == {"a1": ["slowcore", "indie rock"]}


async def test_raw_genres_metadatasi_yazilmamis_idyi_ATLIYOR() -> None:
    """Eksik anahtar "bu sanatçı henüz zenginleştirilmedi" demek; boş liste
    yazmak "türü yok" derdi ve ikisi farklı şeyler."""
    repo = InMemoryArtistMetadataRepository()

    assert await repo.raw_genres_by_provider_id("spotify", ["hic-yok"]) == {}
```

> Not: dosyanın başındaki import bloğunda `ArtistRef`, `ResolvedArtist`, `ArtistMetadata`, `Tag`, `TagSource` zaten var mı diye bak; yoksa `app.services.metadata.models`ten ekle.

- [ ] **Step 2: Testi koş, kırmızı olduğunu gör**

Run: `.venv/Scripts/python.exe -m pytest tests/test_metadata_repositories.py -k raw_genres -q`
Expected: FAIL — `AttributeError: 'InMemoryArtistMetadataRepository' object has no attribute 'raw_genres_by_provider_id'`

- [ ] **Step 3: Protokole ekle**

`apps/api/app/repositories/protocols.py`, `tags_by_provider_id`in hemen altına:

```python
    async def raw_genres_by_provider_id(
        self, provider: str, provider_artist_ids: list[str]
    ) -> dict[str, list[str]]:
        """Sağlayıcı sanatçı id'sinden HAM Wikidata türlerine.

        `tags_by_provider_id` ile aynı join, farklı kolon — `confidence_by_provider_id`
        ile aynı gerekçeyle ayrı metot. Fark anlamsal: o metot EŞLENMİŞ ontoloji
        etiketini veriyor (`grindcore` -> `metal`), bu metot kaynaktaki tür adını.
        Rapor spesifik adı gösteriyor; eşlenmiş etiket ekranda künt kalırdı.

        Metadata'sı yazılmamış id'ler sonuçta yer almaz.
        """
        ...
```

- [ ] **Step 4: Bellek uygulamasını yaz**

`apps/api/app/repositories/memory.py`, `tags_by_provider_id`in altına:

```python
    async def raw_genres_by_provider_id(
        self, provider: str, provider_artist_ids: list[str]
    ) -> dict[str, list[str]]:
        result: dict[str, list[str]] = {}
        for provider_artist_id in provider_artist_ids:
            resolved = self._identities.get((provider, provider_artist_id))
            if resolved is None or resolved.mbid is None:
                continue
            metadata = self._metadata.get(resolved.mbid)
            if metadata is None:
                continue
            result[provider_artist_id] = list(metadata.raw_genres)
        return result
```

- [ ] **Step 5: SQL uygulamasını yaz**

`apps/api/app/repositories/sql.py`, `tags_by_provider_id`in altına:

```python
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
```

- [ ] **Step 6: Testleri koş**

Run: `.venv/Scripts/python.exe -m pytest tests/test_metadata_repositories.py -q && .venv/Scripts/python.exe -m pytest tests/sql -q`
Expected: PASS (SQL testleri gerçek Postgres yoksa atlanır — `skipped` normal)

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/repositories apps/api/tests/test_metadata_repositories.py
git commit -m "feat(rapor): raw_genres_by_provider_id depo metodu"
```

---

### Task 3: `listening_reports` tablosu ve deposu

**Files:**
- Modify: `apps/api/app/models/listening.py` (`ListeningReportRow`)
- Create: `apps/api/migrations/versions/0014_listening_report.py`
- Modify: `apps/api/app/repositories/protocols.py` (`ListeningReportRepository`)
- Modify: `apps/api/app/repositories/sql.py`, `apps/api/app/repositories/memory.py`
- Modify: `apps/api/app/api/dependencies.py`
- Test: `apps/api/tests/test_report_repository.py` (yeni)

**Interfaces:**
- Consumes: `app.schemas.report.ListeningReport` (Task 1)
- Produces:
  - `StoredReport` dataclass: `fingerprint: str`, `report: ListeningReport`
  - `ListeningReportRepository.get(user_id: str) -> StoredReport | None`
  - `ListeningReportRepository.save(user_id: str, fingerprint: str, report: ListeningReport) -> None`
  - `ListeningReportRepoDep`

- [ ] **Step 1: Düşen testi yaz**

`apps/api/tests/test_report_repository.py`:

```python
"""Rapor deposu: kullanıcı başına TEK satır (spec §5).

Geçmiş rapor tutulmuyor — kayan pencerenin doğrudan sonucu (§1). İkinci bir
`save` üzerine yazmalı; yeni satır eklemek sessizce bir arşiv kurardı.
"""

from __future__ import annotations

from app.repositories.memory import InMemoryListeningReportRepository
from app.schemas.report import ListeningReport, ReportFacts, ReportTag

# `asyncio_mode = "auto"` (pyproject.toml): async testler işaretsiz koşuyor.


def _report(tag: str) -> ListeningReport:
    return ListeningReport(
        has_data=True,
        facts=ReportFacts(genre_tags=[ReportTag(value=tag, artist_count=3, sources=["spotify"])]),
    )


async def test_kayit_yoksa_none() -> None:
    repo = InMemoryListeningReportRepository()

    assert await repo.get("u1") is None


async def test_yazilan_rapor_iziyle_birlikte_okunuyor() -> None:
    repo = InMemoryListeningReportRepository()
    await repo.save("u1", "iz-1", _report("slowcore"))

    stored = await repo.get("u1")

    assert stored is not None
    assert stored.fingerprint == "iz-1"
    assert stored.report.facts.genre_tags[0].value == "slowcore"


async def test_ikinci_kayit_UZERINE_yaziyor() -> None:
    repo = InMemoryListeningReportRepository()
    await repo.save("u1", "iz-1", _report("slowcore"))
    await repo.save("u1", "iz-2", _report("shoegaze"))

    stored = await repo.get("u1")

    assert stored is not None
    assert stored.fingerprint == "iz-2"
    assert stored.report.facts.genre_tags[0].value == "shoegaze"


async def test_kullanicilar_birbirinin_raporunu_gormuyor() -> None:
    repo = InMemoryListeningReportRepository()
    await repo.save("u1", "iz-1", _report("slowcore"))

    assert await repo.get("u2") is None
```

> `InMemoryListeningReportRepository`, `memory.py`de `InMemoryCreditRepository`in yanına gelir; `StoredReport` ve `ListeningReport` importları dosyanın başına eklenir.

- [ ] **Step 2: Testi koş, kırmızı olduğunu gör**

Run: `.venv/Scripts/python.exe -m pytest tests/test_report_repository.py -q`
Expected: FAIL — `ImportError: cannot import name 'InMemoryListeningReportRepository'`

- [ ] **Step 3: ORM satırını yaz**

`apps/api/app/models/listening.py` sonuna:

```python
class ListeningReportRow(Base):
    """Aylık dinleme raporu — kullanıcı başına TEK satır (spec 2026-08-30 §5).

    `user_id` birincil anahtar: geçmiş rapor tutulmuyor. Bu, kayan pencere
    kararının (§1) doğrudan sonucu — arşiv olmayan bir veriden "Temmuz raporu"
    üretilemez, dolayısıyla satır biriktirmenin anlamı yok.

    `payload_json` çizime hazır raporun kendisi (`schemas/report.ListeningReport`).
    Olguları kolonlara açmak, ekran her değiştiğinde migration gerektirirdi ve
    bu veri sorgulanmıyor: tek okuyucusu aynı kullanıcının ekranı.
    """

    __tablename__ = "listening_reports"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    period_fingerprint: Mapped[str] = mapped_column(Text, nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    source_captured_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
```

> Dosyanın başındaki importlara bak: `JSONB`, `Text`, `DateTime`, `ForeignKey`, `text` zaten var mı? Yoksa ekle.

- [ ] **Step 4: Migration'ı yaz**

`apps/api/migrations/versions/0014_listening_report.py`:

```python
"""listening report

Revision ID: 0014
Revises: 0013
Create Date: 2026-08-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0014'
down_revision: str | None = '0013'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'listening_reports',
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('period_fingerprint', sa.Text(), nullable=False),
        sa.Column('payload_json', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('source_captured_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            'generated_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ['user_id'], ['users.id'],
            name=op.f('fk_listening_reports_user_id_users'),
            ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('user_id', name=op.f('pk_listening_reports')),
    )


def downgrade() -> None:
    op.drop_table('listening_reports')
```

- [ ] **Step 5: Protokolü ve iki uygulamayı yaz**

`apps/api/app/repositories/protocols.py`:

```python
@dataclass(frozen=True)
class StoredReport:
    """Saklanan rapor ve dayandığı pencerenin izi.

    İz raporun İÇİNDE değil YANINDA: `ListeningReport` kullanıcıya giden gövde
    ve iz onun bir parçası değil — istemcinin görmesi gereken bir şey değil,
    sunucunun yeniden üretim kararı.
    """

    fingerprint: str
    report: ListeningReport


class ListeningReportRepository(Protocol):
    async def get(self, user_id: str) -> StoredReport | None:
        """Kullanıcının saklanan raporu; hiç üretilmediyse None."""
        ...

    async def save(self, user_id: str, fingerprint: str, report: ListeningReport) -> None:
        """Raporu YAZAR ya da ÜZERİNE yazar — kullanıcı başına tek satır (§5)."""
        ...
```

`memory.py`:

```python
class InMemoryListeningReportRepository:
    def __init__(self) -> None:
        self._rows: dict[str, StoredReport] = {}

    async def get(self, user_id: str) -> StoredReport | None:
        return self._rows.get(user_id)

    async def save(self, user_id: str, fingerprint: str, report: ListeningReport) -> None:
        self._rows[user_id] = StoredReport(fingerprint=fingerprint, report=report)
```

`sql.py`:

```python
class SqlListeningReportRepository:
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
        # istek ikinci satırı yazmaya çalışıp PK ihlaliyle düşerdi.
        statement = pg_insert(ListeningReportRow).values(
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
```

> `pg_insert` importu dosyada zaten var (`sql.py` başka upsert'lerde kullanıyor); yoksa `from sqlalchemy.dialects.postgresql import insert as pg_insert`.

- [ ] **Step 6: DI bağını kur**

`apps/api/app/api/dependencies.py`, `get_feedback_repository` desenini birebir izleyerek:

```python
_memory_reports = InMemoryListeningReportRepository()


async def get_listening_report_repository(
    settings: SettingsDep,
) -> AsyncIterator[ListeningReportRepository]:
    if not settings.has_database:
        yield _memory_reports
        return
    maker = get_sessionmaker()
    assert maker is not None
    async with maker() as session:
        yield SqlListeningReportRepository(session)


ListeningReportRepoDep = Annotated[
    ListeningReportRepository, Depends(get_listening_report_repository)
]
```

- [ ] **Step 7: Testleri ve migration'ı doğrula**

Run: `.venv/Scripts/python.exe -m pytest tests/test_report_repository.py -q && .venv/Scripts/python.exe -m alembic upgrade head`
Expected: testler PASS; `alembic` DATABASE_URL varsa `0014`e çıkar, yoksa açıkça hata verir (o durumda migration'ı elle gözden geçir, atlama)

- [ ] **Step 8: Commit**

```bash
git add apps/api/app/models/listening.py apps/api/migrations/versions/0014_listening_report.py apps/api/app/repositories apps/api/app/api/dependencies.py apps/api/tests/test_report_repository.py
git commit -m "feat(rapor): listening_reports tablosu ve deposu"
```

---

### Task 4: LLM katmanı — ifadeler ve dayanak doğrulaması

**Files:**
- Create: `apps/api/app/services/report/phrases.py`
- Modify: `apps/api/app/services/llm/protocols.py` (`ReportWriter`)
- Modify: `apps/api/app/services/llm/openai.py` (`OpenAIReportWriter`, `REPORT_TIMEOUT_SECONDS`)
- Modify: `apps/api/app/api/dependencies.py` (`get_report_writer`, `ReportWriterDep`)
- Test: `apps/api/tests/test_report_phrases.py`

**Interfaces:**
- Consumes: `ReportFacts`, `ReportPhrase` (Task 1)
- Produces:
  - `report_json_schema() -> dict`
  - `build_report_messages(facts: ReportFacts) -> list[dict]`
  - `to_phrases(raw: object, *, allowed: set[str]) -> list[ReportPhrase]`
  - `allowed_basis(facts: ReportFacts) -> set[str]`
  - `ReportWriter.write(facts: ReportFacts) -> ReportResult` (`ReportResult(phrases, usage)`)

- [ ] **Step 1: Düşen testleri yaz**

`apps/api/tests/test_report_phrases.py`:

```python
"""Raporun LLM katmanı (spec §4).

Test edilen şey ifadelerin GÜZELLİĞİ değil (o hakem göz), dayanağın
doğrulanması: modelin uydurduğu bir etikete yaslanan ifade rapora giremez.
Motorun en pahalı dersi buydu — model doğrulanamayan bir şey söylediğinde
kimse fark etmiyor.
"""

from __future__ import annotations

from app.schemas.report import ReportFacts, ReportTag
from app.services.report.phrases import (
    allowed_basis,
    build_report_messages,
    report_json_schema,
    to_phrases,
)


def _facts() -> ReportFacts:
    return ReportFacts(
        genre_tags=[ReportTag(value="slowcore", artist_count=5, sources=["spotify"])],
        mood_tags=[ReportTag(value="melancholic", artist_count=11, sources=["llm"])],
    )


def test_dayanagi_gecerli_ifade_duruyor() -> None:
    phrases = to_phrases(
        {"phrases": [{"text": "twin peaks", "basis": ["slowcore", "melancholic"]}]},
        allowed=allowed_basis(_facts()),
    )

    assert [p.text for p in phrases] == ["twin peaks"]


def test_UYDURULMUS_dayanak_tasiyan_ifade_ATILIYOR() -> None:
    """Tur düşmüyor, o ifade düşüyor: sayılmış kısım tek başına ayakta."""
    phrases = to_phrases(
        {
            "phrases": [
                {"text": "alone walk", "basis": ["slowcore"]},
                {"text": "stadium rock", "basis": ["arena anthems"]},
            ]
        },
        allowed=allowed_basis(_facts()),
    )

    assert [p.text for p in phrases] == ["alone walk"]


def test_dayanagi_bos_ifade_atiliyor() -> None:
    """Dayanaksız ifade tam olarak engellenmek istenen şey: havada iddia."""
    phrases = to_phrases(
        {"phrases": [{"text": "her sey", "basis": []}]}, allowed=allowed_basis(_facts())
    )

    assert phrases == []


def test_hepsi_atilirsa_bos_liste() -> None:
    """Rapor ifadesiz üretilebilir; LLM süs değil ama zorunlu da değil."""
    phrases = to_phrases(
        {"phrases": [{"text": "x", "basis": ["yok"]}]}, allowed=allowed_basis(_facts())
    )

    assert phrases == []


def test_bozuk_yanit_tur_dusurmuyor() -> None:
    for raw in ({}, {"phrases": "hayir"}, [], None, {"phrases": [{"text": ""}]}):
        assert to_phrases(raw, allowed=allowed_basis(_facts())) == []


def test_istem_yalnizca_SAYILMIS_olgulari_tasiyor() -> None:
    """Ham dinleme geçmişi, kullanıcı kimliği ve sayılmamış hiçbir alan gitmiyor."""
    messages = build_report_messages(_facts())
    birlesik = "\n".join(m["content"] for m in messages)

    assert "slowcore" in birlesik
    assert "melancholic" in birlesik
    assert "user_id" not in birlesik


def test_sema_basisi_ZORUNLU_kiliyor() -> None:
    schema = report_json_schema()
    item = schema["schema"]["properties"]["phrases"]["items"]

    assert set(item["required"]) == {"text", "basis"}
```

- [ ] **Step 2: Testleri koş, kırmızı olduklarını gör**

Run: `.venv/Scripts/python.exe -m pytest tests/test_report_phrases.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.report.phrases'`

- [ ] **Step 3: Saf katmanı yaz**

`apps/api/app/services/report/phrases.py`:

```python
"""Raporun LLM katmanı (spec 2026-08-30 §4).

Saf: ağ yok. Adaptör `services/llm/openai.py`de, hattın geri kalanıyla aynı
ayrım.

**Modele giden tek şey `ReportFacts`**: ilk beş sanatçı, ilk beş şarkı ve
sayılmış iki etiket listesi. Ham dinleme geçmişi ve kullanıcı kimliği gitmiyor.

**`basis` doğrulaması bu dosyanın var oluş sebebi.** Kullanıcının örneğindeki
`twin peaks` ve `alone walk` hiçbir yerde yazmıyor — uydurulacak. Uydurmanın
serbest olduğu yerde tek koruma, ifadenin sayılmış bir olguya BAĞLI olmasını
şart koşmak. Dayanağı doğrulanamayan ifade atılıyor; tur düşmüyor, çünkü
sayılmış kısım tek başına ayakta duruyor.
"""

from __future__ import annotations

from app.schemas.report import ReportFacts, ReportPhrase

_SYSTEM = """You write a few short free-form phrases that name what someone's
listening looked like over the last four weeks.

You are given counted facts: their top artists, top tracks, and two counted tag
lists (genres and moods). Everything you write must rest on those facts.

Write 3-5 phrases. A phrase is short — two or three words, lowercase, the way
someone would describe a mood to a friend: `twin peaks`, `alone walk`,
`late shift`. Not a sentence, not a genre name repeated back, not a compliment.

For every phrase, return `basis`: the tags it rests on. Each entry MUST be one
of the tags you were given, copied exactly. A phrase whose basis is not in the
list is discarded, so do not invent tags to justify a phrase you like.

Do not describe the person. Do not guess where they live, what they do, how
they feel about anything outside the music. You are naming the shape of a
listening period, not diagnosing a listener.

Return only the requested JSON."""


def allowed_basis(facts: ReportFacts) -> set[str]:
    """`basis`te kabul edilen değerler: sayılmış etiketlerin hepsi."""
    return {tag.value for tag in facts.genre_tags} | {tag.value for tag in facts.mood_tags}


def report_json_schema() -> dict:
    return {
        "name": "listening_report_phrases",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["phrases"],
            "properties": {
                "phrases": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        # `basis` ZORUNLU: opsiyonel olsaydı model onu atlayarak
                        # doğrulamadan kaçabilirdi ve dayanak kuralı yalnızca bir
                        # temenni olurdu.
                        "required": ["text", "basis"],
                        "properties": {
                            "text": {"type": "string"},
                            "basis": {"type": "array", "items": {"type": "string"}},
                        },
                    },
                },
            },
        },
    }


def build_report_messages(facts: ReportFacts) -> list[dict]:
    def tag_lines(tags: list) -> str:
        return "\n".join(f"- {t.value} ({t.artist_count} artists)" for t in tags) or "- (none)"

    artists = ", ".join(a.name for a in facts.top_artists) or "(none)"
    tracks = "\n".join(f"- {t.name} — {t.artist_name or '?'}" for t in facts.top_tracks)
    return [
        {"role": "system", "content": _SYSTEM},
        {
            "role": "user",
            "content": (
                f"Top artists: {artists}\n\n"
                f"Top tracks:\n{tracks or '- (none)'}\n\n"
                f"Genre tags (counted by artist):\n{tag_lines(facts.genre_tags)}\n\n"
                f"Mood tags (counted by artist):\n{tag_lines(facts.mood_tags)}"
            ),
        },
    ]


def to_phrases(raw: object, *, allowed: set[str]) -> list[ReportPhrase]:
    """Yanıtı doğrular. Kurallar sessizce uygulanıyor, tur düşmüyor.

    - `text` boşsa ifade yok sayılır.
    - `basis` boş olamaz: dayanaksız ifade tam olarak engellenmek istenen şey.
    - `basis`in HER öğesi verilen etiketlerden biri olmalı. Bir tanesi bile
      uydurulmuşsa ifade atılır — "çoğu doğruysa geçer" kuralı, uydurmayı
      doğruların arasına saklamayı ödüllendirirdi.
    """
    entries = raw.get("phrases") if isinstance(raw, dict) else None
    if not isinstance(entries, list):
        return []

    phrases: list[ReportPhrase] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        text = str(entry.get("text") or "").strip()
        basis_raw = entry.get("basis")
        if not text or not isinstance(basis_raw, list) or not basis_raw:
            continue
        basis = [str(b).strip() for b in basis_raw]
        if not all(b in allowed for b in basis):
            continue
        phrases.append(ReportPhrase(text=text, basis=basis))
    return phrases
```

- [ ] **Step 4: Testleri koş, yeşil olduklarını gör**

Run: `.venv/Scripts/python.exe -m pytest tests/test_report_phrases.py -q`
Expected: PASS (7 test)

- [ ] **Step 5: Protokolü, adaptörü ve DI'yı yaz**

`apps/api/app/services/llm/protocols.py`:

```python
class ReportWriter(Protocol):
    async def write(self, facts: ReportFacts) -> ReportResult:
        """Sayılmış olgulardan 3-5 serbest ifade (spec 2026-08-30 §4).

        `PlaylistCurator`/`SelectionAuditor` ile aynı hata politikası: yükseltmez,
        BOŞ sonuç döner. Rapor ifadesiz de üretiliyor — sayılmış kısım tek başına
        ayakta duruyor, LLM bir kalite katmanı.
        """
        ...
```

`ReportResult` dataclass'ı `services/report/phrases.py`de tanımlanır:

```python
@dataclass(frozen=True)
class ReportResult:
    phrases: list[ReportPhrase] = field(default_factory=list)
    usage: LlmUsage = LlmUsage()
```

`apps/api/app/services/llm/openai.py` sonuna — `OpenAIAuditor` desenini birebir izle (aynı `_post_with_single_retry`, aynı `except` demeti, aynı log satırı biçimi):

```python
# Rapor yazımı: girdi küçük (iki etiket listesi + on satır), çıktı 3-5 kısa ifade.
# Kullanıcı ekranda bekliyor ama bu bir playlist üretimi değil; 20 sn ölçülen
# yükün kat kat üstünde ve beklemeyi uzatmıyor.
REPORT_TIMEOUT_SECONDS = 20.0


class OpenAIReportWriter:
    """Aylık raporun ifadeleri (spec 2026-08-30).

    `OpenAICurator`/`OpenAIAuditor` ile aynı hata politikası: yükseltmez, boş
    sonuç döner ve rapor ifadesiz kaydedilir.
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

    async def write(self, facts: ReportFacts) -> ReportResult:
        if not facts.genre_tags and not facts.mood_tags:
            # Dayanacak etiket yok: doğrulama zaten her ifadeyi atardı, çağrı
            # boşa para olurdu.
            return ReportResult()
        started = time.monotonic()
        body = {
            "model": self._model,
            "messages": build_report_messages(facts),
            "response_format": {
                "type": "json_schema",
                "json_schema": report_json_schema(),
            },
        }
        try:
            payload = await _post_with_single_retry(
                lambda: _build_client(
                    self._api_key, self._prefer_ipv4, self._transport, REPORT_TIMEOUT_SECONDS
                ),
                body,
            )
            raw = json.loads(payload["choices"][0]["message"]["content"])
        except (
            httpx.HTTPError,
            KeyError,
            IndexError,
            TypeError,
            json.JSONDecodeError,
        ) as exc:
            logger.warning(
                "Rapor ifadeleri alınamadı, rapor ifadesiz üretiliyor: %s (%.1f sn)",
                type(exc).__name__,
                time.monotonic() - started,
            )
            return ReportResult()

        phrases = to_phrases(raw, allowed=allowed_basis(facts))
        logger.info(
            "llm rapor: model=%s ifade=%d süre=%.1fsn",
            self._model,
            len(phrases),
            time.monotonic() - started,
        )
        return ReportResult(phrases=phrases, usage=usage_from_payload(payload))
```

`dependencies.py` — `get_selection_auditor` desenini izle:

```python
def get_report_writer(settings: SettingsDep) -> ReportWriter | None:
    """Anahtar yoksa None — rapor ifadesiz üretilir (kalite katmanı)."""
    if not settings.openai_api_key:
        return None
    return OpenAIReportWriter(
        settings.openai_api_key,
        settings.llm_model or DEFAULT_LLM_MODEL,
        prefer_ipv4=settings.prefer_ipv4_egress,
    )


ReportWriterDep = Annotated[ReportWriter | None, Depends(get_report_writer)]
```

- [ ] **Step 6: Lint ve tam takım**

Run: `.venv/Scripts/python.exe -m ruff check app tests --output-format=concise | tail -2 && .venv/Scripts/python.exe -m pytest -q | tail -2`
Expected: yeni lint hatası yok, tam takım yeşil

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/services/report/phrases.py apps/api/app/services/llm apps/api/app/api/dependencies.py apps/api/tests/test_report_phrases.py
git commit -m "feat(rapor): llm ifadeleri ve dayanak dogrulamasi"
```

---

### Task 5: Rapor servisi — parmak izi kararı

Raporun "ne zaman yeniden üretilir" kararı. Bu görevin testleri, **saklanan iz aynıysa LLM'e HİÇ çıkılmadığını** kanıtlıyor — o kanıt olmadan rapor her açılışta para yakabilir.

**Files:**
- Create: `apps/api/app/services/report/service.py`
- Test: `apps/api/tests/test_report_service.py`

**Interfaces:**
- Consumes: `build_report_facts`, `period_fingerprint` (Task 1); `raw_genres_by_provider_id`, `tags_by_provider_id` (Task 2); `ListeningReportRepository`, `StoredReport` (Task 3); `ReportWriter` (Task 4)
- Produces: `build_report(*, user_id, snapshots, artists_repo, reports, writer) -> ListeningReport`

- [ ] **Step 1: Düşen testleri yaz**

`apps/api/tests/test_report_service.py`:

```python
"""Rapor servisi: parmak izi kararı (spec §5).

Buradaki en önemli test `test_iz_ayniysa_llme_HIC_cikilmiyor`. O test olmadan
rapor her açılışta bir LLM çağrısı yapabilir ve kimse fark etmez — sayaç
tutmayan bir maliyet, tam olarak bu projenin reddettiği sessiz gevşeme.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.repositories.memory import (
    InMemoryArtistMetadataRepository,
    InMemoryListeningReportRepository,
    InMemoryListeningSnapshotRepository,
)
from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.schemas.report import ReportFacts, ReportPhrase
from app.services.music.models import TimeRange
from app.services.report.phrases import ReportResult
from app.services.report.service import build_report

PROVIDER = "spotify"


class FakeWriter:
    """Çağrı SAYAN sahte yazar: "LLM'e çıkılmadı" iddiası ancak sayaçla test edilir."""

    def __init__(self, phrases: list[str] | None = None) -> None:
        self._phrases = phrases or ["twin peaks"]
        self.calls = 0

    async def write(self, facts: ReportFacts) -> ReportResult:
        self.calls += 1
        allowed = [t.value for t in facts.genre_tags] or ["slowcore"]
        return ReportResult(
            phrases=[ReportPhrase(text=p, basis=[allowed[0]]) for p in self._phrases]
        )


def _snapshot(*names: str, captured: datetime | None = None) -> Snapshot:
    return Snapshot(
        snapshot_type=SnapshotType.top_artists,
        time_range=TimeRange.short_term,
        captured_at=captured or datetime(2026, 8, 29, 12, 0, tzinfo=UTC),
        items=[
            SnapshotItem(
                rank=i,
                provider_artist_id=f"a{i}",
                weight=1.0,
                item_metadata={"name": name, "genres": ["slowcore"]},
            )
            for i, name in enumerate(names, start=1)
        ],
    )


async def _setup(*names: str):
    snapshots = InMemoryListeningSnapshotRepository()
    await snapshots.replace("u1", PROVIDER, [_snapshot(*names)])
    return snapshots, InMemoryArtistMetadataRepository(), InMemoryListeningReportRepository()


async def test_ilk_istekte_rapor_uretiliyor_ve_saklaniyor() -> None:
    snapshots, artists, reports = await _setup("Duster", "Bedhead")
    writer = FakeWriter()

    report = await build_report(
        user_id="u1", snapshots=snapshots, artists_repo=artists, reports=reports, writer=writer
    )

    assert report.has_data is True
    assert [p.text for p in report.phrases] == ["twin peaks"]
    assert writer.calls == 1
    assert await reports.get("u1") is not None


async def test_iz_ayniysa_llme_HIC_cikilmiyor() -> None:
    """Saklanan rapor aynen dönüyor: pencere değişmediyse yeni bir rapor yok."""
    snapshots, artists, reports = await _setup("Duster", "Bedhead")
    writer = FakeWriter()

    first = await build_report(
        user_id="u1", snapshots=snapshots, artists_repo=artists, reports=reports, writer=writer
    )
    second = await build_report(
        user_id="u1", snapshots=snapshots, artists_repo=artists, reports=reports, writer=writer
    )

    assert writer.calls == 1
    assert second.phrases == first.phrases


async def test_dinleme_degisince_yeniden_uretiliyor() -> None:
    snapshots, artists, reports = await _setup("Duster", "Bedhead")
    writer = FakeWriter()
    await build_report(
        user_id="u1", snapshots=snapshots, artists_repo=artists, reports=reports, writer=writer
    )

    await snapshots.replace("u1", PROVIDER, [_snapshot("Duster", "Grouper", "Alvvays")])
    await build_report(
        user_id="u1", snapshots=snapshots, artists_repo=artists, reports=reports, writer=writer
    )

    assert writer.calls == 2


async def test_anlik_goruntu_yoksa_veri_yok_bayragi() -> None:
    """Hata DEĞİL: boş rapor "bu ay hiçbir şey dinlemedin" gibi okunurdu."""
    writer = FakeWriter()

    report = await build_report(
        user_id="u1",
        snapshots=InMemoryListeningSnapshotRepository(),
        artists_repo=InMemoryArtistMetadataRepository(),
        reports=InMemoryListeningReportRepository(),
        writer=writer,
    )

    assert report.has_data is False
    assert writer.calls == 0


async def test_yazar_yokken_rapor_IFADESIZ_uretiliyor() -> None:
    """Anahtarsız kurulum: sayılmış kısım tek başına ayakta."""
    snapshots, artists, reports = await _setup("Duster")

    report = await build_report(
        user_id="u1", snapshots=snapshots, artists_repo=artists, reports=reports, writer=None
    )

    assert report.has_data is True
    assert report.phrases == []
    assert report.facts.genre_tags[0].value == "slowcore"


async def test_kaynak_zamani_raporda_duruyor() -> None:
    """Kullanıcı raporun ne zamanki veriye dayandığını görebilmeli."""
    captured = datetime(2026, 8, 25, 9, 30, tzinfo=UTC)
    snapshots = InMemoryListeningSnapshotRepository()
    await snapshots.replace("u1", PROVIDER, [_snapshot("Duster", captured=captured)])

    report = await build_report(
        user_id="u1",
        snapshots=snapshots,
        artists_repo=InMemoryArtistMetadataRepository(),
        reports=InMemoryListeningReportRepository(),
        writer=FakeWriter(),
    )

    assert report.source_captured_at == captured
```

> `InMemoryListeningSnapshotRepository`in yazma metodu `replace(user_id, provider, snapshots: list[Snapshot])` — tekil `save` yok, anahtar `(user_id, provider, snapshot_type, time_range)`. Test bu yüzden listeyle çağırıyor.

- [ ] **Step 2: Testleri koş, kırmızı olduklarını gör**

Run: `.venv/Scripts/python.exe -m pytest tests/test_report_service.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.report.service'`

- [ ] **Step 3: Servisi yaz**

`apps/api/app/services/report/service.py`:

```python
"""Raporu kuran birleştirici (spec 2026-08-30 §5).

Tek karar veriyor: **yeniden üretilecek mi.** Saklanan raporun izi hesaplanan
izle aynıysa saklanan rapor aynen dönüyor ve LLM'e HİÇ çıkılmıyor. Bu, raporun
maliyet modelinin tamamı — ekran her açıldığında üretmek, hiçbir şey değişmemiş
olsa bile kullanıcı başına günde birkaç çağrı demekti.

Depolar enjekte ediliyor: servis ağ ve DB bilmiyor, sahte depolarla test
ediliyor.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.repositories.protocols import (
    ArtistMetadataRepository,
    ListeningReportRepository,
    ListeningSnapshotRepository,
)
from app.schemas.listening import SnapshotType
from app.schemas.report import ListeningReport
from app.services.llm.protocols import ReportWriter
from app.services.music.models import TimeRange
from app.services.report.facts import build_report_facts, period_fingerprint

PROVIDER = "spotify"

# Raporun penceresi: Spotify'ın kayan ~4 haftası (spec §1). Arşiv tutulmadığı
# sürece "Temmuz raporu" diye bir şey olamaz; bu bilinçli.
REPORT_RANGE = TimeRange.short_term


async def build_report(
    *,
    user_id: str,
    snapshots: ListeningSnapshotRepository,
    artists_repo: ArtistMetadataRepository,
    reports: ListeningReportRepository,
    writer: ReportWriter | None,
) -> ListeningReport:
    artists = await snapshots.get(user_id, PROVIDER, SnapshotType.top_artists, REPORT_RANGE)
    tracks = await snapshots.get(user_id, PROVIDER, SnapshotType.top_tracks, REPORT_RANGE)

    fingerprint = period_fingerprint(artists)
    if not fingerprint:
        # Anlık görüntü yok: hata değil, "henüz veri yok". Saklamıyoruz da —
        # boş bir satır, veri geldiğinde eskimiş bir iz olarak kalırdı.
        return ListeningReport(has_data=False)

    stored = await reports.get(user_id)
    if stored is not None and stored.fingerprint == fingerprint:
        return stored.report

    ids = [item.provider_artist_id for item in artists.items if item.provider_artist_id]
    facts = build_report_facts(
        artists,
        tracks,
        genres_by_id=await artists_repo.raw_genres_by_provider_id(PROVIDER, ids),
        tags_by_id=await artists_repo.tags_by_provider_id(PROVIDER, ids),
    )

    # Yazar yoksa (anahtarsız kurulum) ya da çağrı düşerse rapor İFADESİZ
    # üretiliyor: sayılmış kısım tek başına ayakta duruyor.
    phrases = []
    if writer is not None:
        result = await writer.write(facts)
        phrases = result.phrases

    report = ListeningReport(
        has_data=True,
        facts=facts,
        phrases=phrases,
        source_captured_at=artists.captured_at,
        generated_at=datetime.now(UTC),
    )
    await reports.save(user_id, fingerprint, report)
    return report
```

- [ ] **Step 4: Testleri koş, yeşil olduklarını gör**

Run: `.venv/Scripts/python.exe -m pytest tests/test_report_service.py -q`
Expected: PASS (6 test)

- [ ] **Step 5: Mutasyonla doğrula**

Parmak izi kontrolünü geçici olarak devre dışı bırak (`if stored is not None and False:`), testi koş, `test_iz_ayniysa_llme_HIC_cikilmiyor`ın kırmızıya döndüğünü gör, sonra geri al. Bu adım atlanırsa testin gerçekten o kabloyu koruduğu bilinmiyor demektir.

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/services/report/service.py apps/api/tests/test_report_service.py
git commit -m "feat(rapor): parmak izi karari -- pencere degismediyse llm'e cikilmiyor"
```

---

### Task 6: `GET /listening/report` ucu

**Files:**
- Modify: `apps/api/app/api/v1/listening.py`
- Test: `apps/api/tests/test_listening_endpoints.py` (mevcut dosyaya ekleme)

**Interfaces:**
- Consumes: `build_report` (Task 5), `ListeningReportRepoDep` (Task 3), `ReportWriterDep` (Task 4), `StreamingConnectionRepoDep` (mevcut)
- Produces: `GET /api/v1/listening/report` -> `ListeningReport`

- [ ] **Step 1: Düşen testleri yaz**

`apps/api/tests/test_listening_endpoints.py` sonuna:

```python
def _connect(repos) -> None:
    """Bağlı Spotify hesabı. `conftest.spotify_ready` bunu YAPMIYOR — o fixture
    anlık görüntü ve token yöneticisi kuruyor, bağlantı satırı değil; raporun
    409 kontrolü bağlantı satırına bakıyor."""
    _users, _generations, connections, _snapshots = repos
    connections._store[(TEST_USER_ID, "spotify")] = ProviderConnection(
        provider="spotify",
        provider_user_id="sp-1",
        connected_at=datetime.now(UTC),
    )


def test_rapor_spotify_bagli_degilse_409(client, auth_headers) -> None:
    """"Veri yok" ile "bağlı değil" farklı şeyler: ilki bekle, ikincisi bağlan
    demek. Bağlanmamış kullanıcıya hiç dolmayacak bir ekran açmak yanlış olurdu."""
    response = client.get("/api/v1/listening/report", headers=auth_headers)

    assert response.status_code == 409
    assert "Spotify" in response.json()["detail"]


def test_rapor_veri_yokken_bayrak_donuyor(client, auth_headers, repos) -> None:
    """Hata değil: boş rapor "bu ay hiçbir şey dinlemedin" gibi okunurdu."""
    _connect(repos)

    response = client.get("/api/v1/listening/report", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["has_data"] is False
    assert body["facts"]["genre_tags"] == []
```

Importlar: `from datetime import UTC, datetime`, `from app.schemas.integration import ProviderConnection`, ve `TEST_USER_ID` (`tests/conftest.py`den; `test_account_deletion.py` aynı `connections._store` desenini kullanıyor).

> Dolu bir rapor için uçtan uca test YAZILMIYOR: servisin kendi testleri (Task 5) o yolu zaten kapsıyor ve uçta tekrar etmek aynı iddiayı ikinci kez kurmak olurdu. Uçta test edilen şey yalnızca uca ait: bağlantı kontrolü ve gövde şekli.

- [ ] **Step 2: Testleri koş, kırmızı olduklarını gör**

Run: `.venv/Scripts/python.exe -m pytest tests/test_listening_endpoints.py -k rapor -q`
Expected: FAIL — 404 (rota yok)

- [ ] **Step 3: Ucu yaz**

`apps/api/app/api/v1/listening.py`:

```python
@router.get("/report", response_model=ListeningReport)
async def read_report(
    user: CurrentUser,
    snapshots: ListeningSnapshotRepoDep,
    artists_repo: ArtistMetadataRepoDep,
    reports: ListeningReportRepoDep,
    connections: StreamingConnectionRepoDep,
    writer: ReportWriterDep,
) -> ListeningReport:
    """Son dört haftanın raporu (spec 2026-08-30).

    Kredi harcamıyor ve `Idempotency-Key` kabul etmiyor. **Yeni bir rate limit
    kovası da yok**: LLM'e çıkmanın tek yolu parmak izinin değişmesi, o da
    anlık görüntünün değişmesine bağlı ve `sync` saatte bir tazeleniyor. Sayaç
    eklemek var olan bir kapıya ikinci kilit takmak olurdu.

    Bağlantı kontrolü BU uçta var ama `GET /listening`te yok: özet saklanan
    veriyi okuyor, rapor ise bağlanmamış bir kullanıcı için hiç dolmayacak bir
    ekran açardı. 409 ona "bekle" değil "bağlan" diyor.
    """
    connection = await connections.get(user.id, PROVIDER)
    if connection is None or not connection.is_active:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Spotify hesabı bağlı değil")

    return await build_report(
        user_id=user.id,
        snapshots=snapshots,
        artists_repo=artists_repo,
        reports=reports,
        writer=writer,
    )
```

Import eklemeleri: `from fastapi import APIRouter, HTTPException, status`, `ListeningReportRepoDep`, `ReportWriterDep`, `StreamingConnectionRepoDep`, `from app.schemas.report import ListeningReport`, `from app.services.report.service import build_report`.

> `is_active` bir property; `ProviderConnection` (`app/schemas/integration.py`) `disconnected_at is None` ise aktif sayıyor. Kopmuş bağlantı da `get`ten dönüyor, kontrol çağırana ait.

- [ ] **Step 4: Testleri koş**

Run: `.venv/Scripts/python.exe -m pytest tests/test_listening_endpoints.py -q && .venv/Scripts/python.exe -m pytest -q | tail -2`
Expected: PASS, tam takım yeşil

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/api/v1/listening.py apps/api/tests/test_listening_endpoints.py
git commit -m "feat(rapor): GET /listening/report ucu"
```

---

### Task 7: Mobil ekran

Mobilde test yok (proje kararı): elle doğrulama. Saf mantık çıkarsa `src/lib/format.ts`e.

**Files:**
- Create: `apps/mobile/src/app/report.tsx`
- Modify: `apps/mobile/src/lib/types.ts`, `apps/mobile/src/lib/api.ts`
- Modify: `apps/mobile/src/app/index.tsx` (başlık satırına üçüncü ikon)

**Interfaces:**
- Consumes: `GET /listening/report` (Task 6)
- Produces: `api.listeningReport()`, `/report` rotası

- [ ] **Step 1: Tipleri ekle**

`apps/mobile/src/lib/types.ts` sonuna:

```typescript
export interface ReportTag {
  value: string;
  artist_count: number;
  sources: string[];
}

export interface ReportArtist {
  name: string;
  rank: number;
  image_url: string | null;
}

export interface ReportTrack {
  name: string;
  rank: number;
  artist_name: string | null;
}

export interface ReportPhrase {
  text: string;
  basis: string[];
}

export interface ReportFacts {
  top_artists: ReportArtist[];
  top_tracks: ReportTrack[];
  genre_tags: ReportTag[];
  mood_tags: ReportTag[];
}

export interface ListeningReport {
  has_data: boolean;
  facts: ReportFacts;
  phrases: ReportPhrase[];
  source_captured_at: string | null;
  generated_at: string | null;
}
```

- [ ] **Step 2: API metodunu ekle**

`apps/mobile/src/lib/api.ts`, `listeningOverview`in hemen altına:

```typescript
  listeningReport: () => request<ListeningReport>('/listening/report'),
```

- [ ] **Step 3: Ekranı yaz**

`apps/mobile/src/app/report.tsx`. Yapı yukarıdan aşağı (spec §7): ifadeler (en büyük tipografi) → "son dört haftada çok" (tür etiketleri + sanatçı sayısı) → "ruh hâli" → ilk beş sanatçı (görselli) → ilk beş şarkı (metin).

`archive.tsx`in iskeletini birebir izle: `useGradientOrigin('top')`, `useAuth`, `useQuery` + `userKey(userId, 'report')`, `goBackOr`, `Card`, `Overline`, `useTheme().palette`, `type` (typography), `space`/`radius` tokenları.

Zorunlu davranışlar:
- **Başlık "son dört hafta"** — "bu ay" YASAK (Global Constraints; kayan pencereye ay demek yanlış söz).
- `has_data === false` → tek bir sakin cümle: `"henüz yeterli dinleme verisi yok. spotify'ı bağlayıp birkaç gün dinledikten sonra buraya dön."` Boş kartlar çizme.
- `409` (`ApiError`) → "spotify bağlı değil" ve `/settings/integrations`'a giden bir düğme.
- `phrases` boşsa ifade bölümü **hiç çizilmiyor** (başlığıyla birlikte): boş bir başlık, eksik bir şey varmış gibi durur.
- Etiket satırı: `slowcore — 5 sanatçı`. Tekil/çoğul için ek yok, Türkçe'de "5 sanatçı" doğru.
- `sources` GÖSTERİLMİYOR (spec §3).
- Hex yok, casing `upperTr` üzerinden.

- [ ] **Step 4: Ana ekrana giriş ikonu ekle**

`apps/mobile/src/app/index.tsx`, `styles.topRight` içine, arşiv ikonunun yanına — mevcut `Pressable` desenini birebir izle:

```tsx
            <Pressable
              accessibilityRole="link"
              accessibilityLabel="Dinleme raporu"
              onPress={() => router.push('/report')}
              hitSlop={8}
              style={styles.iconButton}
            >
              <Text style={[styles.shelf, { color: palette.textMuted }]}>◷</Text>
            </Pressable>
```

Glif emoji DEĞİL (ikon başlık satırının kuralı: renkli emoji bu tipografik dilde yabancı durur ve tema rengini almaz).

- [ ] **Step 5: Elle doğrula**

Run: `cd apps/mobile && npx expo start --web` (ya da Android emülatörü — bkz. hafıza: android-emulator-kurulumu)

Kontrol listesi:
- [ ] Ana ekrandaki üçüncü ikon `/report`'a gidiyor
- [ ] Rapor açık ve koyu temada okunuyor (gradyan zemin altına sızmıyor)
- [ ] Veri yokken sakin cümle çıkıyor, boş kart yok
- [ ] Etiket satırları `slowcore — 5 sanatçı` biçiminde
- [ ] Geri düğmesi `goBackOr` ile ana ekrana dönüyor

- [ ] **Step 6: Lint**

Run: `cd apps/mobile && npx eslint src --max-warnings 0 && npx tsc --noEmit`
Expected: temiz

- [ ] **Step 7: Commit**

```bash
git add apps/mobile/src
git commit -m "feat(rapor): mobil rapor ekrani"
```

---

## Kapanış

- [ ] `docs/ROADMAP.md` ya da MVP belgesine dokunulmuyor: rapor MVP kapsamı dışı, yeni bir özellik.
- [ ] Tam takım + lint son bir kez: `cd apps/api && .venv/Scripts/python.exe -m pytest -q && .venv/Scripts/python.exe -m ruff check app tests scripts --output-format=concise | tail -2`
- [ ] `main`'e merge + push (proje tercihi: bitmiş iş sorulmadan entegre edilir).

**Ölçülmemiş kalan, bilerek:** LLM ifadelerinin KALİTESİ. `basis` doğrulaması yanlış bağlantıyı engelliyor, kötü yazıyı engellemiyor (spec §10). İlk gerçek raporlar okunmadan bu katman "çalışıyor" sayılmamalı — ilk kullanımdan sonra ifadelere bakılacak.
