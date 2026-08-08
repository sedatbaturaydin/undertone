# Faz Durumu

`docs/MVP.md §13`'teki altı fazın güncel durumu. MVP.md kapsamı tanımlar, bu belge nerede
olduğumuzu takip eder. Bir faz tamamlandığında buradaki maddeler kanıtla (dosya yolu, test
komutu) işaretlenir.

Son güncelleme: 2026-08-08

## Şu an neredeyiz

> **Biten iş: Faz 4A — öneri motoru çekirdeği.** 2026-08-08'de tamamlandı. Beş
> bileşenli skorlama, MMR çeşitlilik, semantik intensity sıralaması — hepsi saf Python
> paketi (ağ yok, DB yok, deterministik). **503 test geçiyor**; lint, pyright temiz.
>
> **Ölçüm üç doküman varsayımını çürüttü** (ayrıntı 4A bölümünde): Spotify `popularity`
> alanını kaldırmış (`popularity_fit` veri kaynaksız kaldı), Last.fm'in yerine
> düşünülen co-occurrence grafiği dejenere çıktı, ve `artists/{id}/top-tracks` ucu
> kaldırılmış (403) — sonuncusu 4B'nin aday üretimini şekillendiriyor.
>
> **Sıradaki iş: Faz 4B — aday üretimi ve bağlama.** Spotify katalog okumalarıyla aday
> üretmek (`artists/{id}/albums` → `albums/{id}/tracks`, `search`, kayıtlı şarkılar),
> motoru gerçek üretim akışına bağlamak ve `stub_generator`'ı emekliye ayırmak.
> `CandidateTrack` sözleşmesi 4A'da tanımlandı ve bekliyor.
>
> **Kalan doğrulama boşluğu:** SQL entegrasyon testleri atlanıyor (`TEST_DATABASE_URL`
> ayarlı değil; 44 test `skipped`).

## Özet

| Faz | Konu | Durum | Bitiş |
|---|---|---|---|
| 1 | Temel altyapı | **Tamamlandı** | 2026-08-02 |
| 2 | Provider ve metadata entegrasyonu | **Tamamlandı** | 2026-08-07 |
| 3 | Prompt analizi | **Tamamlandı** | 2026-08-08 |
| 4 | Recommendation engine | **Kısmen** — 4A bitti, 4B sıradaki | — |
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

## Faz 2 — Provider ve metadata entegrasyonu ✅ (bitti: 2026-08-07)

Faz kapsamı, risk profilleri farklı olduğu için dört bağımsız alt sisteme ayrıldı;
her biri kendi spec → plan → uygulama turunu alıyor.

| Alt sistem | Konu | Durum |
|---|---|---|
| 2A | Spotify OAuth (PKCE), token yönetimi, capability check, bağlantı ekranı | **Tamamlandı** (2026-08-02) |
| 2B | `MusicProvider`, top tracks / artists, recently played, `listening_snapshots` | **Tamamlandı** (2026-08-02) |
| 2C | MusicBrainz kimlik, Wikidata genre, ontology eşlemesi, metadata cache, `enrichment_jobs`, confidence modeli | **Tamamlandı** (2026-08-04) |
| 2D | Spotify katalog doğrulama ve playlist export | **Tamamlandı** (2026-08-07) |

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

**Kapandı (2026-08-07).** 2D'nin canlı denemesinde Spotify yeniden bağlandı ve zevk
profili ekranı gerçek veriyle Expo üzerinde görüldü.

**Ama bir sunum kusuru ortaya çıktı.** `TasteTag` şeması yalnızca `value` + `weight`
taşıyor, `source` taşımıyor; ekran hepsini yan yana diziyor. Yani Wikidata'dan
**gözlenmiş** genre etiketi ile `genre_priors`'tan **türetilmiş** mood etiketi kullanıcıya
birebir aynı görünüyor — aralarındaki tek fark `DERIVED_WEIGHT_FACTOR = 0.6`'nın
sıralamaya etkisi. Veri katmanı ayrımı doğru tutuyor, sunum katmanı düşürüyor. Faz 5'te
`TasteTag`'e `source` eklenip türetilmişler işaretlenmeli.

**Sonradan ortaya çıkan boşluk (2026-08-08).** Spotify artist nesnesinden `genres`
alanını kaldırdı (`/artists/{id}` ve `/me/top/artists`, ikisinde de yok). Yani
`ArtistRef.provider_genres` artık hep boş geliyor ve onunla beslenen confidence çapraz
kontrolü (`enrichment_jobs.genres_hint`) **sessizce ölü**. Zararsız — çapraz kontrol
yokluğu cezalandırmıyor, sadece devre dışı kalıyor — ama Faz 6'da ya kaldırılmalı ya
başka bir sinyalle beslenmeli.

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

### 2D — Katalog doğrulama ve playlist export ✅ (bitti: 2026-08-07)

| Madde | Nerede |
|---|---|
| Nötr modeller ve eşleştirme mantığı | `app/services/catalog/models.py`, `matching.py` |
| Katalog ve export arayüzleri | `app/services/catalog/protocols.py` |
| Çözümleme merdiveni | `app/services/catalog/resolver.py` |
| Spotify katalog okuması | `app/services/spotify/catalog.py`, `normalize.py` |
| Spotify playlist yazımı | `app/services/spotify/export.py`, `client.py` (`post_json`/`put_json`) |
| Export orkestrasyonu | `app/services/playlists/export.py`, `errors.py` |
| Çözümleme cache tablosu | `migrations/versions/0005_faz2d_catalog_matches.py`, `app/models/catalog.py` |
| İki repository | `app/repositories/{protocols,memory,sql}.py` (`PlaylistRepository`, `CatalogMatchRepository`) |
| Endpoint'ler | `app/api/v1/playlists.py`, `app/schemas/playlist.py` |
| ISRC backfill | `app/services/listening/sync.py` (opsiyonel `catalog` parametresi) |
| Aktarma ekranı | `apps/mobile/src/app/result/[id].tsx` |

Spec ve plan: `docs/superpowers/specs/2026-08-04-faz2d-katalog-export-design.md`,
`docs/superpowers/plans/2026-08-04-faz2d-katalog-export.md`.

**Doğrulandı.** 379 test geçiyor (271'den 108 yeni), `ruff` / `pyright` /
`alembic check` sıfır hata; mobilde `pnpm lint` ve `pnpm typecheck` temiz. Migration 0005
dev veritabanında aşağı-yukarı turu yapılarak uygulandı.

**Gerçek Spotify hesabıyla uçtan uca (2026-08-07):**

- Stub playlist'in **20 parçasının 20'si** katalogda eşleşti, hepsi ad araması yoluyla
  (`match_method='search'`). Spec §10'daki ölçülmemiş soru böylece cevaplandı: **%100**.
  Eşiğin (`ACCEPT_THRESHOLD = 0.60`) düşürülmesine gerek kalmadı.
- Playlist Spotify hesabında oluştu: doğru başlık, `Undertone · ` atıf öneki açıklamada,
  20 şarkı.
- **Dört kez arka arkaya aktarıldı; ikinci bir playlist oluşmadı ve parça sayısı 20'de
  kaldı.** `replace_tracks` kararının asıl testi buydu ve geçti.
- ISRC backfill, aşağıdaki uç düzeltmesinden sonra çalışıyor.

**Uç adresleri yanlıştı — Şubat 2026 migrasyonu.** İlk uygulama bayat API bilgisiyle
yazılmıştı; canlı denemede üç uç `403 Forbidden` verdi. Spotify'ın
[Şubat 2026 migrasyon rehberi](https://developer.spotify.com/documentation/web-api/tutorials/february-2026-migration-guide)
sebebi doğruladı:

| İlk hali | Doğrusu |
|---|---|
| `POST /v1/users/{id}/playlists` (kaldırıldı) | `POST /v1/me/playlists` |
| `PUT/POST /v1/playlists/{id}/tracks` | `PUT/POST /v1/playlists/{id}/items` |
| `GET /v1/tracks?ids=` (kaldırıldı) | parça başına `GET /v1/tracks/{id}` |

Yan etkiler: sahip kimliği artık gerekmiyor (`/me` token'dan çıkarıyor) ve ISRC
backfill'in maliyeti "50 parça = 1 çağrı"dan "parça başına 1 çağrı"ya çıktı.

**Testler bunu neden yakalayamadı.** 2D'nin tüm Spotify testleri `httpx.MockTransport`
kullanıyor; sahte sunucu, kodun gittiği yolları doğruluyordu. Yani testler Spotify'ın
sözleşmesini değil **bizim varsayımımızı** doğruladı ve yeşil kaldı. Ders: dış sağlayıcı
sözleşmesi yalnızca canlı çağrıyla doğrulanır.

**Capability probe bu yüzden genişletildi (kapandı, 2026-08-07).** Probe artık 2D'nin
dayandığı iki ucu da yokluyor: `track_read` (sabit bir parça kimliğiyle `GET
/v1/tracks/{id}`; 404 de "erişim var" sayılır çünkü ölçülen şey uca erişim) ve
`playlist_write`. Yazma ucu yan etkisiz problanıyor: **kasıtlı geçersiz gövde** (`name`
alanı yok) gönderiliyor — yetki reddedilirse 403, yetki geçilirse 400 "Missing required
field: name" dönüyor ve hiçbir şey oluşmuyor; canlıda doğrulandı. Böylece bu sınıf erişim
kaybı artık export anında değil **bağlantı anında** görünür. Ayrıca 403 artık ayrı bir
hata tipi (`SpotifyForbidden`): kullanıcıya "sonra tekrar dene" yerine "Spotify bu işleme
izin vermiyor" deniyor, çünkü kalıcı bir reddi geçici gibi sunmak kullanıcıyı boşuna
uğraştırır.

**Gizli playlist oluşturulamıyor.** `public: false` gönderiliyor, create yanıtı da
`false` diyor, ama playlist geri okununca `public: true` ve arayüzde "Public Playlist"
görünüyor; sonradan `PUT` ile düzeltmek `200` dönüp hiçbir şey değiştirmiyor. Spotify Web
API'sinde `public` **erişim denetimi değil**, yalnızca "profilde yayınlansın mı"
tercihi — gerçek gizliliği API'den ayarlamanın yolu yok. Mobil artık export sonrası
kullanıcıyı açıkça uyarıyor; sessiz kalmak veremediğimiz bir söz vermek olurdu.

**Kalan doğrulama boşluğu.** SQL entegrasyon testleri atlanıyor (`TEST_DATABASE_URL` bu
makinede ayarlı değil; 35 test `skipped`). `catalog_track_matches`'in kullanıcı silinince
**silinmediği** ve playlist deposunun kullanıcı kapsamı yalnızca orada doğrulanıyor.

**Tasarım kararları ve gerekçeleri:**

- **`MusicProvider` yerine iki yeni Protocol** (`CatalogProvider`, `PlaylistExporter`).
  `TECH_STACK §7.4` hepsini tek arayüzde gösteriyor; okuma ile yazmanın izin profili,
  hata modu ve idempotency'si farklı olduğu için bölündü — 2C'nin `IdentityProvider` /
  `GenreProvider` ayrımıyla aynı gerekçe.
- **Playlist çözümlemeden *sonra* açılıyor.** Tersi olsaydı hiçbir parça bulunamadığında
  kullanıcının hesabında boş bir playlist kalırdı. Hiçbiri çözülmezse `422` ve Spotify'da
  hiçbir şey oluşmuyor; testle sabitlendi.
- **Yeniden export mevcut playlist'in içeriğini değiştiriyor** (`PUT .../tracks`). Butona
  ikinci basış hesabı kopyalarla doldurmuyor. Bedeli: kullanıcı Spotify'da elle
  düzenlediyse düzenlemesi kayboluyor — kabul edildi, alternatifi (her basışta yeni
  playlist) daha kötü. Spotify 404 verirse yenisi açılıp kimlik güncelleniyor.
- **Playlist private** (`public=false`). Otomatik üretilmiş taslağı herkese açık profile
  koymak sürpriz olur. API'de toggle var, iki scope da 2A'da alındı.
- **Çözülemeyen parça atlanıp raporlanıyor**, export'u düşürmüyor. Dört sebep:
  `no_match`, `low_confidence`, `deadline`, `provider_error`. Son ikisi cache'lenmiyor.
- **Puanlamada iki *sert eleme* kuralı, ağırlıklı toplamdan bağımsız.** Ağırlıklı toplam
  bir bileşendeki mükemmel puanın diğerindeki felaketi maskelemesine izin veriyordu:
  yanlış sanatçının aynı adlı parçası 0.685, doğru sanatçının başka parçası 0.65 alıp
  0.60 eşiğini geçiyordu. Şimdi `artist_ratio < 0.50` veya `title_ratio < 0.60` olan aday
  puanı ne olursa olsun eleniyor.
- **Yeni bağımlılık yok.** Bulanık eşleştirme için `rapidfuzz` değerlendirildi ve
  gerekmedi: Spotify aramanın kendisi bulanık, buradaki iş ilk sonuçları *doğrulamak*.
  `unicodedata` + `difflib` (stdlib) 50 parçalık girdide yeterli ve hızlı.
- **Türkçe `İ`/`ı` elle eşleniyor.** `ı` NFKD ile ayrışmıyor, `İ`nin casefold'u iki kod
  noktası üretiyor; eşlenmezse "İstanbul" ile "istanbul" eşleşmiyor.
- **`market` parametresi geçilmiyor.** Kullanıcı access token'ı varken Spotify bölge
  filtresini hesaptan uyguluyor; `streaming_connections`'a ülke kolonu eklemek gerekmedi.
- **`catalog_track_matches` kullanıcıya bağlı değil**, kullanıcı silinince silinmiyor —
  kişisel veri içermiyor ve kullanıcılar arasında amortize ediyor (2C'nin
  `artist_identities` kararının aynısı). Negatif cache zorunlu: `match_method='none'`
  satırı olmadan her export aynı çözümsüz parçalar için yeniden arama yapardı.
- **`confidence` her durumda "ulaşılan en iyi puan".** `none` satırlarında bu *reddedilen*
  puan; ayrı kolon açmak yerine tek alan, çünkü eşik kalibrasyonunda ikisi de gerekiyor.
- **Export senkron, kuyruk yok.** Kullanıcı ekranda bekliyor ve iş sınırlı (≤50 parça).
  `DESIGN_NOTES §2.1` bütçesi *üretim* yolu için. 15 saniye deadline: sayaç çözümlemenin
  başında başlıyor, yazma adımları dahil değil — yarıda kesilen yazma playlist'i tutarsız
  bırakırdı.
- **Eşzamanlılık `Semaphore(5)`, token bucket yok.** Spotify'ın limiti kayan 30 saniyelik
  pencere, MusicBrainz'in sert 1 istek/sn'si gibi değil; `http.py` 429'da `Retry-After`
  ile zaten bir kez deniyor.
- **Partileme adaptörün içinde.** `PlaylistExporter` tek çağrıda tüm listeyi alıyor,
  Spotify'ın 100 URI sınırı `spotify/export.py`'de kalıyor. MVP tavanı 50 olduğu için
  bugün tetiklenmiyor ama yazıldı ve test edildi: sessizce kesilen bir playlist'in teşhisi
  zor.
- **`provider_playlist_url` ve `resolved_count` türetilmiş** (`computed_field`), kolon
  değil. Saklamak senkronize tutulacak ikinci bir alan yaratırdı.

**Uygulama sırasında bulunan dört şey:**

- **Testler gerçek Spotify'a çıkabiliyordu.** `test_metadata_endpoints.py`'nin `synced`
  fixture'ı yalnızca `_build_provider`'ı sahteliyordu; sahte parçalar ISRC taşımadığı için
  ISRC backfill gerçek `SpotifyCatalogProvider`'ı kuruyor ve `api.spotify.com`'a çıkmayı
  deniyordu. Hata yutulduğu için test yine geçiyordu — yani sessizce ağa çıkan bir suite.
  2C'de aynı sınıf hata yaşandı (`MUSICBRAINZ_CONTACT_EMAIL`). `_build_catalog` da
  sahtelendi ve gerekçe fixture'a yazıldı.
- **`SpotifyNotFound` orkestrasyona sızıyordu.** Plan aşamasında yakalandı: sağlayıcıdan
  bağımsız olması gereken `playlists/export.py` Spotify'a özgü bir hata tipini
  yakalıyordu. Nötr `TargetPlaylistMissing` eklendi, çeviri adaptörde yapılıyor.
- **Regex karakter sınıfı gömülünce bozuluyordu.** `_DASH = r"[-–—]"` sonra `[^{_DASH}]`
  içine gömülünce `[^[-–—]]` oluyordu. Sabit artık sınıfın *içeriğini* tutuyor. Plan
  aşamasında yakalandı ve planın 24 eşleştirme test durumu gerçek implementasyona karşı
  koşturularak doğrulandı.
- **`HTTP_422_UNPROCESSABLE_ENTITY` bu Starlette sürümünde deprecated.**
  `HTTP_422_UNPROCESSABLE_CONTENT` kullanılıyor.

**Faz 3 ve 4'ü etkileyen notlar:**

- **`catalog_track_matches` Faz 4'ün aday doğrulamasına hazır.** Aday üretim okumaları
  (sanatçının diğer parçaları, tag ile katalog araması, kayıtlı parçalar) **kasıtlı olarak
  yazılmadı**: Faz 4 motoru hangi aday kaynağını nasıl istediğini tanımlamadan yazılırsa
  spekülatif arayüz olurdu (2A'da `MusicProvider`'ın ertelenmesiyle aynı gerekçe).
- **`match_method='none'` satırlarının `confidence` dağılımı eşik kalibrasyonunun
  girdisi.** `ACCEPT_THRESHOLD = 0.60` ölçülmüş değil, hesapla türetilmiş bir sınır.
- **Spotify ToS §IV.3.1.** `catalog_track_matches` Spotify içeriğini (parça kimliği, ad,
  süre) saklıyor; export ve aday doğrulama bunu gerektirdiği için "SDA'yı çalıştırmak için
  kesinlikle gerekli" istisnasında duruyor — `listening_snapshots` ile aynı gerekçe.
  §IV.2.1.a gereği bu adlar Faz 3'te LLM'e verilmemeli.
- **`uv run <script>` bu makinede yine bozuldu** (`uv trampoline failed to canonicalize
  script path`). `uv run python -m uvicorn` çalışıyor; ROADMAP'in "Ortam notu" bölümündeki
  çare geçerli.

---

## Faz 3 — Prompt analizi ✅ (bitti: 2026-08-08)

| Madde | Nerede |
|---|---|
| `PromptIntent` şeması (`source`, `IntensityShape` enum) | `app/schemas/intent.py` |
| LLM gateway arayüzü | `app/services/llm/protocols.py` |
| Ontology'den strict JSON Schema + savunmalı dönüşüm | `app/services/llm/schema.py` |
| OpenAI yorumlayıcısı (httpx, retry, fallback) | `app/services/llm/openai.py` |
| Deterministik fallback | `app/services/llm/fallback.py` |
| Kullanıcı başına rate limit | `app/core/ratelimit.py` |
| Endpoint bağlama + intent kalıcılığı | `app/api/v1/generations.py`, `app/repositories/sql.py` |
| Golden canlı değerlendirme | `tests/golden_prompts.jsonl`, `tests/test_llm_golden.py` |

Spec ve plan: `docs/superpowers/specs/2026-08-08-faz3-prompt-analizi-design.md`,
`docs/superpowers/plans/2026-08-08-faz3-prompt-analizi.md`.

**Doğrulandı.** 426 test geçiyor (418 birim/API + 8 golden). Golden canlı test **ilk
koşumda 8/8** (4 TR / 4 EN, 19.5 sn): schema adherence %100 (sıfır fallback), ontology
dışı etiket 0, "40 şarkılık" → `playlist_length=40`, "Phoebe Bridgers gibi" →
`reference_artists`, "no metal please" → `excluded_genres=[metal]`. Uçtan uca gerçek
zincir: Supabase imzalı token → `POST /generations` → OpenAI → `{calm: 0.9,
nostalgic: 0.9}` + prompt'taki "12 şarkılık" yakalandı → `parsed_intent_json` DB'de
`source=openai` ile duruyor. Ölçülen: **750 girdi / 113 çıktı token, 2.1 sn,
~$0.0005/üretim** — spec §10'un "enum şema girdiyi şişirir mi" riski boş çıktı.

**Tasarım kararları ve gerekçeleri:**

- **Kullanıcı kararları (2026-08-08):** istemci düz **httpx** (yeni bağımlılık yok,
  tüm dış servislerle aynı desen), model **gpt-4.1-mini** (reasoning'siz: öngörülebilir
  fatura, boş-yanıt tuzağı yok; `LLM_MODEL` config, geçiş tek satır + golden koşumu).
- **Bilinmeyen etiket sorunu şemada çözüldü.** Strict mod serbest sözlüğe izin vermiyor;
  bu kısıt avantaja çevrildi: `semantic_tags` LLM tarafında 53 kanonik etiketlik
  **enum'lu** `{tag, weight}` dizisi — model ontology dışı etiket üretemiyor. Enum'lar
  koda gömülü değil, çalışma anında `music_ontology.v2.json`'dan kurulur.
- **Savunma katmanı yine de var** (alias → at-ve-logla, kıskaçlar, sanatçı listesi
  temizliği): "model şemaya uydu" varsayımı dış sisteme ait — 2D'nin dersi.
- **`interpret` hata fırlatmaz.** Sağlayıcı hatası/zaman aşımı/şema ihlali/anahtarsızlık
  → `source="fallback"` işaretli nötr intent; üretim düşmez (MVP §8.10). `source`
  alanı TECH_STACK şemasında yoktu — MVP §11'in "LLM parse hata oranı" metriği için
  eklendi (kasıtlı sapma).
- **Rate limit LLM çağrısından önce** (korunan şey maliyet): kullanıcı başına dk'da 5,
  süreç içi kayan pencere; reddedilen istek pencereye yazılmıyor (yoksa spam kullanıcı
  süresiz kilitlenirdi). Gerçek dağıtık limit Faz 6.
- **`playlist_length` çakışması:** istekteki değer varsayılan; kullanıcı prompt'ta sayı
  verdiyse LLM'inki kazanır (strict modda opsiyonellik `integer|null`).
- **Anahtarsız `pnpm api:dev` çalışmaya devam ediyor:** interpreter dependency'si `None`
  → doğrudan fallback (Faz 1'den beri süren ilke).
- **Ham prompt loglanmıyor** (TECH_STACK §6.5); loglanan model, token sayıları, süre.
  LLM'e giden tek metin kullanıcının kendi prompt'u — dinleme verisinden sanatçı/parça
  adı gitmiyor (Spotify ToS §IV.2.1.a).

**Faz 4'ü etkileyen notlar:**

- `PromptIntent.intensity_curve.shape` beş değerli enum (`flat`, `gradual_rise`,
  `gradual_fall`, `peak_middle`, `wave`) — sıralama (sequencing, TECH_STACK §5.7)
  bunu `intensity_map.v1.json` ile birlikte tüketecek.
- `semantic_tags` boş fallback intent'te `prompt_similarity` nötr skora düşmeli
  (MVP §8.6) — skorlama bunu varsaymalı.
- Uygulama INFO loglarını basmıyor (kök logger yapılandırılmamış); `llm intent`
  token/süre satırları Faz 6'nın structured logging'iyle görünür olacak.

---

## Faz 4 — Recommendation engine ← devam ediyor

Faz, risk profilleri farklı olduğu için ikiye bölündü: 4A saf ve deterministik
(fixture'larla tam test edilebilir), 4B ağ ve entegrasyon.

| Alt sistem | Konu | Durum |
|---|---|---|
| 4A | Kullanıcı profili, beş bileşenli skorlama, MMR çeşitlilik, intensity sıralaması | **Tamamlandı** (2026-08-08) |
| 4B | Spotify katalog okumalarıyla aday üretimi, üretim akışına bağlama, stub'ın kaldırılması | Sıradaki |

Önce 4A yapıldı: motor hangi aday şeklini istediğini söylemeden katalog okumalarını
yazmak spekülatif olurdu — 2D'de aday okumalarının bilerek ertelenmesinin gerekçesi buydu.

### 4A — Öneri motoru çekirdeği ✅ (bitti: 2026-08-08)

| Madde | Nerede |
|---|---|
| Sağlayıcıdan bağımsız modeller | `app/services/recommendation/models.py` |
| Ağırlıklar ve eşikler (kodda sabit değil) | `packages/domain-data/scoring_config.v1.json`, `config.py` |
| Kosinüs ve normalizasyon | `app/services/recommendation/vectors.py` |
| Snapshot'lardan kullanıcı profili | `app/services/recommendation/profile.py` |
| Beş bileşen, sert filtreler, confidence cezası | `app/services/recommendation/scoring.py` |
| MMR seçimi + sanatçı kotası | `app/services/recommendation/diversity.py` |
| Intensity eğrisi + sanatçı aralığı | `app/services/recommendation/sequencing.py` |
| Giriş noktası | `app/services/recommendation/engine.py` |
| Golden dataset | `tests/test_recommendation_golden.py` |

Spec ve plan: `docs/superpowers/specs/2026-08-08-faz4a-oneri-motoru-cekirdegi-design.md`,
`docs/superpowers/plans/2026-08-08-faz4a-oneri-motoru-cekirdegi.md`.

**Doğrulandı.** 503 test geçiyor (418'den 85 yeni); `ruff` ve `pyright` sıfır hata.
Golden dataset (20 aday, gerçek veriden esinlenmiş dağılım) dokuz **davranış iddiası**
ile geçiyor: sakin istekte metal listeye girmiyor, sert istekte ambient başa gelmiyor,
sert filtreler hiç sızdırmıyor, sanatçı kotası tutuyor, etiketsiz parçalar listeyi
domine etmiyor, iki zıt prompt farklı liste veriyor, aynı girdi bit bit aynı çıktı.
Sabit parça listesi yerine davranış iddiası kullanıldı: sabit liste ilk koşumda kendi
çıktısına göre yazılırsa hiçbir şey kanıtlamaz.

**Ölçümle çürütülen üç varsayım.** `DESIGN_NOTES §1` yazıldığından beri:

| Varsayım | Gerçek (ölçüm 2026-08-08) |
|---|---|
| `popularity_fit` Spotify `popularity` alanını kullanır | **Alan kaldırılmış** — `/me/top/tracks` ve `/tracks/{id}` yanıtlarında yok |
| `similar_artist_proximity` Last.fm grafiğinden gelir | Last.fm 2C'de elendi; yerine düşünülen co-occurrence grafiği **dejenere** çıktı |
| Aday üretimi `artists/{id}/top-tracks` ile | Uç **kaldırılmış** (403). 4B'nin sorunu |

**Tasarım kararları ve gerekçeleri:**

- **`popularity_fit` kaldırıldı**, payı `prompt_similarity`'ye verildi (0.25 → 0.30):
  veri kaynağı olmayan bir bileşen için uydurma vekil skor gürültü olurdu; kullanıcının
  açıkça yazdığı istek, kaldırılan pasif sinyalden değerli.
- **`similar_artist_proximity` yerine `nearest_artist_similarity`.** İlk fikir kullanıcının
  kendi verisinden co-occurrence grafiği kurmaktı; tasarım sırasında **dejenere** olduğu
  görüldü — kullanıcının top sanatçıları zaten aynı snapshot'ta birlikte geçtiği için graf
  neredeyse tam bağlı, ve asıl amaç olan "listede **olmayan** adayı sevdiklerine
  yakınlığından ödüllendirmek" hiç çalışmıyor (kenarı olmayan adayın skoru daima 0).
  Yerine adayın sanatçı vektörü ile kullanıcının top sanatçıları arasındaki **en yüksek**
  kosinüs: `tag_cosine` adayı ortalamayla, bu en yakın tek sanatçıyla karşılaştırıyor.
- **Yeni bağımlılık yok** (kullanıcı kararı): NumPy/pandas/scikit-learn/SciPy eklenmedi,
  `TECH_STACK §5.2`'den kasıtlı sapma. 53 boyutlu seyrek vektörlerde düz Python yeterli.
- **Ağırlıklar dosyada, kodda değil** (`scoring_config.v1.json`) — `DESIGN_NOTES §1.7`
  kalibrasyonu şart koşuyor ve sabit değerler Faz 6'da ayarlanamaz olurdu.
- **`max_tracks_per_artist` seçim, `min_artist_gap` sıralama kısıtı** — ayrı modüllerde.
  Biri kümeyi, diğeri diziyi kısıtlıyor; karıştırmak yaygın hata.
- **Sert filtreler puanlamadan önce.** `intent.excluded_artists`/`excluded_genres` adayı
  eliyor, düşük skorla geçirmiyor; `preferred_genres` prompt vektörünü güçlendiriyor.
  Faz 3 bu alanları çıkarıyordu, tüketilmezse ölü kalırlardı.
- **Motor istisna fırlatmıyor.** Boş aday, tümü filtrelenmiş, yetersiz aday, etiketsiz
  aday, `fallback` intent — hepsi sonuç + `metadata` sebep kodu döndürüyor (MVP §8.10).
- **`intensity_map` ontology'nin 28/53 etiketini kapsıyor** (ölçüldü). Kapsanmayanlar
  (`dark`, `dream_pop`, `art_rock`, `blues`, `country`, `classical` ve tüm `context`
  etiketleri) nötr 0.5 alıyor. Haritayı genişletmek 4A kapsamında değil: ölçmeden etiket
  ağırlığı uydurmak kalibre edilmemiş sabit eklemek olurdu.

**Uygulama sırasında bulunan üç şey:**

- **Plan yazılırken bir test kurgusu yanlıştı.** `test_artist_gap_is_respected` beraberlik
  bozma sırasını hesaba katmıyordu; tüm parçalar aynı intensity'de olduğu için sıra
  `provider_track_id`'ye göre belirleniyor ve kimlikler sona düşünce test kısıtın
  *gevşediği* bir kurguyu "kısıt çalışıyor" diye sınayacaktı.
- **`dict.get()` içindeki hesaplanmış sentinel pyright'ı kırdı** (`int | None`). Sentinel
  numarası (`-min_gap - 1`) zaten okunabilirliği düşürüyordu; açık üyelik kontrolüne
  geçildi. Not: `uv run pyright 2>&1 | tail -1` boru hattı çıkış kodunu yutuyor — `&&`
  zincirinde bu yüzden hata görülmeden commit atılabildi, sonraki commit'te düzeltildi.
- **Bir golden iddiası yanlış şeye bakıyordu.** "discovery_ratio=1.0'da bilinen parça ilk
  üçe girmemeli" iddiası iki hata içeriyordu: sonuç listesi skor sırası değil intensity
  dizilimi, ve `discovery_fit` ağırlığı 0.10 — diğer dördünü tutan tanıdık parçanın zayıf
  bir yeni parçayı geçmesi tasarım gereği. Doğru iddiaya çevrildi ve ölçüldü: tanıdık–yeni
  skor farkı `discovery_ratio` 0→1 olunca **+0.394'ten +0.205'e** iniyor.

**Faz 4B'yi etkileyen notlar:**

- **`CandidateTrack` sözleşmesi hazır:** `tags` ve `tag_confidence` 2C'nin
  `artist_metadata`'sından, gerisi Spotify katalog okumalarından gelecek. Etiketler
  **sanatçı düzeyinde** (2C'nin sınırı) — aynı sanatçının sakin ve sert parçası aynı
  vektörü taşıyor.
- **Aday kaynakları ölçüldü (2026-08-08):** `artists/{id}/top-tracks` → **403
  (kaldırıldı)**; `artists/{id}/albums` → 200 ve `albums/{id}/tracks` → 200 (sanatçı
  kataloğuna iki adımlı yol); `me/tracks` (kayıtlı şarkılar) → 200; `search` `genre:` ve
  `year:` filtreleriyle → 200; `related-artists` → 403 (zaten MVP dışı).
- **`build_profile` girdisi:** snapshot listesi + `tags_by_artist` + `confidence_by_artist`.
  İkincisini 4B `artist_metadata` deposundan okuyacak.
- **`RecommendationRequest.playlist_length`** motorun kullandığı uzunluk;
  `PromptIntent.playlist_length` ayrı bir alan ve 4B ikisini eşitlemeli.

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

**Expo web'i `127.0.0.1` üzerinden aç, `localhost` üzerinden değil.** `makeRedirectUri`
web'de sayfanın origin'ini kullanıyor (`scheme` yalnızca native'de geçerli), yani
`localhost:8081`'den açılırsa redirect_uri `http://localhost:8081/spotify-callback`
oluyor ve Spotify `redirect_uri: Not matching configuration` diyor: kayıtlı olan
`http://127.0.0.1:8081/spotify-callback` ve Spotify birebir string karşılaştırıyor —
ayrıca 2024'ten beri redirect URI'de `localhost`'u tamamen reddediyor, loopback IP şart.

**`uv run <script>` bozulabiliyor.** Bu makinede `uv run pytest` bir noktada
`uv trampoline failed to canonicalize script path` vermeye başladı. Çözüm:
`uv sync --project apps/api --reinstall-package pytest` (ilgili paketi yeniden kurmak
entrypoint'i yeniden yazıyor). Geçici çare olarak `uv run python -m pytest` de çalışıyor.
