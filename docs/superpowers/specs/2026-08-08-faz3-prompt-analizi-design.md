# Faz 3 — Prompt analizi (tasarım)

Tarih: 2026-08-08
Durum: onaylandı (senkron akış + `source` alanı kullanıcıyla konuşuldu)
İlgili: `docs/MVP.md §8.6, §8.10`, `docs/TECH_STACK.md §6`, `docs/ROADMAP.md`

## 1. Amaç

Kullanıcının serbest metnini (`"gece yürüyüşü için hüzünlü ama karanlık olmayan bir şey"`)
kontrollü bir `PromptIntent` nesnesine çevirmek ve `generation_requests.parsed_intent_json`
kolonuna (Faz 1'den beri boş bekliyor) yazmak. Playlist üretimi **stub kalır** — intent'i
Faz 4'ün öneri motoru tüketecek.

Kullanıcıya ait iki karar alındı (2026-08-08): istemci **httpx** (yeni bağımlılık yok,
projenin tüm dış servisleriyle aynı desen) ve model **gpt-4.1-mini** (reasoning'siz:
öngörülebilir fatura, hızlı yanıt, boş-yanıt tuzağı yok — bkz. ROADMAP Faz 3 bulgusu).
Model `LLM_MODEL` config'i; değiştirmek tek satır.

### Kapsam dışı (bilinçli)

- **`AnthropicPromptInterpreter` / Gemini** — arayüz hazır, implementasyon yok
  (`TECH_STACK §6.3` geçiş kriterlerini tanımlıyor; golden set ölçmeden geçiş yok).
- **Redis'li gerçek rate limiting** — Faz 6. Buradaki bellek içi sayaç maliyet sigortası.
- **Intent'in mobilde gösterimi** — Faz 5. Ama API yanıtı `parsed_intent`'i şimdiden
  taşıyor: uçtan uca doğrulama tarayıcıdan yapılabilsin ve Faz 5 hazır bulsun.
- **`openai` SDK** — kullanılmıyor; düz httpx.

## 2. Sınırlar

Yeni paket `app/services/llm/` — mevcut desenle aynı: endpoint yalnızca Protocol'ü
bilir, sağlayıcının yanıt şekli sınırın dışına çıkmaz.

```python
# app/services/llm/protocols.py
class PromptInterpreter(Protocol):
    async def interpret(self, prompt: str, *, playlist_length: int) -> PromptIntent:
        """Serbest metni intent'e çevirir.

        Hata fırlatmaz: sağlayıcı hatası / zaman aşımı / şema ihlalinde
        `source="fallback"` işaretli deterministik intent döner (MVP §8.10 —
        üretim akışı LLM yüzünden düşmez).
        """
        ...
```

| Dosya | Sorumluluk |
|---|---|
| `app/schemas/intent.py` | `PromptIntent`, `IntensityCurve`, `IntentSource` (Pydantic) |
| `app/services/llm/protocols.py` | `PromptInterpreter` |
| `app/services/llm/schema.py` | Ontology'den strict JSON Schema üretimi + LLM yanıtı → `PromptIntent` dönüşümü |
| `app/services/llm/openai.py` | `OpenAIPromptInterpreter` — httpx, chat completions |
| `app/services/llm/fallback.py` | `fallback_intent(playlist_length)` |
| `app/services/llm/errors.py` | `LLMUnavailable`, `LLMResponseInvalid` (iç kullanım; Protocol dışına çıkmaz) |
| `app/core/ratelimit.py` | `SlidingWindowLimiter` — süreç içi, kullanıcı başına |

## 3. LLM sözleşmesi

`POST https://api.openai.com/v1/chat/completions`, `response_format:
{"type": "json_schema", ..., "strict": true}`. Zaman aşımı **15 sn**; 429/5xx'te
**tek** yeniden deneme (429'da `Retry-After`'a saygı); sonra fallback. `PREFER_IPV4_EGRESS`
istemciye geçirilir (ROADMAP "Ortam notu"nun Faz 3 için istediği şey).

**Bilinmeyen etiket sorunu şemada çözülüyor.** Strict mod serbest sözlüğe izin vermiyor
(`additionalProperties: false` zorunlu) — bu kısıt avantaja çevriliyor: `semantic_tags`
LLM tarafında **enum'lu** `{tag, weight}` dizisi olarak isteniyor ve enum, ontology
v2'nin 53 kanonik etiketi. Model ontology dışı etiket **üretemiyor**; `TECH_STACK
§6.4`'ün "bilinmeyen tag alias'a düşürülür" doğrulaması ölü yol haline geliyor (yine de
savunma olarak kalıyor, aşağıda). Aynı şekilde `contexts` context boyutunun 8 değeriyle,
`preferred/excluded_genres` genre boyutunun 30 değeriyle enum'lanır.
`reference/excluded_artists` serbest metin — kullanıcının kendi yazdığı adlar.

Enum listeleri koda gömülmez: `schema.py` bunları çalışma anında
`app/services/metadata/ontology.py`'nin yüklediği `music_ontology.v2.json`'dan kurar.
Ontology değişince şema kendiliğinden değişir; iki kopya ayrışamaz.

Sistem prompt'u İngilizce (girdi TR/EN olabilir, bu belirtilir): yalnızca kullanıcının
söylediğini çıkar, söylenmeyeni uydurma; ağırlıklar `[0,1]` ve "ne kadar merkezi"
anlamında; sanatçı adı ancak kullanıcı andıysa. Kullanıcı metni ayrı `user` mesajı
olarak gider.

## 4. `PromptIntent` (`app/schemas/intent.py`)

`TECH_STACK §6.4`'teki şema, üç kasıtlı sapmayla:

```python
class IntentSource(StrEnum):
    openai = "openai"
    fallback = "fallback"

class IntensityCurve(BaseModel):
    start: float = Field(ge=0, le=1)
    end: float = Field(ge=0, le=1)
    shape: IntensityShape   # flat | gradual_rise | gradual_fall | peak_middle | wave

class PromptIntent(BaseModel):
    semantic_tags: dict[str, float]        # kanonik etiket -> [0,1]
    intensity_curve: IntensityCurve
    discovery_ratio: float = Field(ge=0, le=1)
    familiarity_ratio: float = Field(ge=0, le=1)
    contexts: list[str]
    preferred_genres: list[str]
    excluded_genres: list[str]
    reference_artists: list[str]
    excluded_artists: list[str]
    playlist_length: int = Field(ge=10, le=50)
    source: IntentSource                   # sapma 1
```

**Sapmalar ve gerekçeleri:**

1. **`source` alanı eklendi.** Faz 4 ve metrikler LLM'li üretimle fallback'li üretimi
   ayırt etmeli; alan olmadan "LLM parse hata oranı" metriği (MVP §11) ölçülemez.
2. **`shape` serbest string değil enum.** Tüketicisi Faz 4'ün sıralaması; serbest
   string orada eşlenemezdi. Beş şekil: `flat`, `gradual_rise`, `gradual_fall`,
   `peak_middle`, `wave`.
3. **LLM tarafındaki şekil `PromptIntent` değil.** Strict mod sözlüğe izin vermediği
   için LLM `{tag, weight}` dizisi döndürür; `schema.py` diziyi sözlüğe çevirir
   (yinelenen etikette **en yüksek** ağırlık kazanır).

`playlist_length`: istekteki `GenerationCreate.playlist_length` varsayılandır; kullanıcı
prompt'ta açıkça sayı verdiyse ("40 şarkılık olsun") LLM'in çıkardığı değer kazanır,
her durumda `[10, 50]`'ye kıskaçlanır. Strict mod tüm alanları zorunlu kıldığı için
"opsiyonel" LLM tarafında `integer | null` birleşimiyle ifade edilir: kullanıcı sayı
vermediyse model `null` döndürür, `schema.py` istek değerine düşer.

`Generation` şemasına `parsed_intent: PromptIntent | None = None` eklenir; SQL repo
bunu `parsed_intent_json`'a yazar/okur, bellek içi repo nesneyle taşır.
`GenerationRepository.create` imzası değişmez (sınır tipi zaten `Generation`).

## 5. Doğrulama (savunma katmanı)

Enum'lar sayesinde normalde ölü yol; yine de `schema.py` dönüşümde uygular, çünkü
"model şemaya uydu" varsayımı dış sisteme ait ve 2D'nin dersi belli:

- Etiket kanonik listede değilse → `tag_aliases.v2.json` üzerinden eşle
  (`metadata/ontology.py` yeniden kullanılır); eşleşmezse **at ve logla** (sessiz
  `other` yok — ontology dosyasının kendi ilkesi).
- Ağırlıklar `[0,1]`'e kıskaçlanır; `start/end` aynı şekilde.
- `discovery_ratio`/`familiarity_ratio` kıskaçlanır; toplamları zorlanmaz
  (`TECH_STACK` da zorlamıyor).
- Sanatçı listeleri: boş dizeler atılır, öğe başına 100 karakter, liste başına 10 öğe.
- JSON parse edilemiyor ya da zorunlu alan eksikse → `LLMResponseInvalid` → fallback.

## 6. Deterministik fallback (`fallback.py`)

```python
PromptIntent(
    semantic_tags={},                      # nötr: prompt_similarity nötr skora düşer (MVP §8.6)
    intensity_curve=IntensityCurve(start=0.5, end=0.5, shape="flat"),
    discovery_ratio=0.3, familiarity_ratio=0.7,
    contexts=[], preferred_genres=[], excluded_genres=[],
    reference_artists=[], excluded_artists=[],
    playlist_length=<istekten>, source="fallback",
)
```

Fallback'e düşüren üç yol: sağlayıcı hatası/zaman aşımı (retry sonrası), şema ihlali,
**anahtar yokluğu**. `OPENAI_API_KEY` boşsa dependency `None` interpreter verir ve
endpoint doğrudan fallback üretir — anahtarsız `pnpm api:dev` çalışmaya devam eder
(Faz 1'den beri süren ilke).

## 7. Endpoint entegrasyonu

`POST /api/v1/generations` yeni akışı:

1. `SlidingWindowLimiter.check(user_id)` — kullanıcı başına **dk'da 5 üretim**, aşımda
   `429` + Türkçe mesaj. Süreç içi `deque` penceresi; yeniden başlatmada sıfırlanır,
   dev-mode ≤25 kullanıcı için yeterli maliyet sigortası. LLM çağrısından **önce**
   çalışır — korunması gereken maliyet o.
2. `interpreter.interpret(prompt, playlist_length=payload.playlist_length)` →
   `PromptIntent` (hata durumunda bile intent döner; endpoint'te LLM'e özgü except yok).
3. `generate_stub(...)` — değişmez; yalnızca uzunluk artık `intent.playlist_length`.
4. `generations.create(user.id, generation)` — `parsed_intent` dolu.

Durum makinesi değişmez: üretim senkron tamamlanıyor, `completed` dönülüyor. LLM ~1-2 sn
ekler; `DESIGN_NOTES §2.1` bütçesi (p50 ≤ 5 sn, LLM domine eder) tam bunu öngörmüştü.

## 8. Güvenlik ve maliyet (`TECH_STACK §6.5` karşılığı)

- Key yalnızca backend'de (`.env`, gitignore'da).
- LLM'e giden tek şey **kullanıcının kendi yazdığı prompt** — dinleme verisinden
  sanatçı/parça adı asla gitmez (Spotify ToS §IV.2.1.a, 2C'nin notu).
- Ham prompt loglanmaz; loglanan şey `user_id`, model, token sayıları, süre, `source`.
- Prompt injection duruşu: kullanıcı metni yalnızca `user` mesajı, çıktı strict şemayla
  kısıtlı — enjeksiyonun etki alanı "yanlış etiket seçtirmek"ten ibaret, o da zaten
  kullanıcının hakkı.
- Maliyet: iş başına ~$0.001-0.002 (gpt-4.1-mini, ~1.5-2k girdi / ~300 çıktı token).
  Rate limit tavanı: kullanıcı başına ≤ $0.6/saat teorik uçta.

## 9. Test stratejisi

| Katman | Kapsam |
|---|---|
| Unit — `schema.py` | Ontology'den şema üretimi (53 etiket enum'da, `strict` uyumlu); dizi→sözlük dönüşümü; yinelenen etikette maks ağırlık; alias düşüşü ve at-logla yolu; kıskaçlar |
| Unit — `openai.py` | `MockTransport`: doğru uç/gövde/`response_format`; 429'da tek retry (`Retry-After`); zaman aşımı → fallback; bozuk JSON → fallback; `usage` loglanıyor |
| Unit — `fallback.py` | Alan değerleri, `playlist_length` geçişi |
| Unit — `ratelimit.py` | Pencere kayması, kullanıcı izolasyonu, sınır durumları |
| API | Intent `parsed_intent_json`'a yazılıyor (bellek içi + varsa SQL); anahtarsızken `source="fallback"`; 6. istek `429`; yanıtın `parsed_intent` alanı |
| **Golden (canlı)** | `OPENAI_LIVE=1` ile açılır, yoksa `skip`. 8 prompt (4 TR / 4 EN, `tests/golden_prompts.jsonl`): şema uyum oranı, ontology dışı etiket sayısı (enum sayesinde 0 beklenir), beklenen etiket alt kümeleri. `TECH_STACK §6.3` kriterlerinin ölçüm yeri |

2D'nin dersi gereği: `MockTransport` testleri OpenAI'nin sözleşmesini **kanıtlamaz**;
canlı doğrulama golden testtir ve implementasyon bittiğinde bir kez koşulması zorunludur.

## 10. Riskler ve açık noktalar

- **53 değerlik enum şemayı büyütür** (~girdi tokenına yansır). Ölçüldü sayılmaz;
  golden testte gerçek token sayısı loglanacak. Sorun olursa enum'u sistem prompt'una
  taşıyıp şemada `string` bırakmak mümkün ama doğrulama garantisi zayıflar — ancak
  ölçümle gerekçelenirse yapılır.
- **`gpt-4.1-mini`'nin TR performansı** golden sette ölçülecek; yetersizse
  `LLM_MODEL=gpt-5-mini` + `reasoning_effort` denemesi tek satır config + golden
  yeniden koşumu.
- **Rate limiter süreç içi** — çoklu süreçte kullanıcı başına N×5 olur. Dev-mode'da
  tek süreç; Faz 6'nın gerçek rate limiting'i bunu değiştirecek.
- **Config yorumu düzeltilecek:** `config.py` LLM bloğu "Faz 4" diyor, doğrusu Faz 3.
