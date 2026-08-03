# Faz 2C — Metadata Enrichment Uygulama Planı

**Goal:** Kullanıcının dinleme verisindeki sanatçılar kanonik MBID'ye bağlanıp Wikidata
genre'larından ontology etiketlerine dönüşsün, kalıcı olarak cache'lensin ve uygulamada
görünsün.

**Architecture:** İki CC0 kaynak (MusicBrainz core = kimlik, Wikidata = genre) iki ayrı
Protocol arkasında. Ontology eşlemesi yerel ve ağsız. Zenginleştirme istek yolunda değil:
senkron sanatçıları `enrichment_jobs`'a yazar, lifespan'deki tek asyncio işçisi
`FOR UPDATE SKIP LOCKED` ile talep edip işler. Cache (`artist_identities`,
`artist_metadata`) kullanıcıya bağlı değil.

**Referans spec:** `docs/superpowers/specs/2026-08-03-faz2c-metadata-enrichment-design.md`

## Global Constraints

- Python `>=3.12`; ruff `line-length = 100`; pyright `basic`; pytest `asyncio_mode = "auto"`.
- TypeScript `strict: true`; path alias `@/*` → `./src/*`.
- Kod yorumları **Türkçe** ve **neden** olduğunu açıklar (`TECH_STACK §15.16`). Mevcut
  dosyaların üslubunu taklit et — özellikle `services/spotify/` ve `services/listening/`.
- **Yeni bağımlılık eklenmez.** httpx, SQLAlchemy, Alembic zaten var.
- **Ticari lisanslı kaynak kullanılmaz:** Last.fm yok, MusicBrainz tag/genre yok
  (yalnızca core: MBID, ad, skor). Wikidata ve MusicBrainz core CC0.
- MusicBrainz **1 istek/sn** ve tanımlı User-Agent zorunlu. Wikidata batch SPARQL.
- `prefer_ipv4_egress` her yeni httpx istemcisine geçirilir (`ROADMAP` ortam notu).
- Hiçbir dış servis hatası kullanıcı isteğini düşürmez (`MVP §8.10`).
- Test komutları repo kökünden: `pnpm api:test`, `pnpm api:lint`, `pnpm api:typecheck`,
  `pnpm api:migrate:check`. Tek dosya: `cd apps/api && uv run pytest tests/<dosya>`.
- SQL entegrasyon testleri `TEST_DATABASE_URL` gerektirir ve şemayı sıfırlar.
- Her task kendi commit'iyle biter. Dal: `faz2c-metadata-enrichment` (açıldı).
- TDD: her task failing test ile başlar (`superpowers:test-driven-development`).

---

## Task 1: Ontology dosyaları ve eşleme motoru

Saf fonksiyon, ağsız — en alt katman, önce bu.

- [ ] `packages/domain-data/music_ontology.v2.json` — genre boyutu 25–30 etikete
      genişletilir; mood/energy/context aynı kalır (spec §7)
- [ ] `packages/domain-data/tag_aliases.v2.json` — v1'in içeriği + gözlemlenen Wikidata
      sözlüğü (`alternative rock`, `anatolian rock`, `turkish folk music`, `shoegaze`, …)
- [ ] `packages/domain-data/genre_priors.v1.json` — canonical genre → mood/enerji ağırlıkları
- [ ] Failing test: `tests/test_metadata_ontology.py` — kanonikleştirme, prior türetimi,
      `derived` × 0.6 katsayısı, eşlenemeyen etiket sayacı, bilinmeyen etiket `other`'a
      düşmüyor (sayaçta kalıyor)
- [ ] `app/services/metadata/ontology.py` — JSON'ları yükler (`lru_cache`), `map_genres()`
- [ ] Testler geçiyor, lint + typecheck, commit

## Task 2: Ortak HTTP istemcisi ve token bucket

- [ ] Failing test: `tests/test_metadata_http.py` (503/429 yeniden deneme, `Retry-After`,
      bağlantı hatası → `MetadataUnavailable`) ve `tests/test_metadata_ratelimit.py`
      (enjekte edilen saat, gerçek `sleep` yok)
- [ ] `app/services/metadata/errors.py` — `MetadataUnavailable`, `IdentityNotFound`
- [ ] `app/services/metadata/http.py` — `spotify/http.py` deseni, `prefer_ipv4`
- [ ] `app/services/metadata/ratelimit.py` — token bucket
- [ ] Testler geçiyor, commit

## Task 3: Nötr modeller ve Protocol'ler

- [ ] `app/services/metadata/models.py` — `MatchMethod`, `TagSource`, `ArtistRef`,
      `ResolvedArtist`, `Tag`, `ArtistMetadata` (spec §4)
- [ ] `app/services/metadata/protocols.py` — `IdentityProvider`, `GenreProvider`
- [ ] Protocol uyum testi (structural typing derleniyor), commit

## Task 4: MusicBrainz kimlik sağlayıcısı

- [ ] Failing test: `tests/test_metadata_musicbrainz.py` — `MockTransport` + kaydedilmiş
      yanıtlar: skor 100 tek aday → `exact`; iki aday 100 → `scored`; skor ≥90 → `scored`;
      <90 → `none`; boş sonuç; `503`; User-Agent gönderiliyor; rate limit çağrılıyor
- [ ] `app/services/metadata/musicbrainz.py`
- [ ] Testler geçiyor, commit

## Task 5: Wikidata genre sağlayıcısı

- [ ] Failing test: `tests/test_metadata_wikidata.py` — batch SPARQL kurulumu (`VALUES`),
      25'lik gruplama, MBID → etiket eşlemesi, boş sonuç, `429`
- [ ] `app/services/metadata/wikidata.py`
- [ ] Testler geçiyor, commit

## Task 6: ORM modelleri ve migration

- [ ] `app/models/metadata.py` — `ArtistIdentity`, `ArtistMetadata`, `EnrichmentJob`
      (spec §5: CHECK'ler, kısmi UNIQUE index, `users`'a FK **yok**)
- [ ] `app/models/__init__.py` güncellenir
- [ ] `pnpm api:migrate:autogen` → `0004_faz2c_metadata.py`; kısmi index ve CHECK'lerin
      migration'a girdiği elle doğrulanır
- [ ] `pnpm api:migrate` + `pnpm api:migrate:check` temiz
- [ ] CHECK'lerin gerçekten uygulandığı gerçek PostgreSQL'e karşı doğrulanır, commit

## Task 7: Repository katmanı

- [ ] `app/repositories/protocols.py` — `ArtistMetadataRepository`, `EnrichmentJobRepository`
- [ ] Failing test: `tests/test_repositories.py` genişletmesi — upsert, negatif cache,
      `enqueue` idempotency (kısmi UNIQUE), claim `SKIP LOCKED`, stale kurtarma,
      **kullanıcı silinince `artist_*` tablolarının silinmediği**
- [ ] `memory.py` ve `sql.py` implementasyonları
- [ ] `app/api/dependencies.py` — yeni depo dependency'leri
- [ ] Bellek içi + SQL testleri geçiyor, commit

## Task 8: Enrichment orkestrasyonu

- [ ] Failing test: `tests/test_metadata_enrichment.py` — confidence hesabı: çapraz
      kontrol bonusu (kesişim var), cezası (iki taraf dolu, kesişim yok), **taraflardan
      biri boşsa değişiklik yok**, `mapped_ratio`, kimlik yoksa negatif cache yazılıyor
- [ ] `app/services/metadata/enrichment.py`
- [ ] Testler geçiyor, commit

## Task 9: Arka plan işçisi

- [ ] Failing test: `tests/test_metadata_worker.py` — claim → done, geçici hatada backoff
      (1/5/25 dk), `attempts >= 3` → `failed` + `last_error`, stale `running` kurtarma,
      kuyruk boşken uyuma
- [ ] `app/core/config.py` — `metadata_worker_enabled`, `metadata_batch_size` (25)
- [ ] `app/services/metadata/worker.py`
- [ ] `app/main.py` lifespan bağlantısı: `DATABASE_URL` veya
      `MUSICBRAINZ_CONTACT_EMAIL` yoksa başlatma + uyarı logu
- [ ] Testler geçiyor, commit

## Task 10: Kuyruğa alma ve endpoint genişletmesi

- [ ] Failing test: `tests/test_metadata_endpoints.py` — `POST /sync` sonrası üç snapshot
      tipinden de sanatçı kuyruğa alınıyor (spec §8 tablosu), ikinci senkron yeni iş
      oluşturmuyor; `GET /listening` `enrichment` + `taste_tags` dönüyor (dolu, boş,
      kısmen zenginleşmiş)
- [ ] `app/schemas/listening.py` ve `schemas/metadata.py` genişletmeleri
- [ ] `app/api/v1/integrations.py` — senkron sonrası `enqueue`
- [ ] `app/api/v1/listening.py` — `enrichment` + `taste_tags` (normalizasyon spec §8)
- [ ] Testler geçiyor, commit

## Task 11: Mobil

- [ ] `apps/mobile/src/lib/types.ts` — yeni alanlar
- [ ] `apps/mobile/src/app/settings/integrations.tsx` — zenginleştirme sayacı ve zevk
      profili etiketleri
- [ ] `pnpm -r typecheck`, `pnpm -r lint` temiz, commit

## Task 12: Gerçek hesapla doğrulama ve belgeler

- [ ] Gerçek Spotify hesabı: bağlan → senkron → işçinin gerçek MusicBrainz + Wikidata
      çağrılarıyla zenginleştirdiği gözlenir (spec §11 manuel doğrulama listesi)
- [ ] Biriken `raw_genres_json`'dan en sık eşlenemeyen etiketler listelenir ve
      `tag_aliases.v2` / `music_ontology.v2` bir tur revize edilir (spec §7 — beklenen
      davranış); `mapping_version` artırılır
- [ ] `docs/ROADMAP.md` — 2C tamamlandı, bulgular ve kasıtlı sapmalar
- [ ] `docs/DESIGN_NOTES.md` — §1.1/§1.2/§2.2'nin kaynak değişikliği not düşülür
- [ ] `README.md` — servis anahtarları bölümü (Last.fm artık gerekmiyor)
- [ ] Tüm doğrulama komutları geçiyor, commit
