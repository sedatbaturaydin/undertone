# Wikidata Hızlı Yolu — P1902 kimlik çözümleme, JIT zenginleştirme ve süpürme

Statü: **TASARIM — onaylandı (2026-08-15, kullanıcı: spec sonrası doğrudan uygulamaya geç)**
Tarih: 2026-08-15
Öncül: `2026-08-03-faz2c-metadata-enrichment-design.md` (enrichment mimarisi),
Faz 4B bitti (`docs/ROADMAP.md`). Faz 4C'nin ön koşulu olarak araya alındı.

---

## 1. Amaç ve sınır

### 1.1 Teşhis (2026-08-15'te ölçüldü)

Kullanıcı raporu: "prompt hiç önemsenmiyor, sadece son dinlenenler toplamı bir liste
üretiliyor." Kök neden analizi şunu gösterdi:

- Prompt analizi **kusursuz çalışıyor**: son üretimlerin hepsi `source=openai` ve doğru
  `semantic_tags` taşıyor (DB'de doğrulandı).
- Prompt'un skora tek dokunma noktası `prompt_similarity` ve o da adayın **sanatçı
  etiketlerine** bağlı. Etiketsiz adayda bileşen nötr sabite düşer
  (`scoring.py`, `neutral_prompt_similarity: 0.50`).
- 2026-08-09 19:13 üretiminde ("otobüste giderken huzurlu" → K-pop/parti listesi çıktı)
  listedeki 25 parçanın yalnızca **4'ünün** sanatçısı etiketliydi. Havuzun %84'ü için
  prompt bileşeni sabitti; sıralamayı `artist_affinity + recency` belirledi — yani
  birebir "son dinlenenler toplamı".
- Etiket kapsamı düşüktü çünkü enrichment MusicBrainz ad araması **1 istek/sn** ile
  sıralı ilerliyor ve worker yalnızca API süreci ayaktayken çalışıyor. Yeni bağlanan
  bir hesapta senkrondan hemen sonra üretim yapılırsa kapsam sıfıra yakın.

### 1.2 Bu işin kapsamı

1. **P1902 hızlı yolu:** Wikidata sanatçı öğeleri Spotify artist ID'sini `P1902` ile
   taşıyor. Elimizde Spotify ID zaten var — MusicBrainz ad aramasını (1 istek/sn duvarı
   + aynı-ad belirsizliği) atlayıp doğrudan Spotify ID → Wikidata (MBID `P434` +
   genre `P136`) gidilir. Worker turunun ön aşaması olur; kaçaklar mevcut yola düşer.
2. **Üretim anında JIT zenginleştirme:** `POST /generations` etiketsiz profil
   sanatçılarını best-effort tek batch'le çözer. "Bağlan → hemen üret" akışında bile
   prompt ilk üretimde çalışır.
3. **Görünürlük:** hat metadata'sına `tagged_candidate_ratio` eklenir ve loglanır.
4. **Haftalık Wikidata süpürmesi (pre-warm):** P1902+P434+P136 taşıyan tüm sanatçılar
   dilim dilim yerel cache'e indirilir; yeni kullanıcının popüler sanatçıları ağa hiç
   çıkmadan etiketlenir. Kullanıcının "büyük setimiz olsun" isteğinin lisans-temiz
   karşılığı.

### 1.3 Kapsam DIŞI (gerekçeleriyle)

| Dışarıda | Gerekçe |
|---|---|
| **Kuyruğa öncelik kolonu** | `collect_artist_refs` top-artist sırasını koruyor, `enqueue` her ref'e artan `datetime.now()` ile `scheduled_at` yazıyor, `claim` `scheduled_at`'e göre sıralıyor — kuyruk **zaten** kullanıcının en çok dinlediği sanatçıdan başlıyor. Kolon eklemek YAGNI. |
| **MusicBrainz dump / mirror** | Kullanıcı kararı (2026-08-08) geçerli. P1902 yolu kimlik darboğazını zaten kaldırıyor; mirror'ın marjinal değeri uzun kuyruk kaçaklarına indi. Yetersiz kalırsa ayrı iş. |
| **MusicBrainz tag/genre (mbdump-derived)** | CC-BY-NC-SA 3.0 — ticari kullanım kapalı. **Hiçbir koşulda ingest edilmez** (2C kararı). |
| **Mobilde "profil hazırlanıyor" görünürlüğü** | Faz 4C'nin profil onay ekranının parçası. |
| **`neutral_prompt_similarity` kalibrasyonu** | Düşük kapsamda nötr-0.5'in etiketli-ama-uyumsuz adayı cezalandırması gerçek bir konu ama kalibrasyon işi → Faz 6 listesine not düşüldü. |

---

## 2. Ölçümler (2026-08-15, canlı)

Tasarım şu canlı problara dayanıyor (2D'nin dersi: dış sözleşme yalnızca canlı çağrıyla
doğrulanır):

- **Kapsam probu** — DB'deki 100 gerçek sanatçı ID'siyle tek batch SPARQL:
  P1902 eşleşen **73/100**; onlardan MBID taşıyan **70**, genre taşıyan **66**,
  ikisini birden taşıyan **66**. Karşılaştırma: mevcut MusicBrainz ad-arama yolunun
  bugüne kadarki kapsamı 91/147 = **%62**. Yani hızlı yol tek başına mevcut kapsamı
  koruyor; kaçakların MB fallback'i kapsamı yalnızca artırır.
- **WDQS davranışı** — probun ilk batch sorgusu sorunsuz döndü (~2 sn, 100 ID'lik
  `VALUES`). Ancak ardışık COUNT sorguları **429** yedi: "Aggressively rate-limiting
  to 1 req / min - this rule was created during active wdqs outage". Çıkarım: süpürme
  **yavaş tempolu, 429-toleranslı ve kaldığı yerden devam edebilir** olmak zorunda;
  toplam öğe sayısı bu yüzden ölçülemedi, tasarım ölçeğe toleranslı (satır tavanı var).

---

## 3. Lisans ve ToS

- Wikidata yapısal verisi **CC0**: ticari kısıt yok, saklama tavanı yok. Süpürme ve
  hızlı yol tamamen bu veride kalıyor.
- Spotify ToS: Wikidata'ya giden tek şey **Spotify artist ID'si** (SPARQL sorgu
  anahtarı). Mevcut mimari MusicBrainz'e sanatçı **adı** gönderiyordu; ID göndermek
  daha azını ifşa eder. Wikidata bir AI modeli değil (§IV.2.1.a kapsamına girmiyor),
  kamuya açık bir veritabanına sorgu anahtarıdır.
- MusicBrainz core (CC0) fallback olarak aynen kalıyor; `inc=tags`/`inc=genres`
  istenmemeye devam ediyor.

---

## 4. Tasarım

### 4.1 `WikidataSpotifyProvider` — P1902 batch sorgusu

`app/services/metadata/wikidata.py` içine ikinci sınıf (mevcut
`WikidataGenreProvider`'ın deseniyle: aynı `http.py` altyapısı, aynı batch mantığı):

```python
@dataclass(frozen=True)
class SpotifyLookupResult:
    mbid: str | None
    genres: list[str]

class WikidataSpotifyProvider:
    async def lookup(self, spotify_ids: list[str]) -> dict[str, SpotifyLookupResult]: ...
```

SPARQL: `VALUES ?sid { ... } ?artist wdt:P1902 ?sid . OPTIONAL { ?artist wdt:P434 ?mbid }
OPTIONAL { ?artist wdt:P136 ?genre }` + İngilizce label servisi. Batch boyutu 25
(mevcut `DEFAULT_BATCH_SIZE` ile tutarlı). Hata modeli mevcutla aynı:
`MetadataUnavailable` yukarı taşınır, 404/veri yokluğu boş sonuçtur.

Bir Spotify ID'ye birden çok Wikidata öğesi eşlenmişse (veri hatası) **ilk MBID'li
öğe** kazanır; genre'lar yalnızca kazanan öğeden alınır — iki farklı sanatçının
etiketi karışmamalı.

### 4.2 `ArtistEnricher.enrich_fast` — hızlı yol

`enrichment.py`'ye yeni metot:

```python
async def enrich_fast(self, refs: list[ArtistRef]) -> set[str]:
    """P1902 hızlı yolu. Çözülen provider_artist_id kümesini döndürür.

    Tek batch başarısızlığı (WDQS 429/timeout) İSTİSNA DEĞİL boş küme:
    kaçaklar zaten MB yoluna düşecek (MVP §8.10 — kaynak hatası üretimi düşürmez).
    """
```

Karar kuralları:

- **MBID + genre var** (%66): kimlik yaz (`MatchMethod.spotify_id`, confidence
  **0.98**) + metadata yaz (`sources: ["wikidata"]`, `map_genres` ile ontology
  eşlemesi, `confidence = mapped_ratio × 0.98`). Çözüldü sayılır.
- **MBID var, genre yok** (~%4): kimlik + boş metadata yaz (mevcut MB yolunun aynı
  durumda yaptığı gibi — negatif cache). Çözüldü sayılır; MB yoluna düşürmek anlamsız,
  o yol da aynı boş Wikidata sonucuna varırdı.
- **P1902 eşleşti ama MBID yok** (~%3): çözülmemiş sayılır → MB ad-arama fallback'i.
  `artist_metadata` PK'sı MBID olduğu için MBID'siz satır yazılamaz; bu %3 için şema
  değiştirmek maliyetine değmez.
- **P1902 eşleşmedi** (%27): çözülmemiş → MB fallback (bugünkü davranış).

Confidence çapraz kontrolü (`cross_checked_confidence`) hızlı yolda **uygulanmaz**:
ID eşleşmesi adın aksine belirsizlik taşımıyor, genre uyuşmazlığıyla cezalandırmak
yanlış sinyal olur. (Zaten Spotify `genres` alanını kaldırdığı için kontrol bugün ölü —
ROADMAP 2C notu.)

`MatchMethod`'a yeni değer: `spotify_id = "spotify_id"`. Kolon düz string, migration
gerektirmiyor. 0.98 > `EXACT_CONFIDENCE` (0.95) bilinçli: doğrudan ID eşleşmesi ad
eşleşmesinden güçlü kanıt.

### 4.3 `run_round` entegrasyonu

Tur akışı şöyle değişir:

1. `claim(batch_size)` — değişmiyor.
2. Talep edilen işlerin ref'leri **tek batch** `enrich_fast`'e gider.
3. Çözülenler `complete` edilir.
4. Kalanlar mevcut **tek tek** MB döngüsünden geçer (backoff/fail mantığı değişmiyor).

`enrich_fast` boş küme döndürürse (WDQS çöktü) tur bugünkü davranışın aynısına düşer.
Tur sonucu (`RoundResult`) değişmiyor; log satırına `fast_resolved` sayısı eklenir.

### 4.4 Üretim anında JIT zenginleştirme

`POST /generations` (`app/api/v1/generations.py`), `tags_by_artist` yüklendikten sonra:

1. Etiketsiz profil sanatçılarını bulur (`tags_by_provider_id` sonucu boş olanlar).
2. Varsa, en fazla **2 batch = 50 sanatçı** için `enrich_fast` çağırır; toplam süre
   `asyncio.wait_for` ile **4 sn** ile sınırlı. Aşarsa/hata verirse sessizce geçilir
   (log INFO) — üretim düşmez, gecikmez.
3. Başarılı sonuçlar repo'ya kalıcı yazılır (bir dahaki üretim cache'ten okur) ve
   `tags_by_artist`/`confidence_by_artist` sözlüklerine eklenip hatta verilir.

Bekleyen enrichment işlerine dokunulmaz: worker aynı sanatçıyı sonra tekrar işlerse
upsert idempotent, zarar yok. (İş tablosuna JIT'ten dokunmak, endpoint'e kuyruk
bağımlılığı eklerdi.)

50 sanatçı tavanı bilinçli: profil ~70-150 sanatçı taşıyabilir; affinity sıralamasında
üstteki 50, aday havuzunu domine eden sanatçıları zaten kapsar. Kalan kuyruğu worker
bitirir.

### 4.5 `tagged_candidate_ratio`

`pipeline.py` aday listesi kurulduktan sonra hesaplar:
`etiketi boş olmayan aday / toplam aday` (aday yoksa alan yazılmaz). `metadata`'ya
yuvarlanmış float olarak konur; `generations.py`'deki `_LOGGED_METADATA_KEYS` beyaz
listesine eklenir. Bu haftaki teşhisi ("prompt neden etkisiz") loglardan görünür kılan
tek satırlık sigorta.

### 4.6 Haftalık Wikidata süpürmesi

Yeni modül `app/services/metadata/sweep.py` + worker'a ikinci periyodik görev.

**Dilimleme:** Spotify ID base62 alfabesinin ilk karakterine göre **62 dilim**
(`STRSTARTS(STR(?sid), "0")` … `"z"`). Dilim başına tek SPARQL sorgusu; sorgu 4.1'in
şablonunun `VALUES` yerine `STRSTARTS` filtreli hali, yalnızca **üç özelliği birden**
(P1902+P434+P136) taşıyan öğeleri ister. Bir dilim WDQS zaman aşımına uğrarsa dilim
ikinci karaktere göre 62 alt dilime bölünür (tek seviye derinlik yeterli; base62²
= 3844 alt dilim en kötü durumda).

**Tempo ve dayanıklılık:** dilimler arası bekleme `wikidata_sweep_query_interval_seconds`
(varsayılan 10 sn). 429'da `Retry-After` varsa ona, yoksa 60 sn'ye uyulur; art arda
5 hatada süpürme turu bırakılır (sonraki kontrol penceresinde kaldığı dilimden devam).
Ölçülen "1 req/min" acil kuralı altında bile 62 dilim ≈ 1 saat — arka planda kabul
edilebilir.

**Yazım:** her dilimin sonuçları mevcut repo üzerinden upsert edilir:
`artist_identities` (provider='spotify', `match_method='spotify_id'`, confidence 0.98)
+ `artist_metadata` (4.2 ile aynı formül). Hızlı yol ve süpürme aynı satırı üretir —
idempotent, çakışma sorunu yok.

**Durum tablosu (migration 0006):** `wikidata_sweep_state` — tek satır:
`id=1, last_completed_at, current_slice (int, 0-61 | null), rows_upserted, updated_at`.
`current_slice` null değilse yarım kalmış tur var, oradan devam edilir.

**Tetikleme:** worker döngüsü kuyruk boş kaldığında (`IDLE_SLEEP` dalına girerken)
kontrol eder: `wikidata_sweep_enabled` açık **ve** `last_completed_at` >
`wikidata_sweep_interval_days` (7) eskiyse süpürmeye bir dilim ilerletir. Ayrı task
yerine worker döngüsüne dilim-dilim iliştirmek kasıtlı: kuyruk işi her zaman süpürmeden
öncelikli ve tek eşzamanlılık kaynağı var (WDQS'e aynı anda iki istek atılmaz).

**Tavan:** `wikidata_sweep_max_artists` (varsayılan 500.000). Aşılırsa süpürme durur ve
WARNING loglanır — Supabase disk bütçesini sessizce yemek yok. Kaba hesap: ~300 bin
sanatçı × ~200 bayt ≈ 60 MB; tavan güvenlik payı.

**Varsayılan KAPALI** (`wikidata_sweep_enabled: bool = False`). Gerekçe: WDQS bugün
olağandışı agresif limitte; ilk koşu bu makinede gözetimli yapılıp ölçülecek
(kaç öğe, kaç dakika, kaç 429). Production'a bilinçli açılır. Hızlı yol + JIT
kullanıcı ağrısını süpürmesiz de çözüyor; süpürme optimizasyon katmanı.

### 4.7 Config

`app/core/config.py`:

```python
wikidata_sweep_enabled: bool = False
wikidata_sweep_interval_days: int = 7
wikidata_sweep_query_interval_seconds: float = 10.0
wikidata_sweep_max_artists: int = 500_000
```

`.env.example` güncellenir. JIT ve hızlı yol config istemez: davranışları sabit,
kapatma senaryoları yok (Wikidata çökerse zaten kendiliğinden no-op'a düşüyorlar).

---

## 5. Veri akışı (özet)

```
POST /sync ──> enqueue(refs)  [değişmiyor; sıra = örtük öncelik]
worker turu ──> claim ──> enrich_fast (1 batch, %66-70 çözer) ──> kalan MB yolu (1/sn)
POST /generations ──> tags_by_artist ──> eksikler için JIT enrich_fast (≤4 sn) ──> hat
worker boşta ──> süpürme dilimi (bayrak açıksa) ──> upsert ──> state ilerler
```

Üç tüketici de aynı iki yazım noktasından geçiyor (`save_identity`, `save_metadata`);
veri şekli tek.

---

## 6. Hata modları

| Durum | Davranış |
|---|---|
| WDQS 429/timeout (hızlı yol, worker) | `enrich_fast` boş küme → tur bugünkü MB davranışına düşer; iş kaybı yok |
| WDQS 429/timeout (JIT) | 4 sn bütçe → sessiz geç, INFO log; üretim etkilenmez |
| WDQS 429 (süpürme) | Retry-After/60 sn bekle; 5 ardışık hatada turu bırak, dilimden devam |
| Aynı Spotify ID'ye çok öğe | İlk MBID'li öğe kazanır; genre karışmaz |
| P1902 var, MBID yok | MB ad-arama fallback'i (ölçülen ~%3) |
| Süpürme tavanı aşıldı | Dur + WARNING; mevcut veri kalır |
| Süreç süpürme ortasında ölür | `current_slice` state'te; sonraki açılışta devam |

---

## 7. Test stratejisi

Mevcut desenler aynen: `httpx.MockTransport` fixture'ları, memory repo, davranış
iddiaları.

- **`WikidataSpotifyProvider`:** SPARQL yanıt fixture'ı — MBID'li/MBID'siz/genre'sız/
  çoklu-öğe satırları; batch bölme; 429 → `MetadataUnavailable`.
- **`enrich_fast`:** dört karar kuralının her biri (4.2); batch hatasında boş küme ve
  hiçbir yazım olmaması.
- **`run_round`:** hızlı çözülenler `complete`, kaçaklar MB yoluna düşüyor; hızlı yol
  tamamen çökünce tur eski davranışın aynısı (regresyon iddiası).
- **JIT:** endpoint testi — etiketsiz sanatçı JIT ile etiketleniyor ve kalıcılaşıyor;
  zaman aşımı üretimi düşürmüyor (yavaş sahte transport).
- **Süpürme:** dilim üretici saf test; state ilerleme/devam; tavan durması; 429
  backoff'u; alt dilime bölünme. Worker entegrasyonu: kuyruk doluyken süpürme dilimi
  çalışmıyor.
- **`tagged_candidate_ratio`:** hat testi + log beyaz listesi testi.
- **Canlı golden (opsiyonel, env-gated):** `TEST_WIKIDATA_LIVE=1` ile bugünkü kapsam
  probunun test hali — golden LLM testleriyle aynı desen. CI'da koşmaz.

SQL entegrasyon testleri (`TEST_DATABASE_URL`) süpürme state repo'su için de yazılır;
bu makinede yine atlanacak (bilinen boşluk, ROADMAP'te kayıtlı).

---

## 8. Başarı ölçütleri

1. Taze hesap senaryosu: senkron sonrası **ilk** üretimde `tagged_candidate_ratio`
   ≥ 0.5 (bugün ~0.16 ölçüldü).
2. Worker'ın 70 sanatçılık kuyruğu eritme süresi dakikalardan ~yarım dakikaya iner:
   %66'sı 3 batch'te saniyeler içinde, kalan ~24 sanatçı MB yolunda 1 istek/sn ile.
3. 4A/4B golden davranış iddiaları ve 572 mevcut test değişmeden geçer.
4. `ruff check` ve `pyright` sıfır hata.
