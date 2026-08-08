# Faz 4B — Aday Üretimi, Parça Düzeyi Semantik ve Bağlama — Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `POST /generations`'ı sahte playlist döndürmekten çıkarıp kullanıcının gerçek Spotify kataloğundan üretilmiş, parça düzeyinde ayrıştırılmış, 4A motoruyla puanlanmış gerçek bir playlist döndürür hale getirmek.

**Architecture:** Üç katman. (1) `app/services/recommendation/` **saf** kalır — yeni `track_semantics.py` de ağsız/DB'siz. (2) Yeni `app/services/generation/` paketi ağ ve orkestrasyonu üstlenir: Spotify katalog okumalarından aday toplar, sabit bir çağrı bütçesiyle sınırlanır, 4A motorunu çağırır. (3) `app/api/v1/generations.py` yalnızca bağlar ve alan hatalarını HTTP koduna çevirir.

**Tech Stack:** Python 3.12, FastAPI, httpx, pytest, uv. **Yeni bağımlılık eklenmiyor.**

Spec: `docs/superpowers/specs/2026-08-08-faz4b-aday-uretimi-design.md`

## Global Constraints

- **Yeni bağımlılık yasak.** NumPy, pandas, scikit-learn, SciPy, rapidfuzz eklenmez (kullanıcı kararı 2026-08-08). Saf Python + stdlib.
- **`app/services/recommendation/` saf kalır**: `import httpx`, `import sqlalchemy`, `app.repositories.*` bu pakete giremez.
- **Servis katmanı `HTTPException` fırlatmaz.** Alan hatası fırlatır; HTTP koduna çeviren yer endpoint. (`app/services/spotify/errors.py` docstring'i bu kuralı yazıyor.)
- **Determinizm zorunlu.** Aynı girdi → bit bit aynı çıktı. Beraberlik bozma anahtarı daima `provider_track_id`. `set` üzerinde sırasız iterasyon yapılmaz; `sorted()` kullanılır.
- **Sabitler kodda değil `packages/domain-data/` altındaki JSON'larda.** Faz 6 kalibrasyonu bunları ayarlayacak.
- **4A'nın hiçbir dosyası değişmiyor**: `scoring.py`, `diversity.py`, `sequencing.py`, `engine.py`, `profile.py`, `vectors.py`, `models.py`, `config.py`. (`models.py`'ye dokunmak gerekirse bu bir tasarım hatası sinyalidir — dur ve sor.)
- **Migration yok.** Bu faz şemaya dokunmuyor.
- **Türkçe**: kod yorumları, docstring'ler ve kullanıcıya dönen mesajlar Türkçe; kod tanımlayıcıları İngilizce.
- Doğrulama komutları: `pnpm api:test`, `pnpm -r lint`, `pnpm -r typecheck`.
- **`ruff format` ÇALIŞTIRMA.** CI yalnızca `ruff check`, `pyright` ve `pytest` koşuyor
  (`.github/workflows/ci.yml`); biçimlendirme dayatılmıyor ve bu kod tabanı elle
  sarmalanmış. Düz `ruff format .` 30 dosyayı (4A kaynakları ve migration'lar dahil)
  yeniden biçimlendiriyor — Task 5 sırasında bir kez oldu ve geri alındı.
- **`uv run pyright 2>&1 | tail -1` kullanma** — boru hattı çıkış kodunu yutuyor ve 4A'da hatalı commit'e yol açtı. `uv run pyright` çıplak çalıştırılır.

---

### Task 1: `ProviderTrack`'e albüm ve explicit alanları

Parça düzeyi katmanın ihtiyaç duyduğu üç alan Spotify yanıtında zaten var ama okunmuyor.

**Files:**
- Modify: `apps/api/app/services/music/models.py`
- Modify: `apps/api/app/services/spotify/normalize.py`
- Test: `apps/api/tests/test_spotify_normalize.py` (yeni dosya)

**Interfaces:**
- Consumes: yok (ilk task)
- Produces: `ProviderTrack.album_type: str | None`, `ProviderTrack.release_date: str | None`, `ProviderTrack.explicit: bool`; `ProviderAlbum` dataclass'ı (Task 4 kullanacak)

- [ ] **Step 1: Write the failing test**

`apps/api/tests/test_spotify_normalize.py` oluştur:

```python
"""`to_track`'in albüm ve explicit alanlarını okuduğunun testi.

4B parça düzeyi semantiği bu üç alana dayanıyor; Faz 2'de okunmuyorlardı.
"""

from __future__ import annotations

from app.services.spotify.normalize import to_track


def test_to_track_reads_album_fields() -> None:
    item = {
        "id": "t1",
        "name": "Motion Sickness - Acoustic",
        "explicit": True,
        "artists": [{"id": "a1", "name": "Phoebe Bridgers"}],
        "album": {
            "name": "Stranger in the Alps",
            "album_type": "album",
            "release_date": "2017-09-22",
        },
        "external_ids": {"isrc": "USA2P1745501"},
        "duration_ms": 240000,
    }

    track = to_track(item)

    assert track.album_name == "Stranger in the Alps"
    assert track.album_type == "album"
    assert track.release_date == "2017-09-22"
    assert track.explicit is True


def test_to_track_without_album_leaves_fields_none() -> None:
    """`albums/{id}/tracks` sadeleştirilmiş nesne döndürüyor: `album` anahtarı yok."""
    item = {
        "id": "t2",
        "name": "Funeral",
        "artists": [{"id": "a1", "name": "Phoebe Bridgers"}],
        "duration_ms": 200000,
    }

    track = to_track(item)

    assert track.album_name is None
    assert track.album_type is None
    assert track.release_date is None
    assert track.explicit is False
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd apps/api && uv run pytest tests/test_spotify_normalize.py -v
```

Expected: FAIL — `AttributeError: 'ProviderTrack' object has no attribute 'album_type'`

- [ ] **Step 3: Genişlet `ProviderTrack` ve ekle `ProviderAlbum`**

`apps/api/app/services/music/models.py` içinde `ProviderTrack`'in son alanından sonra ekle:

```python
    # 4B parça düzeyi semantiği bu üçünü kullanıyor. `albums/{id}/tracks`
    # sadeleştirilmiş nesne döndürdüğü için albüm alanları orada boş kalır ve
    # çağıran (`get_album_tracks`) albüm bağlamını dışarıdan doldurur.
    album_type: str | None = None
    # Spotify 'YYYY', 'YYYY-MM' veya 'YYYY-MM-DD' döndürüyor; parse edilmiyor çünkü
    # tüketicisi yok (PromptIntent'te era alanı yok, spec §1.1).
    release_date: str | None = None
    explicit: bool = False
```

Aynı dosyanın sonuna ekle:

```python
@dataclass(frozen=True)
class ProviderAlbum:
    """Sanatçı kataloğundaki bir albüm.

    `albums/{id}/tracks` yanıtı albüm bilgisi taşımıyor; parçalara albüm bağlamını
    bu nesneden veriyoruz.
    """

    provider_id: str
    name: str
    album_type: str | None = None
    release_date: str | None = None
```

- [ ] **Step 4: `to_track`'i güncelle**

`apps/api/app/services/spotify/normalize.py` içindeki `to_track`'in `return` bloğuna üç satır ekle:

```python
        popularity=item.get("popularity"),
        album_type=album.get("album_type"),
        release_date=album.get("release_date"),
        explicit=bool(item.get("explicit", False)),
    )
```

- [ ] **Step 5: Run tests to verify they pass**

```bash
cd apps/api && uv run pytest tests/test_spotify_normalize.py -v
```

Expected: 2 passed

- [ ] **Step 6: Tüm testleri koştur — regresyon kontrolü**

```bash
cd apps/api && uv run pytest -q
```

Expected: 503 passed (+2 yeni = 505), 44 skipped

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/services/music/models.py apps/api/app/services/spotify/normalize.py apps/api/tests/test_spotify_normalize.py
git commit -m "feat(api): ProviderTrack'e album_type, release_date ve explicit"
```

---

### Task 2: Sürüm sinyali çıkarma

`catalog/matching.py` sürüm eklerini tanıyor ama **atmak** için (`strip_version_suffix`). Aynı regex ailesinin çıkaran kardeşi gerekiyor.

**Files:**
- Modify: `apps/api/app/services/catalog/matching.py`
- Test: `apps/api/tests/test_catalog_matching.py`

**Interfaces:**
- Consumes: yok
- Produces: `extract_version_signals(track_name: str, album_name: str | None = None) -> frozenset[str]`; dönen küme yalnızca şu değerleri içerebilir: `"acoustic"`, `"live"`, `"remix"`, `"instrumental"`, `"demo"`

- [ ] **Step 1: Write the failing test**

`apps/api/tests/test_catalog_matching.py` dosyasının **sonuna** ekle:

```python
# --- 4B: sürüm sinyali çıkarma ---


def test_extract_signals_from_dash_suffix() -> None:
    assert extract_version_signals("Wonderwall - Acoustic Version") == frozenset({"acoustic"})


def test_extract_signals_from_parentheses() -> None:
    assert extract_version_signals("Karma Police (Live)") == frozenset({"live"})


def test_extract_signals_ignores_title_words_outside_version_region() -> None:
    """"Live and Let Die" canlı kayıt değil; sinyal yalnızca sürüm eki bölgesinde aranır."""
    assert extract_version_signals("Live and Let Die") == frozenset()


def test_extract_signals_from_album_name() -> None:
    assert extract_version_signals("Layla", "MTV Unplugged") == frozenset({"acoustic"})


def test_extract_signals_live_album_requires_locational_form() -> None:
    assert extract_version_signals("Hey Jude", "Live at Wembley") == frozenset({"live"})
    assert extract_version_signals("Hey Jude", "Live and Let Die") == frozenset()


def test_extract_signals_multiple() -> None:
    assert extract_version_signals("Song (Acoustic) - Live at Home") == frozenset(
        {"acoustic", "live"}
    )


def test_neutral_version_suffixes_produce_no_signal() -> None:
    """Remaster, deluxe, radio edit semantik olarak nötr (spec §4.3)."""
    for title in (
        "Bohemian Rhapsody - Remastered 2011",
        "Song (Deluxe Edition)",
        "Song - Radio Edit",
        "Song - Mono Version",
        "Song (Bonus Track)",
    ):
        assert extract_version_signals(title) == frozenset(), title


def test_extract_signals_remix_and_instrumental_and_demo() -> None:
    assert extract_version_signals("Song - Extended Mix") == frozenset({"remix"})
    assert extract_version_signals("Song (Instrumental)") == frozenset({"instrumental"})
    assert extract_version_signals("Song - Demo") == frozenset({"demo"})


def test_strip_version_suffix_behaviour_unchanged() -> None:
    """2D'nin katalog eşleştirmesi buna dayanıyor; yeni fonksiyon onu değiştirmemeli."""
    assert strip_version_suffix("Bohemian Rhapsody - Remastered 2011") == "Bohemian Rhapsody"
    assert strip_version_suffix("(Live)") == "(Live)"
```

Dosyanın en üstündeki import satırını güncelle — `extract_version_signals`'ı ekle (mevcut importların yanına):

```python
from app.services.catalog.matching import (
    extract_version_signals,
    strip_version_suffix,
)
```

> Not: dosyada zaten bir `from app.services.catalog.matching import ...` satırı var. Yenisini eklemek yerine mevcut olana `extract_version_signals` adını ekle.

- [ ] **Step 2: Run test to verify it fails**

```bash
cd apps/api && uv run pytest tests/test_catalog_matching.py -v
```

Expected: FAIL — `ImportError: cannot import name 'extract_version_signals'`

- [ ] **Step 3: Implement**

`apps/api/app/services/catalog/matching.py` içinde `_DASH_SUFFIX` tanımından **sonra**, `strip_version_suffix`'ten **önce** ekle:

```python
# --- Sürüm sinyali çıkarma (4B) ---
#
# `strip_version_suffix` sürüm bilgisini eşleştirme için ATIYOR; parça düzeyi semantik
# katman aynı bilgiyi ÇIKARMAK istiyor. İki fonksiyon aynı kavramı iki yönde kullanıyor,
# bu yüzden aynı dosyada duruyorlar; `strip_version_suffix`'in davranışı değişmiyor.

# Parça adında sinyal yalnızca **sürüm eki bölgelerinde** aranır: parantez/köşeli
# parantez içi ve tire sonrası. Serbest arama yanlış pozitif üretirdi — "Live and Let
# Die" canlı kayıt değil.
_VERSION_REGION_PAREN = re.compile(r"[\(\[]([^\)\]]*)[\)\]]")
_VERSION_REGION_DASH = re.compile(rf"\s+[{_DASHES}]\s+(.*)$")

_SIGNAL_PATTERNS: dict[str, re.Pattern[str]] = {
    "acoustic": re.compile(r"\b(?:acoustic|unplugged)\b", re.IGNORECASE),
    "live": re.compile(r"\blive\b", re.IGNORECASE),
    "remix": re.compile(r"\b(?:remix|club mix|extended mix|dub mix)\b", re.IGNORECASE),
    "instrumental": re.compile(r"\binstrumental\b", re.IGNORECASE),
    "demo": re.compile(r"\bdemo\b", re.IGNORECASE),
}

# Albüm adında sürüm bilgisi parantezsiz yazılıyor ("Live at Wembley", "MTV Unplugged"),
# o yüzden bölge kısıtı uygulanamıyor. Karşılığında kalıplar dar tutuldu: `live` yer
# bildiren bir edat istiyor, yoksa "Live and Let Die" albümü canlı kayıt sayılırdı.
_ALBUM_PATTERNS: dict[str, re.Pattern[str]] = {
    "live": re.compile(r"\blive\s+(?:at|in|from|@)\b", re.IGNORECASE),
    "acoustic": re.compile(r"\bunplugged\b", re.IGNORECASE),
}


def _version_regions(title: str) -> str:
    """Başlığın yalnızca sürüm eki bölgelerini birleştirip döndürür."""
    regions = _VERSION_REGION_PAREN.findall(title)
    dash = _VERSION_REGION_DASH.search(title)
    if dash:
        regions.append(dash.group(1))
    return " ".join(regions)


def extract_version_signals(track_name: str, album_name: str | None = None) -> frozenset[str]:
    """Parça ve albüm adından semantik sürüm sinyallerini çıkarır.

    Yalnızca **semantik** sürümler döner. Remaster, deluxe, radio edit, mono/stereo ve
    bonus track kasıtlı olarak yok: bunlar kimlik/dedup bilgisi, semantik değil, ve
    onlara intensity deltası vermek kalibre edilmemiş gürültü eklemek olurdu (spec §4.3).
    """
    haystack = _version_regions(track_name)
    if album_name:
        haystack = f"{haystack} {_version_regions(album_name)}"

    signals = {name for name, pattern in _SIGNAL_PATTERNS.items() if pattern.search(haystack)}

    if album_name:
        signals |= {
            name for name, pattern in _ALBUM_PATTERNS.items() if pattern.search(album_name)
        }

    return frozenset(signals)
```

Ayrıca `_VERSION_WORDS`'e üç kelime ekle (`strip_version_suffix` bunları da atsın — "Song - Acoustic" eşleştirmede "Song"a inmeli):

```python
_VERSION_WORDS = (
    r"remaster(?:ed)?|live|radio edit|single version|album version|mono|stereo|"
    r"deluxe|bonus track|anniversary|edit|mix|version|feat\.?|featuring|with|"
    r"acoustic|unplugged|instrumental|demo"
)
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd apps/api && uv run pytest tests/test_catalog_matching.py -v
```

Expected: hepsi PASS. **`strip_version_suffix` ve `score_candidate` testlerinin tamamı da geçmeli** — geçmiyorsa `_VERSION_WORDS` genişletmesi 2D'nin eşleştirmesini bozmuş demektir, dur ve raporla.

- [ ] **Step 5: Run full suite**

```bash
cd apps/api && uv run pytest -q
```

Expected: tüm testler geçiyor (2D'nin `test_catalog_resolver.py` dahil)

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/services/catalog/matching.py apps/api/tests/test_catalog_matching.py
git commit -m "feat(api): parça ve albüm adından semantik sürüm sinyali çıkarma"
```

---

### Task 3: Parça düzeyi semantik katman

Sanatçı vektörünü sürüm sinyallerine göre düzelten **saf** modül.

**Files:**
- Create: `packages/domain-data/track_modifiers.v1.json`
- Create: `apps/api/app/services/recommendation/track_semantics.py`
- Test: `apps/api/tests/test_recommendation_track_semantics.py`

**Interfaces:**
- Consumes: `extract_version_signals` (Task 2), `normalize_vector` (`recommendation/vectors.py`)
- Produces:
  - `apply_version_modifiers(tags: dict[str, float], signals: frozenset[str]) -> dict[str, float]`
  - `confidence_penalty(signals: frozenset[str]) -> float`

- [ ] **Step 1: Yapılandırma dosyasını oluştur**

`packages/domain-data/track_modifiers.v1.json`:

```json
{
  "version": 1,
  "description": "Parça düzeyi sürüm sinyallerinin sanatçı vektörüne uyguladığı deltalar. Yalnızca music_ontology.v2.json'daki mevcut 53 etikete dokunur; yeni boyut tanımlamaz. Değerler kalibre edilmemiş başlangıç değerleri — Faz 6 golden dataset ile ayarlayacak.",
  "confidence_penalty": 0.85,
  "penalty_rationale": "Sinyaller yalnızca ad sezgisinden geliyor ve gürültülü. Vektörü değiştirdiysek ona daha az güveniyoruz.",
  "modifiers": {
    "acoustic": {
      "calm": 0.35,
      "mellow": 0.30,
      "intimate": 0.25,
      "intense": -0.40,
      "energetic": -0.30
    },
    "live": {
      "energetic": 0.25,
      "uplifting": 0.20,
      "focus": -0.30,
      "study": -0.30,
      "sleep": -0.35
    },
    "remix": {
      "electronic": 0.35,
      "driving": 0.30,
      "party": 0.25
    },
    "instrumental": {
      "focus": 0.25,
      "study": 0.25
    },
    "demo": {
      "lo_fi": 0.30,
      "intimate": 0.20
    }
  }
}
```

- [ ] **Step 2: Write the failing test**

`apps/api/tests/test_recommendation_track_semantics.py`:

```python
"""Parça düzeyi semantik katmanın testleri.

Saf modül: ağ yok, DB yok. Bütün iddialar deterministik.
"""

from __future__ import annotations

from app.services.recommendation.track_semantics import (
    apply_version_modifiers,
    confidence_penalty,
)

ARTIST_VECTOR = {"indie_rock": 1.0, "energetic": 0.8, "melancholic": 0.5}


def test_no_signals_returns_vector_unchanged() -> None:
    assert apply_version_modifiers(ARTIST_VECTOR, frozenset()) == ARTIST_VECTOR


def test_acoustic_raises_calm_and_lowers_energetic() -> None:
    result = apply_version_modifiers(ARTIST_VECTOR, frozenset({"acoustic"}))

    assert result["calm"] > 0.0, "akustik sürüm calm kazanmalı"
    assert result["energetic"] < ARTIST_VECTOR["energetic"]


def test_live_raises_energetic() -> None:
    result = apply_version_modifiers(ARTIST_VECTOR, frozenset({"live"}))

    assert result["energetic"] > ARTIST_VECTOR["energetic"] * 0.99


def test_empty_artist_vector_stays_empty() -> None:
    """Etiketsiz sanatçının parçasına ad sezgisinden vektör UYDURULMAZ.

    Düzelticiler var olan vektörü düzeltir, yoktan var etmez.
    """
    assert apply_version_modifiers({}, frozenset({"live", "acoustic"})) == {}


def test_result_is_normalized() -> None:
    result = apply_version_modifiers(ARTIST_VECTOR, frozenset({"acoustic"}))

    assert abs(max(result.values()) - 1.0) < 1e-9


def test_values_stay_in_unit_range() -> None:
    result = apply_version_modifiers(
        {"energetic": 1.0, "intense": 0.1}, frozenset({"acoustic", "live"})
    )

    assert all(0.0 <= value <= 1.0 for value in result.values())


def test_multiple_signals_are_order_independent() -> None:
    """Determinizm: sinyal kümesinin iterasyon sırası sonucu değiştirmemeli."""
    a = apply_version_modifiers(ARTIST_VECTOR, frozenset({"acoustic", "demo"}))
    b = apply_version_modifiers(ARTIST_VECTOR, frozenset({"demo", "acoustic"}))

    assert a == b


def test_zeroed_tags_are_dropped() -> None:
    result = apply_version_modifiers({"intense": 0.2, "indie_rock": 1.0}, frozenset({"acoustic"}))

    assert "intense" not in result, "sıfıra inen etiket vektörde yer tutmamalı"


def test_confidence_penalty_applies_only_with_signals() -> None:
    assert confidence_penalty(frozenset()) == 1.0
    assert confidence_penalty(frozenset({"live"})) == 0.85


def test_confidence_penalty_ignores_unknown_signals() -> None:
    """Tabloda karşılığı olmayan sinyal vektörü değiştirmez, dolayısıyla ceza da yok."""
    assert confidence_penalty(frozenset({"bilinmeyen"})) == 1.0
```

- [ ] **Step 3: Run test to verify it fails**

```bash
cd apps/api && uv run pytest tests/test_recommendation_track_semantics.py -v
```

Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.recommendation.track_semantics'`

- [ ] **Step 4: Implement**

`apps/api/app/services/recommendation/track_semantics.py`:

```python
"""Parça düzeyi semantik: sanatçı vektörünü sürüm sinyalleriyle düzeltir.

**4A'nın bilinen zaafının telafisi.** 2C yalnızca sanatçı düzeyinde zenginleştirme
yapıyor, yani aynı sanatçının akustik ve canlı kaydı aynı vektörü taşıyordu
(`models.py` docstring'i). Sürüm sinyalleri bu ayrımı Spotify'ın zaten verdiği
veriden (parça adı, albüm adı) ek ağ maliyeti olmadan kuruyor.

Saf: ağ yok, DB yok, deterministik. Deltalar kodda değil
`packages/domain-data/track_modifiers.v1.json`'da — Faz 6 kalibrasyonu onlara dokunacak.

**Yeni ontoloji boyutu tanımlamıyor**: deltalar yalnızca `music_ontology.v2.json`'daki
mevcut 53 etikete dokunuyor.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from app.services.recommendation.vectors import normalize_vector

_MODIFIERS_FILE = "track_modifiers.v1.json"


def _data_dir() -> Path:
    # parents: [0]=recommendation [1]=services [2]=app [3]=api [4]=apps [5]=repo kökü
    return Path(__file__).resolve().parents[5] / "packages" / "domain-data"


@lru_cache(maxsize=1)
def _config() -> dict:
    return json.loads((_data_dir() / _MODIFIERS_FILE).read_text(encoding="utf-8"))


def apply_version_modifiers(
    tags: dict[str, float], signals: frozenset[str]
) -> dict[str, float]:
    """Sanatçı vektörünün sürüm sinyalleriyle düzeltilmiş kopyasını döndürür.

    Girdi değiştirilmez. Deltalar toplanır, [0,1]'e kırpılır, sıfıra inen etiketler
    düşürülür ve sonuç yeniden normalize edilir.

    **Etiketsiz vektör etiketsiz kalır.** Düzelticiler var olan bir vektörü düzeltir;
    ad sezgisinden yoktan vektör üretmek, zenginleştirilmemiş bir sanatçıya sahte
    semantik atfetmek olurdu.
    """
    if not tags or not signals:
        return dict(tags)

    table = _config()["modifiers"]
    result = dict(tags)

    # `sorted`: küme iterasyonu sıralı değil, deltalar kırpma yüzünden sıraya duyarlı
    # olabilir ve determinizm zorunlu (TECH_STACK §5.8).
    for signal in sorted(signals):
        for tag, delta in table.get(signal, {}).items():
            result[tag] = max(0.0, min(1.0, result.get(tag, 0.0) + delta))

    return normalize_vector({tag: value for tag, value in result.items() if value > 0.0})


def confidence_penalty(signals: frozenset[str]) -> float:
    """Sürüm düzelticisi uygulandıysa güven cezası, uygulanmadıysa 1.0.

    Tabloda karşılığı olmayan sinyal vektörü değiştirmez, dolayısıyla ceza üretmez.
    """
    config = _config()
    if any(signal in config["modifiers"] for signal in signals):
        return float(config["confidence_penalty"])
    return 1.0
```

- [ ] **Step 5: Run tests to verify they pass**

```bash
cd apps/api && uv run pytest tests/test_recommendation_track_semantics.py -v
```

Expected: 10 passed

- [ ] **Step 6: Saflık kontrolü**

```bash
cd apps/api && grep -rn "httpx\|sqlalchemy\|app.repositories" app/services/recommendation/
```

Expected: hiçbir çıktı yok (paket saf kaldı)

- [ ] **Step 7: Commit**

```bash
git add packages/domain-data/track_modifiers.v1.json apps/api/app/services/recommendation/track_semantics.py apps/api/tests/test_recommendation_track_semantics.py
git commit -m "feat(api): parça düzeyi semantik katman — sürüm sinyali düzelticileri"
```

---

### Task 4: Spotify sanatçı kataloğu okumaları

**Files:**
- Modify: `apps/api/app/services/spotify/catalog.py`
- Test: `apps/api/tests/test_spotify_catalog.py`

**Interfaces:**
- Consumes: `ProviderAlbum` (Task 1)
- Produces:
  - `SpotifyCatalogProvider.get_artist_albums(artist_id: str, *, limit: int = 20) -> list[ProviderAlbum]`
  - `SpotifyCatalogProvider.get_album_tracks(album: ProviderAlbum) -> list[ProviderTrack]`
  - `SpotifyCatalogProvider.get_saved_tracks(limit: int = 50) -> list[ProviderTrack]`

- [ ] **Step 1: Write the failing test**

`apps/api/tests/test_spotify_catalog.py` dosyasının sonuna ekle. Mevcut dosyadaki sahte transport kurulumunu (`httpx.MockTransport` deseni) aynen kullan — dosyanın başındaki mevcut yardımcıya bak ve onunla aynı biçimde yaz.

```python
# --- 4B: sanatçı kataloğu okumaları ---


def test_get_artist_albums_parses_albums() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/artists/a1/albums"
        assert request.url.params["include_groups"] == "album,single"
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "al1",
                        "name": "Punisher",
                        "album_type": "album",
                        "release_date": "2020-06-18",
                    }
                ]
            },
        )

    provider = SpotifyCatalogProvider("token", transport=httpx.MockTransport(handler))
    albums = asyncio.run(provider.get_artist_albums("a1"))

    assert len(albums) == 1
    assert albums[0].provider_id == "al1"
    assert albums[0].album_type == "album"
    assert albums[0].release_date == "2020-06-18"


def test_get_album_tracks_fills_album_context() -> None:
    """`albums/{id}/tracks` sadeleştirilmiş nesne döndürüyor: albüm alanları yok."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/albums/al1/tracks"
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "t1",
                        "name": "Kyoto",
                        "artists": [{"id": "a1", "name": "Phoebe Bridgers"}],
                        "duration_ms": 183000,
                        "explicit": False,
                    }
                ]
            },
        )

    album = ProviderAlbum(
        provider_id="al1", name="Punisher", album_type="album", release_date="2020-06-18"
    )
    provider = SpotifyCatalogProvider("token", transport=httpx.MockTransport(handler))
    tracks = asyncio.run(provider.get_album_tracks(album))

    assert len(tracks) == 1
    assert tracks[0].album_name == "Punisher"
    assert tracks[0].album_type == "album"
    assert tracks[0].release_date == "2020-06-18"
    assert tracks[0].isrc is None, "sadeleştirilmiş nesnede ISRC yok (spec §1.1)"


def test_get_saved_tracks_unwraps_items() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/me/tracks"
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "track": {
                            "id": "t9",
                            "name": "Funeral",
                            "artists": [{"id": "a1", "name": "Phoebe Bridgers"}],
                            "album": {"name": "Punisher", "album_type": "album"},
                            "duration_ms": 200000,
                        }
                    },
                    {"track": None},
                ]
            },
        )

    provider = SpotifyCatalogProvider("token", transport=httpx.MockTransport(handler))
    tracks = asyncio.run(provider.get_saved_tracks())

    assert [t.provider_id for t in tracks] == ["t9"], "null track atlanmalı"
```

Import satırına `ProviderAlbum`'ü ekle:

```python
from app.services.music.models import ProviderAlbum
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd apps/api && uv run pytest tests/test_spotify_catalog.py -v
```

Expected: FAIL — `AttributeError: 'SpotifyCatalogProvider' object has no attribute 'get_artist_albums'`

- [ ] **Step 3: Implement**

`apps/api/app/services/spotify/catalog.py` — import satırlarına ekle:

```python
from app.services.music.models import ProviderAlbum, ProviderTrack
```

Modül sabitlerine ekle:

```python
# `include_groups`: compilation ve appears_on hariç. Compilation'lar aynı kaydın
# tekrarı, appears_on ise sanatçının kendi işi değil; ikisi de aday havuzunu
# sulandırırdı (spec §5.4).
ALBUM_INCLUDE_GROUPS = "album,single"

# Spotify'ın sayfa üst sınırı; sayfalama yapılmıyor çünkü aday havuzu için ilk sayfa
# fazlasıyla yeterli ve her ek sayfa ağ bütçesinden yiyor.
PAGE_LIMIT = 50
```

`SpotifyCatalogProvider` sınıfına üç metot ekle:

```python
    async def get_artist_albums(
        self, artist_id: str, *, limit: int = 20
    ) -> list[ProviderAlbum]:
        """Sanatçının albüm ve single'ları.

        `artists/{id}/top-tracks` Şubat 2026'da kaldırıldığından (403) sanatçı
        kataloğuna tek yol bu iki adımlı yol.
        """
        payload = await self._client.get_json(
            f"/v1/artists/{artist_id}/albums",
            {"include_groups": ALBUM_INCLUDE_GROUPS, "limit": limit},
        )
        items = payload.get("items") or []
        return [
            ProviderAlbum(
                provider_id=item["id"],
                name=item["name"],
                album_type=item.get("album_type"),
                release_date=item.get("release_date"),
            )
            for item in items
            if item and item.get("id")
        ]

    async def get_album_tracks(self, album: ProviderAlbum) -> list[ProviderTrack]:
        """Albümün parçaları.

        Yanıt **sadeleştirilmiş** track nesnesi: `album` ve `external_ids` alanları yok,
        yani ISRC de yok. Albüm bağlamı bu yüzden dışarıdan dolduruluyor — parça düzeyi
        semantik katman albüm adına bakıyor (`Live at ...`, `MTV Unplugged`).
        """
        payload = await self._client.get_json(
            f"/v1/albums/{album.provider_id}/tracks", {"limit": PAGE_LIMIT}
        )
        items = payload.get("items") or []
        tracks: list[ProviderTrack] = []
        for item in items:
            if not item or not item.get("id"):
                continue
            base = to_track(item)
            tracks.append(
                replace(
                    base,
                    album_name=album.name,
                    album_type=album.album_type,
                    release_date=album.release_date,
                )
            )
        return tracks

    async def get_saved_tracks(self, limit: int = PAGE_LIMIT) -> list[ProviderTrack]:
        """Kullanıcının kayıtlı şarkıları. Yanıt `{items: [{track: {...}}]}` sarmalında."""
        payload = await self._client.get_json("/v1/me/tracks", {"limit": limit})
        items = payload.get("items") or []
        return [to_track(i["track"]) for i in items if i and i.get("track")]
```

Dosyanın başına `replace` import'unu ekle:

```python
from dataclasses import replace
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd apps/api && uv run pytest tests/test_spotify_catalog.py -v
```

Expected: hepsi PASS (mevcut testler dahil)

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/spotify/catalog.py apps/api/app/services/music/models.py apps/api/tests/test_spotify_catalog.py
git commit -m "feat(api): sanatçı albümleri, albüm parçaları ve kayıtlı şarkı okumaları"
```

---

### Task 5: Aday üretimi ve ağ bütçesi

**Files:**
- Create: `packages/domain-data/candidate_config.v1.json`
- Create: `apps/api/app/services/generation/__init__.py`
- Create: `apps/api/app/services/generation/candidates.py`
- Test: `apps/api/tests/test_generation_candidates.py`

**Interfaces:**
- Consumes: `SpotifyCatalogProvider.get_artist_albums/get_album_tracks/get_saved_tracks` (Task 4), `UserProfile` (4A), `PromptIntent` (Faz 3)
- Produces:
  - `CallBudget(limit: int)` — `.take() -> bool`, `.spent -> int`, `.exhausted -> bool`
  - `CandidateCollection(tracks: list[ProviderTrack], stats: dict[str, int | bool])`
  - `async collect(catalog, profile, intent, *, budget) -> CandidateCollection`
  - `candidate_config() -> dict`

- [ ] **Step 1: Yapılandırma dosyasını oluştur**

`packages/domain-data/candidate_config.v1.json`:

```json
{
  "version": 1,
  "description": "Aday üretiminin ağ bütçesi ve kaynak payları. scoring_config.v1.json'dan AYRI: onu recommendation/config.py okuyor ve o paket saf; ağ yapılandırmasını oraya koymak saf katmanı I/O'ya bağlardı. Değerler kalibre edilmemiş — uygulama sırasında gerçek veriyle ölçülecek.",
  "max_spotify_calls": 60,
  "max_artists": 20,
  "albums_per_artist": 3,
  "target_candidate_pool": 400,
  "search_genre_count": 3,
  "search_limit": 50
}
```

- [ ] **Step 2: Write the failing test**

`apps/api/tests/test_generation_candidates.py`:

```python
"""Aday üretiminin testleri: kaynak sırası, ağ bütçesi, hata izolasyonu, dedup.

Spotify sağlayıcısı sahte: gerçek ağ çağrısı yok.
"""

from __future__ import annotations

import asyncio

import pytest

from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent
from app.services.generation.candidates import CallBudget, collect
from app.services.music.models import ProviderAlbum, ProviderTrack
from app.services.recommendation.models import UserProfile
from app.services.spotify.errors import SpotifyUnavailable

INTENT = PromptIntent(
    semantic_tags={"melancholic": 0.8},
    intensity_curve=IntensityCurve(start=0.3, end=0.6, shape=IntensityShape.gradual_rise),
    discovery_ratio=0.5,
    familiarity_ratio=0.5,
    contexts=[],
    preferred_genres=["indie_folk"],
    excluded_genres=[],
    reference_artists=[],
    excluded_artists=[],
    playlist_length=20,
    source=IntentSource.fallback,
)

PROFILE = UserProfile(
    taste_vector={"indie_folk": 1.0, "melancholic": 0.8},
    artist_affinity={"a1": 0.9, "a2": 0.4},
)


class FakeCatalog:
    """Çağrı sayan sahte katalog sağlayıcısı."""

    def __init__(self, *, fail_on: str | None = None) -> None:
        self.calls: list[str] = []
        self._fail_on = fail_on

    async def get_artist_albums(self, artist_id: str, *, limit: int = 20):
        self.calls.append(f"albums:{artist_id}")
        if self._fail_on == "albums":
            raise SpotifyUnavailable("sahte hata")
        return [ProviderAlbum(provider_id=f"al-{artist_id}", name="Album", album_type="album")]

    async def get_album_tracks(self, album: ProviderAlbum):
        self.calls.append(f"tracks:{album.provider_id}")
        return [
            ProviderTrack(
                provider_id=f"t-{album.provider_id}",
                name="Parça",
                artist_names=["Sanatçı"],
                artist_provider_ids=["a1"],
                album_name=album.name,
                album_type=album.album_type,
            )
        ]

    async def get_saved_tracks(self, limit: int = 50):
        self.calls.append("saved")
        if self._fail_on == "saved":
            raise SpotifyUnavailable("sahte hata")
        return [
            ProviderTrack(
                provider_id="t-saved",
                name="Kayıtlı",
                artist_names=["Sanatçı"],
                artist_provider_ids=["a2"],
            )
        ]

    async def search_tracks(self, query, limit: int):
        self.calls.append("search")
        if self._fail_on == "search":
            raise SpotifyUnavailable("sahte hata")
        return [
            ProviderTrack(
                provider_id="t-search",
                name="Aranan",
                artist_names=["Yeni"],
                artist_provider_ids=["a9"],
            )
        ]


def test_budget_counts_and_exhausts() -> None:
    budget = CallBudget(2)

    assert budget.take() is True
    assert budget.take() is True
    assert budget.take() is False
    assert budget.spent == 2
    assert budget.exhausted is True


def test_collect_gathers_from_all_sources() -> None:
    catalog = FakeCatalog()
    result = asyncio.run(collect(catalog, PROFILE, INTENT, budget=CallBudget(60)))

    ids = {t.provider_id for t in result.tracks}
    assert "t-saved" in ids
    assert "t-search" in ids
    assert any(i.startswith("t-al-") for i in ids)


def test_collect_respects_budget() -> None:
    catalog = FakeCatalog()
    budget = CallBudget(2)
    asyncio.run(collect(catalog, PROFILE, INTENT, budget=budget))

    assert len(catalog.calls) <= 2, "bütçe aşıldı"
    assert budget.exhausted is True


def test_collect_reports_budget_exhaustion() -> None:
    result = asyncio.run(collect(FakeCatalog(), PROFILE, INTENT, budget=CallBudget(1)))

    assert result.stats["budget_exhausted"] is True


def test_failing_source_does_not_drop_others() -> None:
    """Bir kaynağın hatası diğerlerini düşürmemeli (MVP §8.10)."""
    catalog = FakeCatalog(fail_on="saved")
    result = asyncio.run(collect(catalog, PROFILE, INTENT, budget=CallBudget(60)))

    ids = {t.provider_id for t in result.tracks}
    assert "t-search" in ids
    assert result.stats["source_errors"] >= 1


def test_dedup_by_provider_id() -> None:
    class DuplicatingCatalog(FakeCatalog):
        async def get_saved_tracks(self, limit: int = 50):
            self.calls.append("saved")
            duplicate = ProviderTrack(
                provider_id="t-al-a1",
                name="Parça",
                artist_names=["Sanatçı"],
                artist_provider_ids=["a1"],
            )
            return [duplicate, duplicate]

    result = asyncio.run(collect(DuplicatingCatalog(), PROFILE, INTENT, budget=CallBudget(60)))
    ids = [t.provider_id for t in result.tracks]

    assert len(ids) == len(set(ids)), "aynı parça iki kez girmemeli"


def test_result_is_deterministic() -> None:
    a = asyncio.run(collect(FakeCatalog(), PROFILE, INTENT, budget=CallBudget(60)))
    b = asyncio.run(collect(FakeCatalog(), PROFILE, INTENT, budget=CallBudget(60)))

    assert [t.provider_id for t in a.tracks] == [t.provider_id for t in b.tracks]


def test_no_artists_still_returns_saved_and_search() -> None:
    empty_profile = UserProfile()
    result = asyncio.run(collect(FakeCatalog(), empty_profile, INTENT, budget=CallBudget(60)))

    assert result.tracks, "sanatçı yoksa da kayıtlı + arama adayları gelmeli"
```

- [ ] **Step 3: Run test to verify it fails**

```bash
cd apps/api && uv run pytest tests/test_generation_candidates.py -v
```

Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.generation'`

- [ ] **Step 4: Implement**

`apps/api/app/services/generation/__init__.py` — boş dosya oluştur.

`apps/api/app/services/generation/candidates.py`:

```python
"""Aday parça üretimi: Spotify katalog okumalarının sabit bütçeli fan-out'u.

**Bu modül I/O yapar**, dolayısıyla `app/services/recommendation/` altında değil —
o paketin saflığı 4A'nın bilinçli kararı.

Ağ bütçesi kasıtlı: bütçesiz bir fan-out `POST /generations`'ı dakikalara çıkarırdı.
Bütçe bittiğinde sessizce az aday üretmek yerine `stats`'a yazılıyor; "havuz küçüktü"
demek teşhis edilemez olurdu (4A'nın `short_by` raporlama ilkesi).

Kaynak sırası önemli: sanatçı kataloğu → kayıtlı şarkılar → tag komşuluğu araması.
Sonuncusu `related-artists` Şubat 2026'da kaldırıldığından (403) **gerçekten yeni
sanatçıya açılan tek kapı**; bütçenin sonuna bırakılmıyor, kendi payı ayrılıyor.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from app.schemas.intent import PromptIntent
from app.services.catalog.matching import name_key
from app.services.catalog.models import CatalogQuery
from app.services.music.models import ProviderAlbum, ProviderTrack
from app.services.recommendation.models import UserProfile
from app.services.spotify.errors import SpotifyError

logger = logging.getLogger(__name__)

_CONFIG_FILE = "candidate_config.v1.json"


def _data_dir() -> Path:
    # parents: [0]=generation [1]=services [2]=app [3]=api [4]=apps [5]=repo kökü
    return Path(__file__).resolve().parents[5] / "packages" / "domain-data"


@lru_cache(maxsize=1)
def candidate_config() -> dict:
    return json.loads((_data_dir() / _CONFIG_FILE).read_text(encoding="utf-8"))


class CatalogReader(Protocol):
    """`SpotifyCatalogProvider`'ın bu modülün kullandığı yüzeyi.

    Protocol olarak duruyor ki test sahte bir sağlayıcı verebilsin ve ileride başka
    bir sağlayıcı (Apple Music) aynı yüzeyi karşılayabilsin.
    """

    async def get_artist_albums(
        self, artist_id: str, *, limit: int = 20
    ) -> list[ProviderAlbum]: ...

    async def get_album_tracks(self, album: ProviderAlbum) -> list[ProviderTrack]: ...

    async def get_saved_tracks(self, limit: int = 50) -> list[ProviderTrack]: ...

    async def search_tracks(self, query: CatalogQuery, limit: int) -> list[ProviderTrack]: ...


class CallBudget:
    """Üretim başına Spotify çağrı sayacı.

    Sınıf, sayaç fonksiyonu değil: bütçe birden çok kaynak arasında paylaşılıyor ve
    her kaynağın kendi sayacını tutması, toplamın kaçmasına açık kapı bırakırdı.
    """

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._spent = 0

    def take(self) -> bool:
        """Bir çağrı hakkı ayırır. Bütçe dolmuşsa `False` — çağıran çağrıyı yapmamalı."""
        if self._spent >= self._limit:
            return False
        self._spent += 1
        return True

    @property
    def spent(self) -> int:
        return self._spent

    @property
    def exhausted(self) -> bool:
        return self._spent >= self._limit


@dataclass(frozen=True)
class CandidateCollection:
    tracks: list[ProviderTrack] = field(default_factory=list)
    # Şeffaflık: kaynak başına sayı, harcanan çağrı, hata sayısı, bütçe durumu.
    stats: dict[str, int | bool] = field(default_factory=dict)


def _top_artist_ids(profile: UserProfile, limit: int) -> list[str]:
    """Affinity'si en yüksek sanatçılar. Beraberlikte id: determinizm zorunlu."""
    ranked = sorted(profile.artist_affinity.items(), key=lambda kv: (-kv[1], kv[0]))
    return [artist_id for artist_id, _ in ranked[:limit]]


def _search_genres(profile: UserProfile, intent: PromptIntent, limit: int) -> list[str]:
    """Arama için genre listesi: önce prompt'un tercihleri, sonra zevk vektörünün zirvesi.

    Prompt öncelikli çünkü kullanıcının açıkça yazdığı istek pasif profilden değerli
    (4A'nın `prompt_similarity` ağırlığını artırırken kullandığı gerekçenin aynısı).
    """
    genres = list(dict.fromkeys(intent.preferred_genres))
    if len(genres) < limit:
        ranked = sorted(profile.taste_vector.items(), key=lambda kv: (-kv[1], kv[0]))
        for tag, _ in ranked:
            if tag not in genres:
                genres.append(tag)
            if len(genres) >= limit:
                break
    return genres[:limit]


async def collect(
    catalog: CatalogReader,
    profile: UserProfile,
    intent: PromptIntent,
    *,
    budget: CallBudget,
) -> CandidateCollection:
    """Aday havuzunu toplar. **İstisna fırlatmaz**: kaynak hatası sayılır ve geçilir."""
    config = candidate_config()
    collected: dict[str, ProviderTrack] = {}
    stats: dict[str, int | bool] = {
        "from_artist_catalog": 0,
        "from_saved": 0,
        "from_search": 0,
        "source_errors": 0,
    }

    def add(tracks: list[ProviderTrack], counter: str) -> None:
        for track in tracks:
            if track.provider_id in collected:
                continue
            collected[track.provider_id] = track
            stats[counter] = int(stats[counter]) + 1

    # 1. Sanatçı kataloğu — deep cut'ların tek kaynağı.
    for artist_id in _top_artist_ids(profile, int(config["max_artists"])):
        if not budget.take():
            break
        try:
            albums = await catalog.get_artist_albums(artist_id)
        except SpotifyError as exc:
            logger.info("Sanatçı albümleri alınamadı: artist=%s hata=%s", artist_id, exc)
            stats["source_errors"] = int(stats["source_errors"]) + 1
            continue
        for album in albums[: int(config["albums_per_artist"])]:
            if not budget.take():
                break
            try:
                add(await catalog.get_album_tracks(album), "from_artist_catalog")
            except SpotifyError as exc:
                logger.info("Albüm parçaları alınamadı: album=%s hata=%s", album.provider_id, exc)
                stats["source_errors"] = int(stats["source_errors"]) + 1

    # 2. Kayıtlı şarkılar — tanıdık taraf.
    if budget.take():
        try:
            add(await catalog.get_saved_tracks(), "from_saved")
        except SpotifyError as exc:
            logger.info("Kayıtlı şarkılar alınamadı: %s", exc)
            stats["source_errors"] = int(stats["source_errors"]) + 1

    # 3. Tag komşuluğu araması — yeni sanatçıya açılan tek kapı.
    for genre in _search_genres(profile, intent, int(config["search_genre_count"])):
        if not budget.take():
            break
        try:
            found = await catalog.search_tracks(
                CatalogQuery(genre=genre), int(config["search_limit"])
            )
        except SpotifyError as exc:
            logger.info("Genre araması başarısız: genre=%s hata=%s", genre, exc)
            stats["source_errors"] = int(stats["source_errors"]) + 1
            continue
        add(found, "from_search")

    stats["spotify_calls"] = budget.spent
    stats["budget_exhausted"] = budget.exhausted

    # Sıralama determinizm için: dict ekleme sırası kaynak sırasını yansıtıyor ama
    # açık sıralama, ileride kaynak sırası değişse de çıktıyı öngörülebilir tutar.
    tracks = sorted(collected.values(), key=lambda t: t.provider_id)
    return CandidateCollection(tracks=tracks, stats=stats)
```

- [ ] **Step 5: `CatalogQuery`'ye genre alanı ekle**

`apps/api/app/services/catalog/models.py` içindeki `CatalogQuery`'ye `genre: str | None = None` alanı ekle, ve `apps/api/app/services/spotify/catalog.py` içindeki `build_query`'ye genre dalını ekle:

```python
    parts: list[str] = []
    if query.track_name:
        parts.append(f'track:"{_sanitize(query.track_name)}"')
    if query.artist_name:
        parts.append(f'artist:"{_sanitize(query.artist_name)}"')
    if query.genre:
        # Spotify `genre:` filtresi ontology etiketimizi değil kendi sözlüğünü
        # kullanıyor; alt çizgiler boşluğa çevriliyor ("indie_folk" → "indie folk").
        parts.append(f'genre:"{_sanitize(query.genre).replace("_", " ")}"')
    return " ".join(parts)
```

`build_query` için `apps/api/tests/test_spotify_catalog.py`'ye bir test ekle:

```python
def test_build_query_with_genre() -> None:
    assert build_query(CatalogQuery(genre="indie_folk")) == 'genre:"indie folk"'
```

- [ ] **Step 6: Run tests to verify they pass**

```bash
cd apps/api && uv run pytest tests/test_generation_candidates.py tests/test_spotify_catalog.py -v
```

Expected: hepsi PASS

- [ ] **Step 7: Commit**

```bash
git add packages/domain-data/candidate_config.v1.json apps/api/app/services/generation/ apps/api/app/services/catalog/models.py apps/api/app/services/spotify/catalog.py apps/api/tests/test_generation_candidates.py apps/api/tests/test_spotify_catalog.py
git commit -m "feat(api): aday üretimi ve üretim başına Spotify çağrı bütçesi"
```

---

### Task 6: Üretim hattı

**Files:**
- Create: `apps/api/app/services/generation/errors.py`
- Create: `apps/api/app/services/generation/pipeline.py`
- Test: `apps/api/tests/test_generation_pipeline.py`

**Interfaces:**
- Consumes: `collect`, `CallBudget`, `candidate_config` (Task 5); `apply_version_modifiers`, `confidence_penalty` (Task 3); `extract_version_signals` (Task 2); `build_profile`, `generate_playlist` (4A)
- Produces:
  - `NoListeningData(GenerationError)`
  - `async run(...) -> PipelineResult` — `PipelineResult(playlist_items: list[PlaylistItem], metadata: dict[str, object])`

- [ ] **Step 1: Write the failing test**

`apps/api/tests/test_generation_pipeline.py`:

```python
"""Üretim hattının uçtan uca testleri (sahte Spotify, bellek içi depolar)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent
from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.generation.errors import NoListeningData
from app.services.generation.pipeline import run
from app.services.metadata.models import Tag, TagSource
from app.services.music.models import ProviderAlbum, ProviderTrack, TimeRange

INTENT = PromptIntent(
    semantic_tags={"melancholic": 0.8, "mellow": 0.6},
    intensity_curve=IntensityCurve(start=0.3, end=0.5, shape=IntensityShape.gradual_rise),
    discovery_ratio=0.5,
    familiarity_ratio=0.5,
    contexts=[],
    preferred_genres=["indie_folk"],
    excluded_genres=[],
    reference_artists=[],
    excluded_artists=[],
    playlist_length=10,
    source=IntentSource.fallback,
)

SNAPSHOT = Snapshot(
    snapshot_type=SnapshotType.top_artists,
    time_range=TimeRange.medium_term,
    captured_at=datetime(2026, 8, 8, tzinfo=UTC),
    items=[
        SnapshotItem(
            rank=1,
            weight=1.0,
            provider_artist_id="a1",
            item_metadata={"name": "Sanatçı"},
        )
    ],
)

TAGS = {"a1": [Tag(value="indie_folk", weight=1.0, source=TagSource.wikidata)]}
CONFIDENCE = {"a1": 0.9}


class FakeCatalog:
    def __init__(self, *, track_names: list[str] | None = None) -> None:
        self._names = track_names or ["Parça 1", "Parça 2"]

    async def get_artist_albums(self, artist_id: str, *, limit: int = 20):
        return [ProviderAlbum(provider_id="al1", name="Albüm", album_type="album")]

    async def get_album_tracks(self, album: ProviderAlbum):
        return [
            ProviderTrack(
                provider_id=f"t{i}",
                name=name,
                artist_names=["Sanatçı"],
                artist_provider_ids=["a1"],
                album_name=album.name,
                album_type=album.album_type,
            )
            for i, name in enumerate(self._names)
        ]

    async def get_saved_tracks(self, limit: int = 50):
        return []

    async def search_tracks(self, query, limit: int):
        return []


def test_run_produces_playlist_items() -> None:
    result = asyncio.run(
        run(FakeCatalog(), [SNAPSHOT], TAGS, CONFIDENCE, INTENT)
    )

    assert result.playlist_items, "gerçek parça üretilmeli"
    assert result.playlist_items[0].position == 1
    assert result.playlist_items[0].provider_track_id is not None


def test_run_raises_when_no_snapshots() -> None:
    with pytest.raises(NoListeningData):
        asyncio.run(run(FakeCatalog(), [], TAGS, CONFIDENCE, INTENT))


def test_run_reports_metadata() -> None:
    result = asyncio.run(run(FakeCatalog(), [SNAPSHOT], TAGS, CONFIDENCE, INTENT))

    assert "candidate_count" in result.metadata
    assert "spotify_calls" in result.metadata


def test_run_without_artist_metadata_still_produces_playlist() -> None:
    """Zenginleştirilmemiş sanatçı akışı düşürmez; confidence sıfıra iner."""
    result = asyncio.run(run(FakeCatalog(), [SNAPSHOT], {}, {}, INTENT))

    assert result.playlist_items
    assert result.metadata["average_confidence"] == 0.0


def test_acoustic_version_gets_lower_intensity_than_live() -> None:
    """Parça düzeyi katman gerçekten bağlı: aynı sanatçının iki sürümü ayrışmalı."""
    from app.services.recommendation.sequencing import track_intensity
    from app.services.recommendation.track_semantics import apply_version_modifiers
    from app.services.recommendation.models import CandidateTrack

    base = {"indie_rock": 1.0, "energetic": 0.6}
    acoustic = CandidateTrack(
        provider_track_id="x",
        name="Parça - Acoustic",
        artist_id="a1",
        artist_name="Sanatçı",
        tags=apply_version_modifiers(base, frozenset({"acoustic"})),
    )
    live = CandidateTrack(
        provider_track_id="y",
        name="Parça - Live",
        artist_id="a1",
        artist_name="Sanatçı",
        tags=apply_version_modifiers(base, frozenset({"live"})),
    )

    assert track_intensity(acoustic) < track_intensity(live)


def test_run_is_deterministic() -> None:
    a = asyncio.run(run(FakeCatalog(), [SNAPSHOT], TAGS, CONFIDENCE, INTENT))
    b = asyncio.run(run(FakeCatalog(), [SNAPSHOT], TAGS, CONFIDENCE, INTENT))

    assert [i.provider_track_id for i in a.playlist_items] == [
        i.provider_track_id for i in b.playlist_items
    ]
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd apps/api && uv run pytest tests/test_generation_pipeline.py -v
```

Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.generation.errors'`

- [ ] **Step 3: Implement errors**

`apps/api/app/services/generation/errors.py`:

```python
"""Üretim hattının alan hataları.

Servis katmanı `HTTPException` fırlatmaz; endpoint bunları duruma çevirir
(`app/services/spotify/errors.py` ile aynı ilke).

Spotify bağlantısı ve yeniden yetkilendirme için ayrı tip **tanımlanmadı**:
`SpotifyNotConnected` ve `SpotifyReauthRequired` zaten var ve `generations.py` onları
doğrudan yakalayacak. İkinci bir hiyerarşi kurmak aynı durumu iki adla anlatırdı.
"""

from __future__ import annotations


class GenerationError(Exception):
    """Üretim hattı hatalarının ortak atası."""


class NoListeningData(GenerationError):
    """Kullanıcının hiç dinleme snapshot'ı yok; önce senkron gerekiyor. → 409"""
```

- [ ] **Step 4: Implement pipeline**

`apps/api/app/services/generation/pipeline.py`:

```python
"""Üretim hattı: snapshot'tan playlist'e.

Ağ ve orkestrasyon burada; kalite mantığının tamamı saf katmanlarda
(`recommendation/`). Bu ayrım kasıtlı — hattın karar verme kısmı ağsız test edilebilir.

Sıra: profil → aday toplama → parça düzeyi vektör → motor → PlaylistItem.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.schemas.generation import PlaylistItem
from app.schemas.intent import PromptIntent
from app.schemas.listening import Snapshot
from app.services.catalog.matching import extract_version_signals
from app.services.generation.candidates import (
    CallBudget,
    CatalogReader,
    candidate_config,
    collect,
)
from app.services.generation.errors import NoListeningData
from app.services.metadata.models import Tag
from app.services.music.models import ProviderTrack
from app.services.recommendation.engine import generate_playlist
from app.services.recommendation.models import (
    CandidateTrack,
    RecommendationRequest,
    ScoredTrack,
)
from app.services.recommendation.profile import build_profile
from app.services.recommendation.track_semantics import (
    apply_version_modifiers,
    confidence_penalty,
)

# Açıklamada gösterilecek bileşen sayısı. Beşinin tamamı kullanıcıya gürültü;
# en güçlü ikisi "neden bu parça" sorusunu cevaplıyor.
EXPLANATION_COMPONENTS = 2

_COMPONENT_LABELS = {
    "taste_similarity": "zevkine yakın",
    "prompt_similarity": "isteğine uygun",
    "artist_affinity": "dinlediğin sanatçı",
    "recency_relevance": "son dönemde dinlediğin",
    "discovery_fit": "keşif dengesine uygun",
}


@dataclass(frozen=True)
class PipelineResult:
    playlist_items: list[PlaylistItem] = field(default_factory=list)
    metadata: dict[str, object] = field(default_factory=dict)


def _to_candidate(
    track: ProviderTrack,
    tags_by_artist: dict[str, list[Tag]],
    confidence_by_artist: dict[str, float],
) -> CandidateTrack:
    """Sağlayıcı parçasını motorun aday tipine çevirir; parça düzeyi düzeltmeyi uygular."""
    artist_id = track.artist_provider_ids[0] if track.artist_provider_ids else ""
    artist_name = track.artist_names[0] if track.artist_names else ""

    artist_tags = {tag.value: tag.weight for tag in tags_by_artist.get(artist_id, [])}
    signals = extract_version_signals(track.name, track.album_name)

    return CandidateTrack(
        provider_track_id=track.provider_id,
        name=track.name,
        artist_id=artist_id,
        artist_name=artist_name,
        album_name=track.album_name,
        duration_ms=track.duration_ms,
        isrc=track.isrc,
        tags=apply_version_modifiers(artist_tags, signals),
        tag_confidence=(
            confidence_by_artist.get(artist_id, 0.0) * confidence_penalty(signals)
        ),
    )


def _explain(scored: ScoredTrack) -> str:
    """Skorun en güçlü iki bileşeninden Türkçe açıklama."""
    ranked = sorted(scored.components.items(), key=lambda kv: (-kv[1], kv[0]))
    labels = [
        _COMPONENT_LABELS[name]
        for name, value in ranked[:EXPLANATION_COMPONENTS]
        if value > 0.0 and name in _COMPONENT_LABELS
    ]
    return ", ".join(labels).capitalize() if labels else "Havuzdaki en uygun aday"


async def run(
    catalog: CatalogReader,
    snapshots: list[Snapshot],
    tags_by_artist: dict[str, list[Tag]],
    confidence_by_artist: dict[str, float],
    intent: PromptIntent,
) -> PipelineResult:
    """Uçtan uca üretim.

    Yalnızca `NoListeningData` fırlatır: kullanıcının düzeltebileceği tek durum bu.
    Diğer her şey sonuç + `metadata` sebep kodu (4A'nın motor ilkesinin hat düzeyindeki
    karşılığı).
    """
    if not snapshots:
        raise NoListeningData("Dinleme verisi yok: önce Spotify senkronu yapılmalı")

    profile = build_profile(snapshots, tags_by_artist, confidence_by_artist)

    budget = CallBudget(int(candidate_config()["max_spotify_calls"]))
    collection = await collect(catalog, profile, intent, budget=budget)

    candidates = [
        _to_candidate(track, tags_by_artist, confidence_by_artist)
        for track in collection.tracks
    ]

    result = generate_playlist(
        RecommendationRequest(
            user_profile=profile,
            prompt_intent=intent,
            candidates=candidates,
            # 4A notu: motorun uzunluğu ile intent'inki eşitlenmeli.
            playlist_length=intent.playlist_length,
        )
    )

    items = [
        PlaylistItem(
            position=index + 1,
            track_name=scored.track.name,
            artist_name=scored.track.artist_name,
            album_name=scored.track.album_name,
            provider_track_id=scored.track.provider_track_id,
            relevance_score=round(scored.score, 4),
            explanation=_explain(scored),
        )
        for index, scored in enumerate(result.tracks)
    ]

    metadata: dict[str, object] = dict(result.metadata)
    metadata.update(collection.stats)
    return PipelineResult(playlist_items=items, metadata=metadata)
```

- [ ] **Step 5: Run tests to verify they pass**

```bash
cd apps/api && uv run pytest tests/test_generation_pipeline.py -v
```

Expected: hepsi PASS

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/services/generation/errors.py apps/api/app/services/generation/pipeline.py apps/api/tests/test_generation_pipeline.py
git commit -m "feat(api): üretim hattı — snapshot'tan gerçek playlist'e"
```

---

### Task 7: Depoya sanatçı confidence okuması

`ArtistMetadataRepository` sağlayıcı id'sinden **etiket** döndürüyor (`tags_by_provider_id`) ama **confidence** döndürmüyor. Confidence olmadan `build_profile` her sanatçıya 0.0 verir ve zevk vektörü tamamen boşalır — 2C'nin confidence modeli motora hiç ulaşmaz.

**Files:**
- Modify: `apps/api/app/repositories/protocols.py`
- Modify: `apps/api/app/repositories/memory.py`
- Modify: `apps/api/app/repositories/sql.py`
- Test: `apps/api/tests/test_metadata_repositories.py`

**Interfaces:**
- Consumes: yok
- Produces: `ArtistMetadataRepository.confidence_by_provider_id(provider: str, provider_artist_ids: list[str]) -> dict[str, float]`

- [ ] **Step 1: Write the failing test**

`apps/api/tests/test_metadata_repositories.py` içindeki mevcut `tags_by_provider_id` testinin hemen altına ekle. Test o dosyada hem bellek içi hem SQL depo için parametrize çalışıyor olabilir — mevcut testin fixture/parametrize desenini **aynen** taklit et.

```python
async def test_confidence_by_provider_id_returns_stored_confidence(repo) -> None:
    """2C'nin confidence'ı motora bu metotla ulaşıyor."""
    ref = ArtistRef(provider="spotify", provider_artist_id="a1", name="Sanatçı")
    resolved = ResolvedArtist(
        mbid="11111111-1111-1111-1111-111111111111",
        name="Sanatçı",
        match_method=MatchMethod.exact,
        confidence=0.95,
    )
    await repo.save_identity(ref, resolved)
    await repo.save_metadata(
        ArtistMetadata(
            mbid=resolved.mbid,
            name="Sanatçı",
            tags=[Tag(value="indie_folk", weight=1.0, source=TagSource.wikidata)],
            raw_genres=["indie folk"],
            confidence=0.72,
            sources=["musicbrainz", "wikidata"],
            mapping_version=1,
        )
    )

    result = await repo.confidence_by_provider_id("spotify", ["a1", "yok"])

    assert result == {"a1": 0.72}, "metadata confidence'ı, kimlik confidence'ı değil"


async def test_confidence_by_provider_id_omits_unenriched(repo) -> None:
    """Kimliği çözülmüş ama metadata'sı yazılmamış sanatçı sonuçta yer almaz."""
    ref = ArtistRef(provider="spotify", provider_artist_id="a2", name="Öteki")
    await repo.save_identity(
        ref,
        ResolvedArtist(mbid=None, name="Öteki", match_method=MatchMethod.none, confidence=0.0),
    )

    assert await repo.confidence_by_provider_id("spotify", ["a2"]) == {}


async def test_confidence_by_provider_id_empty_input(repo) -> None:
    assert await repo.confidence_by_provider_id("spotify", []) == {}
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd apps/api && uv run pytest tests/test_metadata_repositories.py -v
```

Expected: FAIL — `AttributeError: ... has no attribute 'confidence_by_provider_id'`

- [ ] **Step 3: Protocol'e ekle**

`apps/api/app/repositories/protocols.py` içinde `ArtistMetadataRepository`'nin `tags_by_provider_id` metodunun **altına**:

```python
    async def confidence_by_provider_id(
        self, provider: str, provider_artist_ids: list[str]
    ) -> dict[str, float]:
        """Sağlayıcı sanatçı id'sinden metadata confidence'ına.

        `tags_by_provider_id` ile **aynı** join, farklı kolon. Ayrı metot olması kasıtlı:
        birleşik bir dönüş tipi (tag + confidence tuple'ı) iki çağıranı da ilgilenmediği
        veriyi taşımaya zorlardı — `listening.py` yalnızca etiket istiyor.

        Dönen değer `artist_metadata.confidence`, `artist_identities.confidence` DEĞİL:
        motorun ihtiyacı "bu sanatçının etiketleri ne kadar güvenilir", "kimliği ne kadar
        güvenilir" değil. İkincisi zaten birincinin çarpanı (2C `enrichment.py`).

        Metadata'sı yazılmamış id'ler sonuçta yer almaz.
        """
        ...
```

- [ ] **Step 4: Bellek içi implementasyon**

`apps/api/app/repositories/memory.py` içindeki `InMemoryArtistMetadataRepository`'ye ekle. `tags_by_provider_id`'nin gövdesine bak ve **aynı** arama yolunu izle (provider id → identity → mbid → metadata), yalnızca `tags` yerine `confidence` döndür.

- [ ] **Step 5: SQL implementasyon**

`apps/api/app/repositories/sql.py` içindeki `SqlArtistMetadataRepository`'ye ekle. `tags_by_provider_id`'nin sorgusunu kopyala, `select` listesinde `ArtistMetadata.tags_json` yerine `ArtistMetadata.confidence` seç.

- [ ] **Step 6: Run tests**

```bash
cd apps/api && uv run pytest tests/test_metadata_repositories.py -v
```

Expected: hepsi PASS. (SQL testleri `TEST_DATABASE_URL` yoksa `skipped` — bu normal, ama **ayarlayıp bir kez koştur**: bu metot SQL tarafında doğrulanmadan Task 8'e geçme.)

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/repositories/ apps/api/tests/test_metadata_repositories.py
git commit -m "feat(api): depoya sağlayıcı id'sinden sanatçı confidence okuması"
```

---

### Task 8: Endpoint'e bağlama ve `stub_generator`'ı silme

**Files:**
- Modify: `apps/api/app/api/v1/generations.py`
- Delete: `apps/api/app/services/playlists/stub_generator.py`
- Test: `apps/api/tests/test_generations.py`

**Interfaces:**
- Consumes: `run`, `PipelineResult`, `NoListeningData` (Task 6); `confidence_by_provider_id` (Task 7); `SpotifyTokenManagerDep`, `ListeningSnapshotRepoDep`, `ArtistMetadataRepoDep` (mevcut)
- Produces: gerçek playlist döndüren `POST /api/v1/generations`

- [ ] **Step 1: Mevcut testleri incele ve güncelle**

`apps/api/tests/test_generations.py` şu an sahte playlist bekliyor. Aç, `is_stub` ve sabit parça adlarına dayanan iddiaları bul. Bunları şu davranışlara çevir:

```python
def test_create_generation_without_spotify_returns_409(client, auth_headers) -> None:
    """Katalog yoksa sahte playlist döndürmüyoruz: açık hata (spec §7.2)."""
    response = client.post(
        "/api/v1/generations",
        json={"prompt": "gece yürüyüşü", "playlist_length": 10},
        headers=auth_headers,
    )

    assert response.status_code == 409
    assert "Spotify" in response.json()["detail"]
```

> Mevcut testlerin tam listesi ve fixture adları için dosyayı aç. Sahte üreticiye dayanan her iddia ya 409 iddiasına çevrilmeli ya da silinmeli; `GET /generations` ve `GET /generations/{id}` testleri değişmiyor.

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd apps/api && uv run pytest tests/test_generations.py -v
```

Expected: FAIL — endpoint hâlâ 201 ve sahte playlist döndürüyor

- [ ] **Step 3: Endpoint'i yeniden yaz**

`apps/api/app/api/v1/generations.py` içindeki `create_generation`'ı değiştir. Import bloğu:

```python
from app.api.dependencies import (
    ArtistMetadataRepoDep,
    CurrentUser,
    GenerationRepoDep,
    ListeningSnapshotRepoDep,
    PromptInterpreterDep,
    SettingsDep,
    SpotifyTokenManagerDep,
)
from app.schemas.generation import Generation, GenerationCreate, GenerationStatus, Playlist
from app.schemas.listening import SnapshotType
from app.services.generation.errors import NoListeningData
from app.services.generation.pipeline import run as run_pipeline
from app.services.llm.fallback import fallback_intent
from app.services.metadata.collect import collect_artist_refs
from app.services.music.models import TimeRange
from app.services.spotify.catalog import SpotifyCatalogProvider
from app.services.spotify.errors import SpotifyNotConnected, SpotifyReauthRequired
```

Modül sabitleri:

```python
PROVIDER = "spotify"

# Profil bu üç snapshot'tan kuruluyor; `listening.py` de aynı üçlüyü okuyor.
_PROFILE_SNAPSHOTS = (
    (SnapshotType.top_artists, TimeRange.short_term),
    (SnapshotType.top_artists, TimeRange.medium_term),
    (SnapshotType.top_artists, TimeRange.long_term),
    (SnapshotType.top_tracks, TimeRange.short_term),
    (SnapshotType.top_tracks, TimeRange.medium_term),
    (SnapshotType.top_tracks, TimeRange.long_term),
    (SnapshotType.recently_played, None),
)
```

`create_generation` gövdesi (rate limit ve intent üretimi mevcut haliyle kalıyor; sonrası değişiyor):

```python
    if tokens is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Spotify yapılandırılmamış: playlist üretimi kullanılamıyor",
        )

    try:
        access_token = await tokens.get_access_token(user.id)
    except SpotifyNotConnected as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="Playlist üretmek için Spotify hesabını bağlaman gerekiyor",
        ) from exc
    except SpotifyReauthRequired as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="Spotify izni sona ermiş: hesabı yeniden bağla",
        ) from exc

    stored = [
        snapshot
        for snapshot in [
            await snapshots.get(user.id, PROVIDER, snapshot_type, time_range)
            for snapshot_type, time_range in _PROFILE_SNAPSHOTS
        ]
        if snapshot is not None
    ]

    refs = collect_artist_refs(stored, PROVIDER)
    artist_ids = [ref.provider_artist_id for ref in refs]
    tags_by_artist = await artists_repo.tags_by_provider_id(PROVIDER, artist_ids)
    confidence_by_artist = await artists_repo.confidence_by_provider_id(PROVIDER, artist_ids)

    catalog = SpotifyCatalogProvider(access_token, prefer_ipv4=settings.prefer_ipv4_egress)
    try:
        pipeline_result = await run_pipeline(
            catalog, stored, tags_by_artist, confidence_by_artist, intent
        )
    except NoListeningData as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="Dinleme verisi yok: önce Spotify verilerini senkronla",
        ) from exc

    generation_id = str(uuid.uuid4())
    now = datetime.now(UTC)
    generation = Generation(
        id=generation_id,
        status=GenerationStatus.completed,
        prompt=payload.prompt,
        created_at=now,
        completed_at=now,
        playlist=Playlist(
            # UUID zorunlu: generated_playlists.id bir UUID kolonu. uuid5 deterministik.
            id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"playlist:{generation_id}")),
            title=payload.prompt[:60],
            description=f'"{payload.prompt[:80]}" isteğinden üretildi.',
            items=pipeline_result.playlist_items,
        ),
        parsed_intent=intent,
        is_stub=False,
    )
    return await generations.create(user.id, generation)
```

Fonksiyon imzasına yeni dependency'leri ekle:

```python
async def create_generation(
    payload: GenerationCreate,
    user: CurrentUser,
    generations: GenerationRepoDep,
    interpreter: PromptInterpreterDep,
    tokens: SpotifyTokenManagerDep,
    snapshots: ListeningSnapshotRepoDep,
    artists_repo: ArtistMetadataRepoDep,
    settings: SettingsDep,
) -> Generation:
```

Dosyanın başına `from datetime import UTC, datetime` ekle.

- [ ] **Step 4: `stub_generator`'ı sil**

```bash
git rm apps/api/app/services/playlists/stub_generator.py
```

Kalan referans olmadığını doğrula:

```bash
cd apps/api && grep -rn "stub_generator\|generate_stub" app/ tests/
```

Expected: hiçbir çıktı yok

- [ ] **Step 5: Run tests**

```bash
cd apps/api && uv run pytest -q
```

Expected: tüm testler geçiyor

- [ ] **Step 6: Lint ve tip kontrolü**

```bash
cd apps/api && uv run ruff check . && uv run pyright
```

Expected: sıfır hata. (`| tail -1` **kullanma** — çıkış kodunu yutuyor.)

- [ ] **Step 7: Commit**

```bash
git add -A
git commit -m "feat(api): üretim endpoint'i gerçek motora bağlandı, stub_generator silindi"
```

---

### Task 9: Golden dataset genişletmesi

**Files:**
- Modify: `apps/api/tests/test_recommendation_golden.py`

**Interfaces:**
- Consumes: `apply_version_modifiers` (Task 3), `track_intensity` (4A), `generate_playlist` (4A)
- Produces: yok (test)

- [ ] **Step 1: Yeni iddiaları yaz**

`apps/api/tests/test_recommendation_golden.py` dosyasının sonuna ekle:

```python
# --- 4B: parça düzeyi davranış iddiaları ---

from app.services.recommendation.sequencing import track_intensity  # noqa: E402
from app.services.recommendation.track_semantics import (  # noqa: E402
    apply_version_modifiers,
)

# Aynı sanatçının aynı temel vektöre sahip üç sürümü.
_BASE_TAGS = {"indie_rock": 1.0, "energetic": 0.7, "melancholic": 0.5}


def _variant(track_id: str, name: str, signals: frozenset[str]) -> CandidateTrack:
    return CandidateTrack(
        provider_track_id=track_id,
        name=name,
        artist_id="varyant",
        artist_name="Varyant",
        tags=apply_version_modifiers(_BASE_TAGS, signals),
        tag_confidence=0.9,
    )


def test_acoustic_and_live_versions_diverge() -> None:
    """4A'nın bilinen zaafının kapandığının kanıtı: aynı sanatçı, farklı vektör."""
    acoustic = _variant("v-ac", "Parça - Acoustic", frozenset({"acoustic"}))
    live = _variant("v-live", "Parça - Live", frozenset({"live"}))

    assert acoustic.tags != live.tags
    assert track_intensity(acoustic) < track_intensity(live)


def test_neutral_version_suffix_leaves_vector_untouched() -> None:
    """Remaster semantik değil: vektör de intensity de değişmemeli (spec §4.3)."""
    plain = _variant("v-plain", "Parça", frozenset())
    remastered = _variant("v-rm", "Parça - Remastered 2011", extract_version_signals(
        "Parça - Remastered 2011"
    ))

    assert remastered.tags == plain.tags
    assert track_intensity(remastered) == track_intensity(plain)


def test_calm_prompt_prefers_acoustic_over_live() -> None:
    """Sakin istekte aynı sanatçının akustik sürümü canlı sürümün önüne geçmeli."""
    calm_intent = PromptIntent(
        semantic_tags={"calm": 0.9, "mellow": 0.8},
        intensity_curve=IntensityCurve(start=0.2, end=0.3, shape=IntensityShape.flat),
        discovery_ratio=0.5,
        familiarity_ratio=0.5,
        contexts=[],
        preferred_genres=[],
        excluded_genres=[],
        reference_artists=[],
        excluded_artists=[],
        playlist_length=10,
        source=IntentSource.fallback,
    )
    acoustic = _variant("v-ac", "Parça - Acoustic", frozenset({"acoustic"}))
    live = _variant("v-live", "Parça - Live", frozenset({"live"}))

    result = generate_playlist(
        RecommendationRequest(
            user_profile=PROFILE,
            prompt_intent=calm_intent,
            candidates=[acoustic, live],
            playlist_length=2,
        )
    )
    scores = {item.track.provider_track_id: item.score for item in result.tracks}

    assert scores["v-ac"] > scores["v-live"]


def test_untagged_track_gains_no_vector_from_version_signal() -> None:
    """Etiketsiz sanatçıya ad sezgisinden semantik atfedilmiyor."""
    empty = CandidateTrack(
        provider_track_id="v-bos",
        name="Parça - Live",
        artist_id="bilinmeyen",
        artist_name="Bilinmeyen",
        tags=apply_version_modifiers({}, frozenset({"live"})),
        tag_confidence=0.0,
    )

    assert empty.tags == {}
```

Dosyanın import bloğuna `extract_version_signals`'ı ekle:

```python
from app.services.catalog.matching import extract_version_signals
```

> Not: yukarıdaki `# noqa: E402` satırları geçici. Import'ları dosyanın üst bloğuna taşı ve `noqa`'ları kaldır — ruff aksi halde şikâyet eder.

- [ ] **Step 2: Run tests**

```bash
cd apps/api && uv run pytest tests/test_recommendation_golden.py -v
```

Expected: yeni dört iddia PASS **ve 4A'nın mevcut dokuz iddiası da PASS**.

> 4A'nın iddialarından biri kırılırsa düzelticiler fazla agresif demektir. Bu bir bulgu: `track_modifiers.v1.json`'daki deltaları küçült ve ROADMAP'e not düş — testi zayıflatma.

- [ ] **Step 3: Full suite + lint + typecheck**

```bash
cd apps/api && uv run pytest -q && uv run ruff check . && uv run pyright
```

Expected: hepsi temiz

- [ ] **Step 4: Commit**

```bash
git add apps/api/tests/test_recommendation_golden.py
git commit -m "test(api): golden dataset'e parça düzeyi davranış iddiaları"
```

---

### Task 10: Gerçek Spotify hesabıyla doğrulama ve ROADMAP güncellemesi

**Files:**
- Modify: `docs/ROADMAP.md`

**Interfaces:**
- Consumes: tüm önceki task'lar
- Produces: yok

- [ ] **Step 1: `GET /v1/albums?ids=` ucunu ölç**

Spec §5.1 bunu açık bıraktı. Gerçek token'la dene:

```bash
curl -s -o /dev/null -w "%{http_code}\n" \
  -H "Authorization: Bearer $SPOTIFY_TOKEN" \
  "https://api.spotify.com/v1/albums?ids=4LH4d3cOWNNsVw41Gqt2kv"
```

200 ise: albüm başına çağrıyı 20'ye bölecek bir toplu okuma eklenebilir — bunu **bu fazda yapma**, ROADMAP'e bulgu olarak yaz. 403 ise: bulguyu yine yaz.

- [ ] **Step 2: Uçtan uca doğrula**

Gerçek Spotify hesabıyla: bağlan → dinleme senkronu → zenginleştirme kuyruğunun bir kısmı dönsün → `POST /generations`. Şunları kaydet:

- İstek süresi (saniye)
- `metadata.spotify_calls`, `metadata.candidate_count`, `metadata.average_confidence`
- `metadata.budget_exhausted`
- Listede kaç farklı sanatçı var
- Parça düzeyi sinyal yakalanan aday sayısı

- [ ] **Step 3: Bütçe sabitlerini ölçüme göre düzelt**

`candidate_config.v1.json`'daki değerler tahmindi. Ölçüme göre ayarla:
- Süre 15 sn'yi aşıyorsa `max_spotify_calls` veya `max_artists`'i düşür.
- `candidate_count` 150'nin altındaysa `albums_per_artist`'i artır.

- [ ] **Step 4: ROADMAP'i güncelle**

`docs/ROADMAP.md`:
- Özet tablosunda Faz 4'ü **Tamamlandı** yap (4A + 4B bitti), bitiş tarihini gir.
- "Şu an neredeyiz" bloğunu Faz 4C'ye kaydır (taste cluster, profil onay ekranı, correction sinyalleri, MusicBrainz artist relationship adayları).
- Faz 4B bölümü ekle: dosya yolları tablosu, ölçülen değerler, tasarım kararları ve gerekçeleri, uygulama sırasında bulunanlar.
- `GET /v1/albums?ids=` ölçüm sonucunu yaz.

- [ ] **Step 5: Commit**

```bash
git add docs/ROADMAP.md packages/domain-data/candidate_config.v1.json
git commit -m "docs: faz 4B tamamlandı; bütçe sabitleri gerçek ölçümle güncellendi"
```

---

## Self-Review Notları

**Spec kapsamı — her bölümün karşılığı:**

| Spec bölümü | Task |
|---|---|
| §3.2 yeni modüller | 1, 3, 5, 6, 7 |
| §3.3 veri akışı | 6, 7 |
| §4.2 Spotify sinyal kaynakları | 1, 2 |
| §4.3 düzelticiler | 3 |
| §4.4 confidence | 3, 6 |
| §5.1 uç ölçümü | 4, 9 |
| §5.2 aday kaynakları | 5 |
| §5.3 ağ bütçesi | 5 |
| §5.4 dedup | 5 |
| §6 motor sözleşmesi | 6 |
| §7.1 sınır durumları | 6, 8 |
| §7.2 stub silme | 8 |
| §8 test | 1–9 |
| §9 migration yok | — (doğrulanıyor: Task 8 Step 5; hiçbir task `migrations/` altına dosya eklemiyor) |
| §4.4 confidence'ın motora ulaşması | 7 |

**Spec'ten sapma (uygulama sırasında bulundu):** Spec §7.1 üç yeni hata tipi öngörüyordu (`StreamingConnectionMissing`, `ProviderAuthExpired`, `NoListeningData`). Kodu okuyunca ilk ikisinin karşılığı zaten var: `SpotifyNotConnected` ve `SpotifyReauthRequired` (`app/services/spotify/errors.py`, ikisi de "→ 409" olarak belgelenmiş). Yalnızca `NoListeningData` yazılıyor. Aynı durumu iki adla anlatmak gereksiz olurdu.

**Plan yazarken bulunan eksik (Task 7'nin varlık sebebi):** `ArtistMetadataRepository` sağlayıcı id'sinden **confidence** döndüren bir metot sunmuyor — yalnızca `tags_by_provider_id` var. Spec bunu gözden kaçırmıştı. Confidence olmadan `build_profile` her sanatçıya 0.0 verir, `taste` toplamı `item.weight * tag.weight * confidence` olduğu için zevk vektörü tamamen boşalır ve `taste_similarity` (0.35 ağırlıklı, en güçlü bileşen) daima 0 döner. Yani motor sessizce çalışır ama zevki hiç dikkate almaz — testlerin yakalamayacağı türden bir hata. Bu yüzden ayrı ve zorunlu bir task.

**Task sırası bağımlılığı:** 1 → 2 → 3 bağımsız zincir; 4 Task 1'e bağlı; 5 Task 4'e; 6 Task 3+5'e; 7 bağımsız (paralel yazılabilir); 8 Task 6+7'ye; 9 Task 3'e; 10 hepsine.
