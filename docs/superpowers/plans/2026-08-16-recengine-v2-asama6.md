# Recommendation Engine V2 — Aşama 6 (Playlist-Level Coverage + Swap Pass) Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** V2'nin son aşaması (spec §21-23, §29 Aşama 6): playlist'in istenen semantik nitelikleri toplu olarak ne kadar karşıladığını ölç, eksik kalan niteliği artıran en fazla 3 takas yap, sonucu logla.

**Architecture:** Yeni saf modül `recommendation/coverage.py` iki iş yapar: `intent_coverage` (playlist agregası vs istenen ağırlıklar) ve `apply_coverage_swaps` (MMR sonrası, sequencing öncesi çalışan sınırlı takas geçişi). Engine sırası: skorla → çeşitlendir → **coverage swap** → dizile → raporla. Çeşitlilik kısıtları (sanatçı/albüm kotası) takas sonrası yeniden doğrulanır — takas kısıtı bozamaz.

**Tech Stack:** Python 3.12, pytest, pyright. NumPy yok.

**Spec:** `docs/superpowers/specs/2026-08-16-recommendation-engine-v2-design.md` (§21, §22, §23, §29 Aşama 6)

## Global Constraints

- Değerler `packages/domain-data/scoring_config.v1.json`'da; kodda sabit yok.
- `recommendation/` saf kalır (ağ/DB yok); motor istisna fırlatmaz; determinizm zorunlu (beraberlikte `provider_track_id`).
- Takas listeyi KISALTMAZ ve uzatmaz: uzunluk sabit; sanatçı kotası (`max_tracks_per_artist`) ve albüm kotası (`max_tracks_per_album`, kimlik `(artist_id, album_name)`, None muaf) takas sonrası da geçerli olmalı.
- Toplam relevance ciddi düşmemeli: takas ancak skor kaybı `max_relevance_drop`'un altındaysa kabul edilir (spec §22 madde 4).
- `MAX_COVERAGE_SWAPS = 3` (spec §35).
- Yorum dili Türkçe; commit'ler ASCII Türkçe. Her task sonunda tam suite (`apps/api` içinden `.venv\Scripts\python.exe -m pytest tests -q`, şu an 686 passed 56 skipped) + pyright (baseline ~140, yeni hata yok).

## Plan kararları

1. **Coverage tanımı:** İstenen nitelik kümesi = `intent.semantic_tags` (pozitifler; negatifler ve preferred_genres dışarıda — negatif zaten skorda cezalandırılıyor, genre bir nitelik değil stil). Playlist agregası, o etiketin listedeki parçalardaki **ortalama** değeri: `aggregate[tag] = sum(track.tags.get(tag, 0)) / len(playlist)`. Eksiklik `deficit[tag] = max(0, istenen − agrega)`.
2. **Under-covered seçimi:** en büyük `deficit`; beraberlikte etiket adı (determinizm). `deficit < min_deficit` (0.15) ise takas yapılmaz — gürültü için liste bozulmaz.
3. **Kurban seçimi:** listedeki en düşük skorlu parça (`score`, beraberlikte `provider_track_id`); yalnızca **eksik niteliği en az taşıyan** adaylar arasından (kurbanın hedef etiket değeri, gelen adayınkinden küçük olmalı — yoksa takas anlamsız).
4. **Aday havuzu:** `apply_coverage_swaps`, MMR'ye giren tam skorlu listeden (seçilmeyenler) beslenir; aday hedef etiketi kurbandan yüksek taşımalı, kotaları bozmamalı ve skor kaybı sınırın altında olmalı.
5. **Etkinin sınırlılığı kabul:** coverage artist-level vektörlerle hesaplanır (düzeltilmiş spec §7 notu); track-level veri gelene kadar takasların çoğu benzer vektörleri değiştirebilir — bu yüzden takas sayısı 3 ile sınırlı ve `min_deficit` eşiği var. Log alanları etkinin ölçülmesini sağlar.

---

### Task 1: `coverage.py` — intent coverage ölçümü

**Files:**
- Create: `apps/api/app/services/recommendation/coverage.py`
- Test (Create): `apps/api/tests/test_recommendation_coverage.py`

**Interfaces:**
- Consumes: `ScoredTrack` (`recommendation/models.py`), `PromptIntent`
- Produces (Task 2 bunlara güvenir):
  - `coverage_report(playlist: list[ScoredTrack], intent: PromptIntent) -> dict[str, float]` — istenen etiket → agrega değer (yalnızca `intent.semantic_tags` anahtarları; boş playlist/intent'te `{}`)
  - `coverage_deficits(playlist: list[ScoredTrack], intent: PromptIntent) -> dict[str, float]` — istenen etiket → `max(0, istenen − agrega)`
  - `weakest_coverage(playlist, intent, *, min_deficit: float) -> str | None` — en büyük eksikli etiket (beraberlikte ad); eşiğin altındaysa `None`

- [ ] **Step 1: Failing testleri yaz** — `tests/test_recommendation_coverage.py` (yeni dosya):

```python
"""Playlist-level coverage ölçümü (V2 spec §21).

Tek tek iyi parçalar bütün olarak istenen hissiyatı vermeyebilir: istek üç
nitelik taşıyorsa ve liste ikisini kapsıyorsa üçüncüsü ölçülebilir biçimde
eksiktir. Bu modül o eksikliği sayıya çevirir; takas kararı Task 2'nin işi.
"""

from __future__ import annotations

import pytest

from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent
from app.services.recommendation.coverage import (
    coverage_deficits,
    coverage_report,
    weakest_coverage,
)
from app.services.recommendation.models import CandidateTrack, ScoredTrack


def intent(**overrides) -> PromptIntent:
    base = {
        "semantic_tags": {"melancholic": 0.8, "intimate": 0.7, "atmospheric": 0.6},
        "negative_semantics": {},
        "intensity_curve": IntensityCurve(start=0.3, end=0.6, shape=IntensityShape.flat),
        "discovery_ratio": 0.5,
        "preferred_genres": [],
        "excluded_genres": [],
        "reference_artists": [],
        "excluded_artists": [],
        "playlist_length": 25,
        "source": IntentSource.openai,
    }
    base.update(overrides)
    return PromptIntent(**base)


def item(track_id: str, tags: dict[str, float], score: float = 0.5) -> ScoredTrack:
    return ScoredTrack(
        track=CandidateTrack(
            provider_track_id=track_id, name=track_id, artist_id=f"a-{track_id}",
            artist_name=f"A {track_id}", tags=tags, tag_confidence=1.0,
        ),
        score=score,
        components={},
    )


def test_coverage_report_averages_requested_tags_only() -> None:
    """Agrega = istenen etiketin listedeki ortalaması; istenmeyen etiketler raporda yok."""
    playlist = [
        item("t1", {"melancholic": 1.0, "loud": 1.0}),
        item("t2", {"melancholic": 0.5}),
    ]

    report = coverage_report(playlist, intent())

    assert report["melancholic"] == pytest.approx(0.75)
    assert report["intimate"] == 0.0
    assert "loud" not in report


def test_deficits_are_clamped_at_zero() -> None:
    """Fazla kapsama eksiklik değildir: istenenin üstü 0 döner."""
    playlist = [item("t1", {"melancholic": 1.0, "intimate": 0.7, "atmospheric": 0.6})]

    deficits = coverage_deficits(playlist, intent())

    assert deficits["melancholic"] == 0.0
    assert deficits["intimate"] == pytest.approx(0.0)
    assert deficits["atmospheric"] == pytest.approx(0.0)


def test_weakest_coverage_picks_largest_deficit() -> None:
    """Spec §21 örneği: melancholic 0.74, intimate 0.31, atmospheric 0.57 →
    en zayıf intimate (eksik 0.39)."""
    playlist = [item("t1", {"melancholic": 0.74, "intimate": 0.31, "atmospheric": 0.57})]

    assert weakest_coverage(playlist, intent(), min_deficit=0.15) == "intimate"


def test_weakest_coverage_returns_none_below_threshold() -> None:
    """Gürültü için liste bozulmaz: eşiğin altındaki eksiklik takas tetiklemez."""
    playlist = [item("t1", {"melancholic": 0.75, "intimate": 0.65, "atmospheric": 0.55})]

    assert weakest_coverage(playlist, intent(), min_deficit=0.15) is None


def test_weakest_coverage_is_deterministic_on_ties() -> None:
    """Eşit eksiklikte etiket adı kazanır (alfabetik) — determinizm zorunlu."""
    tied = intent(semantic_tags={"zephyr": 0.8, "amber": 0.8})
    playlist = [item("t1", {})]

    assert weakest_coverage(playlist, tied, min_deficit=0.15) == "amber"


def test_empty_inputs_are_safe() -> None:
    """Boş liste ya da etiketsiz intent: rapor boş, takas tetiklenmez (motor çökmez)."""
    assert coverage_report([], intent()) == {}
    assert coverage_report([item("t1", {"melancholic": 1.0})], intent(semantic_tags={})) == {}
    assert weakest_coverage([], intent(), min_deficit=0.15) is None
```

- [ ] **Step 2: FAIL doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests/test_recommendation_coverage.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.recommendation.coverage'`

- [ ] **Step 3: `coverage.py`'yi yaz**

```python
"""Playlist düzeyinde niyet kapsaması (V2 spec §21).

Saf: ağ yok, DB yok, deterministik. Tek tek yüksek skorlu parçalar bütün olarak
istenen hissiyatı vermeyebilir — MMR "birbirine benzemesin" der, kapsama "istenen
niteliklerin hepsi listede olsun" der. Bu modül ölçer; takas kararı swap.py'nin
değil `coverage.apply_coverage_swaps`'in işi (Task 2).

Sınır: agrega, parçaların SANATÇI düzeyi vektörlerinden hesaplanır (spec §7 kod
gerçeği notu) — track-level semantik veri gelene kadar ölçüm kabadır.
"""

from __future__ import annotations

from app.schemas.intent import PromptIntent
from app.services.recommendation.models import ScoredTrack


def coverage_report(playlist: list[ScoredTrack], intent: PromptIntent) -> dict[str, float]:
    """İstenen her etiketin listedeki ortalama değeri. İstenmeyen etiket raporda yok."""
    if not playlist or not intent.semantic_tags:
        return {}
    size = len(playlist)
    return {
        tag: sum(item.track.tags.get(tag, 0.0) for item in playlist) / size
        for tag in intent.semantic_tags
    }


def coverage_deficits(playlist: list[ScoredTrack], intent: PromptIntent) -> dict[str, float]:
    """İstenen ağırlık ile agrega arasındaki eksiklik; fazlalık 0'a kırpılır."""
    report = coverage_report(playlist, intent)
    return {
        tag: max(0.0, weight - report.get(tag, 0.0))
        for tag, weight in intent.semantic_tags.items()
    } if report else {}


def weakest_coverage(
    playlist: list[ScoredTrack], intent: PromptIntent, *, min_deficit: float
) -> str | None:
    """En büyük eksikli etiket; eşiğin altındaysa None (gürültü için liste bozulmaz).

    Beraberlikte etiket adı kazanır: determinizm zorunlu (TECH_STACK §5.8).
    """
    deficits = coverage_deficits(playlist, intent)
    if not deficits:
        return None
    tag, deficit = min(deficits.items(), key=lambda kv: (-kv[1], kv[0]))
    return tag if deficit >= min_deficit else None
```

- [ ] **Step 4: PASS doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests -q` ve pyright.
Expected: tümü yeşil (yeni modül henüz tüketilmiyor; mevcut davranış değişmez).

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/recommendation/coverage.py apps/api/tests/test_recommendation_coverage.py
git commit -m "feat(api): playlist-level coverage olcumu - saf modul

V2 spec §21: istenen niteliklerin liste genelindeki agregasi ve eksikligi.
Henuz tuketilmiyor - swap gecisi sonraki gorev.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 2: Coverage swap pass + motora bağlama

**Files:**
- Modify: `apps/api/app/services/recommendation/coverage.py` (`apply_coverage_swaps`)
- Modify: `packages/domain-data/scoring_config.v1.json` (`coverage` bölümü)
- Modify: `apps/api/app/services/recommendation/engine.py` (adım sırası + metadata)
- Modify: `apps/api/app/api/v1/generations.py` (`_LOGGED_METADATA_KEYS`'e `coverage_swaps`)
- Test: `apps/api/tests/test_recommendation_coverage.py`, `apps/api/tests/test_recommendation_engine.py`

**Interfaces:**
- Consumes: Task 1'in `weakest_coverage` / `coverage_deficits`; `scoring_config()`
- Produces:
  - `apply_coverage_swaps(playlist: list[ScoredTrack], pool: list[ScoredTrack], intent: PromptIntent) -> tuple[list[ScoredTrack], int]` — `(yeni_liste, yapılan_takas_sayısı)`; uzunluk korunur
  - Config: `coverage.max_swaps = 3`, `coverage.min_deficit = 0.15`, `coverage.max_relevance_drop = 0.05`
  - Motor metadata: `metadata["coverage_swaps"]: int`

- [ ] **Step 1: Failing testleri yaz** — `tests/test_recommendation_coverage.py`'ye ekle (Task 1'in `intent`/`item` yardımcılarını kullan; `item`'a `artist`/`album` parametreleri ekle):

```python
def item(track_id, tags, score=0.5, artist=None, album=None) -> ScoredTrack:
    return ScoredTrack(
        track=CandidateTrack(
            provider_track_id=track_id, name=track_id,
            artist_id=artist or f"a-{track_id}", artist_name=artist or f"A {track_id}",
            album_name=album, tags=tags, tag_confidence=1.0,
        ),
        score=score, components={},
    )


def test_swap_replaces_weakest_track_with_coverage_gainer() -> None:
    """V2 spec §22: eksik nitelik (intimate) taşıyan aday, o niteliği taşımayan
    EN DÜŞÜK skorlu parçayla yer değişir; uzunluk korunur."""
    playlist = [
        item("iyi", {"melancholic": 1.0}, score=0.80),
        item("zayif", {"melancholic": 0.9}, score=0.60),
    ]
    pool = [item("kapsayan", {"melancholic": 0.8, "intimate": 1.0}, score=0.58)]

    result, swaps = apply_coverage_swaps(playlist, pool, intent())

    assert swaps == 1
    assert [i.track.provider_track_id for i in result] == ["iyi", "kapsayan"]


def test_swap_is_rejected_when_relevance_drop_is_too_large() -> None:
    """Spec §22 madde 4: toplam relevance ciddi düşüyorsa takas yapılmaz."""
    playlist = [item("iyi", {"melancholic": 1.0}, score=0.80),
                item("zayif", {"melancholic": 0.9}, score=0.60)]
    pool = [item("ucuz", {"melancholic": 0.8, "intimate": 1.0}, score=0.20)]

    result, swaps = apply_coverage_swaps(playlist, pool, intent())

    assert swaps == 0
    assert [i.track.provider_track_id for i in result] == ["iyi", "zayif"]


def test_swap_respects_artist_and_album_quotas() -> None:
    """Spec §22 madde 5: takas sonrası çeşitlilik kısıtları yeniden doğrulanır —
    kotayı bozacak aday, kapsamayı artırsa bile alınmaz."""
    playlist = [
        item("a1", {"melancholic": 1.0}, score=0.80, artist="sanatci1", album="X"),
        item("a2", {"melancholic": 0.9}, score=0.70, artist="sanatci1", album="Y"),
        item("b1", {"melancholic": 0.9}, score=0.60, artist="sanatci2", album="Z"),
    ]
    # Kotayı bozar (sanatci1'in 3. parçası) — kapsama kazandırsa da reddedilmeli.
    pool = [item("a3", {"melancholic": 0.8, "intimate": 1.0}, score=0.59,
                 artist="sanatci1", album="W")]

    result, swaps = apply_coverage_swaps(playlist, pool, intent())

    assert swaps == 0
    assert "a3" not in [i.track.provider_track_id for i in result]


def test_swaps_are_capped() -> None:
    """MAX_COVERAGE_SWAPS = 3: havuz daha fazlasını mümkün kılsa da durulur."""
    playlist = [item(f"z{i}", {"melancholic": 0.9}, score=0.60 - i * 0.001) for i in range(6)]
    pool = [
        item(f"k{i}", {"melancholic": 0.9, "intimate": 1.0, "atmospheric": 1.0},
             score=0.59, artist=f"ka{i}")
        for i in range(6)
    ]

    _, swaps = apply_coverage_swaps(playlist, pool, intent())

    assert swaps == scoring_config()["coverage"]["max_swaps"]


def test_no_swap_when_coverage_is_already_good() -> None:
    playlist = [item("t1", {"melancholic": 0.9, "intimate": 0.8, "atmospheric": 0.7})]
    pool = [item("p1", {"melancholic": 1.0, "intimate": 1.0, "atmospheric": 1.0}, score=0.9)]

    _, swaps = apply_coverage_swaps(playlist, pool, intent())

    assert swaps == 0


def test_swap_pass_is_deterministic() -> None:
    playlist = [item("z1", {"melancholic": 0.9}, score=0.6),
                item("z2", {"melancholic": 0.9}, score=0.6)]
    pool = [item("k1", {"melancholic": 0.9, "intimate": 1.0}, score=0.58),
            item("k2", {"melancholic": 0.9, "intimate": 1.0}, score=0.58)]

    first = apply_coverage_swaps(playlist, pool, intent())
    second = apply_coverage_swaps(playlist, pool, intent())

    assert [i.track.provider_track_id for i in first[0]] == [
        i.track.provider_track_id for i in second[0]
    ]
```

(Dosyanın import bloğuna `apply_coverage_swaps` ve `from app.services.recommendation.config import scoring_config` ekle.)

`tests/test_recommendation_engine.py`'ye ekle:

```python
def test_engine_reports_coverage_swaps() -> None:
    """Motor metadata'sı takas sayısını taşımalı (spec §28 gözlemlenebilirlik)."""
    result = generate_playlist(request_with_defaults())

    assert "coverage_swaps" in result.metadata
    assert isinstance(result.metadata["coverage_swaps"], int)
```

(`request_with_defaults` yerine dosyadaki mevcut istek fabrikasını kullan — dosyayı okuyup ismini oradan al.)

- [ ] **Step 2: FAIL doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests/test_recommendation_coverage.py tests/test_recommendation_engine.py -q`
Expected: FAIL — `ImportError: cannot import name 'apply_coverage_swaps'` / `coverage_swaps` metadata'da yok.

- [ ] **Step 3: Config**

`scoring_config.v1.json`'a kök seviyede ekle:

```json
  "coverage": {
    "max_swaps": 3,
    "min_deficit": 0.15,
    "max_relevance_drop": 0.05
  },
```

`changes_from_design_notes`'a ekle: `"Asama 6 (2026-08-16, V2 spec §21-23): playlist-level coverage swap gecisi. min_deficit=0.15 gurultu esigi (kucuk eksiklik icin liste bozulmaz), max_relevance_drop=0.05 tek takasta kabul edilen azami skor kaybi. Etki sinirli: agrega sanatci-duzeyi vektorlerden (spec §7) — track-level veri gelene kadar takaslar benzer vektorleri degistirebilir."`

- [ ] **Step 4: `apply_coverage_swaps`'i yaz** (`coverage.py` sonuna):

```python
def _quota_ok(
    candidate: ScoredTrack, playlist: list[ScoredTrack], victim: ScoredTrack, config: dict
) -> bool:
    """Takas sonrası sanatçı ve albüm kotaları hâlâ sağlanıyor mu (spec §22 madde 5)."""
    others = [item for item in playlist if item is not victim]
    artist_count = sum(
        1 for item in others if item.track.artist_id == candidate.track.artist_id
    )
    if artist_count >= int(config["max_tracks_per_artist"]):
        return False
    album = candidate.track.album_name
    if album is None:
        return True
    album_count = sum(
        1
        for item in others
        if item.track.album_name == album
        and item.track.artist_id == candidate.track.artist_id
    )
    return album_count < int(config["max_tracks_per_album"])


def apply_coverage_swaps(
    playlist: list[ScoredTrack], pool: list[ScoredTrack], intent: PromptIntent
) -> tuple[list[ScoredTrack], int]:
    """Eksik kalan niteliği artıran sınırlı takas geçişi (V2 spec §22).

    MMR sonrası, sıralama öncesi çalışır. Uzunluk korunur: her takas bir parça
    çıkarıp bir parça koyar. Kabul koşulları — (1) eksiklik eşiği aşıyor,
    (2) aday hedef etiketi kurbandan fazla taşıyor, (3) skor kaybı sınırın
    altında, (4) sanatçı/albüm kotaları takas sonrası da sağlanıyor.

    Determinizm: kurban (skor, id), aday (-hedef değer, -skor, id) ile seçilir.
    """
    config = scoring_config()
    coverage_config = config["coverage"]
    diversity_config = config["diversity"]
    max_swaps = int(coverage_config["max_swaps"])
    min_deficit = float(coverage_config["min_deficit"])
    max_drop = float(coverage_config["max_relevance_drop"])

    current = list(playlist)
    available = list(pool)
    swaps = 0

    while swaps < max_swaps:
        tag = weakest_coverage(current, intent, min_deficit=min_deficit)
        if tag is None:
            break

        # Kurban: hedef etiketi en az taşıyanlar arasından en düşük skorlu.
        victim = min(
            current,
            key=lambda item: (
                item.track.tags.get(tag, 0.0),
                item.score,
                item.track.provider_track_id,
            ),
        )
        # Aday: hedef etiketi en çok taşıyan, sonra en yüksek skorlu.
        candidates = [
            item
            for item in available
            if item.track.tags.get(tag, 0.0) > victim.track.tags.get(tag, 0.0)
            and victim.score - item.score <= max_drop
            and _quota_ok(item, current, victim, diversity_config)
        ]
        if not candidates:
            break
        winner = min(
            candidates,
            key=lambda item: (
                -item.track.tags.get(tag, 0.0),
                -item.score,
                item.track.provider_track_id,
            ),
        )

        current = [winner if item is victim else item for item in current]
        available.remove(winner)
        swaps += 1

    return current, swaps
```

`scoring_config` importunu dosya başına ekle: `from app.services.recommendation.config import scoring_config`.

- [ ] **Step 5: Motora bağla**

`engine.py` — `select_diverse` ile `sequence` arasına ekle:

```python
    selected, diversity_counts = select_diverse(scored, request.playlist_length)
    metadata.update(diversity_counts)

    # Playlist-level kapsama (V2 spec §21-22): MMR "birbirine benzemesin" der ama
    # istenen niteliklerden biri listede hiç temsil edilmeyebilir. Havuz = seçilmeyen
    # skorlu adaylar; takas sıralama ÖNCESİ, çünkü sıralama nihai listeyi varsayar.
    chosen_ids = {item.track.provider_track_id for item in selected}
    swap_pool = [item for item in scored if item.track.provider_track_id not in chosen_ids]
    selected, coverage_swaps = apply_coverage_swaps(selected, swap_pool, request.prompt_intent)
    metadata["coverage_swaps"] = coverage_swaps
```

Import: `from app.services.recommendation.coverage import apply_coverage_swaps`. Modül docstring'indeki "Dört adım" cümlesini "Beş adım: filtrele+puanla → çeşitlendir → kapsama takası → dizi → raporla" yap.

`generations.py`: `_LOGGED_METADATA_KEYS`'e `"coverage_swaps"` ekle.

- [ ] **Step 6: PASS doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests -q` ve pyright.
Expected: tümü yeşil. Golden testler takas geçişiyle de geçmeli — golden intent'lerinin çoğu 1-2 etiketli ve MMR listeleri o etiketleri zaten taşıyor, yani eşik çoğunlukla tetiklenmez. Bir golden kırılırsa: takasın gerçekten kapsamayı artırıp artırmadığını incele ve DONE_WITH_CONCERNS raporla (eşik/sınır değerleri plan kararlarıdır, testlere uydurulmaz).

- [ ] **Step 7: Commit**

```bash
git add packages/domain-data/scoring_config.v1.json apps/api/app/services/recommendation apps/api/app/api/v1/generations.py apps/api/tests
git commit -m "feat(api): coverage swap gecisi - eksik nitelik en fazla 3 takasla kapatiliyor

V2 spec §22: kurban en dusuk skorlu ve hedef etiketi en az tasiyan parca;
aday skor kaybi ve kota kisitlarini gecmek zorunda. Takas sayisi loglaniyor.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

## Kapsam dışı (sonraki işler)

- Spec §23'ün tam `playlist_score` amaç fonksiyonu — MVP V2 için basit swap yeterli (spec'in kendi kararı).
- Track-level semantik veri kaynağı; gelince coverage ölçümü gerçek anlam kazanır (spec §7 notu).
- Faz 6 kalibrasyonu: `min_deficit`, `max_relevance_drop`, `max_swaps` golden ölçümüyle.
