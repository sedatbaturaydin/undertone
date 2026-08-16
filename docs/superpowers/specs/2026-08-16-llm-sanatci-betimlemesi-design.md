# LLM Sanatçı Betimlemesi — Tasarım

## 1. Problem

Öneri motoru V2 (Aşama 1-6) tamamlandıktan sonra canlı koşumda ölçüldü: **motor artık altındaki veriden daha iyi.**

Ölçüm (2026-08-16; cache'te 22.354 sanatçı, dağılım 20.000'lik örneklemde):

| Bulgu | Değer |
|---|---|
| Farklı sanatçı vektörü | 1.082 (vektör başına ~18 sanatçı) |
| Hiç etiketi olmayan sanatçı | 4.574 (%23) |
| En kalabalık vektör | `['energetic','pop','uplifting']` — 2.104 sanatçı |

Somut vaka: kullanıcı "clairo sis hissiyatlı şarkılar" istedi. Motorun beklediği komşuları (Snail Mail, Slow Pulp, boygenius) getirememesinin sebebi sıralama değil, **ayırt edememe**:

```
Snail Mail    ['indie_rock', 'driving', 'melancholic']
Slow Pulp     ['indie_rock', 'driving', 'melancholic']
boygenius     ['indie_rock', 'driving', 'melancholic']
Greenskeepers ['indie_rock', 'driving', 'melancholic']   ← alakasız bulunan
Delta Sleep   ['indie_rock', 'driving', 'melancholic']   ← alakasız bulunan
```

Bu beş sanatçı motor için **aynı nokta**. Listede skorları da harfi harfine eşit çıktı (0.3994).

Kök sebep `genre_priors.v1.json`: `"indie_rock": {"driving": 0.5, "melancholic": 0.3}`. Mood etiketleri sanatçıdan değil türden türetiliyor; tek Wikidata genre'ı "indie rock" olan her sanatçı aynı vektörü alıyor.

Prior tablosu kötü bir karar değildi — dosyanın kendi gerekçesinde yazdığı gibi AcousticBrainz 2022'de veri toplamayı durdurdu, Last.fm/MusicBrainz etiketleri ticari kullanıma kapalı. O boşluğu küratörlü bir tahminle doldurdu. Şimdi tavanına vurduğu ölçüldü.

## 2. Çözüm

Sanatçıya özgü mood/energy etiketlerini LLM'den al. Wikidata'nın doğrulanabilir genre verisi korunur; yerini alan şey yalnızca **türden türetilmiş tahmin**.

```
Wikidata P136 → gözlenmiş genre etiketleri     (değişmiyor)
genre_priors  → türetilmiş mood/energy         (LLM varsa DÜŞER)
LLM           → sanatçıya özgü mood/energy     (YENİ)
```

## 3. Kapsam: kimi betimliyoruz

Hedefli toplu doldurma. Bir sanatçı şu koşulu sağlıyorsa aday:

```
etiketi yok  VEYA  ayırt edici etiket sayısı < min_distinct_tags (3)
```

**"Ayırt edici etiket"** = `source != derived` olan etiketler. Türetilmiş etiketler tanım gereği tüm türdaşlarda aynı olduğundan çözünürlüğe katkı vermez; sayıma girmeleri Snail Mail'i (1 gözlenmiş + 2 türetilmiş) zengin göstermiş olurdu.

Eşiğin gerekçesi ölçümden: Snail Mail'in 1 ayırt edici etiketi var, Clairo'nun 6. Eşik `< 3` ikisini doğru tarafa ayırıyor.

**Ölçülen dağılım (22.354 sanatçı) ve dürüst sonuç:**

| Ayırt edici etiket | 0 | 1 | 2 | 3 | 4 | 5+ |
|---|---|---|---|---|---|---|
| Sanatçı | 5.118 | 13.087 | 2.526 | 974 | 397 | 252 |

Eşik `< 3` **20.731 sanatçıyı (%92,7)** hedefliyor. Yani "hedefli doldurma" pratikte tam doldurmaya yakınsıyor — ve bu bir tasarım hatası değil, verinin kendisi hakkındaki bulgu: cache neredeyse baştan sona düşük çözünürlüklü. Snail Mail'in şekli (1 gözlenmiş + 2 türetilmiş) istisna değil, **tipik durum**.

Daha dar bir eşik kurtarmıyor: `< 2` yine 18.205 sanatçı (%81,4); yalnızca etiketsizleri almak (`< 1`, 5.118 sanatçı) ise Snail Mail'i dışarıda bırakır ki bu işin varlık sebebini ortadan kaldırır.

Kapsamı daraltmak yerine **hızı** sınırlıyoruz: günlük tavan (§8) doldurmayı ~11 güne yayar. Bu hem maliyeti öngörülebilir kılar hem ilk günlerde sonucu görüp durma imkânı verir.

Zaten denenmiş sanatçılar (`llm_attempted_at` dolu) tekrar denenmez — sonuç olumlu da olsa olumsuz da.

**Kapsam dışı:** kullanıcı isteği anında (JIT) betimleme. Toplu doldurma havuz kalitesini ilk üretimden itibaren düzeltir; JIT ilk üretimleri yavaşlatır ve bir sanatçı aday olana kadar zayıf bırakır.

## 4. Uydurmaya karşı koruma

Hedef kitle tam olarak niş sanatçılar — modelin tanımama ihtimalinin en yüksek olduğu küme. Bilmediği bir grup için emin bir tonla mood üretmesi, "sinyal yok"u "kendinden emin yanlış sinyal"e çevirir; bu şu ankinden **kötüdür**.

Şema modelden sanatçı başına iki zorunlu alan ister:

- `familiarity`: `high | medium | low | unknown`
- `rationale`: tek cümle, neden o etiketler (denetlenebilirlik; loglanır ve saklanır)

Karar tablosu:

| familiarity | Etiket yazılır mı | confidence çarpanı | Tekrar denenir mi |
|---|---|---|---|
| `high` | Evet | 1.0 | Hayır |
| `medium` | Evet | 0.7 | Hayır |
| `low` | **Hayır** | — | Hayır (negatif cache) |
| `unknown` | **Hayır** | — | Hayır (negatif cache) |

Sistem prompt'u modele açıkça söyler: emin değilsen `low`/`unknown` de; tahmin yürütme, bilmemek geçerli bir cevaptır.

## 5. Öncelik kuralı

Bir sanatçı için LLM etiketi yazıldığında:

1. **Wikidata gözlenmiş genre etiketleri aynen kalır** (`source=wikidata`). Doğrulanabilir gerçek tahminle değiştirilmez.
2. **O sanatçının türetilmiş mood/energy etiketleri tamamen düşer** (`source=derived`). Prior "indie rock ise muhtemelen driving" der; LLM "Snail Mail fısıltılı ve içe dönüktür" der. İkincisi sanatçıya özgü.
3. **LLM etiketleri `source=llm` olarak eklenir**, ağırlıkları familiarity çarpanıyla ölçeklenir.

LLM yalnızca **mood ve energy** boyutlarında etiket üretebilir. Genre ve context boyutları şemadan dışlanır: genre'da Wikidata daha iyi bir kaynak, context (workout/study gibi) sanatçı düzeyinde anlamsız.

## 6. Veri modeli

`TagSource` enum'una `llm` eklenir.

`artist_metadata` tablosuna üç kolon (**migration 0008**):

| Kolon | Tip | Amaç |
|---|---|---|
| `llm_descriptors_json` | JSONB, null | Modelin ham çıktısı: seçtiği etiketler, ağırlıklar, `rationale`. Ontoloji büyüdüğünde LLM'e tekrar çıkmadan yeniden eşleyebilmek için — `raw_genres_json`'ın kurduğu deseni izler. |
| `llm_familiarity` | TEXT, null | `high/medium/low/unknown`. Teşhis ve ileride eşik değiştirilirse yeniden değerlendirme. |
| `llm_attempted_at` | TIMESTAMPTZ, null | Negatif cache. Dolu = denendi, tekrar deneme. |

`mapping_version` mevcut anlamını korur (genre→ontology tablosunun sürümü). LLM çıktısı zaten ontoloji enum'uyla sınırlı olduğundan ayrı bir sürüm alanına gerek yok; ontoloji değişirse `llm_descriptors_json`'dan yeniden eşleme yapılır.

## 7. Mimari

Üç parça, mevcut desenlerin kardeşleri:

### 7.1 `metadata/describe.py` — saf katman

Ağ yok, DB yok, deterministik. `llm/schema.py`'nin birebir kardeşi.

- `describe_json_schema() -> dict` — strict JSON şeması; `tag` enum'ları **çalışma anında ontolojiden** kurulur (mood + energy boyutları), iki kopya ayrışamaz.
- `SYSTEM_PROMPT` — betimleme kuralları + bilmeme talimatı.
- `to_artist_tags(raw: dict, *, familiarity_weights: dict) -> ArtistDescription | None` — yanıtı doğrular, familiarity eşiğini uygular, `Tag` listesi üretir. Eşik altındaysa `None`.
- `merge_tags(existing: list[Tag], llm_tags: list[Tag]) -> list[Tag]` — §5'teki öncelik kuralı. Saf ve tek başına test edilebilir; kuralın yaşadığı tek yer.
- `is_low_resolution(tags: list[Tag], *, min_distinct: int) -> bool` — §3'teki hedef seçimi.

### 7.2 `llm/openai.py` — `OpenAIArtistDescriber`

`OpenAIPromptInterpreter` ile aynı sınıfta yaşayan kardeş istemci: aynı `_client()` kurulumu (timeout, IPv4 tercihi, test transport'u), aynı tek-retry deseni, aynı loglama ilkesi (kullanıcı metni loglanmaz; model, token, süre, sonuç loglanır).

Fark: `interpret` tek prompt alır, `describe` **sanatçı listesi** alır ve liste döner.

```python
async def describe(self, artists: list[ArtistRef]) -> list[ArtistDescription]
```

Hata durumunda istisna fırlatmaz; boş liste döner ve loglar. Zenginleştirme hattının mevcut ilkesi: kaynak hatası turu düşürmez.

### 7.3 İşçi entegrasyonu

`worker.py`'deki `idle_hook` bugün tek slot (süpürme). **Zincire çevrilir:** önce süpürme, o iş bulamazsa betimleyici. İlk iş bulan `True` döner ve tur biter.

```python
async def idle_tick() -> bool:
    if await sweep_tick():
        return True
    return await describe_tick()
```

Ayrı bir asyncio görevi açılmaz — mevcut tur döngüsü kullanılır (süpürmenin kurduğu gerekçenin aynısı).

`describe_tick` bir turda: hedef sanatçıları seçer (limit = grup boyutu), LLM'e tek çağrı yapar, sonuçları `merge_tags` ile birleştirip kaydeder, `llm_attempted_at`'i **tüm** gruba yazar (eşik altında kalanlar dahil — negatif cache).

## 8. Maliyet kontrolü

**Gruplama:** tek çağrıda `llm_describe_batch_size` (varsayılan 20) sanatçı. Token maliyetinin büyük kısmı sistem prompt'unda; gruplayınca sanatçı başına maliyet ~5 kat düşer.

**Tahmin:** hedef küme 20.731 sanatçı (§3'te ölçüldü), 20'lik gruplarla ~1.040 çağrı, gpt-4.1-mini ile **~$2-3**, tek seferlik. Sonrası yalnızca yeni sanatçılar için artımlı.

Günlük tavan 2.000 ile doldurma ~11 güne yayılır. İlk günün sonucu §10'daki ölçütle bakılıp devam/durdurma kararı verilebilir.

**Ayarlar** (`.env`):

| Ayar | Varsayılan | Amaç |
|---|---|---|
| `LLM_DESCRIBE_ENABLED` | `false` | Ana kapatma. Süpürme deseniyle aynı: varsayılan kapalı, bilinçli açılır. |
| `LLM_DESCRIBE_BATCH_SIZE` | `20` | Çağrı başına sanatçı |
| `LLM_DESCRIBE_DAILY_LIMIT` | `2000` | Günlük sanatçı tavanı; kaçak maliyete karşı sert sınır |
| `LLM_DESCRIBE_MIN_DISTINCT_TAGS` | `3` | §3'teki eşik |

Günlük sayaç `wikidata_sweep_state` deseniyle aynı: tek satırlık durum tablosu yerine `llm_attempted_at` üzerinden sayılır (`WHERE llm_attempted_at >= current_date`) — yeni tablo gerekmez.

`LLM_DESCRIBE_ENABLED` kapalıysa ya da `OPENAI_API_KEY` yoksa betimleyici kurulmaz ve `idle_hook` bugünkü davranışını sürdürür.

## 9. Test

**Saf katman (ağsız):**
- Şema enum'ları ontolojiden geliyor; yalnızca mood+energy boyutları var, genre/context yok.
- Strict mod uyumu (her nesnede `properties == required`) — `llm/schema.py`'nin mevcut testinin kardeşi.
- Familiarity eşiği: `high`/`medium` yazar, `low`/`unknown` `None` döner.
- `merge_tags`: wikidata etiketleri korunur, derived düşer, llm eklenir. Aynı etiket hem wikidata hem llm'de ise wikidata kazanır (gözlem tahmini yener).
- `is_low_resolution`: Snail Mail şekli (1 gözlenmiş + 2 türetilmiş) → `True`; Clairo şekli (6 gözlenmiş) → `False`.

**Sağlayıcı:** sahte `httpx` transport'u ile; 429 retry, zaman aşımı, bozuk JSON → boş liste + log.

**İşçi:** `idle_hook` zinciri — süpürme iş bulursa betimleyici çağrılmaz; bulmazsa çağrılır.

**Canlı golden probu** (`LLM_DESCRIBE_LIVE=1`, varsayılan atlanır): Snail Mail, Slow Pulp, Greenskeepers, Delta Sleep, Clairo gerçek modele betimletilir. İddia — **bu beş sanatçının vektörleri artık birbirinden ayrışıyor**, özellikle Snail Mail ile Greenskeepers arasındaki kosinüs 1.0 değil. Bu özelliğin varlık sebebi tam olarak budur; ölçülmeden "çalışıyor" denemez.

## 10. Başarı ölçütü

Doldurma koşusundan sonra, aynı 20 bin sanatçılık cache üzerinde:

- **Farklı vektör sayısı 1.082'den belirgin biçimde artmalı** (hedef: en az 3 katı).
- Snail Mail ile Greenskeepers'ın kosinüsü < 1.0 olmalı.
- Etiketsiz sanatçı oranı düşmeli (4.574'ün bir kısmı `high`/`medium` betimleme alacak).

Ölçüm scripti doldurma sonrası bir kez koşulur ve sonucu ROADMAP'e yazılır.

## 11. Kapsam dışı

- **JIT betimleme** (üretim anında) — §3'te gerekçelendirildi.
- **Genre'ın LLM'den alınması** — Wikidata daha iyi kaynak (§5).
- **Parça düzeyi betimleme** — bu spec sanatçı düzeyinde. Parça düzeyi semantik veri hâlâ açık (V2 spec §7) ve coverage/novelty'nin ince kademelerini o bekliyor.
- **`genre_priors.v1.json`'ın kaldırılması** — LLM betimlemesi olmayan sanatçılarda prior tek mood kaynağı olarak kalır. Doldurma sonrası kapsama ölçülüp yeniden değerlendirilir.
