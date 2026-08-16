# Recommendation Engine V2 — Aşama 5 (Selection V2: Composite Redundancy + Çeşitlilik Kuralları) Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Spec §19'un composite redundancy'si (düzeltilmiş: `semantic 0.65 + same_artist 0.35`), §20'nin kurulabilir çeşitlilik kuralları (albüm başına 1 parça; aynı source_type aşırı dominant olamaz) ve §29 Aşama 5.

**Architecture:** Tüm değişiklik `recommendation/diversity.py` seçim döngüsünde: fazlalık cezası kompozitleşir, sanatçı kotasının yanına albüm kotası ve kaynak tavanı gelir. Kaynak tavanı yumuşaktır — havuz tek kaynaklıysa liste kısalmaz, tavan gevşetilir ve gevşetme sayılır. Yeni sayaçlar API log whitelist'ine eklenir.

**Tech Stack:** Python 3.12, pytest, pyright. NumPy yok.

**Spec:** `docs/superpowers/specs/2026-08-16-recommendation-engine-v2-design.md` (§19 + kod gerçeği notu, §20, §29 Aşama 5)

## Global Constraints

- Değerler `packages/domain-data/scoring_config.v1.json` `diversity` bölümünde; kodda sabit yok.
- `select_diverse` imzası DEĞİŞMEZ; determinizm korunur (kesin ">" seçimi, girdinin skor+id sıralı olması); MMR skor-kesilmiş havuz ve kota-kapasiteli havuz genişletme mantığı aynen kalır.
- Kısıtlar listeyi KISALTMAZ: kaynak tavanı gevşetilebilir (relaxation ikinci geçişi), sanatçı/albüm kotaları sert kalır (bugünkü davranışla tutarlı — kota dolunca `break`).
- `MMR_LAMBDA = 0.72` DEĞİŞMEZ (§29-5.4 "yeniden ayarla" → değer zaten spec §35'in değeri; kalibrasyon Faz 6).
- Yorum dili Türkçe; commit'ler ASCII Türkçe. Her task sonunda tam suite (`.venv\Scripts\python.exe -m pytest tests -q`, şu an 678 passed 56 skipped) + pyright (baseline ~140, yeni hata yok).

## Plan kararları

1. **Composite redundancy** (düzeltilmiş spec §19): `redundancy(aday, seçilen) = max over seçilen [ 0.65 × cosine(tags) + 0.35 × same_artist ]`. `same_cluster`/`same_era_bucket` ertelenmiş durumda (veri yok).
2. **Albüm kimliği** `(artist_id, album_name)` çiftidir — derleme albümleri (aynı ad, farklı sanatçı) birbirini bloklamasın. `album_name is None` kota-muaf (kimlik kanıtlanamaz).
3. **Kaynak tavanı**: `ceil(playlist_length × max_source_share)` (başlangıç 0.6); YALNIZCA etiketli kaynaklara uygulanır — `"unknown"` muaf (eski yol/test kurulumları davranış değiştirmesin). İlk geçiş tavanla; liste dolmadıysa ikinci geçiş tavansız doldurur ve `source_cap_relaxed` sayacı kaç parçanın gevşetmeyle girdiğini kaydeder.
4. **Cluster diversity (§29-5.3) ertelendi** — taste cluster alt sistemi yok (spec §14 ertelemesiyle tutarlı).

---

### Task 1: Composite redundancy + albüm kotası

**Files:**
- Modify: `packages/domain-data/scoring_config.v1.json` (`diversity` bölümüne `max_tracks_per_album`, `redundancy`)
- Modify: `apps/api/app/services/recommendation/diversity.py`
- Test: `apps/api/tests/test_recommendation_diversity.py`

**Interfaces:**
- Consumes: `ScoredTrack` (score + track.tags/artist_id/album_name), `cosine`
- Produces (Task 2 bunlara güvenir):
  - `select_diverse` iç yapısı: `_redundancy(candidate, selected, weights) -> float` benzeri yardımcı (ad serbest, davranış sabit), `per_album: dict[tuple[str, str], int]` sayacı, `counts["album_quota_skipped"]`
  - Config: `diversity.max_tracks_per_album = 1`, `diversity.redundancy = {"semantic": 0.65, "same_artist": 0.35}`

- [ ] **Step 1: Failing testleri yaz** — `tests/test_recommendation_diversity.py`'ye ekle (dosyanın mevcut yardımcı desenlerini kullan; `ScoredTrack`/`CandidateTrack` kurulumu için dosyadaki mevcut fabrikaya bak, yoksa şu şekilde kur):

```python
def scored(track_id, artist_id, score, tags, album=None):
    return ScoredTrack(
        track=CandidateTrack(
            provider_track_id=track_id, name=track_id, artist_id=artist_id,
            artist_name=artist_id, album_name=album, tags=tags, tag_confidence=1.0,
        ),
        score=score,
        components={},
    )


def test_same_artist_redundancy_penalizes_second_pick() -> None:
    """V2 spec §19: fazlalık yalnızca etiket benzerliği değil — aynı sanatçının
    ETIKETI FARKLI ikinci parçası da ceza yer. Eski salt-kosinüs formülünde A1b
    (cos=0, ceza 0) B'yi geçiyordu; kompozitte same_artist terimi (0.35) onu
    B'nin altına iter. Elle: A1b = .72×.89 − .28×.35 = .5428 < B = .72×.76 = .5472."""
    a1a = scored("a1a", "sanatci1", 0.90, {"slowcore": 1.0})
    a1b = scored("a1b", "sanatci1", 0.89, {"metal": 1.0})
    b = scored("b", "sanatci2", 0.76, {"ambient": 1.0})

    selected, _ = select_diverse([a1a, a1b, b], 2)

    assert [s.track.provider_track_id for s in selected] == ["a1a", "b"]


def test_album_quota_allows_one_track_per_album() -> None:
    """V2 spec §20: aynı albümden en fazla 1 parça. Sanatçı kotası (2) izin verse de
    aynı albümün ikinci parçası elenir; farklı albümden olan girer."""
    x1 = scored("x1", "sanatci1", 0.90, {"slowcore": 1.0}, album="Albüm X")
    x2 = scored("x2", "sanatci1", 0.89, {"ambient": 1.0}, album="Albüm X")
    y1 = scored("y1", "sanatci1", 0.50, {"metal": 1.0}, album="Albüm Y")

    selected, counts = select_diverse([x1, x2, y1], 2)

    assert [s.track.provider_track_id for s in selected] == ["x1", "y1"]
    assert counts["album_quota_skipped"] == 1


def test_album_quota_is_scoped_to_artist() -> None:
    """Plan kararı 2: albüm kimliği (artist_id, album_name) — derleme adı çakışan
    iki farklı sanatçı birbirini bloklamaz."""
    a = scored("a", "sanatci1", 0.9, {"slowcore": 1.0}, album="Greatest Hits")
    b = scored("b", "sanatci2", 0.8, {"ambient": 1.0}, album="Greatest Hits")

    selected, _ = select_diverse([a, b], 2)

    assert len(selected) == 2


def test_albumless_tracks_are_exempt_from_album_quota() -> None:
    """album_name=None kota-muaf: kimlik kanıtlanamaz, parça cezalandırılmaz."""
    a = scored("a", "sanatci1", 0.9, {"slowcore": 1.0})
    b = scored("b", "sanatci1", 0.8, {"ambient": 1.0})

    selected, _ = select_diverse([a, b], 2)

    assert len(selected) == 2
```

(İlk testin RED yönü: eski salt-kosinüs formülünde `a1b` ceza almaz ve `.6408 > .5472` ile ikinci seçilirdi.)

- [ ] **Step 2: FAIL doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests/test_recommendation_diversity.py -q`
Expected: FAIL — `KeyError: 'redundancy'` ya da seçim/sayaç iddiaları eski davranışla tutmaz.

- [ ] **Step 3: Config + diversity.py**

`scoring_config.v1.json` `diversity` bölümüne ekle:

```json
    "max_tracks_per_album": 1,
    "redundancy": {
      "semantic": 0.65,
      "same_artist": 0.35
    },
```

`changes_from_design_notes`'a ekle: `"Asama 5 (2026-08-16, V2 spec §19/§20): MMR fazlaligi kompozit (semantic 0.65 + same_artist 0.35; cluster/era veri yoklugundan ertelendi) ve albume 1 parca kotasi eklendi (kimlik: artist_id + album_name; None muaf)."`

`diversity.py` — seçim döngüsünü güncelle (havuz genişletme ve modül yapısı aynen kalır):

```python
def _redundancy(
    candidate: ScoredTrack, selected: list[ScoredTrack], weights: dict
) -> float:
    """Kompozit fazlalık (V2 spec §19): etiket benzerliği + aynı-sanatçı terimi.

    Salt kosinüs, aynı sanatçının farklı hissiyattaki parçasını 'çeşitli' sayıyordu;
    same_artist terimi sanatçı tekrarını sert kotadan önce yumuşakça caydırır.
    cluster/era terimleri veri yokluğundan ertelendi (spec §19 kod gerçeği notu).
    """
    if not selected:
        return 0.0
    return max(
        weights["semantic"] * cosine(candidate.track.tags, chosen.track.tags)
        + weights["same_artist"]
        * (1.0 if candidate.track.artist_id == chosen.track.artist_id else 0.0)
        for chosen in selected
    )
```

Döngüde:
- `redundancy_weights = config["redundancy"]`, `max_per_album = int(config.get("max_tracks_per_album", 1))`, `per_album: dict[tuple[str, str], int] = {}` ekle; `counts` başlangıcına `"album_quota_skipped": 0` ekle.
- Aday elemesine sanatçı kotasından sonra ekle:

```python
            album = candidate.track.album_name
            if album is not None and per_album.get(
                (candidate.track.artist_id, album), 0
            ) >= max_per_album:
                continue
```

- `penalty = _redundancy(candidate, selected, redundancy_weights)` (eski `max(cosine(...))` bloğunun yerine).
- Seçimden sonra: `if chosen.track.album_name is not None: per_album[(chosen.track.artist_id, chosen.track.album_name)] = per_album.get(..., 0) + 1`.
- Kuyruktaki sayaç bloğuna albüm analoğu ekle:

```python
    counts["album_quota_skipped"] = sum(
        1
        for candidate in remaining
        if candidate.track.album_name is not None
        and per_album.get((candidate.track.artist_id, candidate.track.album_name), 0)
        >= max_per_album
    )
```

Modül docstring'ine albüm kotası cümlesi ekle ("albüm başına 1 parça — kimlik (artist_id, album_name), None muaf").

- [ ] **Step 4: PASS doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests -q` ve pyright.
Expected: tümü yeşil. Golden testler (aynı sanatçı kotası, calm/acoustic karşılaştırması) kompozit fazlalıkla da geçmeli — golden adaylarında `album_name=None` olduğundan albüm kotası golden'a dokunmaz. Geçmeyen olursa kurulumu incele; 0.65/0.35 plan kararı 1'dir.

- [ ] **Step 5: Commit**

```bash
git add packages/domain-data/scoring_config.v1.json apps/api/app/services/recommendation/diversity.py apps/api/tests/test_recommendation_diversity.py
git commit -m "feat(api): kompozit MMR fazlaligi + albume 1 parca kotasi

V2 spec §19/§20: fazlalik = semantic 0.65 + same_artist 0.35; ayni albumden
(artist_id+album_name) en fazla 1 parca, None muaf.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 2: Kaynak-dominansı tavanı (gevşetmeli) + log whitelist

**Files:**
- Modify: `packages/domain-data/scoring_config.v1.json` (`diversity.max_source_share`)
- Modify: `apps/api/app/services/recommendation/diversity.py`
- Modify: `apps/api/app/api/v1/generations.py` (`_LOGGED_METADATA_KEYS`'e `album_quota_skipped`, `source_cap_relaxed` — `artist_quota_skipped`'ın zaten listede olduğunu doğrula, değilse onu da ekle)
- Test: `apps/api/tests/test_recommendation_diversity.py`

**Interfaces:**
- Consumes: Task 1'in `_redundancy` + kota yapısı; `CandidateTrack.source_type` (Aşama 3)
- Produces: `counts["source_cap_relaxed"]: int`; config `diversity.max_source_share = 0.6`; seçim iki geçişli (tavanlı → gevşetilmiş doldurma)

- [ ] **Step 1: Failing testleri yaz** — `tests/test_recommendation_diversity.py` (Task 1'in `scored` fabrikasına `source="unknown"` parametresi ekle ve `CandidateTrack(source_type=source, ...)` geçir):

```python
def test_source_cap_limits_dominant_source() -> None:
    """V2 spec §20: aynı source_type aşırı dominant olamaz. length=5, tavan
    ceil(5×0.6)=3: en yüksek skorlu 5 aday taste_neighbor olsa da en fazla 3'ü
    girer, kalan slotları wildcard alır."""
    komsu = [
        scored(f"k{i}", f"ka{i}", 0.9 - i * 0.01, {f"tag{i}": 1.0}, source="taste_neighbor")
        for i in range(5)
    ]
    yaban = [
        scored(f"w{i}", f"wa{i}", 0.5 - i * 0.01, {f"wtag{i}": 1.0}, source="wildcard")
        for i in range(2)
    ]

    selected, counts = select_diverse([*komsu, *yaban], 5)

    kaynaklar = [s.track.source_type for s in selected]
    assert kaynaklar.count("taste_neighbor") == 3
    assert kaynaklar.count("wildcard") == 2
    assert counts["source_cap_relaxed"] == 0


def test_source_cap_relaxes_instead_of_shortening() -> None:
    """Tek kaynaklı havuzda tavan listeyi KISALTMAZ: ikinci geçiş tavansız doldurur
    ve gevşetme sayılır."""
    komsu = [
        scored(f"k{i}", f"ka{i}", 0.9 - i * 0.01, {f"tag{i}": 1.0}, source="taste_neighbor")
        for i in range(6)
    ]

    selected, counts = select_diverse(komsu, 5)

    assert len(selected) == 5
    assert counts["source_cap_relaxed"] == 2  # tavan 3, kalan 2 gevşetmeyle girdi


def test_unknown_source_is_exempt_from_cap() -> None:
    """Plan kararı 3: etiketsiz kaynak ("unknown" — eski yol/test kurulumları) tavana
    tabi değil; davranış Aşama 5 öncesiyle birebir."""
    adaylar = [
        scored(f"u{i}", f"ua{i}", 0.9 - i * 0.01, {f"tag{i}": 1.0})
        for i in range(5)
    ]

    selected, counts = select_diverse(adaylar, 5)

    assert len(selected) == 5
    assert counts["source_cap_relaxed"] == 0
```

- [ ] **Step 2: FAIL doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests/test_recommendation_diversity.py -q`
Expected: FAIL — `KeyError: 'source_cap_relaxed'` / kaynak sayımları tutmaz.

- [ ] **Step 3: Config + diversity.py + whitelist**

`scoring_config.v1.json` `diversity` bölümüne `"max_source_share": 0.6` ekle; `changes_from_design_notes`'a: `"max_source_share (Asama 5, spec §20): secimde tek source_type'in payi ceil(N×0.6) ile sinirli; havuz tek kaynakliysa tavan gevsetilir (liste kisalmaz), unknown muaf."`

`diversity.py` — seçim döngüsünü iki geçişli hale getir:

```python
    import math  # dosya başındaki importlara

    max_source_share = float(config.get("max_source_share", 1.0))
    source_cap = max(1, math.ceil(playlist_length * max_source_share))
    per_source: dict[str, int] = {}

    def _pick(enforce_source_cap: bool) -> None:
        while remaining and len(selected) < playlist_length:
            best_index = -1
            best_value = float("-inf")
            for index, candidate in enumerate(remaining):
                track = candidate.track
                if per_artist.get(track.artist_id, 0) >= max_per_artist:
                    continue
                if track.album_name is not None and per_album.get(
                    (track.artist_id, track.album_name), 0
                ) >= max_per_album:
                    continue
                # "unknown" muaf (plan kararı 3): etiketsiz eski yol davranış değiştirmesin.
                if (
                    enforce_source_cap
                    and track.source_type != "unknown"
                    and per_source.get(track.source_type, 0) >= source_cap
                ):
                    continue
                value = lambda_value * candidate.score - (1.0 - lambda_value) * _redundancy(
                    candidate, selected, redundancy_weights
                )
                # Kesin ">" : eşitlikte önce gelen kazanır — determinizm (TECH_STACK §5.8).
                if value > best_value:
                    best_value = value
                    best_index = index
            if best_index < 0:
                break
            chosen = remaining.pop(best_index)
            selected.append(chosen)
            per_artist[chosen.track.artist_id] = per_artist.get(chosen.track.artist_id, 0) + 1
            if chosen.track.album_name is not None:
                key = (chosen.track.artist_id, chosen.track.album_name)
                per_album[key] = per_album.get(key, 0) + 1
            per_source[chosen.track.source_type] = per_source.get(chosen.track.source_type, 0) + 1

    _pick(enforce_source_cap=True)
    if len(selected) < playlist_length:
        # Tavan listeyi kısaltamaz (spec §20 + plan kararı 3): kalan slotlar tavansız
        # doldurulur; sanatçı/albüm kotaları sert kalır.
        filled_before_relax = len(selected)
        _pick(enforce_source_cap=False)
        counts["source_cap_relaxed"] = len(selected) - filled_before_relax
```

(`counts` başlangıcına `"source_cap_relaxed": 0` ekle. Eski tek `while` döngüsü `_pick`'in içine taşınır — Task 1'in ceza/kota yapısı korunarak.)

`generations.py`: `_LOGGED_METADATA_KEYS`'e `"album_quota_skipped"` ve `"source_cap_relaxed"` ekle (`artist_quota_skipped` listede değilse onu da ekle) — bunlar int sayaçlar, mevcut tip filtresi geçirir.

- [ ] **Step 4: PASS doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests -q` ve pyright.
Expected: tümü yeşil. Golden/e2e testler etkilenmez (aday kurulumları source_type geçmiyor → "unknown" → muaf). `test_generations`'taki log whitelist testi yeni anahtarlarla da tutarlı olmalı (gerekirse whitelist testine anahtarları ekle).

- [ ] **Step 5: Commit**

```bash
git add packages/domain-data/scoring_config.v1.json apps/api/app/services/recommendation/diversity.py apps/api/app/api/v1/generations.py apps/api/tests
git commit -m "feat(api): kaynak-dominansi tavani - gevsetmeli, unknown muaf

V2 spec §20: tek source_type secimde ceil(N×0.6)'yi asamaz; havuz tek
kaynakliysa tavan gevsetilir (liste kisalmaz) ve gevsetme loglanir.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

## Kapsam dışı (sonraki planlar)

- Cluster diversity (§29-5.3) — taste cluster alt sistemi yokken kurulamaz.
- MMR lambda yeniden kalibrasyonu — Faz 6 (değer zaten spec §35'in 0.72'si).
- Aşama 6: playlist-level coverage + swap pass (§21-23).
