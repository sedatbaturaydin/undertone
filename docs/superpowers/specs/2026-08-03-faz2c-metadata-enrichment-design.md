# Faz 2C — Metadata Enrichment

Tarih: 2026-08-03
Durum: onaylandı, uygulanacak

## 1. Amaç ve kapsam

`docs/ROADMAP.md §Faz 2`'nin üçüncü alt sistemi. 2B kullanıcının dinleme sinyallerini
sağlayıcıdan bağımsız biçimde sakladı; 2C bu sinyallerdeki **sanatçıları** kanonik bir
kimliğe bağlar, semantik etiketlerini çeker ve kalıcı olarak cache'ler. Böylece Faz 4'ün
skorlama motoru ağa çıkmadan çalışabilir.

Bu spec, `DESIGN_NOTES §1` ve `§2`'nin metadata kaynağı varsayımlarını **değiştiriyor**.
Gerekçe §2 ve §3'te; ölçüm kanıtı §3'te.

### Kapsam içi

- `IdentityProvider` / `GenreProvider` soyutlamaları ve sağlayıcıdan bağımsız modeller
- `MusicBrainzIdentityProvider` — sanatçı adı → kanonik MBID, skor eşiği, negatif cache
- `WikidataGenreProvider` — MBID listesi → genre etiketleri, batch SPARQL
- Ontology eşlemesi: `music_ontology.v2.json`, `tag_aliases.v2.json`, `genre_priors.v1.json`
- `artist_identities`, `artist_metadata`, `enrichment_jobs` tabloları
- Rate-limit'e saygılı arka plan işçisi (lifespan görevi, `FOR UPDATE SKIP LOCKED`)
- Senkron sonrası ön ısıtma (`DESIGN_NOTES §2.2` ilke 1)
- `GET /api/v1/listening` genişletmesi: zenginleştirme durumu + zevk profili
- Mobil: zenginleştirme sayacı ve ontology etiketleri

### Kapsam dışı

| Dışlanan | Gerekçe |
|---|---|
| Parça düzeyi metadata (`track_metadata`) | Sanatçı düzeyi yeterli; `DESIGN_NOTES §2.4`'ten kasıtlı sapma (§2) |
| Last.fm | Ticari lisans kısıtı (§3.1) |
| MusicBrainz tag/genre | Supplementary data, CC-BY-NC-SA — ticari kısıt (§3.1) |
| AcousticBrainz | Ölçümde elendi: 2022 sonrası %0 kapsam (§3.2) |
| Artist co-occurrence grafiği | Dış çağrı ve cache gerektirmiyor; kendi verimizden hesaplanır → Faz 4 |
| `user_taste_vector`, skorlama, MMR | Faz 4 |
| Discogs CC0 style dump | Yükseltme yolu olarak kayıtlı (§9), MVP'de gerekmiyor |
| Spotify katalog doğrulama, playlist export | 2D |
| LLM ile etiketleme | Bütçe kısıtı; ayrıca 2C'yi Faz 3'e bağlardı (§3.3) |

## 2. Verilen kararlar

| Karar | Seçim | Gerekçe |
|---|---|---|
| Metadata kaynakları | MusicBrainz core (kimlik) + Wikidata (genre) | İkisi de CC0, anahtarsız, ücretsiz, ticari kullanıma açık (§3.1) |
| Enrichment granülerliği | **Yalnızca sanatçı düzeyi** | Wikidata genre'ı sanatçı MBID'sine bağlı; parça düzeyi tek müşterisi AcousticBrainz'di ve o elendi (§3.2) |
| Kimlik yolu | Sanatçı adı → MB artist search | ISRC → recording zinciri artık gereksiz; MB çağrı hacmi yüzlerce parçadan düzinelerce sanatçıya iniyor |
| Mood boyutu | `genre_priors` ile genre'dan türetilir | Ölçülmüş mood verisi ticari-temiz biçimde mevcut değil (§3.2). Türetilmiş etiketler `source: "derived"` ve × 0.6 |
| Ontology | `v2` — genre boyutu genişletilir | Gerçek sözlük 14 etikete sığmıyor: 38 parçada 77 farklı Wikidata etiketi (§3.2) |
| Cache kapsamı | `artist_*` tabloları kullanıcıya bağlı **değil** | Sanatçı metadata'sı kişisel veri değil; kullanıcılar arasında amortize eder |
| Bulunamayan kimlik | Negatif cache (`mbid IS NULL`) | Her senkronda yeniden aramak 1 istek/sn bütçesini yakar |
| Yeniden eşleme | `raw_genres_json` + `mapping_version` saklanır | Küratörlü tablo revize edilince ağa çıkmadan yeniden eşlenir |
| İşçi | Lifespan asyncio görevi, kendi session'ı | `BackgroundTasks` `yield`'li dependency'lerle çalışmıyor (2B bulgusu) |
| İş talebi | `FOR UPDATE SKIP LOCKED`, 25'lik tur | Çoklu süreçte çift işleme engeli; tur boyutu Wikidata batch'ine göre |
| Ön ısıtma | Senkron sonrası kuyruğa alma | `DESIGN_NOTES §2.2` ilke 1 |

### Kasıtlı sapmalar

- **`DESIGN_NOTES §2.4`'ün `track_metadata` tablosu yazılmıyor.** Belge parça ve sanatçı
  düzeyinde iki cache öngörüyordu. Ölçüm parça düzeyi semantik verinin ticari-temiz
  biçimde mevcut olmadığını gösterdi (§3.2), dolayısıyla tablo boş kalırdı.
- **`DESIGN_NOTES §1.1`'in `similar_artist_proximity` bileşeni Last.fm grafiğine
  dayanıyordu.** Ticari kısıt nedeniyle kaynak değişiyor: kendi artist co-occurrence
  grafiğimiz. Hesabı Faz 4'e ait; 2C yalnızca kaynağı değiştirme kararını kaydediyor.
- **`DESIGN_NOTES §1.2`'nin `track_semantic_vector`'ü Last.fm track+artist tag'lerinden
  üretiliyordu.** Artık sanatçı düzeyi ontology etiketlerinden üretilecek. Aynı sanatçının
  farklı parçaları aynı vektörü alır; bedeli ve telafisi §9'da.
- **`DESIGN_NOTES §2.2` ilke 3 (ISRC öncelikli kimlik) uygulanmıyor.** ISRC'nin amacı
  MusicBrainz'e gitmeden parça eşleştirmekti; sanatçı düzeyine inince parça kimliğine hiç
  ihtiyaç kalmıyor. Bu, 2B'nin "recently_played'de ISRC yok" bulgusunu da alakasız
  hale getiriyor — o uç sanatçı kimliğini zaten veriyor.
- **`MVP §8.4`'ün eşleştirme öncelik sırası (ISRC → MB recording → normalize eşleşme)
  parça içindi.** Sanatçı düzeyindeki karşılığı: MB skor 100 → skor ≥ 90 → eşleşme yok.
- **`music_ontology.v1.json` yerini `v2`'ye bırakıyor.** v1 dosyası yerinde kalır
  (sürümlü dosya politikası), yeni kod v2'yi okur. Faz 3'ün prompt çıktısı da v2'yi
  kullanacak.
- **`TECH_STACK §7.4`'ün `MetadataProvider` arayüzü iki Protocol'e bölünüyor.** Doküman
  `enrich_track` ve `get_similar_artists` metotlarını tek arayüzde gösteriyor. İkisi de
  bu tasarımda yok: parça düzeyi enrichment kapsam dışı, benzerlik kendi
  co-occurrence grafiğimizden gelecek ve dış sağlayıcı değil. Kalan iki sorumluluk —
  kimlik çözümü ve etiket çekimi — farklı servislere, farklı rate limit'lere ve farklı
  hata modlarına sahip; tek arayüzde birleştirmek MusicBrainz'i Wikidata'nın
  yavaşlığına bağlardı. `CachedMetadataProvider` de yazılmıyor: cache bir sarmalayıcı
  değil, repository katmanının kendisi (`ArtistMetadataRepository`).

## 3. Kaynak seçiminin gerekçesi

### 3.1 Lisans tablosu

Kaynaklar 2026-08-03'te lisans metinlerinden doğrulandı.

| Kaynak | Veri | Lisans | Ticari kullanım |
|---|---|---|---|
| MusicBrainz **core** | MBID, ad, ISRC eşlemesi | CC0 | Serbest |
| MusicBrainz **tag/genre** | Topluluk genre oyları | CC-BY-NC-SA 3.0 | **Hayır** |
| Wikidata | `P136` genre | CC0 | Serbest |
| AcousticBrainz | Mood/enerji sınıflandırıcıları | CC0 | Serbest |
| Discogs dump | Genre + style | CC0 | Serbest |
| Last.fm | Tag, similar artists | Non-commercial | **Hayır** — ayrı anlaşma; revenue-share hakkı saklı; 100 MB saklama tavanı |

MetaBrainz'in canlı servisini ticari olarak kullanmak için destek tarifesi bekleniyor
(bugün "Stealth Start-Up" $0, büyüyünce Bronze $100/ay). Veri CC0 olduğu için bu bir
erişim/destek ücreti; ürün ticarileşirse gündeme gelir, 2C'yi bloke etmiyor.

**Ayrıca kayda geçen risk:** en kısıtlayıcı bağımlılık Spotify'ın kendisi. Developer ToS
§IV.3.1 Spotify içeriğini saklamayı/derlemeyi "SDA'yı çalıştırmak için kesinlikle gerekli
olan" dışında yasaklıyor; 2B'nin `listening_snapshots` tablosu bu sınırda. §IV.2.1.a ise
Spotify içeriğini AI modeline beslemeyi yasaklıyor — öneri motorumuz deterministik
matematik olduğu için oraya girmiyor. 2C bu konuyu çözmüyor, riski kaydediyor.

### 3.2 Kapsam ölçümü (2026-08-03)

38 parçalık katmanlı örneklem, gerçek Spotify ISRC'leriyle. Zincir:
Spotify search → MB ISRC → recording + artist MBID → Wikidata `P434→P136` +
AcousticBrainz highlevel.

| Katman | ISRC | MB kaydı | Wikidata genre | AcousticBrainz mood |
|---|---|---|---|---|
| A mainstream <2022 | 100% | 100% | 100% | 87% |
| B mainstream **>2022** | 100% | 100% | 100% | **0%** |
| C indie <2022 | 100% | 100% | 100% | 100% |
| D **Türkçe** | 75% | 50% | **100%** | 37% |
| E uzun kuyruk | 83% | 66% | 50% | 66% |
| **Toplam** | 92% | 84% | **92%** | **57%** |

Üç sonuç:

1. **Wikidata genre kapsamı yüksek ve Anglo-merkezli değil.** Türkçe sanatçıların 8/8'inde
   isabetli veri: Duman → `grunge, psychedelic rock, Anatolian rock`, Müslüm Gürses →
   `Turkish folk music`, Gaye Su Akyol → `Anatolian rock`. Örneklemde 77 farklı etiket.
2. **AcousticBrainz kullanılamaz.** 2022 sonrası çıkışlarda 8/8 boş — proje 2022'de veri
   toplamayı durdurdu, bu yumuşak bozulma değil sert duvar. Son dört yılın müziğinde hiç
   semantik veri olmaması keşif ürünü için baştan kırık. Mevcut değerler de elle
   kontrolde güvenilir bulunmadı (`Creep → party`, `Back to Black → happy`,
   `Dreams → aggressive`); bu ikinci gözlem özneldir ve kararın gerekçesi değildir,
   %0 kapsam tek başına belirleyicidir.
3. **AcousticBrainz düşünce parça düzeyi kimliğe ihtiyaç kalmıyor.** ISRC → MB recording
   zincirinin tek müşterisi oydu. Wikidata genre'ı sanatçı MBID'sine bağlı.

ISRC %92'nin içindeki başarısızlıkların bir kısmı ölçüm betiğinin Spotify arama
sorgusundan kaynaklanıyor (üç parça bulunamadı), kaynakların kısıtından değil. Üretimde
parçalar kullanıcının kütüphanesinden geldiği için arama adımı yok.

Ölçümün yapılamadığı şey: kullanıcının **kendi** kütüphanesiyle doğrulama. 2B'nin
doğrulama verisi veritabanında yok (tablolar boş, `streaming_connections` 0 satır), bu
yüzden katmanlı örneklem kullanıldı. Gerçek kütüphane doğrulaması §8'de manuel adım.

### 3.3 Neden LLM ile etiketleme değil

Sanatçı adını LLM'e verip ontology etiketi istemek teknik olarak cazipti: cache global,
sanatçı düzeyinde ucuz, çıktı bizim verimiz. Üç gerekçeyle dışlandı: (a) OpenAI çağrıları
ücretli ve bütçe yok, (b) 2C'yi Faz 3'ün henüz var olmayan LLM gateway'ine bağlardı,
(c) Spotify ToS §IV.2.1.a Spotify içeriğini modele beslemeyi yasaklıyor — sanatçı adını
MusicBrainz'den almak bunu aşardı ama gereksiz karmaşıklık. Yerel model ile ileride
yeniden değerlendirilebilir; `MetadataProvider` arkasında izole bir ekleme olur.

## 4. Mimari

```text
POST /integrations/spotify/sync                       (2B — mevcut)
  └─ snapshot'lar yazıldıktan sonra
     └─ enrichment.enqueue(sanatçılar)  ──────────►  enrichment_jobs (pending)
                                                            │
lifespan arka plan işçisi (süreç başına tek görev)          │
  └─ claim: FOR UPDATE SKIP LOCKED, 25'lik tur  ◄───────────┘
       ├─ MusicBrainzIdentityProvider     token bucket 1 istek/sn
       ├─ WikidataGenreProvider           tek batch SPARQL
       └─ ontology eşlemesi               yerel, ağsız
     └─ artist_identities + artist_metadata upsert → job = done

GET /api/v1/listening                                 (2B — genişletilir)
  └─ zenginleştirme durumu + kullanıcının en sık ontology etiketleri
```

### Oluşturulacak

| Dosya | Sorumluluk |
|---|---|
| `app/services/metadata/__init__.py` | Paket |
| `app/services/metadata/models.py` | `ArtistRef`, `ResolvedArtist`, `ArtistMetadata`, `Tag`, `MatchMethod`, `TagSource` |
| `app/services/metadata/protocols.py` | `IdentityProvider`, `GenreProvider` Protocol'leri |
| `app/services/metadata/http.py` | Ortak istemci: `prefer_ipv4`, timeout, 503/429 yeniden deneme |
| `app/services/metadata/ratelimit.py` | Token bucket; zaman kaynağı enjekte edilebilir |
| `app/services/metadata/musicbrainz.py` | Sanatçı arama, skor eşiği, User-Agent |
| `app/services/metadata/wikidata.py` | Batch SPARQL, `P434 → P136` |
| `app/services/metadata/ontology.py` | `domain-data` JSON'larını yükler; genre → canonical tag + mood prior |
| `app/services/metadata/enrichment.py` | Tek işi baştan sona yürüten orkestrasyon, confidence hesabı |
| `app/services/metadata/worker.py` | Kuyruk döngüsü, backoff, stale `running` kurtarma |
| `app/services/metadata/errors.py` | `MetadataUnavailable`, `IdentityNotFound` |
| `app/models/metadata.py` | `ArtistIdentity`, `ArtistMetadata`, `EnrichmentJob` ORM |
| `app/schemas/metadata.py` | `EnrichmentStatus`, `TasteTag` ve alt modeller |
| `migrations/versions/0004_faz2c_metadata.py` | Üç tablo |
| `packages/domain-data/music_ontology.v2.json` | Genişletilmiş genre boyutu |
| `packages/domain-data/tag_aliases.v2.json` | Wikidata etiketleri → canonical tag |
| `packages/domain-data/genre_priors.v1.json` | Canonical genre → mood/enerji ağırlıkları |

### Değiştirilecek

| Dosya | Değişiklik |
|---|---|
| `app/main.py` | Lifespan'e işçi görevini bağla; `DATABASE_URL` yoksa başlatma |
| `app/api/v1/integrations.py` | Senkron sonrası `enqueue` çağrısı |
| `app/api/v1/listening.py` | Özete zenginleştirme durumu + zevk profili ekle |
| `app/repositories/protocols.py` | `ArtistMetadataRepository`, `EnrichmentJobRepository` |
| `app/repositories/sql.py`, `memory.py` | İki yeni deponun implementasyonları |
| `app/api/dependencies.py` | Yeni depo dependency'leri |
| `app/core/config.py` | `musicbrainz_contact_email` zaten var; `metadata_worker_enabled`, `metadata_batch_size` eklenir |
| `app/schemas/listening.py` | `ListeningOverview` genişletmesi |
| `apps/mobile/src/app/settings/integrations.tsx` | Zenginleştirme sayacı + etiket listesi |
| `apps/mobile/src/lib/types.ts` | Yeni alanlar |

### Nötr modeller

```python
class MatchMethod(StrEnum):
    exact = "exact"        # MB skoru 100, tek aday
    scored = "scored"      # MB skoru >= 90
    none = "none"          # eşleşme yok — negatif cache


class TagSource(StrEnum):
    wikidata = "wikidata"  # gözlenmiş: Wikidata genre'ından eşlendi
    derived = "derived"    # türetilmiş: genre_priors ile çıkarıldı


@dataclass(frozen=True)
class ArtistRef:
    """Sağlayıcı tarafındaki sanatçı — kimliği henüz çözülmemiş."""
    provider: str
    provider_artist_id: str
    name: str
    provider_genres: list[str]   # çapraz kontrol için (§6)


@dataclass(frozen=True)
class ResolvedArtist:
    mbid: str | None
    name: str
    match_method: MatchMethod
    confidence: float


@dataclass(frozen=True)
class Tag:
    value: str          # canonical ontology etiketi
    weight: float
    source: TagSource


@dataclass(frozen=True)
class ArtistMetadata:
    mbid: str
    name: str
    tags: list[Tag]
    raw_genres: list[str]
    confidence: float
    sources: list[str]
    mapping_version: int
```

`Tag`'in `{value, weight, source}` şekli `MVP §8.4`'teki örnek JSON ile birebir aynı.

## 5. Veri modeli

`artist_identities` ve `artist_metadata` **kullanıcıya bağlı değil**: `users`'a foreign
key taşımıyorlar, kullanıcı silinince silinmiyorlar. Sanatçı metadata'sı kişisel veri
değil ve kullanıcılar arasında amortize eder — 2C'nin biriktirdiği asıl varlık bu.

```text
artist_identities
  provider              text        PK ─┐  'spotify'
  provider_artist_id    text        PK ─┘
  name_at_lookup        text           hangi adla arandı (denetim)
  mbid                  uuid NULL      NULL = denendi, bulunamadı
  match_method          text           CHECK IN ('exact','scored','none')
  confidence            float          CHECK 0 <= confidence <= 1
  resolved_at           timestamptz
  INDEX (mbid) WHERE mbid IS NOT NULL

artist_metadata
  mbid                  uuid        PK
  name                  text
  tags_json             jsonb          [{value, weight, source}]
  raw_genres_json       jsonb          Wikidata'nın ham etiketleri
  confidence            float          CHECK 0 <= confidence <= 1
  sources               text[]
  mapping_version       int
  fetched_at            timestamptz

enrichment_jobs
  id                    uuid        PK
  entity_type           text           CHECK IN ('artist')  — genişlemeye açık
  provider              text
  provider_entity_id    text
  name_hint             text
  status                text           CHECK IN ('pending','running','done','failed')
  attempts              int            DEFAULT 0
  last_error            text NULL
  scheduled_at          timestamptz    DEFAULT now()
  claimed_at            timestamptz NULL
  completed_at          timestamptz NULL
  UNIQUE (entity_type, provider, provider_entity_id)
    WHERE status IN ('pending','running')
  INDEX (status, scheduled_at)
```

`entity_type` CHECK'i tek değerli ama kolon duruyor: `DESIGN_NOTES §2.4` 'recording'i de
öngörüyor ve ileride parça düzeyi eklenirse (§9) tablo değişmez.

Kısmi UNIQUE index aynı sanatçı için ikinci bir bekleyen iş oluşmasını engelliyor;
`done`/`failed` satırlar kısıtın dışında kaldığı için geçmiş korunuyor ve yeniden
zenginleştirme mümkün.

## 6. Kimlik çözümü ve confidence

```text
MusicBrainz artist search (limit=2)
      skor 100 ve ikinci adayın skoru < 100   → exact,  taban 0.95
      skor >= 90                              → scored, taban 0.85
      skor <  90 veya sonuç yok               → none,   0.0

çapraz kontrol — yalnızca İKİ taraf da doluysa uygulanır:
      kesişim varsa   confidence = min(1.0, taban + 0.05)
      kesişim yoksa   confidence = max(0.0, taban - 0.15)
      taraflardan biri boşsa değişiklik yok
```

`exact` için `limit=2` ile arama yapılıyor: MusicBrainz aynı ada sahip birden çok
sanatçıya da 100 verebiliyor, o durumda hangisi olduğundan emin olamayız ve `scored`
seviyesine düşülür.

Çapraz kontrol 2B'nin `listening_snapshot_items.metadata_json` içinde zaten sakladığı
`genres` alanını kullanıyor: ek ağ çağrısı yok, ve aynı adlı yanlış sanatçıyı yakalayan
bağımsız bir sinyal. **Ceza yalnızca iki taraf da doluyken uygulanıyor** — Wikidata'nın
verisi yoksa bu kimliğin yanlış olduğunun kanıtı değildir, yalnızca veri yokluğudur.
Parçalardan keşfedilen sanatçılarda Spotify `genres` alanı bulunmadığı için (yalnızca
`top_artists` öğeleri taşıyor) çapraz kontrol o sanatçılarda çalışmaz.

Metadata confidence:

```text
mapped_ratio      = eşlenebilen ham genre / toplam ham genre
metadata_conf     = mapped_ratio * identity_confidence
derived tag weight = prior_weight * 0.6      # gözlenmiş değil, türetilmiş
```

`derived` ayrımı `MVP §8.4`'ün örneğinde de var; Faz 4'ün gözlenmiş etiketle tahmini
ayırt etmesini sağlıyor. Ham genre hiç eşlenemezse `metadata_conf = 0` ve sanatçı
`raw_genres_json` ile kaydedilir — eşleme tablosu genişletildiğinde `mapping_version`
sayesinde ağa çıkmadan yeniden eşlenir.

## 7. Ontology eşlemesi

Üç dosya, üç ayrı iş:

```text
music_ontology.v2.json   canonical etiket kümesi; genre boyutu genişletilir
                         (v1'in 14 etiketi gerçek sözlüğü karşılamıyor — §3.2)
                         mood / energy / context boyutları değişmiyor

tag_aliases.v2.json      "alternative rock"   → alternative        1:1 kanonikleştirme
                         "anatolian rock"     → psychedelic_rock
                         "turkish folk music" → folk

genre_priors.v1.json     grunge   → {intense: 0.7, aggressive: 0.6, dark: 0.5}
                         shoegaze → {dreamy: 0.8, melancholic: 0.5}
                         slowcore → {melancholic: 0.8, calm: 0.6}
                                                       1:N mood/enerji türetimi
```

**v2'nin genre boyutu nasıl belirlenecek:** liste, gözlemlenen Wikidata sözlüğünden
türetilir — 38 parçalık örneklem 77 farklı etiket verdi, üretimde bu sayı büyüyecek.
Hedef 25–30 canonical genre etiketi: sözlüğün büyük bölümünü kapsayacak kadar geniş,
kosinüs benzerliğini seyrekleştirmeyecek kadar dar. Kararı veri veriyor: ilk manuel
doğrulama turunda `raw_genres_json` biriktikten sonra en sık etiketler listelenir ve
liste ona göre kesinleştirilir. Bu yüzden v2 tek seferde donmuş bir dosya değil; ilk
uygulama turunda bir kez revize edilmesi **beklenen** davranıştır — `mapping_version`
tam olarak bunu ucuz kılmak için var (§5).

`genre_priors` mood ve energy boyutlarını dolduran şey; ölçülmüş mood verisi
ticari-temiz biçimde bulunmadığı için (§3.2) kural tablosuyla türetiliyor.
`intensity_map.v1.json` bu desenin repoda mevcut örneği — canonical etiketten yoğunluk
türetiyor.

Eşlenemeyen ham genre'lar `raw_genres_json`'da kalır ve `ontology.py` bunları sayaçla
loglar; tabloyu hangi etiketlerle genişletmek gerektiği böyle görünür olur. Sessizce
`other`'a düşürmek, eksik küratörlüğü gizler.

`tag_aliases` ve `music_ontology` **v2 olarak yazılıyor**, v1 dosyaları yerinde kalıyor:
sürümlü dosya politikası, ve v1'i okuyan bir tüketici bugün yok.

## 8. İşçi ve akış

### Kuyruğa alma

`POST /sync` snapshot'ları yazdıktan sonra **üç snapshot tipindeki** farklı sanatçıları
toplar ve `enqueue` eder:

| Snapshot tipi | Sanatçı kimliği nereden | Spotify `genres` var mı |
|---|---|---|
| `top_artists` | `provider_artist_id` kolonu | ✅ `metadata_json.genres` |
| `top_tracks` | `metadata_json.artist_provider_ids` | ❌ |
| `recently_played` | `metadata_json.artist_provider_ids` | ❌ |

`recently_played`'in de dahil olması, 2B'nin ISRC boşluğunun neden alakasız kaldığını
gösteriyor: o uçta parça nesnesi sadeleştirilmiş olsa da sanatçı kimliği geliyor, ve
2C'nin ihtiyacı olan tek şey o. Parçalardan keşfedilen sanatçılarda Spotify `genres`
alanı bulunmadığı için çapraz kontrol (§6) yalnızca `top_artists` kaynaklı sanatçılarda
çalışır.

Zaten `artist_identities`'te çözülmüş ve `artist_metadata`'sı tazeyse iş oluşturulmaz —
`enqueue` idempotent.

Kuyruğa alma senkron yanıtını bloke etmiyor: tek `INSERT ... ON CONFLICT DO NOTHING`.

### İşçi döngüsü

```text
başlangıçta:  stale kurtarma — status='running' ve claimed_at < now()-5dk
              olan işler pending'e döner (süreç ortasında ölmüş turlar)

her turda:    claim  SELECT … WHERE status='pending' AND scheduled_at <= now()
                     ORDER BY scheduled_at LIMIT :batch
                     FOR UPDATE SKIP LOCKED
                     → status='running', claimed_at=now()

              MusicBrainz: sıralı, token bucket 1 istek/sn
              Wikidata:    çözülen MBID'ler için tek batch SPARQL
              eşleme:      yerel, ağsız
              yazım:       artist_identities + artist_metadata upsert
                           → status='done', completed_at=now()

kuyruk boşsa: 5 sn uyu
```

- **`SKIP LOCKED`**: çoklu uvicorn sürecinde aynı iş iki kez işlenmez.
- **Tur boyutu Wikidata batch'ine göre** (varsayılan 25): MB kısmı sıralı ve yavaş, ama
  Wikidata 25 MBID'i tek sorguda veriyor.
- **`attempts >= 3` → `failed`**, `last_error` yazılır. Geçici hatalarda `scheduled_at`
  exponential backoff ile ileri alınır (1 dk, 5 dk, 25 dk).
- **`DATABASE_URL` boşsa işçi başlamaz.** Anahtarsız `pnpm api:dev` modu bozulmamalı;
  bellek içi depoda kalıcı kuyruk kavramı da yok.
- **`metadata_worker_enabled`** ayarı testlerde ve CI'da işçiyi kapatır.

### Endpoint genişletmesi

`GET /api/v1/listening` yanıtına iki alan eklenir:

```json
{
  "enrichment": { "total_artists": 52, "enriched": 47, "pending": 4, "failed": 1 },
  "taste_tags": [
    { "value": "indie_rock", "weight": 0.81 },
    { "value": "melancholic", "weight": 0.64 }
  ]
}
```

`taste_tags` **yalnızca gösterim amaçlı**: `top_artists` (`medium_term`) öğelerinin
ontology etiketleri, öğenin `weight` değeriyle çarpılıp etiket bazında toplanır, sonra en
büyük değere bölünerek `[0, 1]`'e normalize edilir. En yüksek 8 etiket döner. Faz 4'ün
`user_taste_vector`'ü **değil** — o zaman sönümü,
confidence ağırlığı ve normalizasyon içerecek (`DESIGN_NOTES §1.1`). Bu ayrım spec'te
açık tutuluyor ki Faz 4 bunu hazır bir profil sanmasın.

## 9. Bilinen bedeller ve yükseltme yolu

**Parça düzeyi ayrım yok.** Aynı sanatçının sakin ve sert parçası aynı semantik vektörü
alır. Telafisi: parça seçimi `artist_affinity`, `discovery_fit` ve `popularity_fit` ile
parça düzeyinde ayrışmaya devam eder; `intensity_map` genre'dan yoğunluk türetir; Faz 5'in
`user_feedback` tablosu zamanla parça düzeyi düzeltme biriktirir.

**Yükseltme yolu — Discogs CC0 dump.** Release düzeyinde *style* veriyor (`Slowcore`,
`Shoegaze`, `Dream Pop` gibi ince etiketler), CC0, ticari kısıt yok. Albüm granülerliği
kazandırır. Bedeli XML dump indirme, parse ve depolama; MVP'de gerekmiyor. `MetadataProvider`
arkasında izole bir ekleme.

**Uzun kuyruk kapsamı.** Wikidata E katmanında %50 — obscure sanatçıda etiket
bulunmayabilir. Bu durumda sanatçı `metadata_conf = 0` ile kaydedilir ve
`DESIGN_NOTES §1.7`'nin güven cezası devreye girer; parça keşif kotasında kullanılabilir,
ana gövdeyi oluşturamaz.

**Ölçülmemiş mood.** `genre_priors` küratörlü bir tahmin, gözlem değil. `derived` etiketler
× 0.6 ile zayıflatılıyor ama kalibrasyonu golden dataset ile Faz 4'te yapılmalı —
`DESIGN_NOTES §1.7`'nin `neutral_prompt_similarity` notuyla aynı mantık.

## 10. Hata yönetimi

| Durum | Davranış |
|---|---|
| MusicBrainz `503` (rate limit) | Token bucket'ı yavaşlat, backoff, yeniden dene |
| MusicBrainz eşleşme yok | `match_method='none'`, negatif cache, iş `done` — hata değil |
| Wikidata `429` / timeout | Batch yeniden kuyruğa; MB kimliği korunur, yeniden aranmaz |
| Wikidata genre döndürmedi | `raw_genres=[]`, `metadata_conf=0`, iş `done` |
| Ham genre hiç eşlenemedi | Kaydedilir + loglanır; eşleme tablosu genişleyince yeniden eşlenir |
| 3 deneme sonrası | `failed` + `last_error`; kullanıcı akışı etkilenmez |
| Süreç tur ortasında öldü | Stale kurtarma işleri `pending`'e döndürür |
| `MUSICBRAINZ_CONTACT_EMAIL` boş | İşçi başlamaz + uyarı loglanır. MusicBrainz kimliksiz istemcileri kısıtlıyor |

Hiçbir dış servis hatası kullanıcı isteğini düşürmüyor: zenginleştirme tamamen arka
planda ve `MVP §8.10`'un zarif bozulma ilkesine uyuyor.

## 11. Test stratejisi

| Dosya | Kapsam |
|---|---|
| `tests/test_metadata_ontology.py` | Genre → canonical eşleme, prior türetimi, eşlenemeyen etiket sayacı, `derived` ağırlık katsayısı. Saf fonksiyon, ağsız |
| `tests/test_metadata_musicbrainz.py` | `MockTransport` + kaydedilmiş yanıtlar: skor 100 / ≥90 / <90, boş sonuç, `503` + backoff, User-Agent gönderiliyor |
| `tests/test_metadata_wikidata.py` | Batch SPARQL kurulumu, çoklu MBID gruplama, boş sonuç, `429` |
| `tests/test_metadata_ratelimit.py` | Token bucket: enjekte edilen saatle, gerçek `sleep` yok |
| `tests/test_metadata_enrichment.py` | Confidence hesabı: çapraz kontrol bonusu/cezası, `mapped_ratio`, kimlik yoksa akış |
| `tests/test_metadata_worker.py` | claim → done, backoff, `attempts` sınırı → `failed`, stale kurtarma |
| `tests/test_metadata_endpoints.py` | `GET /listening` genişletmesi: dolu, boş, kısmen zenginleşmiş |
| `tests/test_repositories.py` (genişletme) | İki yeni depo; `SKIP LOCKED` ve kısmi UNIQUE index gerçek PostgreSQL'e karşı; kullanıcı silinince `artist_*` tablolarının **silinmediği** |

Komutlar: `pnpm api:test`, `pnpm api:lint`, `pnpm api:typecheck`,
`pnpm api:migrate:check`, `pnpm -r typecheck`, `pnpm -r lint`. SQL entegrasyon testleri
`TEST_DATABASE_URL` gerektirir ve şemayı sıfırlar.

### Manuel doğrulama

Gerçek Spotify hesabıyla: bağlan → senkron → işçinin gerçek MusicBrainz ve Wikidata
çağrılarıyla sanatçıları zenginleştirdiğini gör. Ardından kontrol edilecekler:

- `artist_identities`'te MBID'ler var, bulunamayanlar `match_method='none'` ile duruyor
- `artist_metadata.tags_json` canonical ontology etiketleri taşıyor, `source` alanı
  `wikidata` ve `derived` ayrımını yapıyor
- Mobilde zenginleştirme sayacı ilerliyor ve zevk profili kullanıcının müziğini yansıtıyor
- Kullanıcı silindiğinde `artist_*` tabloları etkilenmiyor (global cache)
- İkinci senkron çözülmüş sanatçılar için yeni iş oluşturmuyor

Bu, §3.2'de yapılamayan **kullanıcının kendi kütüphanesiyle** doğrulama adımıdır.

## 12. Tamamlanma kriterleri

- Senkron sonrası sanatçılar otomatik kuyruğa alınıyor, işçi arka planda tüketiyor
- MusicBrainz çağrıları 1 istek/sn sınırına uyuyor ve User-Agent gönderiyor
- Wikidata genre'ları batch SPARQL ile çekiliyor, canonical ontology etiketlerine eşleniyor
- Mood/enerji etiketleri `genre_priors`'dan türetiliyor ve `derived` olarak işaretleniyor
- Confidence hesabı çapraz kontrolü uyguluyor; bulunamayan kimlik negatif cache'leniyor
- Eşlenemeyen ham genre'lar saklanıyor ve loglanıyor; `mapping_version` ile yeniden eşlenebilir
- İşçi süreç yeniden başladığında kaldığı yerden devam ediyor (stale kurtarma)
- Üç deneme sonrası `failed`; hiçbir dış hata kullanıcı isteğini düşürmüyor
- `GET /listening` zenginleştirme durumunu ve zevk profilini dönüyor
- Kullanıcı kendi zevk profilini uygulamada ontology etiketleri olarak görüyor
- `artist_*` tabloları kullanıcı silinince silinmiyor
- Anahtarsız çalışma bozulmuyor; Faz 1, 2A ve 2B endpoint'leri etkilenmiyor
- Tüm doğrulama komutları geçiyor
