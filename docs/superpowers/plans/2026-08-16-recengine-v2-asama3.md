# Recommendation Engine V2 — Aşama 3 (Candidate Generation Policy) Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** V2 spec §29 Aşama 3: her aday `source_type` taşır, `discovery_ratio` aday üretim bütçesini belirler, WILDCARD kaynağı açılır, referans sanatçı bütçesi garanti edilir, affinity'nin tohum sıralaması rolü resmîleşir.

**Architecture:** Saf bir bütçe hesaplayıcı (`generation/budget.py`, ağ yok) discovery_ratio + referans sayısından kaynak-başına çağrı tahsisi üretir; `collect` bu tahsisle altı kaynaktan toplar ve her adayı kaynağıyla etiketler; pipeline üç tohum listesi (referans-komşu, zevk-komşu, wildcard) seçer ve dağılımları metadata'ya yazar. Skorlama DEĞİŞMEZ (novelty 3 kademeli kalır — 6 kademe §16, source_type'ı tüketen ayrı bir iş).

**Tech Stack:** Python 3.12, FastAPI, pytest (asyncio, sahte katalog), pyright. NumPy yok.

**Spec:** `docs/superpowers/specs/2026-08-16-recommendation-engine-v2-design.md` (§8, §9 + birim düzeltmesi, §10, §29 Aşama 3)

## Global Constraints

- Bütçe/oranlar kodda sabit DEĞİL — `packages/domain-data/candidate_config.v1.json`'da yaşar.
- `max_spotify_calls = 59` tavanı korunur; tahsislerin toplamı bunu aşamaz. `CallBudget`/`BudgetShare` mekanizması ve kota devre kesicisi (`asyncio.Event`) aynen kalır.
- Determinizm: tahsis hesabı saf ve tam-sayı aritmetiği; tohum seçimi beraberlikte `provider_artist_id`; dedup ekleme sırası sabit.
- `collect` istisna fırlatmaz; kaynak hataları sayılır ve geçilir.
- Yorum/docstring dili Türkçe; commit mesajları ASCII Türkçe.
- Her task sonunda: `apps/api` içinden `.venv\Scripts\python.exe -m pytest tests -q` tümü yeşil; pyright'ta YENİ hata yok (baseline ~140 ortam import hatası).

## Plan kararları (spec'in çözmediği/çözemediği noktalar — uygulayıcı veri kabul etsin)

1. **Kaynak kümesi** (düzeltilmiş spec §8'in bugünkü veriyle kurulabilir alt kümesi): `user_artist_deep_cut, user_saved, reference_artist, reference_neighbor, taste_neighbor, wildcard`. Sapmalar: spec'in `USER_SAVED_NEIGHBOR`'ı yerine `user_saved` (kayıtlıların komşusunu arayacak ayrı mekanizma yok; kayıtlılar zaten aday); `DISCOVERY_ARTIST` (ikinci derece) ve `GENRE_NEIGHBOR` ertelendi — ikinci derece graf verisi yok, explicit genre zaten pipeline tohum süzgecinin (`filter_tags`) içinde.
2. **Bütçe birimi**: §9 oranları hedef aday sayısı ister; katalog verimi ~8.75 parça/çağrı, arama 10 parça/çağrı — yeterince yakın olduğundan oranlar doğrudan **çağrı kesri** olarak uygulanır (birim düzeltmesinin kabul edilebilir yaklaşıklaması; sapma config açıklamasına yazılır).
3. **Anchor tabloları** (§9'un üç rejiminin 1. karardaki kaynak kümesine indirgenmiş hali, `saved` ve referans rezervi düşüldükten sonraki kalana uygulanır): d=0.0 → deep .60 / neighbor .30 / wildcard .10; d=0.5 → .35/.40/.25; d=1.0 → .10/.45/.45. Ara değerler parçalı-doğrusal.
4. **Referans garantisi**: referans varsa `reference_artist_max = 2` sanatçıya kadar katalog çağrısı (sanatçı başına 4) HER rejimde önceden rezerve edilir; komşu payının yarısı `reference_neighbor` olur.
5. **Affinity → seed budget** (spec §29/3.5): affinity zaten deep-cut sanatçılarını sıralıyor (`_top_artist_ids`); bu görevde referanslar affinity listesinden ayrılıp kendi kaynağına taşınınca rol resmîleşir — ek mekanizma kurulmaz.
6. **WILDCARD mekanizması** (düzeltilmiş spec §10): aynı cache havuzundan (prompt etiketleriyle eşleşmiş) zevk vektörüne kosinüsü EN DÜŞÜK sanatçılar; profil sanatçıları ve diğer tohum listeleri dışlanır.

---

### Task 1: Saf bütçe hesaplayıcı (`source_budget`)

**Files:**
- Create: `apps/api/app/services/generation/budget.py`
- Modify: `packages/domain-data/candidate_config.v1.json` (`reference_artist_max`, `budget_anchors` eklenir; açıklama güncellenir — mevcut anahtarlar bu görevde SİLİNMEZ)
- Test (Create): `apps/api/tests/test_generation_budget.py`

**Interfaces:**
- Consumes: `candidate_config()` (`app.services.generation.candidates`)
- Produces:
  - `CandidateSource(StrEnum)`: `user_artist_deep_cut, user_saved, reference_artist, reference_neighbor, taste_neighbor, wildcard` (modül: `budget.py`)
  - `source_budget(discovery_ratio: float, *, reference_count: int, config: dict) -> dict[str, int]` — anahtarlar: `saved, reference_artist, deep_cut, reference_neighbor, taste_neighbor, wildcard`; değerler çağrı sayısı; toplam == `max_spotify_calls`; `deep_cut` sanatçı-başına-maliyetin (4) katı.

- [ ] **Step 1: Failing testleri yaz** — `tests/test_generation_budget.py` (yeni dosya):

```python
"""Discovery-güdümlü bütçe tahsisi: saf, deterministik, tavana sadık.

Beklenen değerler elle hesaplandı (config: total 59, saved 1, per_artist 4,
anchors plan kararı 3). Tahsis, keşif isteğini havuz kompozisyonuna çevirir —
V2 spec §2.5/§9: discovery yalnızca ranking sinyali olamaz.
"""

from __future__ import annotations

from app.services.generation.budget import source_budget
from app.services.generation.candidates import candidate_config


def alloc(discovery: float, refs: int = 0) -> dict[str, int]:
    return source_budget(discovery, reference_count=refs, config=candidate_config())


def test_balanced_discovery_without_reference() -> None:
    result = alloc(0.5)

    assert result == {
        "saved": 1,
        "reference_artist": 0,
        "deep_cut": 20,       # int(58*.35)=20 -> 5 sanatçı
        "reference_neighbor": 0,
        "taste_neighbor": 23, # kalan
        "wildcard": 15,       # int(58*.25+0.5)
    }
    assert sum(result.values()) == candidate_config()["max_spotify_calls"]


def test_low_discovery_favours_deep_cuts() -> None:
    result = alloc(0.2)

    assert result["deep_cut"] == 28   # f=.50 -> int(29)//4=7 sanatçı
    assert result["wildcard"] == 9    # f=.16 -> int(9.28+0.5)
    assert result["taste_neighbor"] == 21
    assert sum(result.values()) == 59


def test_high_discovery_favours_wildcard() -> None:
    result = alloc(0.9)

    assert result["deep_cut"] == 8    # f=.15 -> 2 sanatçı
    assert result["wildcard"] == 24   # f=.41
    assert result["taste_neighbor"] == 26
    assert result["deep_cut"] < result["wildcard"]


def test_reference_reserve_survives_every_regime() -> None:
    """Spec §10 REFERENCE_ARTIST: referans bütçesi rejimden bağımsız garanti."""
    for discovery in (0.0, 0.5, 1.0):
        result = alloc(discovery, refs=1)
        assert result["reference_artist"] == 4, f"discovery={discovery}"
        assert result["reference_neighbor"] > 0
        assert sum(result.values()) == 59


def test_reference_split_at_balanced() -> None:
    result = alloc(0.5, refs=1)

    assert result == {
        "saved": 1,
        "reference_artist": 4,
        "deep_cut": 16,       # kalan 54: int(18.9)//4=4 sanatçı
        "reference_neighbor": 12,  # komşu 24'ün yarısı
        "taste_neighbor": 12,
        "wildcard": 14,       # int(13.5+0.5)
    }


def test_reference_count_is_capped() -> None:
    """reference_artist_max=2: kullanıcı 10 sanatçı ansa da rezerv 2×4=8'i aşmaz."""
    assert alloc(0.5, refs=10)["reference_artist"] == 8


def test_deep_cut_is_whole_artist_multiple_and_ratio_is_clamped() -> None:
    for discovery in (-0.3, 0.0, 0.37, 0.5, 0.73, 1.0, 1.4):
        result = alloc(discovery)
        assert result["deep_cut"] % 4 == 0, f"discovery={discovery}"
        assert all(value >= 0 for value in result.values())
        assert sum(result.values()) == 59


def test_allocation_is_deterministic() -> None:
    assert alloc(0.42, refs=1) == alloc(0.42, refs=1)
```

- [ ] **Step 2: FAIL doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests/test_generation_budget.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.generation.budget'`

- [ ] **Step 3: Config anahtarlarını ekle**

`packages/domain-data/candidate_config.v1.json`'a ekle (mevcut anahtarlar durur):

```json
  "reference_artist_max": 2,
  "budget_anchors": {
    "0.0": {"deep_cut": 0.60, "neighbor": 0.30, "wildcard": 0.10},
    "0.5": {"deep_cut": 0.35, "neighbor": 0.40, "wildcard": 0.25},
    "1.0": {"deep_cut": 0.10, "neighbor": 0.45, "wildcard": 0.45}
  }
```

`description` alanına ekle: `"Asama 3 (2026-08-16, V2 spec §9): discovery_ratio kaynak paylarini belirler — budget_anchors parcali-dogrusal interpolasyonla cagri kesirlerine cevrilir (spec oranlari aday sayisi ister; katalog ~8.75 vs arama 10 parca/cagri yakin oldugundan kesirler dogrudan cagriya uygulanir, bilincli yaklasiklama). reference_artist_max: referans katalog rezervi tavani (sanatci basina 1+albums_per_artist cagri)."`

- [ ] **Step 4: `budget.py`'yi yaz**

```python
"""Discovery-güdümlü aday bütçesi (V2 spec §9, Aşama 3).

Saf: ağ yok, DB yok, tam-sayı aritmetiği — `collect` tahsisle çağrılır, hesabı
burada yapılır ki politika ağsız test edilebilsin. Discovery artık yalnızca
ranking sinyali değil (spec §2.5): havuzun kompozisyonunu bu modül belirler.

Oranlar çağrı kesri olarak uygulanır (spec §9 birim düzeltmesinin bilinçli
yaklaşıklaması — verimler yakın: katalog ~8.75, arama 10 parça/çağrı).
"""

from __future__ import annotations

from enum import StrEnum


class CandidateSource(StrEnum):
    """Aday kaynak etiketi (V2 spec §8'in kurulabilir çekirdeği).

    Spec'ten sapmalar plan kararı 1'de: USER_SAVED_NEIGHBOR yerine user_saved,
    DISCOVERY_ARTIST/GENRE_NEIGHBOR ertelendi (veri kaynağı yok / süzgeçte örtük).
    """

    user_artist_deep_cut = "user_artist_deep_cut"
    user_saved = "user_saved"
    reference_artist = "reference_artist"
    reference_neighbor = "reference_neighbor"
    taste_neighbor = "taste_neighbor"
    wildcard = "wildcard"


def _interpolated_fractions(
    discovery_ratio: float, anchors: dict[str, dict[str, float]]
) -> dict[str, float]:
    """Anchor tabloları arasında parçalı-doğrusal karışım; uçlarda kıskaçlanır."""
    points = sorted((float(key), value) for key, value in anchors.items())
    clamped = max(points[0][0], min(discovery_ratio, points[-1][0]))
    for (d0, f0), (d1, f1) in zip(points, points[1:]):
        if d0 <= clamped <= d1:
            t = 0.0 if d1 == d0 else (clamped - d0) / (d1 - d0)
            return {key: f0[key] + t * (f1[key] - f0[key]) for key in f0}
    return dict(points[-1][1])


def source_budget(
    discovery_ratio: float, *, reference_count: int, config: dict
) -> dict[str, int]:
    """Kaynak başına çağrı tahsisi. Toplam DAİMA max_spotify_calls.

    Sıra: saved sabiti ve referans rezervi (spec §10 garanti) önce düşülür;
    kalan, anchor kesirleriyle deep_cut/komşu/wildcard'a bölünür. deep_cut tam
    sanatçıya yuvarlanır (sanatçı başına 1 albüm listesi + albums_per_artist
    parça çağrısı); artıklar komşuya akar — arama çağrısı en bölünebilir birim.
    """
    total = int(config["max_spotify_calls"])
    per_artist = 1 + int(config["albums_per_artist"])
    saved = min(int(config["saved_call_share"]), total)
    reference_artist = min(reference_count, int(config["reference_artist_max"])) * per_artist
    reference_artist = min(reference_artist, total - saved)
    remaining = total - saved - reference_artist

    fractions = _interpolated_fractions(discovery_ratio, config["budget_anchors"])
    max_deep_artists = min(remaining // per_artist, int(config["max_artists"]))
    deep_artists = min(int(remaining * fractions["deep_cut"]) // per_artist, max_deep_artists)
    deep_cut = deep_artists * per_artist
    wildcard = min(int(remaining * fractions["wildcard"] + 0.5), remaining - deep_cut)
    neighbor = remaining - deep_cut - wildcard

    if reference_count > 0:
        reference_neighbor = neighbor // 2
        taste_neighbor = neighbor - reference_neighbor
    else:
        reference_neighbor = 0
        taste_neighbor = neighbor

    return {
        "saved": saved,
        "reference_artist": reference_artist,
        "deep_cut": deep_cut,
        "reference_neighbor": reference_neighbor,
        "taste_neighbor": taste_neighbor,
        "wildcard": wildcard,
    }
```

- [ ] **Step 5: PASS doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests/test_generation_budget.py -q` sonra tam suite + pyright.
Expected: yeni testler dahil tümü yeşil (bu görev mevcut davranışı değiştirmez — `source_budget` henüz tüketilmiyor; tüketim Task 2'de).

- [ ] **Step 6: Commit**

```bash
git add packages/domain-data/candidate_config.v1.json apps/api/app/services/generation/budget.py apps/api/tests/test_generation_budget.py
git commit -m "feat(api): discovery-gudumlu kaynak butcesi - saf tahsis hesaplayici

V2 spec §9/§29 Asama 3: discovery_ratio cagri paylarini belirliyor;
referans rezervi her rejimde garanti; deep_cut tam sanatciya yuvarlanir.
Henuz tuketilmiyor - collect baglantisi sonraki gorev.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 2: `collect` tahsisle çalışır; her aday kaynağıyla etiketlenir

**Files:**
- Modify: `apps/api/app/services/generation/candidates.py` (collect imzası + iç yapı, `_collect_similar`→`_collect_search`, `_top_artist_ids` priority→exclude, `CandidateCollection.source_by_track_id`, `select_wildcard_seeds`)
- Modify: `apps/api/app/services/generation/pipeline.py:161-169` (tahsis hesabı + yeni collect çağrısı — bu görevde tek komşu listesi korunur, wildcard tohumları Task 3'te)
- Modify: `packages/domain-data/candidate_config.v1.json` (`artist_catalog_call_share` ve `similar_call_share` SİLİNİR — tahsis artık `source_budget`'tan; açıklama güncellenir)
- Test: `apps/api/tests/test_generation_candidates.py`, `apps/api/tests/test_generation_pipeline.py`

**Interfaces:**
- Consumes: `source_budget`, `CandidateSource` (Task 1)
- Produces (Task 3 bunlara güvenir):
  - `collect(catalog, profile, intent, *, budget: CallBudget, allocations: dict[str, int], taste_seeds: list[CachedArtist] | None = None, reference_seeds: list[CachedArtist] | None = None, wildcard_seeds: list[CachedArtist] | None = None, reference_artist_ids: list[str] | None = None) -> CandidateCollection`
  - `CandidateCollection.source_by_track_id: dict[str, str]` (provider_track_id → CandidateSource değeri; yalnızca nihai `tracks` için)
  - `select_wildcard_seeds(cached, profile, *, limit: int, exclude_ids: frozenset[str] = frozenset()) -> list[CachedArtist]`
  - stats anahtarları: `from_reference_artist, from_deep_cut, from_saved, from_reference_neighbor, from_taste_neighbor, from_wildcard, source_errors, spotify_calls, budget_exhausted, quota_exhausted`

- [ ] **Step 1: Failing testleri yaz** — `tests/test_generation_candidates.py`:

Mevcut `collect(...)` çağrılarını yeni imzaya taşı (örn. `test_collect_gathers_from_all_sources` şu hale gelir) ve yeni testleri ekle:

```python
from app.services.generation.budget import source_budget
from app.services.generation.candidates import select_wildcard_seeds

def default_alloc(refs: int = 0) -> dict[str, int]:
    return source_budget(INTENT.discovery_ratio, reference_count=refs, config=candidate_config())


def test_collect_gathers_from_all_sources() -> None:
    catalog = FakeCatalog()
    result = asyncio.run(
        collect(
            catalog, PROFILE, INTENT,
            budget=CallBudget(59),
            allocations=default_alloc(),
            taste_seeds=SEEDS,
        )
    )

    ids = {t.provider_id for t in result.tracks}
    assert "t-saved" in ids
    assert "t-search" in ids
    assert any(i.startswith("t-al-") for i in ids)


def test_every_final_track_carries_a_source_label() -> None:
    """V2 spec §8: her aday source_type ile gelir; nihai listedeki her parça haritada."""
    catalog = FakeCatalog()
    result = asyncio.run(
        collect(
            catalog, PROFILE, INTENT,
            budget=CallBudget(59),
            allocations=default_alloc(),
            taste_seeds=SEEDS,
        )
    )

    sources = result.source_by_track_id
    assert {t.provider_id for t in result.tracks} <= set(sources)
    assert sources["t-saved"] == "user_saved"
    assert sources["t-search"] == "taste_neighbor"
    assert any(value == "user_artist_deep_cut" for value in sources.values())


def test_reference_artist_tracks_are_labelled_and_reserved() -> None:
    """Referans sanatçının kataloğu kendi payından okunur ve etiketi reference_artist."""
    catalog = FakeCatalog()
    result = asyncio.run(
        collect(
            catalog, PROFILE, INTENT,
            budget=CallBudget(59),
            allocations=default_alloc(refs=1),
            taste_seeds=None,
            reference_seeds=SEEDS,
            reference_artist_ids=["ref1"],
        )
    )

    assert "albums:ref1" in catalog.calls
    assert result.source_by_track_id["t-al-ref1"] == "reference_artist"
    assert result.source_by_track_id["t-search"] == "reference_neighbor"
    assert int(result.stats["from_reference_artist"]) >= 1


def test_wildcard_seeds_are_searched_and_labelled() -> None:
    catalog = FakeCatalog()
    wild = [CachedArtist(provider_artist_id="w1", name="Uzak", tags={"punk": 1.0})]
    result = asyncio.run(
        collect(
            catalog, PROFILE, INTENT,
            budget=CallBudget(59),
            allocations=default_alloc(),
            wildcard_seeds=wild,
        )
    )

    assert result.source_by_track_id["t-search"] == "wildcard"
    assert int(result.stats["from_wildcard"]) == 1


def test_select_wildcard_seeds_prefers_taste_distant_artists() -> None:
    """Plan kararı 6: wildcard = prompt'a uyan (SQL süzgeci) ama zevke EN UZAK sanatçı."""
    cached = [
        CachedArtist(provider_artist_id="yakin", name="Yakın", tags={"indie_folk": 1.0}),
        CachedArtist(provider_artist_id="uzak", name="Uzak", tags={"metal": 1.0}),
        CachedArtist(provider_artist_id="a1", name="Profilde", tags={"metal": 1.0}),
    ]

    seeds = select_wildcard_seeds(cached, PROFILE, limit=1)

    assert [s.provider_artist_id for s in seeds] == ["uzak"]  # a1 profilde, yakin zevke yakın


def test_select_wildcard_seeds_respects_exclusions() -> None:
    cached = [
        CachedArtist(provider_artist_id="uzak", name="Uzak", tags={"metal": 1.0}),
        CachedArtist(provider_artist_id="uzak2", name="Uzak2", tags={"hip_hop": 1.0}),
    ]

    seeds = select_wildcard_seeds(cached, PROFILE, limit=2, exclude_ids=frozenset({"uzak"}))

    assert [s.provider_artist_id for s in seeds] == ["uzak2"]
```

Dosyadaki diğer `collect` çağrılarını (`test_collect_respects_budget`, hata/kota/dedup testleri) aynı desenle `allocations=default_alloc()` + `taste_seeds=` geçecek şekilde güncelle; bütçe-kısıt testlerinde tavan iddialarını `CallBudget(N)` küçük değerleriyle kurmaya devam et (tahsis payı `budget.reserve` üzerinden hâlâ toplam tavana tabidir).

`tests/test_generation_pipeline.py`: `test_reference_artist_steers_intent_and_seeds` iddiasını sıralama yerine üyeliğe çevir: `assert "Punk Komşu" in catalog.searched` (Task 3'te birden çok arama kaynağı eşzamanlı koşacağından indeks iddiası kırılgan; docstring'i güncelle).

- [ ] **Step 2: FAIL doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests/test_generation_candidates.py -q`
Expected: FAIL — `collect() got an unexpected keyword argument 'allocations'` / `source_by_track_id` yok.

- [ ] **Step 3: `candidates.py`'yi yeniden yapılandır**

1. Import: `from app.services.generation.budget import CandidateSource` (dairesel import YOK: budget.py candidates'tan import etmiyor — `candidate_config` çağıran taraftan config dict alır).
2. `CandidateCollection`'a alan ekle:

```python
    # provider_track_id -> CandidateSource değeri; yalnızca nihai tracks kapsanır.
    # Birinci kademe dedup'ta ilk gelen kaynak kazanır (tanıdık kaynak etiketi
    # yenilikçi olandan önce eklenir — novelty semantiğiyle tutarlı).
    source_by_track_id: dict[str, str] = field(default_factory=dict)
```

3. `_top_artist_ids`'te `priority` parametresini `exclude: set[str] | None = None` ile değiştir: referanslar artık kendi kaynağında; affinity listesi onları İÇERMEZ:

```python
def _top_artist_ids(profile: UserProfile, limit: int, *, exclude: set[str] | None = None) -> list[str]:
    """Affinity'si en yüksek sanatçılar (seed budget'ın sahibi — spec §6/§29-3.5).
    Beraberlikte id: determinizm zorunlu. `exclude`: referans sanatçılar kendi
    kaynağından (reference_artist) okunur, deep-cut payını yemez."""
    banned = exclude or set()
    ranked = sorted(profile.artist_affinity.items(), key=lambda kv: (-kv[1], kv[0]))
    return [artist_id for artist_id, _ in ranked if artist_id not in banned][:limit]
```

4. `_collect_similar`'ı `_collect_search`'e çevir (gövde aynı; docstring "arama tabanlı kaynakların ortak toplayıcısı: reference_neighbor / taste_neighbor / wildcard aynı mekanik, farklı tohum listesi ve etiket").
5. `select_wildcard_seeds` ekle (select_similar_seeds'in altına):

```python
def select_wildcard_seeds(
    cached: list[CachedArtist],
    profile: UserProfile,
    *,
    limit: int,
    exclude_ids: frozenset[str] = frozenset(),
) -> list[CachedArtist]:
    """Zevke EN UZAK cache sanatçıları (saf) — V2 spec §10 WILDCARD.

    Havuz zaten prompt etiketleriyle süzülmüş geldiğinden (artists_matching_tags)
    "prompta makul uyum" örtük; wildcard ekseni zevk mesafesidir. related-artists
    API'si kalktığı (Şubat 2026) ve genre araması kaldırıldığı için tek gerçekçi
    kaynak bu. Profil sanatçıları ve diğer tohum listeleri dışlanır; artan
    kosinüs + id ile deterministik.
    """
    ranked = sorted(
        (
            a
            for a in cached
            if a.provider_artist_id not in profile.artist_affinity
            and a.provider_artist_id not in exclude_ids
        ),
        key=lambda a: (cosine(profile.taste_vector, a.tags), a.provider_artist_id),
    )
    return ranked[:limit]
```

6. `collect`'i yeni imzaya geçir. İskelet (mevcut yardımcılar korunur; kritik farklar: tahsisten rezerv, referans kataloğu ayrı, üç arama kaynağı, kaynak etiketli `add`):

```python
async def collect(
    catalog: CatalogReader,
    profile: UserProfile,
    intent: PromptIntent,
    *,
    budget: CallBudget,
    allocations: dict[str, int],
    taste_seeds: list[CachedArtist] | None = None,
    reference_seeds: list[CachedArtist] | None = None,
    wildcard_seeds: list[CachedArtist] | None = None,
    reference_artist_ids: list[str] | None = None,
) -> CandidateCollection:
    """Aday havuzunu tahsise göre toplar (V2 spec §9). İstisna fırlatmaz."""
    config = candidate_config()
    per_artist_cost = _ARTIST_LIST_CALL + int(config["albums_per_artist"])

    saved_share = budget.reserve(int(allocations["saved"]))
    reference_catalog_share = budget.reserve(int(allocations["reference_artist"]))
    reference_search_share = budget.reserve(int(allocations["reference_neighbor"]))
    taste_search_share = budget.reserve(int(allocations["taste_neighbor"]))
    wildcard_share = budget.reserve(int(allocations["wildcard"]))
    catalog_share = budget.reserve(int(allocations["deep_cut"]))

    reference_ids = list(reference_artist_ids or [])[: reference_catalog_share.capacity // per_artist_cost]
    deep_artist_ids = _top_artist_ids(
        profile, catalog_share.capacity // per_artist_cost, exclude=set(reference_ids)
    )

    semaphore = asyncio.Semaphore(int(config["fetch_concurrency"]))
    quota = asyncio.Event()
    albums_per_artist = int(config["albums_per_artist"])
    search_limit = int(config["search_limit"])
    (
        reference_catalog_result,
        catalog_result,
        saved_result,
        reference_search_result,
        taste_search_result,
        wildcard_result,
    ) = await asyncio.gather(
        _collect_artist_catalog(
            catalog, reference_ids, albums_per_artist=albums_per_artist,
            share=reference_catalog_share, semaphore=semaphore, quota=quota,
        ),
        _collect_artist_catalog(
            catalog, deep_artist_ids, albums_per_artist=albums_per_artist,
            share=catalog_share, semaphore=semaphore, quota=quota,
        ),
        _collect_saved(catalog, share=saved_share, semaphore=semaphore, quota=quota),
        _collect_search(
            catalog, reference_seeds or [], limit=search_limit,
            share=reference_search_share, semaphore=semaphore, quota=quota,
        ),
        _collect_search(
            catalog, taste_seeds or [], limit=search_limit,
            share=taste_search_share, semaphore=semaphore, quota=quota,
        ),
        _collect_search(
            catalog, wildcard_seeds or [], limit=search_limit,
            share=wildcard_share, semaphore=semaphore, quota=quota,
        ),
    )

    collected: dict[str, ProviderTrack] = {}
    sources: dict[str, str] = {}
    stats: dict[str, int | bool] = {
        "from_reference_artist": 0,
        "from_deep_cut": 0,
        "from_saved": 0,
        "from_reference_neighbor": 0,
        "from_taste_neighbor": 0,
        "from_wildcard": 0,
        "source_errors": 0,
    }

    def add(tracks: list[ProviderTrack], counter: str, source: CandidateSource) -> None:
        for track in tracks:
            if not track.provider_id or track.provider_id in collected:
                continue
            collected[track.provider_id] = track
            sources[track.provider_id] = source.value
            stats[counter] = int(stats[counter]) + 1

    # Ekleme sırası sabit ve tanıdıktan yeniye: dedup'ta ilk gelen etiketi kazanır.
    add(reference_catalog_result[0], "from_reference_artist", CandidateSource.reference_artist)
    add(catalog_result[0], "from_deep_cut", CandidateSource.user_artist_deep_cut)
    add(saved_result[0], "from_saved", CandidateSource.user_saved)
    add(reference_search_result[0], "from_reference_neighbor", CandidateSource.reference_neighbor)
    add(taste_search_result[0], "from_taste_neighbor", CandidateSource.taste_neighbor)
    add(wildcard_result[0], "from_wildcard", CandidateSource.wildcard)

    stats["source_errors"] = (
        reference_catalog_result[1] + catalog_result[1] + saved_result[1]
        + reference_search_result[1] + taste_search_result[1] + wildcard_result[1]
    )
    stats["spotify_calls"] = budget.spent
    stats["budget_exhausted"] = budget.exhausted
    stats["quota_exhausted"] = quota.is_set()

    tracks = sorted(
        _dedup_by_version(list(collected.values())), key=lambda t: t.provider_id or ""
    )
    kept_ids = {t.provider_id for t in tracks}
    return CandidateCollection(
        tracks=tracks,
        stats=stats,
        source_by_track_id={tid: src for tid, src in sources.items() if tid in kept_ids},
    )
```

Modül docstring'indeki pay aritmetiği paragrafını güncelle: paylar artık sabit değil, `source_budget` tahsisinden gelir; "affordable_artists / mark_short" mantığı tahsis zaten tam-sanatçı geldiği için sadeleşir (eski `if len(artist_ids) > affordable_artists: budget.mark_short()` bloğu kalkar — tahsis üstü sanatçı kesimi artık `_top_artist_ids(limit=...)` içinde).

7. Config'ten `artist_catalog_call_share` ve `similar_call_share` anahtarlarını sil; `description`'a ekle: `"artist_catalog_call_share ve similar_call_share kaldirildi (Asama 3): paylar source_budget tahsisinden gelir."` (`saved_call_share`, `max_artists`, `albums_per_artist`, `search_limit`, `fetch_concurrency`, `similar_candidate_pool`, `similar_artist_count` durur — sonuncusu Task 3'te ele alınır.)

- [ ] **Step 4: pipeline'ı asgari bağla** (`pipeline.py:161-169`)

```python
    allocations = source_budget(
        intent.discovery_ratio, reference_count=len(reference_ids), config=config
    )
    budget = CallBudget(int(config["max_spotify_calls"]))
    collection = await collect(
        catalog,
        profile,
        intent,
        budget=budget,
        allocations=allocations,
        # Geçiş durumu (Task 3'e kadar): tek komşu listesi bugünkü gibi çapaya göre
        # tek kaynaktan verilir; wildcard tohumları Task 3'te seçilecek.
        taste_seeds=None if reference_vector else similar_seeds,
        reference_seeds=similar_seeds if reference_vector else None,
        reference_artist_ids=reference_ids or None,
    )
```

Import satırına `from app.services.generation.budget import source_budget` ekle. DİKKAT sıra: `allocations = source_budget(...)` hesabı TOHUM SEÇİM BLOĞUNUN ÜSTÜNE taşınır (bugün tohumlar :136-159'da, bütçe :161'de kuruluyor — tohum limiti tahsise bağlanacağı için tahsis önce gelmeli). Tohum limiti: `select_similar_seeds(..., limit=allocations["reference_neighbor"] + allocations["taste_neighbor"], ...)` (sabit `similar_artist_count` yerine — anahtar Task 3'te kaldırılacak).

- [ ] **Step 5: PASS doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests -q` ve pyright.
Expected: tümü yeşil. Özellikle kota/bütçe/dedup candidates testleri yeni imzayla geçmeli; pipeline testlerinde arama üyelik iddiası yeşil.

- [ ] **Step 6: Commit**

```bash
git add packages/domain-data/candidate_config.v1.json apps/api/app/services/generation apps/api/tests
git commit -m "feat(api): collect tahsisle calisiyor - source_type etiketleri ve referans rezervi

V2 spec §8/§9: alti kaynak, her aday kaynagiyla etiketli; referans katalogu
kendi payindan okunur, affinity listesi referanslari icermez. Sabit paylar
config'ten kalkti - tahsis source_budget'tan.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 3: Pipeline'da üç tohum listesi, wildcard ve kaynak dağılımı metadata'sı

**Files:**
- Modify: `apps/api/app/services/generation/pipeline.py` (tohum seçimi bloğu :136-159, `_to_candidate`, metadata)
- Modify: `apps/api/app/services/recommendation/models.py` (`CandidateTrack.source_type`)
- Modify: `packages/domain-data/candidate_config.v1.json` (`similar_artist_count` silinir)
- Test: `apps/api/tests/test_generation_pipeline.py`

**Interfaces:**
- Consumes: Task 2'nin `collect` imzası, `select_similar_seeds` / `select_wildcard_seeds`, `source_budget`
- Produces:
  - `CandidateTrack.source_type: str = "unknown"` (saf katman; enum İTHAL ETMEZ — generation→recommendation yönlü bağımlılık korunur)
  - `PipelineResult.metadata["allocations"]: dict[str, int]`, `metadata["final_source_distribution"]: dict[str, int]`

- [ ] **Step 1: Failing testleri yaz** — `tests/test_generation_pipeline.py` (dosyanın mevcut Fake desenlerini kullan — `FakeArtistRepo`, `FakeCatalog`, `run(...)`):

```python
def test_high_discovery_searches_wildcard_seeds() -> None:
    """Yüksek keşif isteğinde zevke uzak cache sanatçısı da aranmalı (V2 spec §10)."""
    intent = INTENT.model_copy(update={"discovery_ratio": 0.9})

    class PoolRepo(FakeArtistRepo):
        async def artists_matching_tags(self, provider: str, tags: list, *, limit: int):
            return [
                CachedArtist(provider_artist_id="p-yakin", name="Zevke Yakın",
                             tags={"indie_folk": 1.0, "melancholic": 0.8}),
                CachedArtist(provider_artist_id="p-uzak", name="Zevke Uzak",
                             tags={"melancholic": 0.9, "metal": 1.0}),
            ]

    class SearchLog(FakeCatalog):
        def __init__(self) -> None:
            super().__init__()
            self.searched: list[str] = []

        async def search_tracks(self, query, limit: int, *, offset: int = 0):
            self.searched.append(query.artist_name)
            return []

    catalog = SearchLog()
    repo = PoolRepo({}, {})

    asyncio.run(run(catalog, [SNAPSHOT], TAGS, CONFIDENCE, intent, artists=repo))

    assert "Zevke Uzak" in catalog.searched, "wildcard tohumu aranmadı"


def test_metadata_reports_allocations_and_final_source_distribution() -> None:
    catalog = FakeCatalog()
    result = asyncio.run(run(catalog, [SNAPSHOT], TAGS, CONFIDENCE, INTENT))

    allocations = result.metadata["allocations"]
    assert sum(allocations.values()) == candidate_config()["max_spotify_calls"]
    distribution = result.metadata["final_source_distribution"]
    assert isinstance(distribution, dict)
    assert all(isinstance(v, int) for v in distribution.values())
```

(Testlerin başındaki import bloğuna `from app.services.generation.candidates import candidate_config` ve `CachedArtist` zaten varsa dokunma; `run` yardımcı imzası dosyada mevcut.)

- [ ] **Step 2: FAIL doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests/test_generation_pipeline.py -q`
Expected: FAIL — wildcard aranmıyor / metadata anahtarları yok.

- [ ] **Step 3: models + pipeline**

1. `models.py` — `CandidateTrack`'e alan ekle (tags'in üstüne):

```python
    # V2 spec §8: adayın hangi kaynaktan geldiği (CandidateSource değeri). Saf katman
    # enum'u İTHAL ETMEZ (bağımlılık yönü generation -> recommendation); "unknown"
    # yalnızca test/eski-yol kurulumları için.
    source_type: str = "unknown"
```

(dataclass alan sırası: default'lu alanlar default'suzlardan sonra — mevcut yapı zaten default'lu bölgede, `tags`'ten önce eklenebilir.)

2. `pipeline.py` tohum bloğunu (:136-159) şuna genişlet:

```python
    allocations = source_budget(
        intent.discovery_ratio, reference_count=len(reference_ids), config=config
    )

    # Üç tohum listesi (V2 spec §8): referans-komşu (çapa=referans), wildcard
    # (zevke en uzak) ve zevk-komşu (çapa=zevk). Listeler ayrık — aynı sanatçı iki
    # kaynaktan aranıp çağrı israf etmesin. Seçim sırası ref → wildcard → taste:
    # wildcard havuzun UZAK ucundan, taste YAKIN ucundan seçer; küçük havuzda
    # taste önce seçseydi tüm havuzu yutup wildcard'ı aç bırakırdı (politikanın
    # yeni kaldıracı wildcard — kıt olan o korunur).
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
            if reference_vector:
                reference_seeds = select_similar_seeds(
                    cached, profile,
                    limit=int(allocations["reference_neighbor"]),
                    anchor=reference_vector,
                )
            taken = {a.provider_artist_id for a in reference_seeds}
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
```

Import satırını güncelle: `select_wildcard_seeds` eklenir. Task 2'nin geçiş bloğu (taste/reference tek liste) bu blokla değiştirilir.

3. `_to_candidate` imzasına `source_by_track_id: dict[str, str]` ekle ve alanı doldur:

```python
        source_type=source_by_track_id.get(track.provider_id, "unknown"),
```

Çağrı yeri: `_to_candidate(track, tags_by_artist, confidence_by_artist, collection.source_by_track_id)`.

4. Metadata (PipelineResult dönüşünden önce):

```python
    metadata["allocations"] = dict(allocations)
    distribution: dict[str, int] = {}
    for scored in result.tracks:
        distribution[scored.track.source_type] = distribution.get(scored.track.source_type, 0) + 1
    # Deterministik okunabilirlik: anahtarlar sıralı.
    metadata["final_source_distribution"] = dict(sorted(distribution.items()))
```

5. Config: `similar_artist_count` anahtarını sil (tek tüketicisi eski sabit tohum limitiydi); `description`'a `"similar_artist_count kaldirildi (Asama 3): tohum limitleri tahsisten gelir."` ekle. `grep -rn "similar_artist_count" apps/api --include=*.py` boş dönmeli.

- [ ] **Step 4: PASS doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests -q` ve pyright.
Expected: tümü yeşil. `test_reference_artist_steers_intent_and_seeds` üyelik iddiasıyla geçmeli (referans-komşu tohumu aranıyor).

- [ ] **Step 5: Commit**

```bash
git add packages/domain-data/candidate_config.v1.json apps/api/app/services/generation apps/api/app/services/recommendation/models.py apps/api/tests
git commit -m "feat(api): wildcard kaynagi + uc tohum listesi + kaynak dagilimi metadata'si

V2 spec §8/§10: wildcard = prompt suzgecinden gecmis, zevke en uzak cache
sanatcilari; adaylar source_type tasir; allocations ve final kaynak dagilimi
metadata'da (spec §28 kismi).

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

## Kapsam dışı (sonraki planlar)

- Novelty'nin source_type tüketen 6 kademeli hali (spec §16) — scorer değişikliği, ayrı iş.
- `COLLABORATOR` / `ERA_NEIGHBOR` / `USER_GRAPH` / `GENRE_NEIGHBOR` / `DISCOVERY_ARTIST` kaynakları (veri yok / ertelendi).
- Diversity kuralı "aynı source_type aşırı dominant olamaz" (spec §20) — Aşama 5.
- Aşama 4+: TrackSemanticProfile, feature-level confidence, uncertainty penalty, coverage swap.
