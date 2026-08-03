# Faz Durumu

`docs/MVP.md §13`'teki altı fazın güncel durumu. MVP.md kapsamı tanımlar, bu belge nerede
olduğumuzu takip eder. Bir faz tamamlandığında buradaki maddeler kanıtla (dosya yolu, test
komutu) işaretlenir.

Son güncelleme: 2026-08-04

## Şu an neredeyiz

> **Biten iş: Faz 2C — metadata enrichment.** 2026-08-04'te tamamlandı. Sanatçılar
> kanonik MusicBrainz kimliğine bağlanıyor, Wikidata genre'ları ontology etiketlerine
> eşleniyor, mood genre'dan türetiliyor ve hepsi kalıcı olarak cache'leniyor. Gerçek
> veriyle doğrulandı: 12 sanatçının 12'si zenginleşti, eşlenemeyen etiket yok.
>
> **Kaynaklar değişti:** Last.fm ve MusicBrainz tag/genre verisi ticari kullanıma
> kapalı olduğu için (CC-BY-NC-SA / non-commercial), AcousticBrainz ise 2022'de
> donduğu için elendi. Yerine MusicBrainz core + Wikidata geldi — ikisi de CC0,
> anahtarsız, ücretsiz. Ayrıntı: 2C bölümü ve `DESIGN_NOTES` başındaki uyarı.
>
> **Sıradaki iş: Faz 2D — Spotify katalog doğrulama ve playlist export.** Ya da
> Faz 3 (prompt analizi); ikisi bağımsız. **Not:** Faz 3 LLM istiyor, `OPENAI_API_KEY`
> boş ve bütçe kısıtı var — orada yerel model seçeneği değerlendirilmeli.

## Özet

| Faz | Konu | Durum | Bitiş |
|---|---|---|---|
| 1 | Temel altyapı | **Tamamlandı** | 2026-08-02 |
| 2 | Provider ve metadata entegrasyonu | **Kısmen** — 2A, 2B, 2C bitti; 2D sıradaki | — |
| 3 | Prompt analizi | Başlanmadı | — |
| 4 | Recommendation engine | Başlanmadı | — |
| 5 | Mobil kullanıcı deneyimi | Kısmen (Faz 1 iskeletiyle) | — |
| 6 | Stabilizasyon | Başlanmadı | — |

Bir faz bittiğinde: tablodaki durumu **Tamamlandı** yap, bitiş tarihini gir, "Şu an
neredeyiz" bloğunu bir sonraki faza kaydır ve ilgili bölüm başlığına ✅ ekle.

Doğrulama komutları: `pnpm api:test`, `pnpm api:migrate:check`, `pnpm -r lint`,
`pnpm -r typecheck`. SQL entegrasyon testleri için `TEST_DATABASE_URL` gerekir
(şemayı sıfırlar — yalnızca atılabilir bir veritabanına yöneltin).

---

## Faz 1 — Temel altyapı ✅ (bitti: 2026-08-02)

| Madde | Durum | Nerede |
|---|---|---|
| Monorepo yapısı | ✅ | `pnpm-workspace.yaml`, `apps/`, `packages/` |
| Expo projesi | ✅ | `apps/mobile/` (SDK 57, expo-router, TS strict) |
| FastAPI projesi | ✅ | `apps/api/` (Python 3.12, uv) |
| Supabase kurulumu | ✅ | `undertone-dev`, `eu-central-1`, PostgreSQL 17.6 |
| Auth akışı | ✅ | `app/core/security.py`, `apps/mobile/src/lib/auth.ts` |
| CI kontrolleri | ✅ | `.github/workflows/ci.yml` |

**Veri katmanı.** Şemanın tek sahibi Alembic (`apps/api/migrations/`). Dört tablo:
`users`, `generation_requests`, `generated_playlists`, `generated_playlist_items`.
`public.users`, Supabase `auth.users.id` ile aynı UUID'yi taşır ama foreign key
konmamıştır — böylece migration'lar `auth` şeması olmayan düz PostgreSQL'de de kurulur
ve CI Supabase'e bağımlı kalmaz. Kullanıcı kaydı ilk kimlikli istekte upsert ile oluşur
(JIT provisioning), trigger yoktur.

Veri erişimi `Protocol` arayüzlerinin arkasındadır (`app/repositories/protocols.py`); iki
implementasyon vardır — `sql.py` ve `memory.py`. `DATABASE_URL` boşsa bellek içi depo
devreye girer, yani anahtarsız `pnpm api:dev` çalışmaya devam eder.

**Auth.** Token doğrulama üç modlu: JWKS/ES256 (bu projenin varsayılanı) → HS256 legacy
secret → yalnızca dev'de imzasız decode. `sub` claim'i UUID olarak doğrulanır.
`DELETE /api/v1/me` uygulama verisini (cascade) ve ardından Supabase auth kaydını siler.

**Mobil.** `@supabase/supabase-js` + parçalayan SecureStore adapter (session 2048 byte
sınırını aşabiliyor), e-posta/şifre giriş & kayıt, oturum geri yükleme kapısı, 401'de tek
seferlik token yenileme.

**Doğrulandı.** 36 test geçiyor (6'sı gerçek PostgreSQL'e karşı). Gerçek Supabase
kullanıcısıyla uçtan uca: kayıt → JWKS doğrulama → JIT kayıt → üretim → backend yeniden
başlatıldıktan sonra geçmişte duruyor. `DELETE /me` sonrası auth kaydı 404, dört tablo 0
satır. Tarayıcıda: giriş kapısı, kayıt, prompt → sonuç ekranı, yenileme sonrası oturum
korunuyor, çıkış, hatalı şifrede Türkçe mesaj.

**Faz 1'de bilinçli olarak yapılmayanlar** (kapsam dışı, ilgili faza taşındı):

- Google / Apple ile giriş → Faz 2 (EAS development build zaten o zaman kurulacak)
- `packages/api-client` (OpenAPI'den üretilen TS client) boş; tipler şimdilik
  `apps/mobile/src/lib/types.ts` içinde elle tutuluyor → Faz 5
- `packages/config` boş → ihtiyaç doğduğunda
- Mobil testleri → Faz 6. **Not:** parçalayan SecureStore adapter'ının commit'lenen testi
  yok; mantığı tek seferlik bir script'le doğrulandı. Faz 6'da gerçek test yazılmalı.
- UI doğrulaması Expo web üzerinde yapıldı, gerçek iOS/Android cihazda değil

---

## Faz 2 — Provider ve metadata entegrasyonu ← devam ediyor

Faz kapsamı, risk profilleri farklı olduğu için dört bağımsız alt sisteme ayrıldı;
her biri kendi spec → plan → uygulama turunu alıyor.

| Alt sistem | Konu | Durum |
|---|---|---|
| 2A | Spotify OAuth (PKCE), token yönetimi, capability check, bağlantı ekranı | **Tamamlandı** (2026-08-02) |
| 2B | `MusicProvider`, top tracks / artists, recently played, `listening_snapshots` | **Tamamlandı** (2026-08-02) |
| 2C | MusicBrainz kimlik, Wikidata genre, ontology eşlemesi, metadata cache, `enrichment_jobs`, confidence modeli | **Tamamlandı** (2026-08-04) |
| 2D | Spotify katalog doğrulama ve playlist export | Sıradaki |

**Hazır olan kararlar:** `MVP.md §8.3-8.4`, `TECH_STACK §7`. Spotify yalnızca
yetkilendirme, izin verilen kullanıcı sinyalleri, katalog doğrulama ve playlist export
için kullanılır. `Audio Features`, `Audio Analysis`, `Recommendations`,
`Related Artists` endpointlerine **bağımlılık eklenmez**.

### 2A — Spotify bağlantısı ✅ (bitti: 2026-08-02)

| Madde | Nerede |
|---|---|
| OAuth (PKCE), backend token exchange | `app/services/spotify/oauth.py`, `app/api/v1/integrations.py` |
| Token şifreleme (Fernet) | `app/core/crypto.py` |
| `streaming_connections` tablosu | `migrations/versions/0002_faz2a_streaming_connections.py` |
| Access token yenileme | `app/services/spotify/tokens.py` |
| Capability check | `app/services/spotify/capabilities.py` |
| Bağlantı ekranı | `apps/mobile/src/app/settings/integrations.tsx` |

Spec ve plan: `docs/superpowers/specs/2026-08-02-faz2a-spotify-baglanti-design.md`,
`docs/superpowers/plans/2026-08-02-faz2a-spotify-baglanti.md`.

**Doğrulandı.** 86 test geçiyor (SQL entegrasyon testleri dahil, gerçek PostgreSQL'e
karşı). Gerçek Spotify hesabıyla uçtan uca: bağlan → refresh token veritabanına Fernet
ile şifreli yazıldı (`gAAAAA…`, düz metin değil) → capability probe sonucu kaydedildi →
kaldır. `mark_disconnected` token kolonlarını `NULL`'luyor ve kullanıcı silindiğinde
bağlantı cascade ile gidiyor; ikisi de gerçek PostgreSQL'e karşı test edildi.

**Capability probe sonucu (2026-08-02, gerçek hesap):** `top_artists`,
`recently_played`, `search` → üçü de `200`. Yani Development Mode 2B'nin dayandığı
endpoint'leri veriyor.

**Kasıtlı sapmalar:**

- `MusicProvider` Protocol'ü 2A'da yazılmadı. Dinleme verisi çekilmediği için tek
  metotlu spekülatif bir arayüz olurdu; 2B'de `SpotifyClient`'tan çıkarılacak.
  `MetadataProvider` 2C'ye ait.
- `MVP.md §10`'daki `GET .../callback`, `POST` olarak uygulandı: PKCE akışında code'u
  mobil alıyor ve gövdeyle backend'e taşıyor.
- `GET /connect` authorize URL değil yapılandırma döndürüyor (aynı gerekçe).

**Açık kalan boşluk — native deep link doğrulanmadı.** `undertone://spotify-callback`
yalnızca Expo Web üzerinde (`http://127.0.0.1:8081/spotify-callback` ile) doğrulandı,
gerçek cihazda değil. Geliştirme cihazı iPhone ve EAS iOS cihaz build'i Apple Developer
Program üyeliği ($99/yıl) gerektiriyor; simülatör build'i ise macOS istiyor. Bu masraf
**Faz 6'da TestFlight için zaten zorunlu**, o yüzden deep link doğrulaması oraya
ertelendi. `apps/mobile/app.json`'da `android.package` ve `scheme` hazır; eksik olan
yalnızca `eas.json` build profili ve `expo-dev-client`.

### 2B — Dinleme verisi ✅ (bitti: 2026-08-02)

| Madde | Nerede |
|---|---|
| `MusicProvider` Protocol'ü ve nötr modeller | `app/services/music/` |
| Spotify adaptörü | `app/services/spotify/provider.py` |
| Senkron orkestrasyonu | `app/services/listening/sync.py` |
| `listening_snapshots(_items)` | `migrations/versions/0003_faz2b_listening_snapshots.py` |
| `POST /sync`, `GET /listening` | `app/api/v1/integrations.py`, `app/api/v1/listening.py` |
| Dinleme özeti ekranı | `apps/mobile/src/app/settings/integrations.tsx` |

Spec ve plan: `docs/superpowers/specs/2026-08-02-faz2b-dinleme-verisi-design.md`,
`docs/superpowers/plans/2026-08-02-faz2b-dinleme-verisi.md`.

**Doğrulandı.** 139 test geçiyor, sıfır atlama (SQL entegrasyon testleri gerçek
PostgreSQL'e karşı). Gerçek hesapla uçtan uca: bağlan → senkron otomatik tetiklendi →
7 snapshot, 332 öğe yazıldı → en çok dinlenen sanatçılar ve şarkılar ekranda görünüyor.

**Tasarım kararları ve gerekçeleri:**

- Yalnızca **en güncel** snapshot tutuluyor (kullanıcı başına 7 satır). Skorlama modeli
  snapshot geçmişine ihtiyaç duymuyor: `DESIGN_NOTES §1.4` recency'yi `short_term` ile
  `long_term` oranından hesaplıyor.
- `weight` rank'ten türüyor (`1 − (rank−1)/n`), zaman sönümü **içermiyor** — sönüm
  hesaplandığı ana çakılı kalırdı; Faz 4 `played_at`'ten hesaplayacak.
- Yedi çağrı paralel, `return_exceptions=True`: bir sağlayıcı hatası senkronu
  düşürmüyor, hepsi başarısızsa `502`.
- Bağlantı sonrası senkronu **mobil** tetikliyor. Sunucu tarafı `BackgroundTasks`
  kullanılamadı: FastAPI 0.106'dan beri `yield`'li dependency'ler background
  task'lardan önce kapatılıyor, arka plan işi istek session'ını kullanamıyor. Sunucu
  tarafı ön ısıtma 2C'de `DESIGN_NOTES §2.3`'ün job tablosuyla gelir.

**2C'yi etkileyen bulgu — recently_played'de ISRC yok.** Spotify
`/v1/me/player/recently-played` uçunda *sadeleştirilmiş* track nesnesi döndürüyor:
`external_ids` ve `popularity` alanları hiç gelmiyor. Gerçek veride 332 öğenin 150'si
(3 × 50 top_tracks) ISRC taşıyor, `recently_played`'in 50 öğesi taşımıyor.
`DESIGN_NOTES §2.2`'nin ISRC öncelikli kimlik stratejisi o 50 parça için çalışmaz.
2C'de iki seçenek: `provider_track_id` üzerinden top_tracks snapshot'larıyla eşleştirme
(çoğu örtüşüyor) veya kalanlar için `GET /v1/tracks?ids=…` ile toplu çekme (izinli
endpoint, çağrı başına 50 parça).

**Ayrıca gözlendi:** Spotify istenen 50 öğeden az döndürebiliyor (`short_term`
top_artists gerçek hesapta 32 geldi); `weight` formülü gerçekte yazılan öğe sayısını
kullanıyor.

### 2C — Metadata enrichment ✅ (bitti: 2026-08-04)

| Madde | Nerede |
|---|---|
| Ontology v2 ve eşleme tabloları | `packages/domain-data/music_ontology.v2.json`, `tag_aliases.v2.json`, `genre_priors.v1.json` |
| Eşleme motoru | `app/services/metadata/ontology.py` |
| MusicBrainz kimlik sağlayıcısı | `app/services/metadata/musicbrainz.py` |
| Wikidata genre sağlayıcısı | `app/services/metadata/wikidata.py` |
| Token bucket ve ortak HTTP | `app/services/metadata/ratelimit.py`, `http.py` |
| Confidence ve orkestrasyon | `app/services/metadata/enrichment.py` |
| Arka plan işçisi | `app/services/metadata/worker.py`, `app/main.py` lifespan |
| Üç tablo | `migrations/versions/0004_faz2c_metadata.py` |
| Kuyruğa alma ve özet | `app/api/v1/integrations.py`, `app/api/v1/listening.py` |
| Zevk profili ekranı | `apps/mobile/src/app/settings/integrations.tsx` |

Spec ve plan: `docs/superpowers/specs/2026-08-03-faz2c-metadata-enrichment-design.md`,
`docs/superpowers/plans/2026-08-03-faz2c-metadata-enrichment.md`.

**Kaynaklar neden değişti.** Faz 0'da semantik veri Last.fm'den gelecekti. 2C'de
yapılan lisans incelemesi bunu geçersiz kıldı:

| Kaynak | Lisans | Ticari kullanım |
|---|---|---|
| MusicBrainz **core** (MBID, ad, skor) | CC0 | ✅ |
| MusicBrainz **tag/genre** | CC-BY-NC-SA 3.0 | ❌ |
| Wikidata `P136` | CC0 | ✅ |
| AcousticBrainz | CC0 | ✅ ama veri 2022'de dondu |
| Last.fm | Non-commercial | ❌ + revenue-share hakkı + 100 MB saklama tavanı |

Kapsam ölçümü (38 parçalık katmanlı örneklem) kararı verdi: Wikidata genre kapsamı
**%92** ve Türkçe müzikte **8/8**, AcousticBrainz mood ise 2022 sonrası çıkışlarda
**8/8 boş**. AcousticBrainz düşünce parça düzeyi kimliğe ihtiyaç kalmadı — onun tek
müşterisi oydu — ve enrichment tamamen sanatçı düzeyine indi.

**Doğrulandı.** 271 test geçiyor (SQL entegrasyon testleri gerçek PostgreSQL'e karşı,
sıfır atlama). Gerçek veriyle uçtan uca: 12 sanatçı kuyruğa alındı, **12'si zenginleşti**,
eşlenemeyen ham genre **yok**. Duman → `grunge, psychedelic_rock` → türetilmiş
`aggressive, dark, intense`; Gaye Su Akyol → `psychedelic_rock`; Sezen Aksu → `pop`;
Grouper → `ambient` → `calm, dreamy`.

**Tasarım kararları ve gerekçeleri:**

- **Yalnızca sanatçı düzeyi enrichment.** Wikidata genre'ı sanatçı MBID'sine bağlı.
  Bedeli: aynı sanatçının sakin ve sert parçası aynı semantik vektörü alıyor. Telafisi
  `artist_affinity` / `discovery_fit` / `popularity_fit` (parça düzeyinde çalışmaya
  devam ediyor) ve Faz 5'in `user_feedback`'i.
- **Mood ölçülmüş değil, `genre_priors` ile türetilmiş.** Ticari-temiz ölçülmüş mood
  verisi yok. Türetilmiş etiketler × 0.6 zayıflatılıyor ve `source: "derived"` ile
  işaretleniyor; kalibrasyon Faz 4'e ait.
- **`artist_identities` ve `artist_metadata` kullanıcıya bağlı değil.** Kişisel veri
  içermiyorlar ve kullanıcılar arasında amortize ediyorlar; kullanıcı silinince
  silinmiyorlar. Gerçek PostgreSQL'e karşı test edildi.
- **Negatif cache.** Bulunamayan sanatçı `mbid IS NULL` ile saklanıyor, yoksa her
  senkron 1 istek/sn bütçesini yeniden yakardı.
- **`raw_genres_json` + `mapping_version`.** Eşleme tabloları büyüdüğünde ağa çıkmadan
  yeniden eşleme yapılabiliyor.
- **`enrichment_jobs` kısmi UNIQUE index** yalnızca `pending`/`running` satırları
  kapsıyor: aynı sanatçı için ikinci bekleyen iş oluşmuyor ama geçmiş korunuyor.
- **`ON CONFLICT ... WHERE` yüklemi literal yazılmak zorunda.** SQLAlchemy cache'lenmiş
  çalıştırmalarda bağlı parametreye düşüyor ve PostgreSQL kısmi index'i eşleştiremiyor.
  Tek ref ile görünmeyen, çoklu ref ile patlayan bir hataydı; testi eklendi.

**Uygulama sırasında bulunan iki boşluk:**

- **Confidence çapraz kontrolü ölü koddu.** `run_round` işe genre ipucu vermiyordu, yani
  aynı adlı yanlış sanatçıya karşı tek savunma üretimde hiç çalışmıyordu.
  `enrichment_jobs.genres_hint` eklendi.
- **Testler gerçek MusicBrainz çağrısı yapabiliyordu.** `TestClient` lifespan'i
  tetikliyor; `MUSICBRAINZ_CONTACT_EMAIL` dolu bir makinede test suite gerçek işçi
  başlatırdı. `conftest.py` bayrağı app import'undan önce kapatıyor.

**Açık kalan boşluk — mobil ekran gerçek cihazda görülmedi.** Zenginleştirme hattı
gerçek veriyle doğrulandı ama zevk profili ekranı Expo üzerinde gözle kontrol edilmedi;
veritabanında Spotify bağlantısı yok (2B'nin doğrulama verisi silinmiş). Bağlanıp
senkron edildiğinde ekran doğrulanmalı.

**2D ve Faz 3'ü etkileyen notlar:**

- **`music_ontology.v2.json` Faz 3'ün prompt çıktı uzayını da belirliyor.**
  `PromptIntent.semantic_tags` yalnızca bu dosyadaki etiketleri içerebilir.
- **Spotify Developer ToS §IV.3.1** Spotify içeriğini saklamayı/derlemeyi "SDA'yı
  çalıştırmak için kesinlikle gerekli" olan dışında yasaklıyor; `listening_snapshots`
  bu sınırda duruyor. §IV.2.1.a Spotify içeriğini AI modeline beslemeyi yasaklıyor —
  öneri motoru deterministik matematik olduğu için oraya girmiyor, ama Faz 3'te prompt
  LLM'e giderken **sanatçı/parça adlarının** modele verilmemesine dikkat edilmeli.
- **MusicBrainz arama ucu gözlemlenebilir sıklıkta zaman aşımına uğruyor** (canlı
  denemede 6 çağrının 2'si). HTTP katmanında tek yeniden deneme var; iş düzeyi backoff
  1/5/25 dakika.

---

## Faz 3 — Prompt analizi

**Kapsam:** Provider-soyut LLM gateway ve varsayılan OpenAI entegrasyonu, structured
output şeması, prompt doğrulama, hatalı çıktı için deterministik fallback.

**Durum:** Başlanmadı. `OPENAI_API_KEY` boş.

**Hazır olan kararlar:** `TECH_STACK §6`. Endpoint'ler yalnızca `PromptInterpreter`
arayüzünü bilir, OpenAI SDK'sına doğrudan bağlanılmaz. Çıktı `PromptIntent` Pydantic
şemasına uymak zorundadır ve `semantic_tags` yalnızca
`packages/domain-data/music_ontology.v1.json` içindeki değerleri içerebilir.

**Bağlantı noktası:** `generation_requests.parsed_intent_json` kolonu bu faz için
hazır bekliyor (şu an null).

---

## Faz 4 — Recommendation engine

**Kapsam:** Kullanıcı profili, aday üretimi, skorlama, MMR çeşitlilik filtresi, playlist
sıralama, unit testler.

**Durum:** Başlanmadı. `app/services/playlists/stub_generator.py` sabit bir katalogdan
sahte playlist döndürüyor.

**Hazır olan kararlar:** `MVP.md §8.5-8.9` ve `docs/DESIGN_NOTES.md` (altı skor
bileşeninin tam tanımı). Engine, FastAPI'den bağımsız saf Python paketi olmalı: HTTP
bilmez, DB'ye bağlı olmaz, input alır output döndürür.

**Bu fazda değişecek:** `app/repositories/protocols.py` şu an sınır tipi olarak API
şeması `Generation`'ı kullanıyor — gerçek domain modeli geldiğinde repository imzaları o
modele geçecek (`TECH_STACK §15.6`). `Generation.is_stub` alanı da kolona taşınacak.

---

## Faz 5 — Mobil kullanıcı deneyimi

**Kapsam:** Prompt ekranı, sonuç ekranı, geçmiş, geri bildirim, loading ve hata durumları.

**Durum:** Kısmen — Faz 1'de uçtan uca akışı test edebilmek için iskelet kuruldu:
`src/app/index.tsx` (prompt + örnekler + geçmiş), `src/app/result/[id].tsx` (playlist).

**Eksik:** Geri bildirim (beğen/beğenme, sanatçıdan az öner), yeniden üretme seçenekleri,
`MVP.md §6`'daki ekran yapısı (tab'lar, profil/ayarlar, Spotify bağlantı ekranı),
`TECH_STACK §2.4`'teki route yapısı, üretim ekranı (durum adımları).

**Bu faza gelen tablo:** `user_feedback`.

**Ayrıca:** `packages/api-client` OpenAPI'den üretilip elle tutulan `types.ts`'in yerini
alacak.

---

## Faz 6 — Stabilizasyon

**Kapsam:** Logging, Sentry, rate limiting, maliyet takibi, güvenlik kontrolleri,
TestFlight ve Android internal testing.

**Durum:** Başlanmadı. `SENTRY_DSN` boş.

**Hazır olan kararlar:** `TECH_STACK §13` (JSON structured logging, alanlar: request_id,
user_id, endpoint, generation_id, provider, duration_ms, status_code, error_code).

**Bu faza gelenler:**

- Mobil testleri (`apps/mobile` `test` script'i şu an placeholder). SecureStore
  adapter'ının testi burada yazılmalı.
- `app/core/logging.py` ve `app/core/exceptions.py` (`TECH_STACK §3.2` yapısında var,
  henüz yok). Şu an yalnızca `app/api/v1/auth.py` içinde tek bir `logger` var.
- Production Supabase projesi (dev'den ayrı) ve `mailer_autoconfirm`'ün production'da
  kapalı olması.

---

## Ortam notu

Bazı Windows/DNS yapılandırmalarında `AF_UNSPEC` çözümlemesi AAAA sorgusu zaman aşımına
uğrayana kadar (~12 sn) bekliyor ve **her dış servis çağrısı** bu kadar gecikiyor. Bu
geliştirme makinesinde durum böyle, o yüzden `PREFER_IPV4_EGRESS=true` ayarlı
(`app/core/config.py`). 2C'de MusicBrainz ve Wikidata istemcilerine de geçirildi; Faz
3'te OpenAI (veya yerel model) istemcisine de geçirilmeli. Production'da `false` kalmalı.

**`uv run <script>` bozulabiliyor.** Bu makinede `uv run pytest` bir noktada
`uv trampoline failed to canonicalize script path` vermeye başladı. Çözüm:
`uv sync --project apps/api --reinstall-package pytest` (ilgili paketi yeniden kurmak
entrypoint'i yeniden yazıyor). Geçici çare olarak `uv run python -m pytest` de çalışıyor.
