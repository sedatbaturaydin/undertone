# Yeniden üretme seçenekleri — tasarım

**Tarih:** 2026-08-29
**Kapsam:** MVP §4.5 son maddesi, §6.6 "yeniden üretme seçenekleri", §10
`POST /generations/{id}/retry`, §11 "yeniden üretme oranı".

## 1. Problem

Sonuç ekranında bugün bir "yenile" düğmesi var ve **aynı promptu aynı ayarlarla**
yeniden koşuyor. MVP'nin istediği bu değil: kullanıcı aynı isteği *daha tanıdık,
daha keşif odaklı, daha enerjik ya da daha karanlık* biçimde isteyebilmeli.

## 2. Doğrudan tehdit: prompt ağırlığı bulgusu

Ölçülmüş bir gerçek var (bkz. hafıza `prompt-agirligi-bulgusu`): **farklı promptlar
örtüşen sanatçı kümeleri üretiyor.** Yani varyantı yalnızca isteme bir cümle
ekleyerek uygularsak, "daha karanlık" düğmesi büyük olasılıkla neredeyse aynı
listeyi döndürür. Kullanıcı 1 kredi öder, hiçbir şey değişmez.

Bu yüzden tasarımın merkezinde tek bir soru var: **varyantın gerçekten bir şey
değiştirdiğini ne garanti ediyor?**

## 3. İki eksen, iki farklı dürüstlük seviyesi

Dört seçenek tek tip değil. Ayrımı gizlemek, ölçülmemiş bir kalite iddiası olurdu.

### 3.1 Tanıdıklık ekseni — YAPISAL, deterministik

`daha tanıdık` ve `daha keşif odaklı` için motorda **gerçek kollar** var:

| kol | yer | varsayılan | tanıdık | keşif |
|---|---|---|---|---|
| `MAX_FAMILIAR_ARTISTS` | `llm_artists.py`, pass 1 istemi | 3 | 8 | 0 |
| `MAX_KNOWN_RATIO` | `llm_pipeline_v2.py`, kota merdiveni | 0.35 | 0.70 | 0.10 |

`MAX_KNOWN_RATIO` deterministik olarak uygulanıyor (merdivenin `max_known`
basamağı), yani bu eksende LLM'in itaatine güvenmiyoruz. Testle LLM olmadan
doğrulanabilir.

### 3.2 Ruh hâli ekseni — YALNIZCA istem, deterministik DEĞİL

`daha enerjik` ve `daha karanlık` için motorda ölçülebilir hiçbir şey yok:

- Spotify'ın `energy`/`tempo`/`valence` uçları **kapalı** (MVP §8.3, ayrıca
  `services/recommendation/sequencing.py:3`).
- Canlı yol `llm_v2` sanatçı etiketlerine **hiç bakmıyor** (`generations.py`
  içindeki dallanma notu); `describe.py`'nin ürettiği mood/energy etiketleri
  yalnızca skorlama yolunda yaşıyor ve o yol canlı değil.

Yani bu iki varyant **istem yönlendirmesinden ibaret** ve öyle olduğu belgelenmeli.
Deterministik bir tavanları yok, olduğunu iddia etmiyoruz. (İleride gerçek bir kol
istenirse yolu `artist_descriptions` tablosudur — ayrı iş.)

### 3.3 Her iki eksenin ortak garantisi: tekrar süzgeci

Varyant ne olursa olsun, yeniden üretim **kaynak listenin şarkılarını havuzdan
düşürüyor**. Bu, yalnızca yeniden üretimde elde olan ve LLM'in davranışından
bağımsız tek sert garanti: liste gözle görülür biçimde değişmek zorunda.

Süzgeç `_song_key` (yani `name_key`) üzerinden çalışıyor, `provider_id` üzerinden
değil — aksi hâlde "Night Shift" gidip "Night Shift - Live" geri gelirdi.

**Gevşeme kuralı** (bu dosyanın kota merdiveniyle aynı ilkesi): süzgeçten sonra
havuzda hedef sayıdan az parça kalırsa süzgeç **tamamen kalkar** ve
`tekrar_suzgeci_gevsedi=True` loglanır. Sessiz gevşeme, eski motorun
`source_cap_relaxed` hatasıydı; tekrarlanmıyor.

## 4. Uç

```
POST /api/v1/generations/{generation_id}/retry
body: {"variant": "familiar" | "discovery" | "energetic" | "darker"}
201 -> Generation (YENİ id)
```

- Kaynak üretim yoksa ya da başkasınınsa **404** (GET/DELETE ile aynı ilke: varlık
  sızdırılmaz).
- Prompt kaynaktan okunuyor; istemci prompt göndermiyor. Gönderebilseydi bu
  "yeniden üretme" değil, gizlenmiş bir yeni üretim olurdu.
- Liste uzunluğu kaynak listenin uzunluğu (10..50'ye kırpılır). Kaynağın playlist'i
  yoksa varsayılan 25.
- **1 kredi**, `POST /generations` ile birebir aynı kredi makinesi (LLM'den önce
  `spend`, başarıda `settle`, hatada `refund`).
- **Aynı** rate limiter sayacı: yeniden üretim de bir üretimdir, ayrı bir kova
  açmak dakikada 5 sınırını sessizce 10'a çıkarırdı.

## 5. Paylaşılan gövde (refactor)

`create_generation` bugün 250 satırlık tek bir handler: kredi bloğu, ucuz korumalar,
motor seçimi, hata çevirisi, `settle`/`refund`. Yeniden üretim bunların **hepsine**
ihtiyaç duyuyor.

Kopyalamak kabul edilemez — kredi mantığının iki kopyası, para hatalarının kaynağı
olurdu (bu spec'in kardeşi `2026-08-24-kredi-sistemi` turunda altı gerçek para
hatası incelemeden çıkmıştı). Gövde `_run_generation(...)` olarak çıkarılıyor ve
iki uç da onu çağırıyor. Fark yalnızca parametrede: `prompt`, `playlist_length`,
`steering`, `retry_of`.

## 6. `Steering` nesnesi

Yeni saf modül `app/services/generation/steering.py`:

```python
@dataclass(frozen=True)
class Steering:
    familiar_artists: int          # pass 1 istem tavanı
    max_known_ratio: float         # kota merdiveni tavanı
    directive: str                 # iki pass'e de giren yönlendirme
    excluded_songs: frozenset[str] # kaynak listenin şarkı anahtarları
```

`DEFAULT` **bugünkü sabitlerin birebir aynısı** (`3`, `0.35`, `""`, boş küme).
Normal üretim yolu böylece yapı gereği değişmiyor; regresyon riski sabitlerin
yerinden oynamasına değil, yalnızca yeni koda bağlı.

Protokol imzaları `steering: Steering = DEFAULT` keyword'ü ile genişliyor
(`ArtistPicker.pick`, `PlaylistCurator.curate`). Varsayılanlı olduğu için mevcut
çağıranlar ve sahte nesneler kırılmıyor.

`familiar_artists=0` için pass 1 isteminde ayrı cümle: "en fazla 0 tanesini
seçebilirsin" bozuk Türkçe ve modele bulanık geliyor; yerine "profilinde geçen
sanatçılardan HİÇBİRİNİ seçme".

## 7. Kalıcılık

MVP §11 "yeniden üretme oranı" metriğini istiyor; bu, yeniden üretimin **kayıtta**
ayırt edilebilir olmasını gerektiriyor. Migration **0013**:

- `generation_requests.retry_of_id` — `UUID NULL`, kendine FK,
  **`ON DELETE SET NULL`**. Kaynak silinince yeniden üretim ölmemeli: o da
  kullanıcının gerçek bir playlist'i. (`CASCADE` sessiz veri kaybı olurdu.)
- `generation_requests.retry_variant` — `VARCHAR(20) NULL` + CHECK.

İkisi de `NULL`: eski satırlar yeniden üretim değil ve öyle okunuyor.

API şemasına `retry_of: str | None` ve `retry_variant: str | None` ekleniyor;
arayüz "yeniden üretildi" rozetini buradan çiziyor.

## 8. Arayüz

Sonuç ekranındaki `yenile` düğmesi dört seçenekli bir sayfaya (`RegenerateSheet`)
dönüşüyor — `TrackFeedbackSheet` ile aynı desen, yeni bir etkileşim dili
öğretilmiyor.

Etiketler küçük harf arayüz sesiyle (bkz. hafıza `arayuz-karakter-kararlari`):

```
daha tanıdık        bildiğin sulara yakın
daha keşif odaklı   hiç duymadıkların
daha enerjik        temposu yüksek
daha karanlık       daha loş bir ton
```

Kredi maliyeti sayfada görünür: **"her seçenek 1 kredi"**. Bugünkü "yenile"
düğmesi bunu hiç söylemiyordu; dört seçenek ücretin görünmemesini daha da kötü
yapardı.

## 9. Canlı ölçüm (2026-08-29, ölçüm hesabı, 2 kredi)

Aynı kaynak üretim (`39eeeaf3`, prompt: "julian casablancas gibi hissediyorum…")
iki varyantla yeniden üretildi. Gerçek OpenAI + Spotify + dev Supabase.

| | keşif | tanıdık |
|---|---|---|
| tanıdık parça | 0 (%0) | 5 (%20) |
| **tanıdık sanatçı** | **1 (%4)** | **21 (%84)** |
| dışlanan tekrar | 6 | 11 |
| tekrar süzgeci gevşedi | hayır | hayır |
| kısa kaldı | 0 | 0 |
| kota gevşemesi | hiçbiri | hiçbiri |

**Sonuçlar:**

1. **Tanıdıklık ekseni gerçek ve iki yönlü.** %4'e karşı %84 tanıdık sanatçı oranı,
   aynı prompt ve aynı profille. Kollar çalışıyor.
2. **Tekrar garantisi tuttu:** keşif turunda kaynak listeyle **0 ortak parça**
   (25/25 yeni), süzgeç hiç gevşemeden.
3. **§2'deki tehdit doğrulandı:** 25 parçalık keşif listesinde kaynakla **5 ortak
   sanatçı** vardı. Yani yalnızca istem yönlendirmesine güvenilseydi liste
   büyük ölçüde tekrar ederdi — parça düzeyindeki deterministik süzgeç
   süs değil, özelliğin işe yaramasının sebebi.
4. Süre 14,8 sn (medyan üretim 9,7 sn; havuz bu turda daha büyük kuruldu).

## 10. Kapsam dışı (bilinçli)

- **Enerjik/karanlık için deterministik tavan.** Ölçüm verisi yok (§3.2).
- **Yeniden üretimi kaynağa bağlı gösterme** (arşivde ağaç görünümü). Rozet var,
  ağaç yok — MVP istemiyor.
- **Ücretsiz yeniden üretim.** Maliyet gerçek (aynı iki LLM çağrısı); bedava
  yapmak kredi tavanını delerdi.
