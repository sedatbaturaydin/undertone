# LLM Playlist V2 — Faz 2 Uygulama Planı (katalog temelli aday üretimi)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Aday üretimini modelin ezberinden Spotify kataloğuna taşımak — LLM sanatçı
seçer, parçalar sağlayıcıdan gelir, LLM gerçek havuzdan küratörlük yapar.

**Architecture:** İki LLM çağrısı, arada bir katalog okuması. Pass 1 sanatçı adları
üretir (modelin güvenilir olduğu düzey). Her sanatçı için `search_tracks(artist_name=…)`
gerçek parçalar döndürür — tam nesne, kapak ve ISRC dahil. Pass 2 bu gerçek havuzdan
25 parça seçer ve sıralar. Parça çözümleyicisi (`TrackResolver`) bu yolda **hiç
çalışmaz**: uydurma inşa gereği imkânsız.

**Spec:** `docs/superpowers/specs/2026-08-23-llm-playlist-v2-design.md`
(§7 düzeltmesi ve §13.2 bu planın gerekçesi)

**Tech Stack:** Python 3.12, FastAPI, pydantic v2, pytest, uv, `gpt-4.1-mini`.

## Ölçülmüş kısıtlar (2026-08-23, gerçek API)

Bu plan tahmin üzerine kurulmadı; aşağıdakiler canlı Spotify'da denendi:

| Kısıt | Ölçüm |
|---|---|
| `GET /artists/{id}/top-tracks` | **403 Forbidden** (her market değeriyle) — kullanılamaz |
| Sanatçı nesnesinde `popularity`/`genres` | **yok** (kısıtlı mod) |
| `search?q=artist:"X"&type=track` | **çalışıyor**, tam nesne: kapak ✓ ISRC ✓ `popularity` ✗ |
| `search` limit tavanı | **10** (20 ve 50 → `400 Invalid limit`) |
| Sanatçı başına dönen parça | 6-10 (ör. Slow Pulp: 6) |

Yani havuz kaynağı **tek**: `artist:"X"` filtreli parça araması. Sanatçı başına
1 çağrı. Deep cut (albüm kazıma) bu plana dahil DEĞİL — `get_album_tracks`
sadeleştirilmiş nesne döndürüyor, kapaklar boş kalır (V1 spec §6'nın bilinen sınırı).

## Global Constraints

- **`TrackResolver` bu yolda kullanılmaz.** Havuzdaki her parça `search_tracks`'ten
  geldi, `provider_id` zaten elde. Ad eşleştirme, negatif cache, çözülmezlik yok.
- **Sağlayıcı doğrusu esas.** Ad/sanatçı/albüm/kapak katalogtan yazılır; LLM'in
  yazdığı metin listeye geçmez (V1 spec §27.7).
- **Kürator yalnızca havuzdan seçer.** Havuzda olmayan bir kimlik atılır.
- **Kürator düşerse üretim düşmez:** pass 1 sanatçı sırası + deterministik
  filtrelerle devam edilir, `kurator_dustu=true` loglanır (spec §9).
- **Ayrı zaman aşımı sabitleri** (spec §9; commit 4607ae9 dersi).
- Testler ağa çıkmaz; sahte katalog/üretici kullanılır.
- Komutlar `apps/api`'den: `uv run pytest -q && uv run ruff check . && uv run pyright`.

---

### Task 1: Sürüm tekilleştirmesini paylaşılan modüle taşı

`candidates.py`'deki `_dedup_by_version` tam ihtiyacımız olan şey (remaster/derleme
tekrarını tek adaya indirger) ama eski motorun modülünde ve private. LLM yolu
skorlama motorundan import etmemeli (V1 spec §2).

**Files:**
- Create: `apps/api/app/services/catalog/dedup.py`
- Modify: `apps/api/app/services/generation/candidates.py` (delegasyon)
- Test: `apps/api/tests/test_catalog_dedup.py`

**Interfaces:**
- Produces: `version_rank(album_type: str | None) -> int`,
  `dedup_key(track: ProviderTrack) -> tuple[str, frozenset[str]]`,
  `dedup_by_version(tracks: list[ProviderTrack]) -> list[ProviderTrack]`
- Consumes: `app.services.catalog.matching.name_key`, `extract_version_signals`

- [ ] **Step 1:** `dedup.py`'yi oluştur — `candidates.py:181-232`'deki üç fonksiyonun
      gövdesi birebir taşınır, yorumları korunur, `_` öneki kalkar.
- [ ] **Step 2:** `candidates.py` bu modülden import etsin;
      `_version_rank`/`_dedup_key`/`_dedup_by_version` adları `dedup.py`'ye delege
      eden tek satırlık takma adlar olur (eski motorun testleri isimlere bakıyor).
- [ ] **Step 3:** `uv run pytest -q` — eski motorun tüm testleri yeşil kalmalı,
      davranış değişmedi.
- [ ] **Step 4:** Yeni modül için doğrudan test: remaster tek adaya iner, `Live`
      ayrı kalır, albüm sürümü single'ı yener.
- [ ] **Step 5:** Commit — `refactor(catalog): surum tekillestirmesi paylasilan modulde`

---

### Task 2: Pass 1 — sanatçı seçici (saf katman + OpenAI istemcisi)

**Files:**
- Create: `apps/api/app/services/generation/llm_artists.py`
- Modify: `apps/api/app/services/llm/openai.py` (`OpenAIArtistPicker`)
- Modify: `apps/api/app/services/llm/protocols.py` (`ArtistPicker`)
- Test: `apps/api/tests/test_llm_artists.py`

**Interfaces:**
- `PickedArtist(name: str)` — donmuş dataclass
- `ArtistPick(artists: list[PickedArtist], plan: str)` — `plan` kürator girdisi
- `TARGET_ARTISTS = 24`
- `build_artist_messages(prompt, profile, *, count) -> list[dict]`
- `artist_json_schema() -> dict`
- `to_artist_pick(raw: dict) -> ArtistPick`
- `ArtistPicker.pick(prompt, profile, *, count) -> ArtistPick` (Protocol);
  başarısızlıkta `PlaylistGenerationFailed`
- `ARTIST_TIMEOUT_SECONDS = 25.0`

**Neden 24 sanatçı:** sanatçı başına 6-10 parça → 150-240 havuz. 25 parça için
`max 2/sanatçı` altında en az 13 tekil sanatçı gerekiyor; 24 seçim bunun iki katı
pay bırakıyor. Çıktı ~150 token (~2 sn).

**İstem kuralları** (Faz 1'in kazandığı kurallar korunur, parça yerine sanatçı):
kullanıcının çekirdek sanatçılarını tekrar etmek yerine estetik komşuluk; referans
sanatçı çapa, listede olmak zorunda değil; popülerlik ölçüt değil; kullanıcının
zaten dinlediği sanatçılardan **en fazla üçü** listeye girebilir (tanıdık çapa),
gerisi yeni olmalı.

- [ ] **Step 1:** Testleri yaz — şema doğrulama, boş/bozuk yanıt, tekrar eden
      sanatçı adı tekilleşiyor, istem bloğunda profilin bölümleri geçiyor, kural
      metinleri istemde.
- [ ] **Step 2:** Testleri koştur, düştüğünü gör.
- [ ] **Step 3:** `llm_artists.py` + `OpenAIArtistPicker` (mevcut `_build_client` /
      `_post_with_single_retry` paylaşılır, zaman aşımı ayrı sabit).
- [ ] **Step 4:** Testler yeşil, `ruff`/`pyright` temiz.
- [ ] **Step 5:** Commit — `feat(playlist-llm): pass 1 - sanatci secici`

---

### Task 3: Katalog havuzu — sanatçı adlarından gerçek parçalar

**Files:**
- Create: `apps/api/app/services/generation/catalog_pool.py`
- Test: `apps/api/tests/test_generation_catalog_pool.py`

**Interfaces:**
- `PoolTrack(track: ProviderTrack, known_track: bool, known_artist: bool)`
- `Pool(tracks: list[PoolTrack], metadata: dict[str, object])`
- `async build_pool(catalog: TrackSearching, artists: list[str], known: KnownSet, *, per_artist: int = 10, concurrency: int = 8) -> Pool`
- `TrackSearching` Protocol: yalnızca `search_tracks` (test sahte sağlayıcı
  verebilsin; `CatalogReader`/`TrackLookup` ile aynı gerekçe)

**Davranış:**
- Sanatçı başına tek `search_tracks(CatalogQuery(artist_name=name), per_artist)`.
- **Sanatçı doğrulaması:** dönen parçanın ilk sanatçısı istenen adla casefold
  eşleşmiyorsa atılır — `artist:"X"` filtresi bazen komşu sanatçı döndürüyor
  (ölçüldü: "Slow Pulp | Catalina" sorgusu ROSALÍA döndürdü).
- Bir sanatçının çağrısı hata verirse o sanatçı atlanır, tur düşmez; sayaç artar.
- `provider_id` tekilleştirmesi + `dedup_by_version` (Task 1).
- `known_track` / `known_artist` `familiarity.py` ile hesaplanır.
- Metadata: `sanatci_istenen`, `sanatci_dondu`, `sanatci_hata`, `havuz`,
  `havuz_tanidik`, `arama_ms`.

- [ ] **Step 1:** Testleri yaz — boş havuz, yanlış sanatçı atılıyor, tekilleştirme,
      hata veren sanatçı turu düşürmüyor, known bayrakları, eşzamanlılık sınırı.
- [ ] **Step 2:** Testleri koştur, düştüğünü gör.
- [ ] **Step 3:** Uygula.
- [ ] **Step 4:** Testler yeşil.
- [ ] **Step 5:** Commit — `feat(playlist-llm): katalog havuzu - sanatci adindan gercek parcalar`

---

### Task 4: Pass 2 — kürator (saf katman + OpenAI istemcisi)

**Files:**
- Create: `apps/api/app/services/generation/llm_curator.py`
- Modify: `apps/api/app/services/llm/openai.py` (`OpenAICurator`)
- Modify: `apps/api/app/services/llm/protocols.py` (`PlaylistCurator`)
- Test: `apps/api/tests/test_llm_curator.py`

**Interfaces:**
- `CandidateRow(id: str, title: str, artist: str, album: str | None, known_track: bool, known_artist: bool)`
- `build_curator_messages(prompt, plan, rows, *, count) -> list[dict]`
- `curator_json_schema() -> dict` — `{"selected": ["c03", "c17", ...]}`
- `to_selection(raw: dict, *, allowed: set[str]) -> list[str]` — tanınmayan kimlik
  atılır, sıra korunur, tekrar tekilleşir
- `PlaylistCurator.curate(prompt, plan, rows, *, count) -> list[str]`
- `CURATOR_TIMEOUT_SECONDS = 30.0`

**Aday kimliği** sunucuda üretilir (`c01`, `c02`, …), Spotify kimliği modele
gönderilmez: kısa kimlik token ucuz ve model uzun base62 kimliği kopyalarken hata
yapıyor. Eşleme sunucuda tutulur.

**Kürator istemi:** yalnızca verilen listeden seç; tanıdık parçalar çapa,
çoğunluk değil; akış kur (açılış / gelişim / oturma); tam `count` kimlik döndür.

- [ ] **Step 1:** Testleri yaz — tanınmayan kimlik atılıyor, tekrar tekilleşiyor,
      sıra korunuyor, eksik/bozuk yanıt boş liste, istemde aday satırları ve
      known bayrakları geçiyor.
- [ ] **Step 2:** Testleri koştur, düştüğünü gör.
- [ ] **Step 3:** Uygula.
- [ ] **Step 4:** Testler yeşil.
- [ ] **Step 5:** Commit — `feat(playlist-llm): pass 2 - kurator, yalnizca havuzdan secer`

---

### Task 5: V2 hattı — kotalar, gevşeme merdiveni, bayrak

**Files:**
- Create: `apps/api/app/services/generation/llm_pipeline_v2.py`
- Modify: `apps/api/app/core/config.py` (`playlist_engine` Literal'ine `llm_v2`)
- Modify: `apps/api/app/api/dependencies.py` (`ArtistPickerDep`, `CuratorDep`)
- Modify: `apps/api/app/api/v1/generations.py` (dallanma + metadata beyaz listesi)
- Modify: `apps/api/.env.example`
- Test: `apps/api/tests/test_generation_llm_pipeline_v2.py`, `tests/test_generations.py`

**Interfaces:**
- `async run_llm_pipeline_v2(picker, catalog, curator, *, prompt, profile, target=25) -> LlmPipelineResult`
  (`LlmPipelineResult` mevcut, yeniden kullanılıyor)

**Kota merdiveni** (spec §8): `provider_id` tekilleştirmesi asla gevşemez →
`max 1/albüm` (gevşerse 2) → `max 2/sanatçı` (gevşerse 3) → tanıdık tavanı →
komşuluk. Her gevşeme ayrı sayaçla loglanır. Dolgu **pozisyonlanır**, sona
eklenmez.

**Metadata:** Task 3'ün havuz sayaçları + `kurator_secti`, `kurator_dustu`,
`dolgu`, `album_kotasi_gevsedi`, `sanatci_kotasi_gevsedi`, `tanidik_tavani_gevsedi`,
`tanidik`, `tanidik_orani`, `tanidik_sanatci_orani`, `tekil_sanatci`, `tekil_album`,
`pass1_ms`, `arama_ms`, `pass2_ms`.

- [ ] **Step 1:** Testleri yaz — mutlu yol, kürator düşünce pass 1 sırasına dönüş,
      kürator tanınmayan kimlik döndürünce dolgu, her kotanın tek başına, merdivenin
      sırayla gevşemesi, gevşeme sayaçları, dolgunun pozisyonlanması, havuz 25'ten
      küçükken kısa liste (sert hata yok).
- [ ] **Step 2:** Testleri koştur, düştüğünü gör.
- [ ] **Step 3:** Uygula.
- [ ] **Step 4:** Bayrak + endpoint dallanması + beyaz liste; `test_generations.py`'ye
      `llm_v2` yolunun skorlamayı ve `TrackResolver`'ı ATLADIĞINI doğrulayan test.
- [ ] **Step 5:** Tam kontrol: `pytest -q && ruff check . && pyright`.
- [ ] **Step 6:** Commit — `feat(playlist-llm): llm_v2 hatti - katalog havuzu + kurator`

---

### Task 6: Ölçüm turu C ve karşılaştırma

**Files:**
- Modify: `apps/api/scripts/measure_llm_playlist.py` (`--engine llm_v2`)
- Modify: `docs/superpowers/specs/2026-08-23-llm-playlist-v2-design.md` (§13 tablosu)

- [ ] **Step 1:** Script'e motor seçimi ekle; `llm_v2` yolunda `run_llm_pipeline_v2`.
- [ ] **Step 2:** Aynı yedi promptu koştur (metinler birebir aynı).
- [ ] **Step 3:** §13 tablosunun `Faz 2-3` kolonunu doldur. Beklenti:
      çözülmezlik ~0 (havuz gerçek), tanıdık oranı %25 bandı, tekil sanatçı ≥ 13,
      gevşeme sayaçları 0.
- [ ] **Step 4:** Üç turun listelerini yan yana koy; kör karşılaştırma notu.
- [ ] **Step 5:** Commit — `docs(playlist-llm): Faz 2 olcum turu`

---

## Self-Review Notları

**Spec kapsamı.** §7 düzeltmesi (katalog temelli aday) → Task 2-3-5. §8 (kotalar,
gevşeme merdiveni, pozisyonlanan dolgu) → Task 5. §9 (kürator, ID seçimi, hata
politikası, ayrı zaman aşımı) → Task 4-5. §11 (`llm_v2` bayrağı) → Task 5.
§13 (ölçüm) → Task 6.

**Kapsam dışı, bilinçli:** deep cut (albüm kazıma) — `get_album_tracks`
sadeleştirilmiş nesne döndürüyor, kapaklar boşalır; havuz derinliği ölçüldükten
sonra ayrı karar. Fan-out (4 mercek) — pass 1 artık parça değil sanatçı üretiyor
ve çıktısı ~150 token, tek çağrı zaten hızlı; mercek ayrımı havuz çeşitliliği
ölçüldükten sonra değerlendirilir. Güçlü model kademesi — kullanıcı kararı
(2026-08-23): mimarinin kazancı ölçülmeden harcanmaz.

**Bilinen risk.** Havuz kaynağı sanatçı başına "en alakalı 6-10 parça", yani
sanatçı içinde popüler parçalara kayıyor. Keşif artık PARÇA düzeyinde değil
SANATÇI düzeyinde: bilinmeyen sanatçı seçmek bilinmeyen parça demek. Bu bilinçli
bir takas; Faz 2 ölçümü tanıdıklık oranını doğrulayacak.
