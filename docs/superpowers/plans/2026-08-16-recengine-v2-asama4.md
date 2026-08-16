# Recommendation Engine V2 — Aşama 4 Çekirdeği (Uncertainty Penalty + Source-Tabanlı Novelty) Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Global metadata çarpanı yerine additif uncertainty penalty (spec §17, §29 Aşama 4 madde 5) ve Aşama 3'ün `source_type` verisini tüketen kademeli novelty merdiveni (spec §16).

**Architecture:** İki bağımsız, küçük scoring değişikliği. Ceza `score_track`'in kuyruğunda çarpan yerine çıkarma olur ve breakdown'da görünür; novelty, bilinen-parça/bilinen-sanatçı kontrollerinden sonra adayın kaynak etiketine bakar. Her iki değer kümesi de config'te yaşar.

**Tech Stack:** Python 3.12, pytest, pyright. NumPy yok.

**Spec:** `docs/superpowers/specs/2026-08-16-recommendation-engine-v2-design.md` (§16, §17, §27, §29 Aşama 4, §35)

## Global Constraints

- Değerler kodda sabit DEĞİL — `packages/domain-data/scoring_config.v1.json`.
- Skor [0,1] aralığında kalır (`max(0, total - penalty)`); motor deterministik; istisna fırlatmaz; `recommendation/` saf.
- `ScoredTrack.components` breakdown'ı `uncertainty_penalty` girdisini taşır (spec §27); `pipeline._explain` yalnızca `_COMPONENT_LABELS`'taki adları gösterdiğinden ceza açıklamaya sızmaz — etiket EKLENMEZ.
- Yorum dili Türkçe; commit'ler ASCII Türkçe.
- Her task sonunda: `apps/api` içinden `.venv\Scripts\python.exe -m pytest tests -q` tümü yeşil; pyright'ta yeni hata yok (baseline ~140 ortam import hatası).

## Plan kararları

1. **Aşama 4'ün madde 1-4'ü (ArtistSemanticProfile/TrackSemanticProfile model sınıfları, unknown modelleme, feature-level confidence) ERTELENDİ**: track-level semantik veri kaynağı hâlâ tanımsız (düzeltilmiş spec §7 notu); tek gerçek confidence kaynağı artist `tag_confidence` iken feature-level confidence global olana çöker — kaynak gelince yapılır. Bu plan yalnızca kurulabilir çekirdeği (madde 5 + §16) alır.
2. **Ceza formülü**: `penalty = max_penalty × (1 − tag_confidence)`; `max_penalty = 0.08` (spec §35). Eski çarpan (`total × (0.7 + 0.3×conf)`) azami %30 kesiyordu — 0.08 additif tavan çok daha yumuşak; yapısal değişiklik doğru, değer Faz 6'da golden'la kalibre edilecek (spec §17 kalibrasyon notu). `metadata.confidence_floor` anahtarı silinir (tek tüketicisi bu çarpandı).
3. **Novelty merdiveni** (spec §16'nın kurulabilir hali): parça biliniyor → 0.0; sanatçı biliniyor → 0.3; değilse kaynak konuşur: `user_saved 0.0, user_artist_deep_cut 0.3, reference_artist 0.3, reference_neighbor 0.55, taste_neighbor 0.55, wildcard 0.9`; etiketsiz kaynak (`unknown`) → 1.0 (Aşama 3 öncesi "ikisi de yeni" davranışıyla aynı — eski test kurulumları anlamlı kalır). Spec'in "çok dinlediği 0.05" (dinlenme sayısı yok) ve "second-degree 0.75" (graf yok) kademeleri ertelendi. `reference_artist = 0.3` bilinçli: kullanıcı adını verdiyse sevdiği sanatçının bilinmeyen parçası gibi davranılır.

---

### Task 1: Additif uncertainty penalty — global çarpan kalkar

**Files:**
- Modify: `packages/domain-data/scoring_config.v1.json` (`metadata.confidence_floor` silinir; `uncertainty.max_penalty = 0.08` eklenir; changes notu)
- Modify: `apps/api/app/services/recommendation/scoring.py` (`score_track` kuyruğu)
- Test: `apps/api/tests/test_recommendation_scoring.py`

**Interfaces:**
- Consumes: mevcut `score_track(track, profile, intent, reference_vector=None)` yapısı
- Produces: `ScoredTrack.components["uncertainty_penalty"]: float` (her skorlamada mevcut); `scoring_config()["uncertainty"]["max_penalty"]`; `metadata.confidence_floor` YOK ARTIK — Task 2 ve sonrası buna güvenmez

- [ ] **Step 1: Failing testleri yaz** — `tests/test_recommendation_scoring.py`: `test_confidence_penalty_applies` testini SİL ve yerine şunları ekle; ayrıca `test_score_track_reports_four_component_vocabulary` iddialarını güncelle:

```python
def test_uncertainty_penalty_is_additive_and_capped() -> None:
    """V2 spec §17: ceza çarpan değil ÇIKARMA — yüksek ve düşük skorlu aday aynı
    mutlak cezayı yer (eski çarpan yüksek skorluyu daha çok kesiyordu).
    conf=1 → 0 ceza, conf=0 → tavan; fark tam olarak tavan kadar."""
    max_penalty = scoring_config()["uncertainty"]["max_penalty"]
    yuksek = score_track(track(confidence=1.0), PROFILE, intent())
    dusuk = score_track(track(confidence=0.0), PROFILE, intent())

    assert yuksek.components["uncertainty_penalty"] == 0.0
    assert dusuk.components["uncertainty_penalty"] == pytest.approx(max_penalty)
    assert dusuk.score == pytest.approx(yuksek.score - max_penalty)


def test_score_never_goes_negative() -> None:
    """max(0, ...) savunma sınırı: tavan (0.08) pratikte nötr prompt tabanının
    (0.5×ağırlık) altında kalır ama sınır yine de sabitlenmeli."""
    bos = CandidateTrack(
        provider_track_id="b1", name="Boş", artist_id="hic", artist_name="Hiç",
        tags={}, tag_confidence=0.0,
    )
    issiz = UserProfile(
        taste_vector={}, artist_affinity={}, artist_tag_vectors={},
        known_track_ids=frozenset(), known_artist_ids=frozenset(),
    )

    assert score_track(bos, issiz, intent(semantic_tags={})).score >= 0.0
```

`test_score_track_reports_four_component_vocabulary` içindeki iki küme iddiası şöyle güncellenir (breakdown artık cezayı da taşır — spec §27):

```python
    assert set(referanssiz.components) == {
        "taste_fit", "prompt_fit", "novelty_fit", "uncertainty_penalty",
    }
    assert set(referansli.components) == {
        "taste_fit", "prompt_fit", "novelty_fit", "reference_fit", "uncertainty_penalty",
    }
```

`tests/test_recommendation_engine.py`'deki components-kümesi iddiasına da `"uncertainty_penalty"` eklenir.

- [ ] **Step 2: FAIL doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests/test_recommendation_scoring.py -q`
Expected: FAIL — `KeyError: 'uncertainty'` / küme iddiaları eski.

- [ ] **Step 3: Config + scoring**

`scoring_config.v1.json`: `metadata` bölümünden `"confidence_floor": 0.7` satırını sil (`neutral_prompt_similarity` durur); kök seviyeye ekle:

```json
  "uncertainty": {
    "max_penalty": 0.08
  },
```

`changes_from_design_notes`'a ekle: `"Asama 4 cekirdegi (2026-08-16, V2 spec §17): confidence_floor carpani kaldirildi (total × (0.7+0.3×conf), azami %30 kesinti) — yerine additif uncertainty.max_penalty (0.08 × (1-conf)). Yapisal degisiklik (carpan→cikarma) breakdown'da gorunur ve yuksek skorlu adayi orantisiz cezalandirmaz; 0.08 spec §35 baslangic degeri, eski %30 tavandan cok daha yumusak — Faz 6'da golden'la kalibre edilecek."`

`scoring.py` — `score_track` kuyruğunu değiştir:

```python
    total = sum(weights[name] * value for name, value in components.items())

    # V2 spec §17: çarpan yerine additif belirsizlik cezası. Eski formül
    # (total × (0.7 + 0.3 × conf)) yüksek skorlu adayı mutlak değerde daha çok
    # kesiyordu; ceza artık skordan bağımsız ve breakdown'da görünür (spec §27).
    # 0.08 tavanı spec §35 başlangıç değeri — Faz 6 golden kalibrasyonuna tabi.
    penalty = float(config["uncertainty"]["max_penalty"]) * (1.0 - track.tag_confidence)
    components["uncertainty_penalty"] = penalty
    adjusted = max(0.0, total - penalty)

    return ScoredTrack(track=track, score=adjusted, components=components)
```

(`floor` satırları ve DESIGN_NOTES §1.7 çarpan yorumu kalkar.) Doğrula: `grep -rn "confidence_floor" apps/api --include=*.py packages/domain-data/scoring_config.v1.json` → yalnızca changes_from_design_notes tarihçe cümlesi.

- [ ] **Step 4: PASS doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests -q` ve pyright.
Expected: tümü yeşil. Golden'da özellikle `test_untagged_tracks_do_not_dominate` geçmeli (etiketsiz aday artık %30 yerine 0.08 kesinti yiyor — elle doğrulanmış: iyi eşleşen etiketli adaylar hâlâ açık farkla önde). Geçmiyorsa değeri değil kurulumu incele; 0.08 plan kararı 2'dir.

- [ ] **Step 5: Commit**

```bash
git add packages/domain-data/scoring_config.v1.json apps/api/app/services/recommendation/scoring.py apps/api/tests
git commit -m "feat(api): additif uncertainty penalty - global confidence carpani kalkti

V2 spec §17/§29 Asama 4: ceza = 0.08 × (1-conf), skordan cikarilir ve
breakdown'da gorunur. Eski carpan yuksek skorlu adayi orantisiz kesiyordu.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 2: Source-tabanlı novelty merdiveni

**Files:**
- Modify: `packages/domain-data/scoring_config.v1.json` (`novelty` bölümü)
- Modify: `apps/api/app/services/recommendation/scoring.py` (`novelty_fit`)
- Test: `apps/api/tests/test_recommendation_scoring.py`

**Interfaces:**
- Consumes: `CandidateTrack.source_type: str` (Aşama 3), Task 1'in components sözleşmesi
- Produces: `novelty_fit` imzası AYNI (`(track, profile, intent) -> float`); yeni config bölümü `scoring_config()["novelty"]`

- [ ] **Step 1: Failing testleri yaz** — `test_novelty_fit_three_tiers` testini (adı ve parametreleri eskimiş üç-kademe) ŞUNLARLA değiştir:

```python
@pytest.mark.parametrize(
    ("track_id", "artist_id", "source", "beklenen_yenilik"),
    [
        ("t1", "a1", "unknown", 0.0),                 # parça biliniyor -> kaynak önemsiz
        ("yeni", "a1", "wildcard", 0.3),              # sanatçı tanıdık -> kaynak önemsiz
        ("yeni", "hic", "user_saved", 0.0),
        ("yeni", "hic", "user_artist_deep_cut", 0.3),
        ("yeni", "hic", "reference_artist", 0.3),
        ("yeni", "hic", "reference_neighbor", 0.55),
        ("yeni", "hic", "taste_neighbor", 0.55),
        ("yeni", "hic", "wildcard", 0.9),
        ("yeni", "hic", "unknown", 1.0),              # etiketsiz kaynak: eski davranış
    ],
)
def test_novelty_ladder(track_id, artist_id, source, beklenen_yenilik) -> None:
    """V2 spec §16'nın kurulabilir merdiveni: bilinen parça/sanatçı kaynaktan önce
    gelir; sonrası kaynak etiketi. discovery_ratio == yenilik iken skor tam 1.0."""
    candidate = CandidateTrack(
        provider_track_id=track_id, name="P", artist_id=artist_id, artist_name="A",
        source_type=source, tags={"melancholic": 1.0}, tag_confidence=1.0,
    )

    tam_uyum = novelty_fit(candidate, PROFILE, intent(discovery_ratio=beklenen_yenilik))

    assert tam_uyum == pytest.approx(1.0)


def test_high_discovery_prefers_wildcard_source() -> None:
    """Aynı etiketli iki aday: yüksek keşif isteğinde wildcard, zevk-komşusunu geçmeli —
    novelty artık source_type'ı gerçekten tüketiyor (Aşama 3'ün açtığı veri)."""
    ortak = {"melancholic": 1.0}
    wild = CandidateTrack(
        provider_track_id="w", name="W", artist_id="w1", artist_name="W",
        source_type="wildcard", tags=ortak, tag_confidence=1.0,
    )
    komsu = CandidateTrack(
        provider_track_id="k", name="K", artist_id="k1", artist_name="K",
        source_type="taste_neighbor", tags=ortak, tag_confidence=1.0,
    )
    istek = intent(discovery_ratio=0.9)

    assert score_track(wild, PROFILE, istek).score > score_track(komsu, PROFILE, istek).score
```

Ayrıca `test_weight_blend_shifts_between_taste_and_prompt` docstring'indeki yaklaşık değerleri güncelle: tanıdık sanatçının novelty'si 0.5→0.3'e indiğinden zayıf uçta "~0.40 vs ~0.37", güçlü uçta "~0.28 vs ~0.50" (iddialar eşitsizlik olduğu için değişmez, yalnızca docstring sayıları).

- [ ] **Step 2: FAIL doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests/test_recommendation_scoring.py -q`
Expected: FAIL — merdiven değerleri eski üç-kademe (0.5, kaynak-körü) mantıkla tutmaz.

- [ ] **Step 3: Config + novelty_fit**

`scoring_config.v1.json`'a kök seviyede ekle:

```json
  "novelty": {
    "known_track": 0.0,
    "known_artist": 0.3,
    "by_source": {
      "user_saved": 0.0,
      "user_artist_deep_cut": 0.3,
      "reference_artist": 0.3,
      "reference_neighbor": 0.55,
      "taste_neighbor": 0.55,
      "wildcard": 0.9
    },
    "unknown_source": 1.0
  },
```

`changes_from_design_notes`'a ekle: `"novelty merdiveni (V2 spec §16'nin kurulabilir hali): kaynak etiketi tuketiliyor; 'cok dinledigi 0.05' (dinlenme sayisi yok) ve 'second-degree 0.75' (graf yok) kademeleri ertelendi; reference_artist=0.3 bilincli (kullanicinin adini verdigi sanatci, sevilen sanatcinin bilinmeyen parcasi gibi)."`

`scoring.py` — `novelty_fit`'i değiştir:

```python
def novelty_fit(track: CandidateTrack, profile: UserProfile, intent: PromptIntent) -> float:
    """Kaynak-farkındalıklı yenilik merdiveni (V2 spec §16'nın kurulabilir hali).

    Sıra önemli: bilinen parça/sanatçı kaynaktan önce konuşur — kullanıcının zaten
    dinlediği şey hangi kaynaktan gelirse gelsin yeni değildir. Sonrası aday
    kaynağının işi: komşular 0.55, wildcard 0.9. Etiketlenmemiş kaynak ("unknown",
    eski yol/test kurulumları) 1.0'a düşer — Aşama 3 öncesi "ikisi de yeni"
    davranışının aynısı, eski kurulum sessizce farklı skorlanmaz.
    """
    config = scoring_config()["novelty"]
    if track.provider_track_id in profile.known_track_ids:
        novelty = float(config["known_track"])
    elif track.artist_id in profile.known_artist_ids:
        novelty = float(config["known_artist"])
    else:
        novelty = float(config["by_source"].get(track.source_type, config["unknown_source"]))
    return 1.0 - abs(intent.discovery_ratio - novelty)
```

- [ ] **Step 4: PASS doğrula**

Run: `.venv\Scripts\python.exe -m pytest tests -q` ve pyright.
Expected: tümü yeşil. Golden `test_discovery_ratio_shifts_the_balance_toward_novel_tracks` değişmeden geçmeli (bilinen parça 0.0 ve etiketsiz-kaynak yabancı sanatçı 1.0 — eski uç değerlerle aynı). `test_generations.py` uçtan uca testleri de geçmeli; geçmiyorsa kurulumu incele ve DONE_WITH_CONCERNS raporla (merdiven değerleri plan kararı 3'tür).

- [ ] **Step 5: Commit**

```bash
git add packages/domain-data/scoring_config.v1.json apps/api/app/services/recommendation/scoring.py apps/api/tests
git commit -m "feat(api): source-tabanli novelty merdiveni - kesif kaynak etiketini tuketiyor

V2 spec §16'nin kurulabilir hali: bilinen parca/sanatci once, sonra kaynak
(komsular 0.55, wildcard 0.9, etiketsiz 1.0 = eski davranis).

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

## Kapsam dışı (sonraki planlar)

- ArtistSemanticProfile/TrackSemanticProfile model sınıfları, unknown modelleme, feature-level confidence (plan kararı 1 — track-level veri kaynağı tanımlanınca).
- "Çok dinlediği 0.05" ve "second-degree 0.75" novelty kademeleri (veri yok).
- Aşama 5-6: MMR composite redundancy + source diversity, coverage swap.
- Faz 6 kalibrasyonu: max_penalty 0.08 golden karşılaştırması; novelty değerleri; dedup etiket sırası (reference_artist > saved) yeniden değerlendirmesi.
