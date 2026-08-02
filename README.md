# theneedledrop

AI destekli kişisel müzik öneri uygulaması. Kullanıcının Spotify dinleme geçmişini
ve doğal dilde yazdığı isteği birlikte değerlendirerek kişiselleştirilmiş playlist
üretir. LLM yalnızca promptu yapılandırılmış niyete çevirir; şarkı seçimi ve
sıralama matematiksel bir öneri motoruna aittir.

## Doküman

- [docs/MVP.md](docs/MVP.md) — ürün kapsamı, akış, veri modeli, kabul kriterleri
- [docs/TECH_STACK.md](docs/TECH_STACK.md) — teknoloji kararları ve mimari
- [docs/DESIGN_NOTES.md](docs/DESIGN_NOTES.md) — skorlama ve latency tasarım notları
- [docs/ROADMAP.md](docs/ROADMAP.md) — altı fazın güncel durumu ve faza dağıtılmış açık maddeler

## Monorepo yapısı

```text
theneedledrop/
├── apps/
│   ├── mobile/          # Expo / React Native (TypeScript)
│   └── api/             # FastAPI (Python 3.12, uv ile yönetilir)
│       └── migrations/  # Alembic (env.py app.models'i import ettiği için app yanında)
├── packages/
│   ├── api-client/      # OpenAPI'den üretilen TypeScript client
│   ├── domain-data/     # versioned ontology, alias ve intensity haritaları
│   └── config/          # ortak repo config
├── docs/
├── infra/               # scripts
└── .github/workflows/   # CI
```

## Gereksinimler

- **Node ≥ 20** ve **pnpm** (`corepack enable pnpm`)
- **uv** (Python 3.12'yi kendi indirir; sistem Python'ı gerekmez)

## Kurulum

```bash
corepack enable pnpm          # pnpm'i etkinleştir
pnpm install                  # mobil + TS paket bağımlılıkları
uv sync --project apps/api    # backend bağımlılıkları (Python 3.12 dahil)

cp apps/api/.env.example apps/api/.env        # Supabase bilgilerini doldur
cp apps/mobile/.env.example apps/mobile/.env  # aynı projenin URL + anon key'i
pnpm api:migrate                              # veritabanı şemasını kur
```

## Geliştirme

```bash
pnpm api:dev                  # FastAPI (http://localhost:8000)
pnpm mobile start             # Expo dev server
pnpm api:test                 # backend testleri
pnpm api:migrate              # migration'ları uygula
pnpm api:migrate:check        # şema modellerle uyumlu mu
```

SQL entegrasyon testleri yalnızca `TEST_DATABASE_URL` verildiğinde çalışır; aksi halde
atlanır. **Dikkat:** bu testler şemayı sıfırlar (`downgrade base` → `upgrade head`), o
yüzden yalnızca atılabilir bir veritabanına yöneltilmelidir.

```bash
TEST_DATABASE_URL='postgresql+asyncpg://...' pnpm api:test
```

> **Not:** Windows'ta `make` kurulu değildir; görevler `pnpm` script'leri ve `uv`
> üzerinden çalışır. `Makefile` yalnızca make bulunan ortamlar için paritede tutulur.

## Servis anahtarları

Supabase yapılandırılmıştır: PostgreSQL veritabanı ve e-posta/şifre ile Auth çalışır
durumdadır. Değerler `apps/api/.env` ve `apps/mobile/.env` içinde tutulur (ikisi de
gitignore'da; şablonlar `.env.example` dosyalarındadır).

Token doğrulaması JWKS üzerinden **ES256** ile yapılır — yeni Supabase projelerinin
varsayılanı bu, o yüzden `SUPABASE_JWT_SECRET` boş bırakılır.

Diğer servisler henüz yapılandırılmamıştır ve uygulama bunlar gelene kadar
**stub/fake provider** ile çalışır: Spotify (Faz 2), Last.fm (Faz 2), OpenAI (Faz 3).
MusicBrainz anahtar gerektirmez.

`DATABASE_URL` boş bırakılırsa backend bellek içi depoya düşer ve yeniden başlatmada
üretimler kaybolur — anahtarsız hızlı deneme için kasıtlı bir moddur.
