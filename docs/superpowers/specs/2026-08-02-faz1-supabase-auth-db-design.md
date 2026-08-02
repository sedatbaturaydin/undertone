# Faz 1 Tamamlama — Supabase Kurulumu, Kalıcı Veri Katmanı ve Gerçek Auth Akışı

Tarih: 2026-08-02
Durum: onaylandı, uygulanacak

## 1. Amaç ve kapsam

`docs/MVP.md §13 Faz 1` altı kalem tanımlar. Dördü tamam (monorepo yapısı, Expo projesi,
FastAPI projesi, CI kontrolleri), ikisi eksik: **Supabase kurulumu** ve **auth akışı**.
Bu spec o iki kalemi kapatır.

Kapsam içi:

- Supabase cloud dev projesinin oluşturulması ve anahtarların yerel ortama alınması
- Alembic ile yönetilen PostgreSQL şeması (Faz 1'in kullandığı 4 tablo)
- SQLAlchemy 2.x async veri erişimi ve repository katmanı
- Playlist üretimlerinin bellek yerine veritabanında saklanması
- Supabase JWT doğrulamasının asimetrik (JWKS/ES256) anahtarları desteklemesi
- Mobilde gerçek e-posta/şifre girişi, kalıcı oturum, oturum yenileme
- `DELETE /api/v1/me` için gerçek hesap ve veri silme

Kapsam dışı (kendi fazlarında gelecek):

- Spotify OAuth, token yönetimi, dinleme verisi (Faz 2)
- `streaming_connections`, `listening_snapshots`, `listening_snapshot_items`,
  `user_feedback` tabloları — bunları kullanan kod yazıldığında kendi migration'larıyla
- Google ve Apple ile giriş, magic link (EAS development build gerektiriyor; Faz 2'de
  Spotify OAuth için dev build zaten kurulurken eklenecek)
- Gerçek LLM prompt analizi ve öneri motoru; `stub_generator` yerinde kalır, çıktısı
  artık kalıcı olarak saklanır
- Mobil testleri (Faz 6)

## 2. Verilen kararlar

| Karar | Seçim | Gerekçe |
|---|---|---|
| Supabase | Şimdi gerçek cloud dev projesi | Yerel Docker yok; makinede docker ve psql kurulu değil |
| Region | `eu-central-1` (Frankfurt) | Kullanıcıya en yakın bölge |
| Şema sahibi | Alembic; Supabase CLI yalnızca provisioning | `TECH_STACK §3.5` kararı korunur, tek DDL kaynağı olur |
| Migration konumu | `apps/api/migrations/` | Alembic `env.py`, `app.models`'i import eder |
| Tablo kapsamı | Faz 1'in kullandığı 4 tablo | Yazılan her tablo gerçekten okunup yazılıyor, yani test kapsamında |
| `public.users` ↔ `auth.users` | FK yok, backend JIT upsert | Şema düz Postgres'te kurulabilir; CI Supabase'e bağımlı olmaz |
| Giriş yöntemi | Yalnızca e-posta + şifre | Expo Go'da çalışır, native yapılandırma ve dev build gerekmez |
| Mobil auth istemcisi | `@supabase/supabase-js` | Otomatik token yenileme; ileride OAuth sağlayıcıları bedava gelir |
| Test stratejisi | Repository Protocol + CI'da `postgres:16` | Endpoint testleri DB'siz hızlı kalır, migration'lar gerçekten doğrulanır |
| Hesap silme | Bu turda gerçeği yazılır | `TECH_STACK §14` zorunlu tutuyor; cascade'i şema kurulurken tanımlamak sonradan eklemekten ucuz |

## 3. Supabase provisioning

Supabase CLI kök `package.json`'a pinli devDependency olarak eklenir. Yalnızca proje
oluşturmak, anahtar çekmek ve auth ayarını yazmak için kullanılır; şemaya karışmaz.

Adımlar:

1. `supabase projects create theneedledrop-dev --org-id <supabase-org-id>
   --region eu-central-1 --db-password <üretilen>`
2. `supabase projects api-keys --project-ref <ref>` ile anon key ve service role key
3. Management API ile `mailer_autoconfirm = true`

Üçüncü adım zorunlu: Supabase varsayılan olarak kayıt sonrası e-posta onayı bekler ve
`signUp` çağrısı session döndürmez. Dev projesinde bu kapatılmadan giriş akışı uçtan uca
test edilemez. Production projesinde açık kalacaktır.

### 3.1 Bağlantı dizesi

Direct database host (`db.<ref>.supabase.co`) artık yalnızca IPv6 üzerinden erişilebilir.
Bu yüzden **session pooler** kullanılır:

```text
postgresql+asyncpg://postgres.<ref>:<password>@aws-0-eu-central-1.pooler.supabase.com:5432/postgres
```

Transaction pooler (port 6543) asyncpg'nin prepared statement cache'iyle çakışır ve
`statement_cache_size=0` gerektirir. Session mode (5432) hem uygulama hem Alembic için
ek yapılandırma istemez.

### 3.2 Ortam değişkenleri

`apps/api/.env` (gitignore'da; `.env.example` şablon olarak güncellenir):

```text
DATABASE_URL=postgresql+asyncpg://...
SUPABASE_URL=https://<ref>.supabase.co
SUPABASE_ANON_KEY=...
SUPABASE_SERVICE_ROLE_KEY=...
```

`apps/mobile/.env` (yeni, gitignore'da; `.env.example` eklenir):

```text
EXPO_PUBLIC_SUPABASE_URL=https://<ref>.supabase.co
EXPO_PUBLIC_SUPABASE_ANON_KEY=...
```

Anon key client'ta durmak üzere tasarlanmış bir değerdir ve RLS ile korunur. Service role
key yalnızca backend'de bulunur (`TECH_STACK §4.3`).

Personal access token hiçbir dosyaya yazılmaz; yalnızca provisioning sırasında ortam
değişkeni olarak kullanılır ve kurulum sonrası iptal edilmesi önerilir.

## 4. Veritabanı şeması

`apps/api/migrations/` altında tek bir başlangıç migration'ı. Alan adları
`docs/MVP.md §9` ile birebir aynı.

### users

`id UUID PRIMARY KEY` — `auth.users.id` ile aynı değeri taşır, foreign key konmaz.
`email TEXT`, `display_name TEXT NULL`, `created_at`, `updated_at TIMESTAMPTZ NOT NULL`.

`auth.users`'a FK konmamasının bedeli: referans bütünlüğü ve otomatik cascade
veritabanından gelmez, backend yönetir. Kazancı: migration'lar `auth` şeması olmayan düz
bir Postgres'te de çalışır, böylece CI ve entegrasyon testleri Supabase'e bağımlı olmaz.

### generation_requests

`id UUID PK`, `user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE`,
`raw_prompt TEXT NOT NULL`, `parsed_intent_json JSONB NULL` (Faz 3'e kadar boş),
`status TEXT NOT NULL`, `created_at`, `completed_at NULL`, `error_message NULL`.
`user_id, created_at DESC` üzerinde index — geçmiş listesi bu sırayla okunuyor.

`status` native PostgreSQL enum yerine `TEXT` + `CHECK (status IN ('pending',
'processing', 'completed', 'failed'))` olarak tutulur. PG enum'a değer eklemek
migration'da ayrı bir `ALTER TYPE` gerektirir ve transaction içinde kısıtlıdır; CHECK
constraint'i değiştirmek düz bir işlem. Python tarafında mevcut `GenerationStatus`
enum'u doğrulamayı yapmaya devam eder.

### generated_playlists

`id UUID PK`, `generation_request_id UUID NOT NULL REFERENCES generation_requests(id)
ON DELETE CASCADE`, `user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE`,
`title TEXT NOT NULL`, `description TEXT`, `provider_playlist_id TEXT NULL`
(Faz 2'de Spotify export dolduracak), `overall_score DOUBLE PRECISION NULL`,
`created_at`.

### generated_playlist_items

`id UUID PK`, `playlist_id UUID NOT NULL REFERENCES generated_playlists(id)
ON DELETE CASCADE`, `position INTEGER NOT NULL`, `track_name TEXT NOT NULL`,
`artist_name TEXT NOT NULL`, `album_name TEXT NULL`, `provider_track_id TEXT NULL`,
`relevance_score`, `diversity_score`, `transition_score DOUBLE PRECISION NULL`,
`explanation TEXT NULL`. `(playlist_id, position)` unique.

`track_name` ve `artist_name` kolonları `MVP.md §9`'daki listede yok ama mevcut
`PlaylistItem` şeması ve `stub_generator` bunları üretiyor; Spotify katalog eşleşmesi
gelene kadar parça kimliği bunlarla taşınıyor.

### Kimlik formatı değişikliği

Şu anda `generations.py` üretim id'sini `uuid.uuid4().hex` (32 karakter, tiresiz) olarak,
`stub_generator` ise playlist id'sini `stub-playlist-{generation_id}` olarak üretiyor.
Tablolar `UUID` kolonu kullandığı için ikisi de kanonik UUID string'ine döner
(`8-4-4-4-12`). API sözleşmesi tip olarak değişmez (her ikisi de `string`), mobil tarafta
kod değişikliği gerekmez; ama kalıcı olmayan eski id'ler yeni formatla uyumsuzdur —
in-memory depoda tutulan mevcut üretimler zaten yeniden başlatmada kayboluyor, bu yüzden
veri taşıma gerekmez.

## 5. Backend mimarisi

```text
apps/api/
├── alembic.ini
├── migrations/
│   ├── env.py                     # app.models'i import eder, DATABASE_URL'i settings'ten okur
│   └── versions/
└── app/
    ├── db/
    │   ├── base.py                # DeclarativeBase + naming convention
    │   └── session.py             # async engine, sessionmaker, get_session dependency
    ├── models/
    │   ├── user.py
    │   └── generation.py          # GenerationRequest, GeneratedPlaylist, GeneratedPlaylistItem
    ├── repositories/
    │   ├── protocols.py           # UserRepository, GenerationRepository (Protocol)
    │   ├── sql.py                 # SQLAlchemy implementasyonları
    │   └── memory.py              # mevcut in-memory dict'in yeni evi
    └── services/auth/admin.py     # Supabase Admin API istemcisi
```

Naming convention `db/base.py` içinde tanımlanır; Alembic autogenerate'in constraint
adlarını tutarlı üretmesi için gerekli.

### 5.1 Repository katmanı

Endpoint'ler `Protocol` tiplerine bağlanır, SQLAlchemy sınıflarına değil
(`TECH_STACK §3.4`). İki implementasyon:

- `sql.py` — gerçek async SQLAlchemy
- `memory.py` — `generations.py`'daki mevcut modül seviyesi dict'in taşındığı yer

`DATABASE_URL` boşsa in-memory repo devreye girer. Böylece anahtar olmadan
`pnpm api:dev` çalışmaya devam eder — `config.py`'ın hiçbir dış servisi zorunlu
tutmama felsefesi korunur.

Repository arayüzleri, endpoint'lerin ihtiyaç duyduğu işlemlerle sınırlı tutulur:
`ensure_user`, `delete_user_data`, `create_generation`, `get_generation`,
`list_generations`.

### 5.2 JWT doğrulama

`core/security.py` üç modlu hale gelir, bu sırayla:

1. **JWKS / ES256** — `SUPABASE_URL` varsa
   `{SUPABASE_URL}/auth/v1/.well-known/jwks.json` adresinden `PyJWKClient` ile anahtar
   çekilir ve cache'lenir. Yeni Supabase projelerinin varsayılanı budur.
2. **HS256 legacy** — `SUPABASE_JWT_SECRET` ayarlıysa mevcut davranış korunur.
3. **Dev fallback** — ikisi de yoksa ve `APP_ENV` dev ise imza doğrulanmadan decode.

`pyjwt[crypto]` zaten bağımlılıklarda; yeni paket gerekmez. `PyJWKClient` ağ çağrısı
yapar, bu yüzden testlerde JWKS URL'i sahte bir sunucuya yönlendirilir.

### 5.3 Kullanıcı kaydının garanti edilmesi

Token doğrulandıktan sonra `INSERT INTO users ... ON CONFLICT (id) DO UPDATE SET
email = EXCLUDED.email, updated_at = now()` çalıştırılır. Tek statement, idempotent,
trigger yok. Kimlik yalnızca token içinden alınır; client'tan gelen `user_id` değerine
güvenilmez (`TECH_STACK §4.2`).

### 5.4 Hesap silme

`DELETE /api/v1/me` iki adımda:

1. `users` satırı silinir; cascade generation_requests → generated_playlists →
   generated_playlist_items zincirini temizler
2. Supabase Admin API `DELETE /auth/v1/admin/users/{id}` (service role key ile)

Sıra bilinçli: auth kaydı önce silinip app verisi kalırsa erişilemeyen yetim veri oluşur.
Tersi durumda (app verisi silindi, auth silinemedi) kullanıcı yeniden giriş yapabilir ve
temiz bir hesapla devam eder — bu yüzden ikinci adımın hatası 500 döndürür ama veri
tutarlılığını bozmaz.

Service role key yoksa (yerel geliştirme) yalnızca birinci adım çalışır ve yanıt bunu
belirtir.

## 6. Mobil

Eklenen bağımlılıklar: `@supabase/supabase-js`, `expo-secure-store`, `react-hook-form`
(`TECH_STACK §2.7` formlar için React Hook Form diyor).

```text
apps/mobile/src/
├── lib/
│   ├── supabase.ts       # createClient + parçalayan SecureStore adapter
│   ├── auth.ts           # yeniden yazılır
│   └── api.ts            # token kaynağı değişir
└── app/
    ├── _layout.tsx       # oturum geri yükleme kapısı
    └── login.tsx         # e-posta/şifre, giriş ↔ kayıt mod geçişi
```

### 6.1 SecureStore adapter

`expo-secure-store` değer başına 2048 byte sınırı uyarır ve Android'de büyük değerlerde
hata verebilir. Supabase session JSON'u (access token + refresh token + user objesi) bu
sınırı aşabiliyor. Bu yüzden değerleri sabit boyutlu parçalara bölen, parça sayısını ayrı
bir anahtarda tutan bir storage adapter yazılır (~30 satır). `supabase-js`'in
`auth.storage` seçeneğine verilir.

### 6.2 Auth durumu

`auth.ts`'deki dev token üreticisi ve elle yazılmış base64url kodlayıcı tamamen kaldırılır.
Bu, mevcut bir bugı da ortadan kaldırıyor: `B64` alfabesi 64 değil 62 karakter
(`-` ve `_` eksik), yani 62/63 değerine denk gelen girdilerde `undefined` üretiyor.

Zustand store artık Supabase session'ını yansıtır: `supabase.auth.onAuthStateChange`
aboneliği ile güncellenir, kaynak `supabase-js`'tir. Sunucu state'i Zustand'da
tutulmaz (`TECH_STACK §2.5`).

`api.ts` token'ı `supabase.auth.getSession()`'dan alır. 401 gelirse bir kez
`refreshSession` denenir, o da başarısızsa oturum kapatılır.

`_layout.tsx` oturum geri yüklenene kadar splash gösterir; aksi halde uygulama her
açılışta bir an login ekranını gösterip ana ekrana atlar.

### 6.3 Giriş ekranı

Tek ekranda giriş ve kayıt modu. React Hook Form ile e-posta ve şifre doğrulaması
(e-posta formatı, minimum 8 karakter şifre — Supabase varsayılanı 6, biz 8 uygularız).
Supabase hata kodları Türkçe mesajlara çevrilir (`invalid_credentials`,
`user_already_exists`, `weak_password`).

## 7. Hata yönetimi

| Durum | Davranış |
|---|---|
| DB erişilemez | 503 + anlaşılır mesaj; `/health` `db: "down"` raporlar |
| Migration uygulanmamış | Uygulama boot eder, ilk sorgu 503 döner; CI `alembic check` ile yakalar |
| Süresi dolmuş token | 401; mobil bir kez yeniler, sonra oturumu kapatır |
| JWKS çekilemez | 503 (503 çünkü geçici altyapı hatası, kullanıcı hatası değil) |
| Kayıtta e-posta zaten var | Türkçe alan hatası, giriş moduna geçiş önerisi |
| Admin API hesap silemez | App verisi silinmiş olur, 500 döner, log'a yazılır |

`/health` artık `{"status", "env", "db"}` döndürür. `db` değeri `"ok" | "down" | "memory"`.

## 8. Test

Mevcut 8 test fake repository ile DB'siz çalışmaya devam eder — dependency override ile
in-memory repo enjekte edilir.

Yeni testler:

- **Repository entegrasyon testleri** — `TEST_DATABASE_URL` ayarlıysa çalışır, yoksa
  skip. Alembic `upgrade head` fixture'da uygulanır, her test transaction'da izole edilir.
- **JWKS doğrulama** — testte ES256 anahtar çifti üretilir, sahte bir JWKS endpoint'i
  sunulur, geçerli/geçersiz/süresi dolmuş token senaryoları doğrulanır.
- **HS256 legacy ve dev fallback** modlarının hâlâ çalıştığı.
- **JIT provisioning** — aynı kullanıcıyla iki istek tek satır üretir, e-posta değişirse
  güncellenir.
- **Hesap silme** — cascade'in generation ve item'ları temizlediği; Admin API sahte
  istemciyle doğrulanır.
- **Kalıcılık** — üretim oluşturulup uygulama yeniden başlatıldığında geçmişte durduğu
  (yeni session, aynı DB).

CI `backend` job'ına `postgres:16` service container eklenir, `TEST_DATABASE_URL` verilir,
`alembic upgrade head` ve `alembic check` adımları koşar (`TECH_STACK §12` "migration
validation" gereksinimi).

Mobil testleri Faz 6'da; `pnpm -r test` mevcut placeholder'ıyla kalır.

## 9. Doküman güncellemeleri

- `README.md` — monorepo ağacında `infra/migrations/` yerine `apps/api/migrations/`,
  kurulum bölümüne migration komutu, servis anahtarları bölümüne Supabase'in artık
  yapılandırıldığı notu
- `docs/TECH_STACK.md §10` — aynı ağaç düzeltmesi
- `apps/api/.env.example` ve yeni `apps/mobile/.env.example`
- Kök `package.json` — `api:migrate` script'i

## 10. Kabul kriterleri

Bu iş tamamlanmış sayılır, eğer:

1. `supabase projects list` çıktısında `theneedledrop-dev` görünüyorsa
2. `pnpm api:migrate` Supabase projesine 4 tabloyu kuruyorsa
3. Mobilde yeni bir e-posta/şifre ile kayıt olup oturum açılabiliyorsa
4. Uygulama kapatılıp açıldığında oturum korunuyorsa
5. Üretilen playlist veritabanında saklanıyor ve backend yeniden başlatıldıktan sonra
   geçmişte görünüyorsa
6. `DELETE /api/v1/me` hem app verisini hem Supabase auth kaydını siliyorsa
7. `pnpm api:test` tüm testleri geçiyorsa (entegrasyon testleri dahil, `TEST_DATABASE_URL`
   verildiğinde)
8. `pnpm api:lint` ve `pnpm -r typecheck` temiz çıkıyorsa
