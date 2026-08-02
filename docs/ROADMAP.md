# Faz Durumu

`docs/MVP.md §13`'teki altı fazın güncel durumu. MVP.md kapsamı tanımlar, bu belge nerede
olduğumuzu takip eder. Bir faz tamamlandığında buradaki maddeler kanıtla (dosya yolu, test
komutu) işaretlenir.

Son güncelleme: 2026-08-02

## Şu an neredeyiz

> **Biten faz: Faz 1 — Temel altyapı.** 2026-08-02'de tamamlandı; kabul kriterlerinin
> tamamı doğrulandı (aşağıda kanıtlarıyla).
>
> **Sıradaki faz: Faz 2 — Provider ve metadata entegrasyonu.** Henüz başlanmadı.
> İlk iş EAS development build kurulumu ve Spotify OAuth (PKCE).

## Özet

| Faz | Konu | Durum | Bitiş |
|---|---|---|---|
| 1 | Temel altyapı | **Tamamlandı** | 2026-08-02 |
| 2 | Provider ve metadata entegrasyonu | Başlanmadı — sıradaki | — |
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
| Supabase kurulumu | ✅ | `theneedledrop-dev`, `eu-central-1`, PostgreSQL 17.6 |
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

## Faz 2 — Provider ve metadata entegrasyonu ← sıradaki

**Kapsam:** Spotify OAuth (PKCE) ve capability check, token yönetimi, top track /
top artist / recently played, MusicBrainz kimlik eşleştirmesi, Last.fm tag ve similar
artist enrichment, metadata cache ve confidence modeli, Spotify playlist oluşturma.

**Durum:** Başlanmadı. Hiçbir Spotify/Last.fm anahtarı yapılandırılmamış.

**Hazır olan kararlar:** `MVP.md §8.3-8.4`, `TECH_STACK §7`. Spotify yalnızca
yetkilendirme, izin verilen kullanıcı sinyalleri, katalog doğrulama ve playlist export
için kullanılır. `Audio Features`, `Audio Analysis`, `Recommendations`,
`Related Artists` endpointlerine **bağımlılık eklenmez**.

**Bu faza gelen tablolar:** `streaming_connections`, `listening_snapshots`,
`listening_snapshot_items` — kendi Alembic migration'larıyla.

**İlk adımlar:** EAS development build kurulumu (deep link + native yapılandırma
gerektiriyor), `MusicProvider` ve `MetadataProvider` Protocol'leri, refresh token'ın
şifreli saklanması (`TOKEN_ENCRYPTION_KEY` henüz boş).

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
(`app/core/config.py`). Faz 2 ve 3'te Spotify / Last.fm / OpenAI çağrıları eklendiğinde
aynı ayarın onların HTTP istemcilerine de geçirilmesi gerekir. Production'da `false`
kalmalı.
