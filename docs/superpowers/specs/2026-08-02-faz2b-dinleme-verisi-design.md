# Faz 2B — Dinleme Verisi Senkronizasyonu

Tarih: 2026-08-02
Durum: onaylandı, uygulanacak

## 1. Amaç ve kapsam

`docs/ROADMAP.md §Faz 2`'nin ikinci alt sistemi. 2A Spotify hesabını bağladı ve
şifreli token'ı sakladı; 2B o token'ı kullanarak kullanıcının dinleme sinyallerini
çeker ve sağlayıcıdan bağımsız biçimde saklar.

### Kapsam içi

- Sağlayıcıdan bağımsız `MusicProvider` Protocol'ü ve nötr modeller
- `SpotifyMusicProvider` — Spotify yanıtlarını bu modellere normalize eder
- Top tracks ve top artists (üç zaman aralığı), recently played
- `listening_snapshots` ve `listening_snapshot_items` tabloları
- `POST /api/v1/integrations/spotify/sync` ve bağlantı sonrası otomatik tetikleme
- `GET /api/v1/listening` — saklanan verinin özeti
- Mobil: son senkron zamanı, "Verileri yenile", en çok dinlenen 5 sanatçı ve 5 şarkı

### Kapsam dışı

- MusicBrainz kimlik eşleştirmesi, Last.fm tag/similar artist, metadata cache,
  `enrichment_jobs` → 2C
- Spotify katalog araması, playlist oluşturma ve export → 2D
- Skorlama, aday üretimi, zaman sönümü uygulaması → Faz 4
- `user_feedback` tablosu → Faz 5
- Native deep link doğrulaması → Faz 6 (2A'dan devreden boşluk)

## 2. Verilen kararlar

| Karar | Seçim | Gerekçe |
|---|---|---|
| Senkron biçimi | Senkron endpoint, 7 çağrı `asyncio.gather` ile paralel | Tek kod yolu; yavaş DNS'te bile tek round-trip. Job tablosu + polling altyapısı `DESIGN_NOTES §2.3`'te 2C'nin MusicBrainz rate limiti için öngörülmüş, 7 çağrı için değil |
| Snapshot saklama | Yalnızca en güncel (`UNIQUE` + değiştirme) | Kullanıcı başına en fazla 7 satır. Skorlama modeli snapshot geçmişine ihtiyaç duymuyor (§5) |
| Tazelik koruması | Son senkron < 1 saat ise no-op, `?force=true` geçer | Yenile düğmesine art arda basmak Spotify kotasını yakmasın |
| `weight` | Rank'ten türeyen sabit taban; zaman sönümü yok | Sönüm hesaplandığı ana çakılı kalırdı; Faz 4 skorlama anında uygular |
| Otomatik tetikleme | Bağlantı başarılı olunca **mobil** `POST /sync` çağırır | Aşağıdaki gerekçe |
| Kısmi hata | Başarılı olanlar yazılır, hepsi başarısızsa 502 | `MVP §8.10`: zarif bozulma |
| Özet zaman aralığı | `medium_term` | Son ~6 ay; en temsili |

### Kasıtlı sapmalar

- **`MusicProvider` imzası `TECH_STACK §7.4`'ten farklı.** Doküman
  `get_recently_played(self, user_id)` gösteriyor; bu, provider'ı token deposuna
  bağımlı kılardı. Provider access token ile kuruluyor, kullanıcıyı token'a çeviren
  tek yer `app/services/spotify/tokens.py`.
- **`MVP §9`'un `listening_snapshots` tanımına `time_range` kolonu eklendi.** Alternatif,
  `snapshot_type`'a `top_tracks_short_term` gibi birleşik değerler yazmaktı; ayrı kolon
  hem sorgulanabilir hem CHECK ile doğrulanabilir.
- **`listening_snapshot_items`'a `played_at` eklendi.** `recently_played` öğelerinin
  dinlenme zamanı `metadata_json` içinde gömülü kalsaydı zaman ağırlığı hesabı JSONB
  içinden okumak zorunda kalırdı.

## 3. Mimari

```text
POST /sync
  │
  ├─ tokens.py            → geçerli access token (gerekirse yeniler)
  ├─ SpotifyMusicProvider → MusicProvider implementasyonu
  │
  └─ listening/sync.py    → 7 çağrı paralel, snapshot'ları yaz
                            (yalnızca MusicProvider'ı görür, Spotify'ı bilmez)
```

### Oluşturulacak

| Dosya | Sorumluluk |
|---|---|
| `app/services/music/__init__.py` | Paket |
| `app/services/music/models.py` | `TimeRange`, `ProviderTrack`, `ProviderArtist`, `PlayEvent` |
| `app/services/music/protocols.py` | `MusicProvider` Protocol'ü |
| `app/services/spotify/provider.py` | `SpotifyMusicProvider` — `SpotifyClient`'ı sarar, yanıtları normalize eder |
| `app/services/listening/__init__.py` | Paket |
| `app/services/listening/sync.py` | Senkron orkestrasyonu ve tazelik koruması |
| `app/models/listening.py` | `ListeningSnapshot`, `ListeningSnapshotItem` |
| `app/schemas/listening.py` | `SyncResult`, `SnapshotResult`, `ListeningOverview` ve alt modelleri |
| `app/api/v1/listening.py` | `GET /api/v1/listening` |
| `migrations/versions/0003_faz2b_listening_snapshots.py` | İki tablo |

### Değiştirilecek

| Dosya | Değişiklik |
|---|---|
| `app/services/spotify/client.py` | Ortak 429 yeniden deneme yardımcısı; `get()` metodu |
| `app/services/spotify/oauth.py` | 429 mantığı ortak yardımcıya taşınır |
| `app/models/__init__.py` | Yeni modellerin export'u |
| `app/repositories/protocols.py` | `ListeningSnapshotRepository` |
| `app/repositories/memory.py`, `sql.py` | İki implementasyon |
| `app/api/dependencies.py` | `ListeningSnapshotRepoDep`, `SpotifyTokenManagerDep` |
| `app/api/v1/integrations.py` | `POST /sync` |
| `app/api/v1/router.py` | `listening` router'ı |
| `apps/mobile/src/lib/types.ts`, `api.ts` | Yeni tipler ve çağrılar |
| `apps/mobile/src/app/settings/integrations.tsx` | Son senkron, yenile düğmesi, top 5 listeleri |

### Nötr modeller

```python
class TimeRange(StrEnum):
    short_term = "short_term"
    medium_term = "medium_term"
    long_term = "long_term"


@dataclass(frozen=True)
class ProviderArtist:
    provider_id: str
    name: str
    genres: list[str]
    popularity: int | None
    image_url: str | None


@dataclass(frozen=True)
class ProviderTrack:
    provider_id: str
    name: str
    artist_names: list[str]
    artist_provider_ids: list[str]
    album_name: str | None
    isrc: str | None
    duration_ms: int | None
    popularity: int | None


@dataclass(frozen=True)
class PlayEvent:
    track: ProviderTrack
    played_at: datetime


class MusicProvider(Protocol):
    async def get_top_tracks(self, time_range: TimeRange, limit: int) -> list[ProviderTrack]: ...
    async def get_top_artists(self, time_range: TimeRange, limit: int) -> list[ProviderArtist]: ...
    async def get_recently_played(self, limit: int) -> list[PlayEvent]: ...
```

`isrc` özellikle taşınıyor: `DESIGN_NOTES §2.2` MusicBrainz çağrı hacmini düşürmek için
ISRC önceliğine dayanıyor ve Spotify bunu top tracks yanıtında `external_ids.isrc`
olarak zaten veriyor.

## 4. Veri modeli

```text
listening_snapshots
- id             uuid         pk
- user_id        uuid         fk users(id) on delete cascade, not null
- provider       varchar(20)  not null      -- CHECK ('spotify')
- snapshot_type  varchar(20)  not null      -- CHECK ('top_tracks','top_artists','recently_played')
- time_range     varchar(20)  null          -- CHECK (null | 'short_term'|'medium_term'|'long_term')
- captured_at    timestamptz  not null default now()

UNIQUE (user_id, provider, snapshot_type, time_range)
CHECK  ((snapshot_type = 'recently_played') = (time_range IS NULL))

listening_snapshot_items
- id                  uuid         pk
- snapshot_id         uuid         fk listening_snapshots(id) on delete cascade, not null
- rank                int          not null
- provider_track_id   varchar(64)  null
- provider_artist_id  varchar(64)  null
- weight              double       not null
- played_at           timestamptz  null
- metadata_json       jsonb        not null

UNIQUE (snapshot_id, rank)
CHECK  (provider_track_id IS NOT NULL OR provider_artist_id IS NOT NULL)
```

**Yalnızca en güncel snapshot tutulur.** `UNIQUE (user_id, provider, snapshot_type,
time_range)` ve her senkronda değiştirme; kullanıcı başına en fazla 7 satır. Kaybedilen
snapshot geçmişini skorlama modeli kullanmıyor: `DESIGN_NOTES §1.4`'teki
`recency_relevance` yakın dönemi `short_term`, all-time'ı `long_term` ile karşılaştırıyor.
Zevkin zaman içindeki değişimi `MVP §15` backlog'unda.

**`UNIQUE` üzerinde NULL uyarısı.** PostgreSQL'de `NULL` değerler unique constraint'te
birbirine eşit sayılmaz, yani `time_range IS NULL` olan `recently_played` satırları
constraint tarafından tekilleştirilmez. Bu yüzden `recently_played` için tekillik
**ayrı bir partial unique index** ile sağlanır:

```sql
CREATE UNIQUE INDEX uq_listening_snapshots_user_recent
  ON listening_snapshots (user_id, provider, snapshot_type)
  WHERE time_range IS NULL;
```

**`weight`.** Top listelerde `1 − (rank − 1) / n`, burada `n` o snapshot'a yazılan öğe
sayısı (Spotify 50 istenmesine rağmen daha az döndürebilir). Rank 1 → `1.0`, son sıra →
`1/n`; hiçbir öğe tam olarak 0 almaz. `recently_played` öğelerinde `1.0`. Zaman sönümü (`DESIGN_NOTES §8.2`
`exp(−λ · gün)`) burada uygulanmaz — Faz 4 skorlama anında `played_at`'ten hesaplar.

**`metadata_json`.** Parçalarda `name`, `artist_names`, `album_name`, `isrc`,
`duration_ms`, `popularity`; sanatçılarda `name`, `genres`, `popularity`, `image_url`.
Hem mobil gösterim hem 2C'nin kimlik eşleştirmesi buradan beslenir.

## 5. Endpoint'ler

```text
POST /api/v1/integrations/spotify/sync?force=false   200 | 409 | 502 | 503
GET  /api/v1/listening                               200
```

### `POST /sync`

Sıra: geçerli access token al → `SpotifyMusicProvider` kur → yedi çağrıyı paralel
yap → snapshot'ları değiştir.

Yedi çağrı: `top_tracks` × `{short,medium,long}_term`, `top_artists` × aynı üçü,
`recently_played`. Her biri `limit=50` (Spotify'ın üst sınırı).

Tazelik kontrolü **kullanıcının tüm snapshot'larındaki en büyük `captured_at`** üzerinden
yapılır, snapshot başına değil: senkron hep yedisini birlikte yeniliyor. Bu değer
1 saatten yeniyse iş yapılmaz:

```json
{"synced": false, "skipped": true, "last_synced_at": "...", "snapshots": []}
```

`?force=true` bu kontrolü atlar. Başarılı yanıt:

```json
{
  "synced": true,
  "skipped": false,
  "last_synced_at": "2026-08-02T17:00:00Z",
  "snapshots": [
    {"snapshot_type": "top_tracks", "time_range": "short_term", "item_count": 50, "ok": true},
    {"snapshot_type": "recently_played", "time_range": null, "item_count": 50, "ok": true}
  ]
}
```

### `GET /listening`

```json
{
  "last_synced_at": "2026-08-02T17:00:00Z",
  "top_artists": [{"provider_artist_id": "...", "name": "...", "rank": 1, "image_url": "..."}],
  "top_tracks": [{"provider_track_id": "...", "name": "...", "artist_name": "...", "rank": 1}],
  "recently_played_count": 50
}
```

Özet `medium_term` snapshot'larından okunur ve her listede **en fazla 10 öğe** döner;
mobil bunların ilk 5'ini gösterir. Parametre yok — sabit sınır, sayfalama gerektiren
bir ekran yok. Hiç senkron yapılmamışsa `last_synced_at: null` ve boş listeler döner —
hata değil.

`recently_played_count`, `recently_played` snapshot'ındaki öğe sayısıdır; liste
döndürülmez, ekranda yalnızca "son 50 dinleme kaydedildi" bilgisi gösterilir.

Bu endpoint sağlayıcıdan bağımsız: saklanan veriyi okuyor, Spotify'a çıkmıyor. Bu
yüzden `integrations` altında değil, kendi router'ında.

### Bağlantı sonrası otomatik tetikleme

Bağlantı kurulduğunda senkron **mobil tarafından** tetiklenir: `connectSpotify()`
başarılı `SpotifyStatus`'u aldıktan sonra `POST /sync` çağırır. Senkron başarısız
olursa bağlantı yine de kurulmuş sayılır; ekran `last_synced_at: null` gösterir ve
kullanıcı "Verileri yenile" ile tekrar dener.

**Neden sunucu tarafı `BackgroundTasks` değil:** FastAPI 0.106'dan beri `yield`'li
dependency'ler background task'lardan **önce** kapatılıyor, yani arka plan işi istek
session'ını kullanamaz — repository DI'ını baypas eden ayrı bir kurulum yolu gerekirdi.
2B'nin ~2 saniyelik senkronu bu karmaşıklığı hak etmiyor. Sunucu tarafı ön ısıtma
2C'de, `DESIGN_NOTES §2.3`'ün öngördüğü dayanıklı job tablosuyla birlikte gelir.

## 6. Hata yönetimi

| Durum | Yanıt |
|---|---|
| Bağlantı yok / kopmuş | `409` — "Spotify hesabı bağlı değil" (`SpotifyNotConnected`) |
| Refresh token reddedilmiş | `409` — "Spotify bağlantısı yeniden kurulmalı". `tokens.py` bağlantıyı koparır (2A'da yazıldı) |
| 7 çağrıdan bazıları başarısız | `200`; başarılı snapshot'lar yazılır, başarısızlar `ok:false` |
| Yedisi de başarısız | `502` — hiçbir şey yazılmaz |
| Top listeler boş (yeni hesap) | `200`, 0 öğeli snapshot. Hata değil |
| Spotify `429` | Tek yeniden deneme, `Retry-After`'a saygı; sonra `SpotifyUnavailable` |
| `TOKEN_ENCRYPTION_KEY` yok | `503` |
| Spotify yapılandırılmamış | `503` |

429 mantığı şu an yalnızca `oauth.py`'de. `client.py`'ye ortak bir yardımcıya taşınır
ve her iki taraf da onu kullanır — provider çağrıları da rate limit görecek.
`prefer_ipv4_egress` yeni istemcilere de geçirilir (`ROADMAP.md` ortam notu).

## 7. Test stratejisi

| Dosya | Kapsam |
|---|---|
| `tests/test_spotify_provider.py` | Yanıt normalizasyonu, ISRC çıkarımı, çoklu sanatçı, eksik alanlar, boş liste, 429 + tek retry |
| `tests/test_listening_sync.py` | Sahte `MusicProvider` ile: 7 snapshot yazılıyor, tazelik koruması, `force`, kısmi hata, tümü hata, boş veri, `weight` hesabı |
| `tests/test_listening_endpoints.py` | `POST /sync` (200, skip, 409, 502), `GET /listening` (dolu, boş) |
| `tests/test_repositories.py` (genişletme) | SQL snapshot deposu: değiştirme tek satır bırakıyor, `recently_played` partial unique index çalışıyor, kullanıcı silinince cascade |
| `tests/test_spotify_http.py` | Ortak 429 yardımcısı: tek yeniden deneme, `Retry-After` kırpma, bağlantı hatası |

Komutlar: `pnpm api:test`, `pnpm api:lint`, `pnpm api:typecheck`,
`pnpm api:migrate:check`, `pnpm -r typecheck`, `pnpm -r lint`. SQL entegrasyon
testleri `TEST_DATABASE_URL` gerektirir ve şemayı sıfırlar.

### Manuel doğrulama

Expo Web'de: Bağlantılar ekranı → **Verileri yenile** → en çok dinlenen 5 sanatçı ve
5 şarkı gerçek Spotify hesabından geliyor. Ardından veritabanında 7 snapshot satırı ve
`metadata_json` içinde ISRC değerleri kontrol edilir.

## 8. Tamamlanma kriterleri

- `POST /sync` gerçek hesaptan yedi snapshot çekip saklıyor
- Bağlantı kurulduğunda senkron mobil tarafından otomatik tetikleniyor
- Tazelik koruması art arda senkronu engelliyor, `force` geçiyor
- Kısmi hata akışı kırmıyor; yedisi de başarısızsa 502
- Bağlantı kopmuşsa 409 dönüyor ve mobil yeniden bağlanmaya yönlendiriyor
- `GET /listening` özeti dönüyor, hiç senkron yoksa boş
- Kullanıcı kendi en çok dinlediği sanatçıları uygulamada görüyor
- `metadata_json` ISRC taşıyor (2C'nin kimlik eşleştirmesi buna dayanacak)
- Anahtarsız çalışma bozulmuyor; Faz 1 ve 2A endpoint'leri etkilenmiyor
- Tüm doğrulama komutları geçiyor
