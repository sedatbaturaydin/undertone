# Faz 2A — Spotify Bağlantısı, OAuth (PKCE) ve Token Yönetimi

Tarih: 2026-08-02
Durum: onaylandı, uygulanacak

## 1. Amaç ve kapsam

`docs/ROADMAP.md §Faz 2` yedi kalem tanımlar. Bunlar birbirinden bağımsız dört alt
sisteme ayrılmıştır ve her biri kendi spec → plan → uygulama turunu alır:

| Alt sistem | İçerik | Bağımlılık |
|---|---|---|
| **2A** (bu belge) | EAS dev build, Spotify OAuth PKCE, token yönetimi, `streaming_connections`, capability check, bağlantı ekranı | yok |
| 2B | `MusicProvider`, top tracks/artists, recently played, `listening_snapshots(_items)`, sync | 2A |
| 2C | `MetadataProvider`, MusicBrainz, Last.fm, metadata cache, `enrichment_jobs`, confidence modeli | 2B |
| 2D | Spotify katalog doğrulama, playlist oluşturma, export endpoint'i | 2A |

Ayrım gerekçesi: alt sistemlerin risk profilleri farklı. 2A'nın tıkanma noktaları dış
adımlardır (Spotify Developer app kaydı, Expo hesabı, native build); 2C ise saf backend
işidir ve latency stratejisi `docs/DESIGN_NOTES.md §2`'de zaten yazılıdır. Tek plana
konsaydı ilk dış blok tüm işi durdururdu.

### Kapsam içi

- Spotify Developer app kaydı ve iki redirect URI'nin yapılandırılması
- Authorization Code with PKCE akışı: mobil code alır, backend token exchange yapar
- Refresh ve access token'ların `Fernet` ile şifreli saklanması
- `streaming_connections` tablosu ve repository katmanı
- Access token'ın gerektiğinde yenilenmesi (tek giriş kapısı: `services/spotify/tokens.py`)
- `SpotifyCapabilityCheck` — yalnızca kullanacağımız endpoint'lerin problanması
- Dört endpoint: `connect`, `callback`, `status`, `DELETE`
- Mobil bağlantı ekranı (`settings/integrations`), istenen izinlerin Türkçe açıklaması
- EAS Android development build ve `theneedledrop://` deep link doğrulaması

### Kapsam dışı

- Dinleme verisi çekme, `listening_snapshots`, `listening_snapshot_items`, `POST /sync` → 2B
- MusicBrainz, Last.fm, metadata cache, `enrichment_jobs` → 2C
- Spotify katalog araması, playlist oluşturma, export → 2D
- Google ve Apple ile giriş → ayrı küçük tur (`ROADMAP.md:75` bunu Faz 2'ye taşımıştı;
  iki farklı OAuth akışını aynı anda hata ayıklamamak için ayrıldı)
- iOS development build ve TestFlight → Faz 6 (Apple Developer hesabı gerektiriyor)
- `MusicProvider` / `MetadataProvider` Protocol'leri → §2 "Kasıtlı sapmalar"

## 2. Verilen kararlar

| Karar | Seçim | Gerekçe |
|---|---|---|
| OAuth akışı | Mobil PKCE + backend token exchange | `client_secret` cihaza inmez (`TECH_STACK §7.2`); backend'in public HTTPS adresi gerekmez; web ve gerçek cihaz aynı kod yolunu kullanır |
| Callback metodu | `POST` (MVP §10'da `GET` yazıyor) | Akış A'da code mobilde alınır; backend'e gövdeyle taşınır |
| Doğrulama sırası | Önce Expo Web, sonra EAS Android dev build | Backend hatalarını build kuyruğu beklemeden ayıkla; ardından deep link'i gerçek cihazda doğrula |
| Şifreleme | `cryptography.fernet.Fernet` | `cryptography` PyJWT ES256 için zaten kurulu; yeni bağımlılık yok (`§15.3`) |
| Anahtar rotasyonu | Yok (tek anahtar) | YAGNI; `MultiFernet`'e geçmek ileride küçük bir değişiklik |
| Bağlantı tekilliği | `UNIQUE (user_id, provider)` + upsert | Partial index ve birikip duran ölü satırlar yerine tek satır |
| Kopma davranışı | `disconnected_at` yazılır, token'lar `NULL`'lanır | MVP §9 soft-delete tanımlıyor, `TECH_STACK §7.3` token silmeyi zorunlu tutuyor; ikisi birlikte |
| `provider` tipi | TEXT + CHECK | `models/generation.py`'deki `status` ile aynı gerekçe: CHECK değiştirmek `ALTER TYPE`'tan ucuz |
| Scope stratejisi | Tümü tek onay ekranında | Spotify'da artımlı onay iyi çalışmıyor; ikinci kez sormak kullanıcıyı akışa geri sokar |
| Anahtarsız mod | Uygulama boot eder, Spotify endpoint'leri 503 | Faz 1 pattern'i korunur |

### Kasıtlı sapmalar

- **`MusicProvider` Protocol'ü 2A'da tanımlanmaz.** `ROADMAP.md:101` bunu 2A'nın ilk
  adımları arasında sayıyor, ancak 2A hiçbir dinleme verisi çekmez; tek metotlu
  spekülatif bir arayüz olurdu. Protocol, gerçek metotları belli olduğunda 2B'de
  `SpotifyClient`'tan çıkarılacak. `MetadataProvider` 2C'ye aittir.
  Token yenileme mantığı bugünden ayrı bir modülde (`services/spotify/tokens.py`)
  tutuluyor ki o soyutlama geldiğinde taşınmadan yerinde kalsın.
- **`GET /connect` authorize URL değil, yapılandırma döndürür.** PKCE mobilde
  üretildiği için URL'i backend kuramaz. Yol MVP §10'daki gibi korunur, gövdesi farklıdır.

## 3. OAuth akışı

Değerlendirilen üç seçenek:

| | Akış | Artı | Eksi |
|---|---|---|---|
| **A** ✅ | Mobil PKCE üretir, code'u alır, `{code, verifier, redirect_uri}` ile backend'e POST eder; backend `client_secret` ile exchange yapar | `client_secret` cihaza inmez; backend'in public HTTPS adresi gerekmez; tek kod yolu | MVP §10'daki `GET` `POST` olur; `redirect_uri` allowlist doğrulaması gerekir |
| B | `redirect_uri` = backend; backend state→verifier saklar, sonra app scheme'ine 302 atar | MVP §10 harfiyen; verifier cihaza inmez | Spotify http'yi yalnızca `127.0.0.1` için kabul ediyor → gerçek Android cihaz dev backend'ine ulaşamaz; HTTPS deploy veya tünel gerektirir |
| C | Exchange tamamen mobilde | — | `client_secret` cihaza inmeli; `TECH_STACK §7.2` ve `§14` yasaklıyor |

Seçilen: **A**.

```text
Mobil (expo-auth-session)
  │  code_verifier + code_challenge üretir
  │  redirect_uri = makeRedirectUri()
  ↓
Spotify /authorize  (openAuthSessionAsync)
  │  kullanıcı onayı
  ↓
redirect_uri'ye authorization code
  │
  ↓  POST /api/v1/integrations/spotify/callback
FastAPI
  │  redirect_uri allowlist doğrulaması
  │  POST /api/token  (client_secret + code_verifier)
  │  GET /v1/me       → provider_user_id, display_name
  │  capability probe (paralel)
  │  Fernet ile şifrele → streaming_connections upsert
  ↓
SpotifyStatus
```

`redirect_uri` platforma göre `expo-auth-session`'ın `makeRedirectUri()`'sinden gelir:

- Expo Web: `http://127.0.0.1:8081/spotify-callback`
- Android development build: `theneedledrop://spotify-callback`

İkisi de Spotify Developer app'ine kaydedilir ve backend allowlist'inde bulunur.
Expo Go'nun `exp://192.168.x.x:8081/--/...` adresi her ağ değişiminde kaydığı için
whitelist'te tutulamaz; gerçek cihaz doğrulaması bu yüzden development build gerektirir.

## 4. Mimari ve modüller

Faz 1 pattern'i korunur: endpoint'ler Protocol'lerin arkasından veriye erişir, dış
servis istemcileri `services/` altındadır, anahtar yoksa uygulama boot etmeye devam eder.

### Backend — oluşturulacak

| Dosya | Sorumluluk | Bağımlılığı |
|---|---|---|
| `app/core/crypto.py` | Fernet ile şifrele/çöz; `TOKEN_ENCRYPTION_KEY` yoksa `None` | yok |
| `app/services/spotify/__init__.py` | paket | — |
| `app/services/spotify/oauth.py` | authorize URL parçaları, `code → token`, `refresh_token → access_token`. DB bilmez, saf HTTP | httpx |
| `app/services/spotify/client.py` | Yetkili Spotify Web API çağrıları; 2A'da yalnızca `GET /v1/me` | httpx |
| `app/services/spotify/capabilities.py` | İzinli endpoint'leri paralel prob eder | client |
| `app/services/spotify/tokens.py` | Geçerli access token döndürür; süresi dolmuşsa yeniler, yeniden şifreleyip yazar. 2A'da HTTP çağıranı yok — unit testle doğrulanır, ilk kullanıcısı 2B'dir (bkz. §2 kasıtlı sapmalar) | oauth + repo + crypto |
| `app/models/streaming.py` | `StreamingConnection` ORM modeli | — |
| `app/schemas/integration.py` | `SpotifyConnectConfig`, `SpotifyCallbackRequest`, `SpotifyStatus` | — |
| `app/api/v1/integrations.py` | Dört endpoint | yukarıdakiler |
| `apps/api/migrations/versions/0002_faz2a_streaming_connections.py` | Tablo migration'ı | — |
| `apps/api/tests/test_crypto.py` | Şifreleme testleri | — |
| `apps/api/tests/test_spotify_oauth.py` | OAuth istemcisi testleri | — |
| `apps/api/tests/test_integrations.py` | Endpoint testleri | — |

### Backend — değiştirilecek

| Dosya | Değişiklik |
|---|---|
| `app/core/config.py` | `spotify_redirect_uri: str \| None` → `spotify_redirect_uris: list[str]` (varsayılan boş liste); `has_spotify` ve `has_token_encryption` property'leri |
| `app/repositories/protocols.py` | `StreamingConnectionRepository` eklenir |
| `app/repositories/sql.py`, `memory.py` | İki implementasyon |
| `app/api/dependencies.py` | `StreamingConnectionRepoDep` |
| `app/api/v1/router.py` | `integrations` router'ı |
| `app/models/__init__.py` | `StreamingConnection` import'u (Alembic autogenerate için) |
| `apps/api/tests/conftest.py` | Sabit test `TOKEN_ENCRYPTION_KEY`, bellek içi bağlantı deposu override'ı |
| `apps/api/tests/test_repositories.py` | `StreamingConnectionRepository` SQL testleri |
| `apps/api/tests/test_account_deletion.py` | `DELETE /me` sonrası bağlantının da silindiği |

### Mobil

| Dosya | Değişiklik |
|---|---|
| `src/lib/spotify.ts` | Auth request kurulumu, `makeRedirectUri()`, `openAuthSessionAsync` |
| `src/app/settings/integrations.tsx` | Bağlantı ekranı (`TECH_STACK §2.4` route yapısı) |
| `src/lib/api.ts`, `src/lib/types.ts` | Yeni endpoint'ler ve tipler |
| `src/app/index.tsx` | Ana sayfada Spotify bağlantı durumu (`MVP.md §6.2`) |
| `eas.json` | `development` build profili |
| `package.json` | `expo-auth-session`, `expo-web-browser` (+ `expo-crypto`, `expo-auth-session`'ın PKCE için gerektirdiği peer) |

Yeni mobil bağımlılıkların gerekçesi (`§15.4`): PKCE verifier/challenge üretimi ve
güvenli tarayıcı oturumu için. Üçüncü taraf OAuth kütüphanesi eklenmiyor; üçü de
Expo'nun kendi paketleri ve `TECH_STACK §2.2` bunları zaten öngörüyor.

## 5. Veri modeli

```text
streaming_connections
- id                       uuid         pk
- user_id                  uuid         fk users(id) on delete cascade, not null
- provider                 varchar(20)  not null    -- CHECK provider IN ('spotify')
- provider_user_id         varchar(64)  not null
- encrypted_refresh_token  text         null
- encrypted_access_token   text         null
- access_token_expires_at  timestamptz  null
- scopes                   text         not null
- scope_version            smallint     not null default 1
- capabilities_json        jsonb        null
- capabilities_probed_at   timestamptz  null
- connected_at             timestamptz  not null default now()
- disconnected_at          timestamptz  null
- updated_at               timestamptz  not null

UNIQUE (user_id, provider)
```

- **`UNIQUE (user_id, provider)` + upsert.** Yeniden bağlanma aynı satırı günceller.
  Kaybedilen: birden fazla bağlan/kopar döngüsünün geçmişi — MVP'de kimse okumuyor.
- **Kopmada token'lar `NULL`'lanır**, satır kalır ve "bir zamanlar bağlanmıştı"
  bilgisini taşır.
- **`scopes`, Spotify'ın gerçekte verdiği listedir**, bizim istediğimiz değil.
  Kullanıcı onay ekranında bir izni reddedebilir; 2B/2D'nin "bu veriyi çekebilir miyim"
  sorusunun doğru cevabı budur.
- **`scope_version`**, istediğimiz scope kümesinin sürümüdür. İleride scope eklenirse
  `scope_version < N` olan bağlantılar yeniden yetkilendirmeye yönlendirilir (`§7.3`).
- **Access token da şifreli saklanır**, `expires_at` ile. Her istekte refresh atmamak
  için; ~1 saatlik ömrü şifresiz saklanmasını gerektirmez.

### Şifreleme

`cryptography.fernet.Fernet` (AES-128-CBC + HMAC-SHA256, versiyonlu token formatı).
`TOKEN_ENCRYPTION_KEY`, `Fernet.generate_key()` çıktısı olan url-safe base64 32 byte'tır.
Anahtar yoksa `app/core/crypto.py` `None` döner ve Spotify endpoint'leri 503 verir —
token'ı düz saklamaktansa akış reddedilir.

### İstenen scope'lar (`scope_version = 1`)

| Scope | Ne için | Kullanılacağı faz |
|---|---|---|
| `user-read-email` | Provider hesabı kimliği | 2A |
| `user-top-read` | Top tracks / artists | 2B |
| `user-read-recently-played` | Recently played | 2B |
| `user-library-read` | Kayıtlı parçalar (`MVP.md §8.5` aday kaynağı) | 2C |
| `playlist-modify-public` | Playlist export | 2D |
| `playlist-modify-private` | Playlist export | 2D |

Bağlantı ekranı her birinin ne işe yaradığını Türkçe açıklar (`MVP.md §6.3`).

## 6. Endpoint'ler

```text
GET    /api/v1/integrations/spotify/connect     200 | 503
POST   /api/v1/integrations/spotify/callback    200 | 400 | 502 | 503
GET    /api/v1/integrations/spotify/status      200
DELETE /api/v1/integrations/spotify             204
```

### `GET /connect`

Authorize URL değil, yapılandırma döndürür:

```json
{
  "client_id": "...",
  "scopes": ["user-read-email", "..."],
  "scope_version": 1,
  "authorize_endpoint": "https://accounts.spotify.com/authorize"
}
```

Scope listesi tek yerde, sunucu kontrolünde kalır ve mobil uygulama güncellemesi
olmadan değişebilir. Yapılandırma yoksa 503.

### `POST /callback`

Gövde: `{code, code_verifier, redirect_uri}`.

Sıra: `redirect_uri` allowlist doğrulaması → token exchange → `GET /v1/me` →
capability probe (paralel) → şifrele → upsert → `SpotifyStatus`.

Aynı `code` ikinci kez gelirse Spotify 400 döner; biz de 400 döneriz.

### `GET /status`

```json
{
  "configured": true,
  "connected": true,
  "provider_user_id": "...",
  "display_name": "...",
  "scopes": ["..."],
  "scope_version": 1,
  "connected_at": "2026-08-02T12:00:00Z",
  "capabilities": { "top_artists": {"allowed": true, "status": 200} }
}
```

`configured=false` (anahtar yok) ile `connected=false` (anahtar var, kullanıcı
bağlamamış) ayrı alanlardır; mobil ikisine farklı ekran gösterir. Bu endpoint
yapılandırma eksik olsa da 200 döner.

### `DELETE`

`disconnected_at` yazar, iki token kolonunu `NULL`'lar, 204 döner. Spotify tarafında
uygulama yetkisini iptal eden bir API yoktur; ekran kullanıcıya
`spotify.com/account/apps` bağlantısını gösterir.

`DELETE /api/v1/me` cascade sayesinde bağlantıyı da siler.

## 7. Capability check

`MVP.md §8.3` bağlantı sonrası kullanılabilir endpoint'lerin kaydedilmesini ister.
Probe, `POST /callback` içinde `asyncio.gather` ile paralel çalışır (bu geliştirme
makinesinde yavaş DNS nedeniyle sıralı çağrı kabul edilemez):

| Probe | İstek |
|---|---|
| `top_artists` | `GET /v1/me/top/artists?limit=1` |
| `recently_played` | `GET /v1/me/player/recently-played?limit=1` |
| `search` | `GET /v1/search?q=a&type=track&limit=1` |

Sonuç `capabilities_json`'a `{allowed: bool, status: int}` olarak yazılır,
`capabilities_probed_at` damgalanır.

**Yasaklı endpoint'ler prob bile edilmez:** `audio-features`, `audio-analysis`,
`recommendations`, `related-artists` (`TECH_STACK §15.21`). Yalnızca gerçekten
kullanacağımız endpoint'ler problanır.

Probe başarısız olursa bağlantı yine de kurulur; ilgili anahtar `allowed:false`
işaretlenir. `MVP.md §8.10`: Spotify erişim değişikliği akışı kırmamalıdır.

## 8. Hata yönetimi

Kural: anahtarsız çalışma bozulmaz ve **token asla loglanmaz** (`TECH_STACK §7.3`).

| Durum | Yanıt | Not |
|---|---|---|
| `SPOTIFY_CLIENT_ID`/`SECRET` yok | `503` "Spotify entegrasyonu yapılandırılmamış" | `GET /status` yine 200, `configured:false` |
| `TOKEN_ENCRYPTION_KEY` yok | `503`, ayrı detay mesajı | Şifrelenemeyecek token'ı düz saklamaktansa reddet |
| `redirect_uri` allowlist'te değil | `400` | Code'un yanlış istemciye gitmesine karşı ikinci savunma hattı |
| Code geçersiz / kullanılmış / süresi geçmiş | `400`, Türkçe mesaj | Spotify'ın `error_description`'ı yanıta konmaz, loglanır |
| Refresh token reddedildi | `tokens.py` `SpotifyReauthRequired` fırlatır; bağlantı `disconnected_at` ile işaretlenir, token'lar silinir | 2A'da HTTP çağıranı yok, unit testle doğrulanır. 2B bunu `409`'a çevirecek ve mobil "yeniden bağlan" ekranına yönlendirecek |
| Spotify `429` | `Retry-After` kadar bekleyip **tek** yeniden deneme | Sonrasında hata yukarı taşınır |
| Spotify `5xx` / timeout | `502` | httpx timeout 20 sn — `SupabaseAdminClient` ile aynı gerekçe |
| Capability probe başarısız | Bağlantı kurulur, ilgili anahtar `allowed:false` | `MVP.md §8.10` |

`prefer_ipv4_egress` yeni httpx istemcilerine de geçirilir — `ROADMAP.md:186` bunu
Faz 2 için açıkça şart koşuyor. Production'da `false` kalır.

## 9. Test stratejisi

### Otomatik (`pnpm api:test`)

| Dosya | Kapsam |
|---|---|
| `tests/test_crypto.py` | Fernet round-trip; anahtar yokken `None`; bozuk ciphertext |
| `tests/test_spotify_oauth.py` | `httpx.MockTransport` ile code exchange, refresh, 400, 429 + tek retry, timeout |
| `tests/test_spotify_tokens.py` | Geçerli token'ı olduğu gibi döndürme; süresi dolmuşsa yenileme ve yeniden şifreleyip yazma; reddedilen refresh token'da `SpotifyReauthRequired` + bağlantının koparılması |
| `tests/test_integrations.py` | 503 yapılandırılmamış; callback happy path; bilinmeyen `redirect_uri` → 400; status connected/disconnected; DELETE 204 sonrası token kolonları `NULL` |
| `tests/test_repositories.py` (genişletme) | `StreamingConnectionRepository` — gerçek PostgreSQL'e karşı upsert ve tekillik |
| `tests/test_account_deletion.py` (genişletme) | `DELETE /me` sonrası `streaming_connections` 0 satır |

`httpx.MockTransport` kullanılır; yeni test bağımlılığı eklenmez.

Diğer komutlar: `pnpm api:migrate:check`, `pnpm -r lint`, `pnpm -r typecheck`.
SQL entegrasyon testleri `TEST_DATABASE_URL` gerektirir (şemayı sıfırlar — yalnızca
atılabilir bir veritabanına yöneltin).

### Manuel doğrulama

1. **Dış adım (kullanıcı):** Spotify Developer app kaydı; iki redirect URI'nin
   girilmesi; Development Mode kullanıcı allowlist'ine kendi Spotify hesabının
   eklenmesi; `client_id` / `client_secret`'ın `apps/api/.env`'e alınması.
2. Expo Web'de uçtan uca: bağlan → onay ekranı → `status` bağlı → backend yeniden
   başlat → hâlâ bağlı → kopar → `status` bağlı değil.
3. **Dış adım (kullanıcı):** Expo hesabı; ardından
   `eas build --profile development --platform android`.
4. Gerçek Android cihazda: `theneedledrop://spotify-callback` deep link'iyle aynı akış.

Adım 1 ve 3 dışarıya bağımlıdır ve planda ayrı task olarak işaretlenir; backend işi
mock'larla çalıştığı için onları beklemeden ilerleyebilir.

## 10. Yeni ortam değişkenleri

```text
SPOTIFY_CLIENT_ID          # Spotify Developer app
SPOTIFY_CLIENT_SECRET      # yalnızca backend
SPOTIFY_REDIRECT_URIS      # JSON dizisi, allowlist
TOKEN_ENCRYPTION_KEY       # Fernet.generate_key() çıktısı
```

`SPOTIFY_REDIRECT_URIS` JSON dizisi olarak yazılır — pydantic-settings karmaşık tipleri
JSON olarak çözer ve mevcut `cors_origins: list[str]` alanı da aynı biçimi kullanır:

```text
SPOTIFY_REDIRECT_URIS=["http://127.0.0.1:8081/spotify-callback","theneedledrop://spotify-callback"]
```

`apps/api/.env` gitignore'dadır; `.env.example` şablon olarak güncellenir.
Hiçbiri commit'lenen dosyaya yazılmaz (`TECH_STACK §15.12`).

## 11. Tamamlanma kriterleri

- Kullanıcı Expo Web'de Spotify hesabını bağlayabiliyor ve bağlantı backend yeniden
  başlatıldıktan sonra duruyor
- Refresh token veritabanında şifreli duruyor; düz metin hiçbir yerde yok
- Access token süresi dolduğunda `tokens.py` yeniliyor ve yeniden şifreleyip yazıyor
  (unit testle doğrulanır; ilk HTTP çağıranı 2B)
- Kullanıcı bağlantıyı kaldırabiliyor ve token'lar siliniyor
- `DELETE /api/v1/me` bağlantıyı da siliyor
- Capability probe sonucu kaydediliyor ve probe hatası bağlantıyı kırmıyor
- Anahtarlar olmadan uygulama boot ediyor, `/health` ve Faz 1 endpoint'leri etkilenmiyor
- EAS Android development build üretilmiş ve `theneedledrop://` deep link gerçek
  cihazda çalışıyor
- `pnpm api:test`, `pnpm api:migrate:check`, `pnpm -r lint`, `pnpm -r typecheck` geçiyor
