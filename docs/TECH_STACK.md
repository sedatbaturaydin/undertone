# AI Destekli Kişisel Müzik Öneri Uygulaması — Tech Stack

## 1. Mimari Karar Özeti

Proje aşağıdaki temel stack ile geliştirilecektir:

```text
CLIENT
- React Native
- Expo
- TypeScript
- Expo Router
- TanStack Query
- Zustand
- React Hook Form

BACKEND
- Python
- FastAPI
- Pydantic
- SQLAlchemy
- Alembic

DATABASE / AUTH
- Supabase PostgreSQL
- Supabase Auth

RECOMMENDATION ENGINE
- Python
- NumPy
- pandas
- scikit-learn
- SciPy

INTEGRATIONS
- Spotify Web API: activity, catalog validation and playlist export only
- MusicBrainz API: canonical identity matching
- Last.fm API: tags and similar-artist graph
- OpenAI API: default prompt-intent provider behind an abstraction

DEPLOYMENT
- EAS Build
- Supabase
- Railway, Render veya Fly.io
- Vercel veya Cloudflare Pages

OBSERVABILITY
- Sentry
- PostHog
- Structured logging
```

Bu stack, iOS ve Android için tek kod tabanı, ileride web desteği, hızlı MVP geliştirme ve Python tabanlı öneri motoru için seçilmiştir.

---

## 2. Client

## 2.1 React Native

Mobil uygulamanın ana framework'ü React Native olacaktır.

Seçilme nedenleri:

- Tek kod tabanıyla iOS ve Android desteği
- TypeScript kullanımı
- Güçlü paket ekosistemi
- Web geliştirme bilgisine yakın geliştirme deneyimi
- React Native Web ile ileride web desteği
- Geniş topluluk ve sürdürülebilirlik

Native Swift veya Kotlin ilk aşamada kullanılmayacaktır.

Platforma özel ihtiyaç oluşursa yalnızca gerekli modül için native kod veya Expo config plugin kullanılacaktır.

## 2.2 Expo

React Native uygulaması Expo ile geliştirilecektir.

Kullanılacak başlıca Expo özellikleri:

- Expo Router
- EAS Build
- EAS Submit
- Development Build
- SecureStore
- AuthSession veya WebBrowser
- Linking
- Notifications, ihtiyaç oluştuğunda
- Constants ve Application

Expo Go yalnızca erken geliştirme ve hızlı prototipleme için kullanılabilir.

Spotify OAuth, deep link ve özel native yapılandırmalar nedeniyle asıl geliştirme süreci Expo Development Build üzerinden yürütülmelidir.

## 2.3 TypeScript

Client tarafında JavaScript yerine TypeScript zorunlu olacaktır.

Kurallar:

- `strict` mode açık olmalıdır.
- `any` mümkün olduğunca kullanılmamalıdır.
- API modelleri tipli olmalıdır.
- Zod veya benzeri runtime validation yalnızca ihtiyaç halinde eklenmelidir.
- Ortak modeller otomatik OpenAPI client üretimiyle paylaşılabilir.

## 2.4 Expo Router

Routing için Expo Router kullanılacaktır.

Önerilen yapı:

```text
app/
├── _layout.tsx
├── index.tsx
├── (auth)/
│   ├── login.tsx
│   └── register.tsx
├── (tabs)/
│   ├── _layout.tsx
│   ├── home.tsx
│   ├── history.tsx
│   └── profile.tsx
├── generate/
│   ├── index.tsx
│   └── [generationId].tsx
├── playlist/
│   └── [playlistId].tsx
└── settings/
    └── integrations.tsx
```

## 2.5 Server state

Server state için TanStack Query kullanılacaktır.

TanStack Query sorumlulukları:

- API çağrıları
- Cache
- Retry
- Loading ve error state
- Query invalidation
- Pagination
- Background refetch

API'den gelen veriler Zustand içinde tekrar tutulmamalıdır.

## 2.6 Client state

Lokal ve kısa ömürlü state için Zustand kullanılacaktır.

Örnek kullanım alanları:

- Playlist oluşturma wizard durumu
- Geçici filtreler
- Onboarding state
- UI tercihleri
- Henüz API'ye gönderilmemiş taslak prompt

Global server state için kullanılmamalıdır.

## 2.7 Form yönetimi

Formlar için React Hook Form kullanılacaktır.

Kullanım alanları:

- Login
- Profil düzenleme
- Prompt ayarları
- Feedback formları

Doğrulama için gerekirse Zod resolver eklenebilir.

## 2.8 Güvenli depolama

Client tarafında hassas oturum bilgileri Expo SecureStore içinde tutulmalıdır.

Saklanabilecek veriler:

- Supabase session tokenları
- Kısa ömürlü uygulama oturum verileri

Saklanmaması gerekenler:

- OpenAI API key
- Spotify client secret
- Backend service role key
- Uzun ömürlü ortak servis sırları

---

## 3. Backend

## 3.1 Python

Backend ve recommendation engine dili Python olacaktır.

Seçilme nedenleri:

- Recommendation system ekosistemi
- NumPy ve pandas
- scikit-learn
- Veri analizi ve notebook uyumluluğu
- Hızlı prototipleme
- İleride model eğitimi için uygunluk

Minimum Python sürümü proje başlangıcında sabitlenmeli ve `pyproject.toml` içinde belirtilmelidir.

Öneri:

```text
Python 3.12+
```

## 3.2 FastAPI

HTTP API için FastAPI kullanılacaktır.

Sorumlulukları:

- Supabase JWT doğrulama
- Spotify OAuth işlemleri
- Spotify API proxy ve orkestrasyonu
- OpenAI prompt analizi
- Recommendation engine çağrıları
- Playlist üretimi
- Kullanıcı feedback kaydı
- Rate limiting
- Hata yönetimi

Önerilen klasör yapısı:

```text
backend/
├── app/
│   ├── main.py
│   ├── api/
│   │   ├── dependencies.py
│   │   └── v1/
│   │       ├── auth.py
│   │       ├── integrations.py
│   │       ├── generations.py
│   │       ├── playlists.py
│   │       └── feedback.py
│   ├── core/
│   │   ├── config.py
│   │   ├── security.py
│   │   ├── logging.py
│   │   └── exceptions.py
│   ├── db/
│   │   ├── session.py
│   │   └── base.py
│   ├── models/
│   ├── schemas/
│   ├── repositories/
│   ├── services/
│   │   ├── spotify/
│   │   ├── llm/
│   │   └── playlists/
│   └── recommendation/
│       ├── user_profile.py
│       ├── candidates.py
│       ├── scoring.py
│       ├── diversification.py
│       ├── sequencing.py
│       └── evaluation.py
├── migrations/
├── tests/
├── pyproject.toml
└── Dockerfile
```

## 3.3 Pydantic

Tüm API request ve response modelleri Pydantic ile tanımlanacaktır.

Ayrıca:

- Environment config
- LLM structured output modeli
- Spotify response normalizasyonu
- Recommendation input/output modelleri

Pydantic modelleri için kullanılacaktır.

## 3.4 SQLAlchemy

ORM ve veritabanı erişimi için SQLAlchemy kullanılacaktır.

Tercih:

- SQLAlchemy 2.x style
- Async session
- Repository katmanı
- Açık transaction yönetimi

Ham SQL yalnızca performans veya karmaşık PostgreSQL sorguları gerektiğinde kullanılmalıdır.

## 3.5 Alembic

Veritabanı migration yönetimi için Alembic kullanılacaktır.

Kurallar:

- Production veritabanında manuel tablo değişikliği yapılmamalıdır.
- Her schema değişikliği migration ile yapılmalıdır.
- Migration dosyaları code review kapsamında tutulmalıdır.

---

## 4. Database ve Auth

## 4.1 Supabase PostgreSQL

Ana veritabanı Supabase tarafından yönetilen PostgreSQL olacaktır.

Supabase seçilme nedenleri:

- Managed PostgreSQL
- Kolay proje kurulumu
- Dashboard
- Auth entegrasyonu
- Backup ve connection yönetimi
- Standart PostgreSQL uyumluluğu
- İleride farklı bir PostgreSQL sağlayıcısına taşınabilme

Supabase yalnızca BaaS gibi değil, ana PostgreSQL sağlayıcısı olarak kullanılacaktır.

## 4.2 Supabase Auth

Kullanıcı kimlik doğrulaması Supabase Auth ile sağlanacaktır.

Desteklenecek yöntemler:

- E-posta ve şifre
- Magic link, opsiyonel
- Google
- Apple, iOS yayını öncesinde

Akış:

```text
React Native
    ↓
Supabase Auth
    ↓ JWT
FastAPI
    ↓
JWT doğrulama
```

FastAPI, Supabase JWT tokenını doğrulamalı ve kullanıcı kimliğini token içinden almalıdır.

Client tarafından gönderilen `user_id` değerine güvenilmemelidir.

## 4.3 Row Level Security

Client'ın Supabase tablolarına doğrudan eriştiği tüm alanlarda RLS aktif olmalıdır.

Ancak ana iş mantığı FastAPI üzerinden çalışacağı için:

- Hassas tablolar client'a açılmamalıdır.
- Streaming token tabloları doğrudan erişilebilir olmamalıdır.
- Service role key yalnızca backend ortamında tutulmalıdır.

## 4.4 Veri erişim kararı

Client doğrudan yalnızca sınırlı ve düşük riskli verilere erişebilir.

Önerilen yaklaşım:

```text
React Native → FastAPI → PostgreSQL
```

Supabase client doğrudan şu işlemler için kullanılabilir:

- Auth
- Basit kullanıcı profil bilgileri
- Public storage içerikleri

Şu işlemler FastAPI üzerinden geçmelidir:

- Spotify token yönetimi
- Dinleme geçmişi
- Playlist üretimi
- Prompt analizi
- Recommendation engine
- Feedback işleme
- Admin işlemleri

---

## 5. Recommendation Engine

## 5.1 Temel ilke

Recommendation engine LLM'den bağımsız olacaktır.

```text
LLM = intent extraction
Recommendation engine = track selection and ranking
Sequencing engine = playlist ordering
```

LLM'nin doğrudan şarkı listesi üretmesine izin verilmeyecektir.

## 5.2 Kullanılacak kütüphaneler

İlk sürüm:

- NumPy
- pandas
- scikit-learn
- SciPy

İleride ihtiyaç halinde:

- implicit
- LightFM
- sentence-transformers
- PyTorch
- NetworkX

Yeni kütüphaneler somut ihtiyaç olmadan eklenmemelidir.

## 5.3 Paket tasarımı

Recommendation engine, FastAPI'den bağımsız saf Python paketi şeklinde yazılmalıdır.

Örnek interface:

```python
from dataclasses import dataclass

@dataclass
class RecommendationRequest:
    user_profile: dict
    prompt_intent: dict
    candidate_tracks: list[dict]
    playlist_length: int

@dataclass
class RecommendationResult:
    tracks: list[dict]
    metadata: dict


def generate_playlist(request: RecommendationRequest) -> RecommendationResult:
    ...
```

Engine:

- HTTP bilgisi bilmemelidir.
- FastAPI dependency kullanmamalıdır.
- Veritabanına doğrudan bağlı olmamalıdır.
- Input almalı, output döndürmelidir.
- Deterministic test senaryolarını desteklemelidir.

## 5.4 Provider-independent track model

Recommendation engine Spotify response modelleriyle çalışmayacaktır.

```python
@dataclass
class SemanticTag:
    value: str
    weight: float
    source: str

@dataclass
class TrackProfile:
    canonical_id: str
    spotify_id: str | None
    isrc: str | None
    artist_ids: list[str]
    tags: list[SemanticTag]
    semantic_vector: list[float]
    semantic_intensity: float | None
    metadata_confidence: float
```

Spotify, Last.fm ve MusicBrainz response'ları service katmanında bu modele normalize edilir.

## 5.5 Prompt similarity implementation

`prompt_similarity` soyut bir alan olarak bırakılmayacaktır.

1. LLM promptu versioned ontology içindeki tag'lere dönüştürür.
2. Last.fm track/artist tag'leri aynı ontology'ye normalize edilir.
3. Alias ve synonym mapping uygulanır.
4. Prompt ve track sparse vector'ları oluşturulur.
5. Confidence-weighted cosine similarity hesaplanır.

```python
def prompt_similarity(prompt: SemanticVector, track: SemanticVector) -> float:
    return weighted_cosine(
        prompt.values,
        track.values,
        weights=track.confidences,
    )
```

Ontology dosyası repository içinde versionlanacaktır:

```text
packages/domain-data/
├── music_ontology.v1.json
├── tag_aliases.v1.json
└── intensity_map.v1.json
```

Embedding tabanlı eşleştirme MVP için zorunlu değildir. İlk sürüm açıklanabilir sparse tag vector'ları kullanır. Embedding ancak golden dataset üzerinde ölçülebilir iyileşme sağlarsa eklenir.

## 5.6 Algoritma konfigürasyonu

```yaml
scoring:
  taste_similarity: 0.35
  prompt_similarity: 0.25
  artist_affinity: 0.15
  recency_relevance: 0.10
  discovery_fit: 0.10
  popularity_fit: 0.05
  metadata_confidence_floor: 0.70

diversity:
  mmr_lambda: 0.72
  max_tracks_per_artist: 2
  min_artist_gap: 4

metadata:
  neutral_prompt_similarity: 0.50
  minimum_match_confidence: 0.75
  lastfm_cache_ttl_days: 30
```

## 5.7 Sequencing without Spotify Audio Features

MVP, Spotify `energy`, `tempo`, `valence`, `danceability` veya audio analysis verilerine dayanmayacaktır.

Playlist sıralaması:

- semantic intensity
- semantic distance
- artist/album repetition penalty
- familiarity/discovery distribution

üzerinden yapılır.

`AudioMetadataProvider` arayüzü gelecekte opsiyonel veri sağlayıcılarını desteklemek için tanımlanır; fakat null implementation MVP'nin tam işlevli çalışmasını sağlamalıdır.

```python
class AudioMetadataProvider(Protocol):
    async def get_features(self, canonical_track_id: str) -> AudioFeatures | None: ...
```

## 5.8 Test stratejisi

- Unit tests
- Golden dataset tests
- Deterministic seed
- Empty candidate tests
- Duplicate artist tests
- Diversity tests
- Semantic intensity curve tests
- Missing metadata tests
- Low-confidence identity tests
- Provider outage fallback tests

zorunlu olmalıdır.

---

## 6. LLM Entegrasyonu

## 6.1 Sağlayıcı kararı

MVP'nin varsayılan sağlayıcısı **OpenAI API** olacaktır; bu seçim tek teknik seçenek olduğu için değil, aşağıdaki nedenlerle yapılmıştır:

- JSON Schema / structured output akışının doğrudan desteklenmesi
- Python SDK ve Pydantic ile düşük entegrasyon maliyeti
- Prompt-intent extraction görevi için yeterli model seçenekleri
- Hızlı MVP geliştirme ve gözlemlenebilir kullanım maliyeti

Anthropic ve Google Gemini de structured output benzeri akışlar sağlayabilir. MVP'de aynı anda birden fazla sağlayıcı işletilmeyecek, ancak uygulama kodu OpenAI SDK'sına doğrudan bağlanmayacaktır.

## 6.2 LLM gateway

```python
class PromptInterpreter(Protocol):
    async def interpret(self, request: PromptInterpretationRequest) -> PromptIntent:
        ...

class OpenAIPromptInterpreter(PromptInterpreter):
    ...
```

FastAPI endpointleri yalnızca `PromptInterpreter` arayüzünü bilir. Provider-specific response modelleri domain katmanına taşınmaz.

Provider seçimi environment/config üzerinden yapılır:

```text
LLM_PROVIDER=openai
LLM_MODEL=<configured-model>
```

## 6.3 Sağlayıcı değerlendirme kriterleri

Alternatif sağlayıcıya geçiş sezgisel değil, küçük bir golden prompt setiyle ölçülür:

- Schema adherence rate
- Mood/tag extraction doğruluğu
- Unsupported tag üretme oranı
- Latency p50/p95
- Prompt başına maliyet
- Türkçe ve İngilizce prompt tutarlılığı

OpenAI bu kriterlerde yetersiz kalırsa `AnthropicPromptInterpreter` veya `GeminiPromptInterpreter` aynı interface altında eklenebilir.

## 6.4 Structured output

LLM çıktısı serbest metin olarak değil, Pydantic şemasına uyan JSON olarak alınmalıdır.

```python
from pydantic import BaseModel, Field

class IntensityCurve(BaseModel):
    start: float = Field(ge=0, le=1)
    end: float = Field(ge=0, le=1)
    shape: str

class PromptIntent(BaseModel):
    semantic_tags: dict[str, float]
    intensity_curve: IntensityCurve
    discovery_ratio: float = Field(ge=0, le=1)
    familiarity_ratio: float = Field(ge=0, le=1)
    contexts: list[str]
    preferred_genres: list[str]
    excluded_genres: list[str]
    reference_artists: list[str]
    excluded_artists: list[str]
    playlist_length: int = Field(ge=10, le=50)
```

`semantic_tags` yalnızca versioned music ontology içindeki değerleri içerebilir. Bilinmeyen tag'ler doğrulama aşamasında alias eşleştirmesine veya `other` kategorisine düşürülür.

## 6.5 Güvenlik ve maliyet

- API key yalnızca backend'de tutulur.
- Kullanıcı başına rate limit uygulanır.
- Prompt uzunluğu sınırlandırılır.
- Token ve maliyet kullanımı loglanır.
- LLM çıktısı doğrulanır.
- Parse veya provider hatasında deterministic fallback intent kullanılır.
- Raw prompt varsayılan olarak üçüncü taraf analitik sistemlere gönderilmez.

---

## 7. Spotify Entegrasyonu

## 7.1 Spotify Web API

İlk streaming sağlayıcısı Spotify olacaktır; fakat recommendation metadata sağlayıcısı olarak kabul edilmeyecektir.

### Kritik kısıt

Spotify 27 Kasım 2024'te yeni uygulamalar için `Related Artists`, `Recommendations`, `Audio Features` ve `Audio Analysis` erişimini kapattı. 2026 Development Mode kuralları da kullanıcı sayısını ve desteklenen endpoint kapsamını daha fazla sınırlamaktadır: **allowlist artık 5 kullanıcı** (2026-09-05'te konsolda görüldü). Faz 0-3 belgelerindeki "≤25" varsayımı bu tarihte GEÇERSİZ; kapasite ve maliyet notları o sayıya dayanıyorsa yeniden okunmalı. Bu nedenle MVP'nin temel işlevi bu endpointlerden hiçbirine bağlı olmayacaktır.

Spotify adapter'ının sorumluluğu:

- OAuth ve kullanıcı bağlantısı
- İzin verilen recently played/top items erişimi
- Temel katalog araması ve kimlik doğrulama
- ISRC ve temel metadata alma
- Playlist oluşturma ve dışa aktarma
- Başlangıçta capability probing


Kullanılacak temel yetenekler:

- Kullanıcı yetkilendirme
- Recently played
- Top tracks
- Top artists
- Track ve artist katalog araması
- Playlist oluşturma
- Playlist'e track ekleme

## 7.2 OAuth

Mobil istemci nedeniyle Authorization Code with PKCE kullanılmalıdır.

Önerilen güvenli akış:

```text
React Native
    ↓ Spotify authorization
Authorization code
    ↓
FastAPI callback / token exchange
    ↓
Encrypted refresh token storage
```

Spotify client secret mobil uygulamaya eklenmemelidir.

## 7.3 Token yönetimi

- Refresh token backend'de şifreli saklanmalıdır.
- Access token gerektiğinde yenilenmelidir.
- Tokenlar loglara yazılmamalıdır.
- Kullanıcı bağlantıyı kaldırdığında tokenlar silinmelidir.
- Scope değişiklikleri versionlanmalıdır.

## 7.4 Provider abstraction

Spotify kodları uygulamanın geneline yayılmamalıdır.

Backend interface örneği:

```python
from typing import Protocol

class MusicProvider(Protocol):
    async def get_recently_played(self, user_id: str): ...
    async def get_top_tracks(self, user_id: str): ...
    async def get_top_artists(self, user_id: str): ...
    async def search_tracks(self, query: str): ...
    async def create_playlist(self, user_id: str, title: str, description: str): ...
    async def add_tracks(self, playlist_id: str, track_ids: list[str]): ...
```

Bu abstraction ileride Apple Music eklenmesini kolaylaştırır.


## 7.4 Metadata provider katmanı

```python
class MetadataProvider(Protocol):
    async def enrich_track(self, identity: TrackIdentity) -> TrackMetadata: ...
    async def get_similar_artists(self, artist: ArtistIdentity) -> list[ArtistSimilarity]: ...
```

MVP implementasyonları:

- `MusicBrainzMetadataProvider`: canonical identity ve recording match
- `LastFmMetadataProvider`: tags ve similar artist graph
- `CachedMetadataProvider`: PostgreSQL cache ve fallback

Tüm dış provider çağrılarında timeout, retry, rate-limit uyumu ve cache zorunludur. Metadata kaynağı kullanılamazsa playlist üretimi tamamen hata vermek yerine daha düşük confidence ile devam etmelidir.

---

## 8. Web Stratejisi

## 8.1 İlk aşama

İlk web desteği Expo Web ve React Native Web üzerinden sağlanabilir.

Ortak kullanılabilecek bölümler:

- Login
- Prompt ekranı
- Playlist sonucu
- Geçmiş
- Profil

## 8.2 İleride ayrı web uygulaması

Aşağıdaki ihtiyaçlar oluşursa ayrı Next.js uygulaması açılabilir:

- SEO
- Landing page
- Blog
- Public playlist sayfaları
- Masaüstü odaklı dashboard
- Pazarlama sayfaları

Bu durumda backend değişmeyecektir.

```text
React Native Mobile ─┐
Expo Web             ├── FastAPI
Next.js Web          ┘
```

MVP sırasında ayrı Next.js projesi açılmayacaktır.

---

## 9. Deployment

## 9.1 Mobile

- Expo EAS Build
- iOS için TestFlight
- Android için Internal Testing
- EAS Submit, opsiyonel

## 9.2 Backend

İlk tercih seçenekleri:

- Railway
- Render
- Fly.io

Backend Docker ile deploy edilebilir olmalıdır.

Zorunlu environment variable örnekleri:

```text
DATABASE_URL
SUPABASE_URL
SUPABASE_ANON_KEY
SUPABASE_SERVICE_ROLE_KEY
SUPABASE_JWT_SECRET_OR_JWKS_URL
SPOTIFY_CLIENT_ID
SPOTIFY_CLIENT_SECRET
SPOTIFY_REDIRECT_URI
OPENAI_API_KEY
LLM_PROVIDER
LLM_MODEL
LASTFM_API_KEY
MUSICBRAINZ_CONTACT_EMAIL
TOKEN_ENCRYPTION_KEY
SENTRY_DSN
APP_ENV
```

## 9.3 Web

- Vercel
- Cloudflare Pages

## 9.4 Database

- Supabase managed PostgreSQL

Production ve development projeleri ayrı tutulmalıdır.

---

## 10. Monorepo Kararı

Proje **kesin olarak monorepo** şeklinde geliştirilecektir. MVP tamamlanana kadar frontend ve backend ayrı repository'lere bölünmeyecektir.

```text
music-app/
├── apps/
│   ├── mobile/                 # Expo / React Native
│   └── api/                    # FastAPI
│       └── migrations/         # Alembic (env.py app.models'i import eder)
├── packages/
│   ├── api-client/             # OpenAPI'den üretilen TypeScript client
│   ├── domain-data/            # ontology, aliases, intensity maps
│   └── config/                 # ortak repo config dosyaları
├── docs/
│   ├── MVP.md
│   └── TECH_STACK.md
├── infra/
│   └── scripts/
├── .github/
│   └── workflows/
├── Makefile
└── README.md
```

Paket yönetimi workspace seviyesinde birleştirilmeye çalışılmayacaktır:

- TypeScript / mobile: `pnpm`
- Python / backend: `uv`
- Python lint hooks: `pre-commit`
- Repo görevleri: kökte `Makefile`

Monorepo gerekçesi:

- AI geliştirme araçlarına tek ve tutarlı bağlam sağlar.
- API contract, ontology ve doküman değişiklikleri aynı committe tutulur.
- Frontend/backend uyumsuzluğu daha kolay yakalanır.
- Tek geliştiricili MVP'de operasyonel yükü azaltır.

Repository ayrımı yalnızca ekiplerin bağımsız release döngülerine geçtiği veya CI süresi ölçülebilir problem olduğu durumda ayrı bir architecture decision record ile değerlendirilebilir.

---

## 11. Kod Kalitesi

## 11.1 Client

- ESLint
- Prettier
- TypeScript strict
- Jest veya Vitest
- React Native Testing Library

## 11.2 Backend

- Ruff
- mypy veya pyright
- pytest
- pytest-asyncio
- coverage

## 11.3 Minimum test kapsamı

Zorunlu test alanları:

- Recommendation scoring
- Diversity filtering
- Playlist sequencing
- Prompt intent validation
- Spotify token refresh
- Auth dependency
- Playlist creation flow

UI snapshot testleri MVP için zorunlu değildir.

---

## 12. CI/CD

GitHub Actions kullanılabilir.

Pull request kontrolleri:

### Mobile

```text
- install
- lint
- typecheck
- test
```

### Backend

```text
- install
- ruff check
- typecheck
- pytest
- migration validation
```

Main branch sonrası:

- Backend staging deploy
- Expo preview build, ihtiyaç halinde
- Database migration kontrollü çalıştırma

Production deploy manuel onaylı olmalıdır.

---

## 13. Logging ve Monitoring

## 13.1 Sentry

Sentry hem React Native hem FastAPI için kullanılacaktır.

Takip edilecekler:

- Client crash
- API exception
- Spotify entegrasyon hataları
- LLM parse hataları
- Playlist generation hataları

## 13.2 Structured logging

Backend logları JSON formatında olmalıdır.

Log alanları:

- request_id
- user_id, güvenli biçimde
- endpoint
- generation_id
- provider
- duration_ms
- status_code
- error_code

Hassas veriler loglanmamalıdır.

## 13.3 Product analytics

PostHog veya benzeri araç kullanılabilir.

Event örnekleri:

- user_signed_up
- spotify_connected
- prompt_submitted
- playlist_generated
- playlist_exported
- playlist_liked
- track_rejected
- regeneration_requested

Raw prompt içeriği varsayılan olarak analitik servise gönderilmemelidir.

---

## 14. Güvenlik

- Tüm API trafiği HTTPS üzerinden olmalıdır.
- Service role key yalnızca backend'de bulunmalıdır.
- OpenAI ve Spotify secret değerleri client'a gönderilmemelidir.
- Refresh tokenlar şifreli saklanmalıdır.
- Database least-privilege yaklaşımı kullanılmalıdır.
- Input validation zorunludur.
- Rate limiting uygulanmalıdır.
- CORS yalnızca gerekli originlere açılmalıdır.
- Kullanıcı hesap silme akışı desteklenmelidir.
- Kullanıcı streaming bağlantısını kaldırabilmelidir.
- Privacy policy ve data deletion akışı mağaza yayını öncesinde hazırlanmalıdır.

---

## 15. AI Destekli Geliştirme Kuralları

AI araçlarının projede ürettiği kod aşağıdaki kurallara uymalıdır:

1. Önce mevcut dosya ve mimari incelenmelidir.
2. Var olan pattern korunmalıdır.
3. Gereksiz dependency eklenmemelidir.
4. Yeni dependency için kısa gerekçe yazılmalıdır.
5. Büyük değişiklikler küçük commitlere bölünmelidir.
6. API modelleri ile domain modelleri karıştırılmamalıdır.
7. Recommendation engine framework bağımsız tutulmalıdır.
8. LLM çıktısı güvenilir kabul edilmemelidir.
9. Dış API response'ları normalize edilmelidir.
10. Her dış servis için timeout ve retry tanımlanmalıdır.
11. Idempotency gereken endpointlerde uygulanmalıdır.
12. Secret değerler örnek kodlara yazılmamalıdır.
13. Migration olmadan schema değiştirilmemelidir.
14. Test yazılmadan algoritma davranışı değiştirilmemelidir.
15. MVP dışı özellikler doğrudan geliştirilmemelidir.
16. Kod yorumları ne yapıldığını değil, neden yapıldığını açıklamalıdır.
17. Her modül tek bir temel sorumluluğa sahip olmalıdır.
18. Dosya boyutu büyüdüğünde modüllere ayrılmalıdır.
19. Mobil ve backend arasında tip sözleşmesi korunmalıdır.
20. Her task sonunda çalıştırılması gereken test komutları belirtilmelidir.
21. Spotify Audio Features, Audio Analysis, Recommendations ve Related Artists endpointleri kullanılmamalıdır.
22. Prompt similarity yalnızca versioned ontology ve normalize metadata üzerinden hesaplanmalıdır.
23. Provider-specific modeller recommendation domain katmanına sızmamalıdır.
24. Monorepo yapısı MVP boyunca korunmalıdır.

---

## 16. Kaçınılacak Teknolojiler ve Yaklaşımlar

MVP sırasında şu teknolojiler varsayılan olarak kullanılmayacaktır:

- Kubernetes
- Microservice mimarisi
- Kafka
- RabbitMQ
- Celery, gerçek ihtiyaç oluşana kadar
- Redis, cache veya queue ihtiyacı oluşana kadar
- GraphQL
- Native Swift ve Kotlin uygulamaları
- Ayrı Next.js web uygulaması
- Ağır ML model serving altyapısı
- Vector database, somut ihtiyaç olmadan
- Event sourcing
- CQRS

İlk hedef çalışan ve ölçülebilir bir ürün çıkarmaktır.

---

## 17. İleride Eklenebilecek Teknolojiler

Ürün büyüdüğünde değerlendirilebilir:

- Redis
- Dramatiq veya Celery
- pgvector
- sentence-transformers
- implicit veya LightFM
- PyTorch
- Next.js
- Apple Music MusicKit
- Feature flag sistemi
- A/B testing altyapısı
- Data warehouse
- dbt
- Airflow veya Prefect

Bu eklemeler yalnızca ürün ihtiyacı ve ölçüm sonucu doğrultusunda yapılmalıdır.

---

## 18. Nihai Karar

Projenin başlangıç stack'i:

```text
Mobile:
React Native + Expo + TypeScript

Web:
Başlangıçta Expo Web, ileride gerekirse Next.js

Backend:
Python + FastAPI

Database:
Supabase PostgreSQL

Authentication:
Supabase Auth

Recommendation Engine:
Saf Python + NumPy + pandas + scikit-learn

Prompt Interpretation:
Provider-soyut LLM gateway; MVP default OpenAI structured output

Streaming Provider:
Spotify Web API yalnızca activity, catalog validation ve playlist export

Metadata Providers:
MusicBrainz + Last.fm + PostgreSQL cache

Build and Release:
EAS Build + TestFlight + Google Play Internal Testing

Deployment:
Supabase + Railway/Render/Fly.io + Vercel/Cloudflare Pages

Monitoring:
Sentry + PostHog
```

Bu karar MVP tamamlanana kadar varsayılan teknik temel olarak korunmalıdır.
