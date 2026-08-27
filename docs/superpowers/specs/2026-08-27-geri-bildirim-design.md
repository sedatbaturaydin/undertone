# Geri Bildirim — Tasarım

Tarih: 2026-08-27
Durum: onaylanmış (kapsam ve satır arayüzü sohbette seçildi, tasarım onaylandı)
Kapsam: `docs/MVP.md` §4.5 ve §12 — **karşılanmayan tek kabul kriteri**

---

## 1. Problem

`docs/MVP.md §12`'nin on bir kabul kriterinden onu karşılanıyor. Karşılanmayan tek
madde:

> Kullanıcı playlist ve parça bazında geri bildirim verebiliyorsa

Bugün hiçbir katmanda yok: `user_feedback` tablosu 0001–0011 migration'larının
hiçbirinde geçmiyor, `playlists.py` yalnızca GET ve Spotify export'u sunuyor,
sonuç ekranında hiçbir geri bildirim tutamağı yok.

MVP §4.5 üç yetenek istiyor:

1. Playlisti beğenip beğenmediğini belirtmek
2. Tek tek şarkılar için beğendim / beğenmedim / **bu sanatçıdan daha az öner**
3. Aynı promptu farklı biçimde yeniden üretmek → *bu spec'in kapsamı dışında*

## 2. Kapsam kararı (kullanıcı, 2026-08-27)

**Kaydet + sanatçı düzeyinde etkile.** Yani:

| Geri bildirim | Kaydediliyor | Sonraki üretimleri etkiliyor |
|---|---|---|
| Playlist beğendim / beğenmedim | ✔ | ✘ |
| Parça beğendim / beğenmedim | ✔ | ✘ (veri birikiyor, backlog) |
| Bu sanatçıdan daha az öner | ✔ | **✔** — pass 1 sanatçı seçiminden düşüyor |

Gerekçe: hiçbir şey yapmadığı belli olan bir düğme MVP'nin en klasik ölü özelliği.
"Bu sanatçıdan daha az öner" V2 hattında ucuz — istem bloğuna bir bölüm, hatta bir
süzgeç. Parça düzeyi etki ise ölçülmemiş bir kalite iddiası olurdu: veri birikmeden
"beğenilmeyen parçayı havuzdan düş" kuralının listeyi iyileştirdiğini kimse
gösteremez. §10'da backlog maddesi olarak duruyor.

---

## 3. Veri modeli

### 3.1 Şema — migration 0012

MVP §9'daki `user_feedback` tablosu, bir ek kolonla (`artist_key`, §3.3):

```
user_feedback
  id                uuid        pk
  user_id           uuid  NOT NULL  fk users(id)                    ON DELETE CASCADE
  playlist_id       uuid  NOT NULL  fk generated_playlists(id)      ON DELETE CASCADE
  playlist_item_id  uuid  NULL      fk generated_playlist_items(id) ON DELETE CASCADE
  feedback_type     text  NOT NULL  CHECK IN ('up', 'down', 'less_artist')
  artist_key        text  NULL
  artist_name       text  NULL
  created_at        timestamptz NOT NULL default now()
```

`playlist_item_id IS NULL` **playlist düzeyi** demek. Ayrı tablo değil çünkü iki
düzey aynı soruyu soruyor ve arayüz ikisini tek istekte okuyor; ayırmak her okumada
bir UNION ya da iki sorgu getirirdi.

`playlist_id` parça satırlarında da dolu (item'dan türetilebilir olmasına rağmen):
sahiplik kontrolü ve "bu listenin bütün geri bildirimi" sorgusu tek indeksten
dönüyor, item tablosuna join gerekmiyor.

`status` gibi burada da native enum yerine **TEXT + CHECK** — projenin mevcut
kuralı (`app/models/generation.py` başlığı): CHECK değiştirmek düz bir işlem,
`ALTER TYPE` transaction içinde kısıtlı.

### 3.2 Tekillik: hedef başına tek satır

İki **kısmi** tekil indeks:

```sql
CREATE UNIQUE INDEX uq_feedback_playlist ON user_feedback (user_id, playlist_id)
  WHERE playlist_item_id IS NULL;
CREATE UNIQUE INDEX uq_feedback_item ON user_feedback (user_id, playlist_item_id)
  WHERE playlist_item_id IS NOT NULL;
```

Kısmi olmak zorundalar: NULL'lar tekil indekste birbirine eşit sayılmaz, yani
`(user_id, playlist_id, playlist_item_id)` üzerinde düz bir tekil indeks playlist
düzeyinde aynı kullanıcıya sınırsız satır yazdırırdı.

**Bu tablo append-only DEĞİL** — `credit_ledger`'ın aksine. Orada defter otoriteydi
ve her satır para hareketiydi; burada saklanan şey "kullanıcı şu an ne düşünüyor".
Arayüzün okuduğu da bu: verdiği geri bildirimi satırda görmesi gerekiyor. Fikir
değişikliğinin tarihçesini tutmak, bugün hiçbir tüketicisi olmayan bir veri için
her okumaya "en son satırı bul" karmaşıklığı eklerdi.

Yazma davranışı:

- Bir değer → upsert (`ON CONFLICT ... DO UPDATE`, `created_at` tazeleniyor).
- `value: null` → satır siliniyor.

**Toggle istemcide.** PUT saf "bu değere ayarla" anlamında kalıyor: aynı değeri iki
kez yazmak aynı sonucu veriyor (idempotent). Seçili düğmeye tekrar dokunmak
`null` göndermek demek — kararı istemci veriyor, çünkü o an ekranda hangi değerin
seçili olduğunu zaten biliyor. Sunucuda toggle yapmak PUT'u idempotent olmaktan
çıkarır ve ağ tekrarında (aynı isteğin iki kez ulaşması) geri bildirimi sessizce
silerdi.

### 3.3 `artist_key` neden var

"Bu sanatçıdan daha az öner", parçaya değil **sanatçıya** ait bir istek. Motor her
üretimde "bu kullanıcının kaçındığı sanatçılar" listesini okuyacak; bu liste
`user_feedback → generated_playlist_items` join'i ve okuma anında ad normalizasyonu
gerektirseydi, üretim yolunun sıcak kısmına gereksiz iş binerdi.

Bu yüzden `less_artist` satırı yazılırken item'ın `artist_name`'i
`app.services.catalog.matching.normalize()` ile normalize edilip `artist_key`'e
yazılıyor (aksan, büyük/küçük harf, noktalama atılıyor; Türkçe harf çevirisi dahil).
İki kolon, iki iş: `artist_key` tekilleştirme ve eşleştirme (aynı sanatçının iki
farklı yazımı tek satıra iniyor, okuma anında normalizasyon gerekmiyor),
`artist_name` istem bloğuna yazılacak **gösterim adı** — `boards of canada` değil
`Boards of Canada`.

```sql
SELECT DISTINCT ON (artist_key) artist_key, artist_name, created_at
FROM user_feedback
WHERE user_id = :user AND feedback_type = 'less_artist'
ORDER BY artist_key, created_at DESC
```

Gösterim adı ilk tasarımda `generated_playlist_items`'a join'lenerek okunuyordu.
SQL testi bunun **iki implementasyonu ayrıştırdığını** yakaladı: bellek içi repo
(item tablosu yok) yazılan değeri döndürüyor, SQL join'den okuyordu; ikisi
çeliştiğinde davranış eşitliği testi bir şey kanıtlamaz olurdu. Adı satıra
yazmak hem bu ayrışmayı hem de üretim yolundaki join'i kaldırdı.

`normalize()` seçildi, `name_key()` değil: ikincisi `artist|track` çifti üretiyor,
burada parça alakasız.

`(user_id, artist_key)` üzerinde tekillik **yok**: aynı sanatçının iki parçası aynı
listede işaretlenirse iki satır oluşur ve bu doğru — işaret parçaya iliştirilmiş,
kullanıcı birini geri alabilmeli. Tekrar `DISTINCT` ile okuma anında düşüyor.

### 3.4 Bütünlük CHECK'leri

```sql
CHECK (feedback_type <> 'less_artist'
       OR (playlist_item_id IS NOT NULL AND artist_key IS NOT NULL AND artist_name IS NOT NULL))
CHECK (feedback_type = 'less_artist' OR (artist_key IS NULL AND artist_name IS NULL))
```

Birincisi playlist düzeyinde `less_artist` yazılmasını imkânsız kılıyor (endpoint
de reddediyor, ama şema tek savunma hattına bırakılmıyor). İkincisi `up`/`down`
satırlarında bayat bir sanatçı kalmasını engelliyor — `less_artist`'ten `down`'a
geçen bir upsert iki kolonu da temizlemek zorunda.

### 3.5 Üç seçenek tek eksende

Menüde üç seçenek birbirini dışlıyor (bir parçada ya beğeni ya sanatçı işareti
var), tablo da öyle. Alternatif — beğeni ve sanatçı işaretini bağımsız iki eksen
yapmak — yazma yolunu çatallaştırır ve arayüzde "hem beğenmedim hem daha az öner"
gibi kullanıcının hiç sormadığı bir durum üretirdi. YAGNI.

---

## 4. API

### 4.1 Uçlar

```text
GET /api/v1/playlists/{playlist_id}/feedback
PUT /api/v1/playlists/{playlist_id}/feedback
    body: {"value": "up" | "down" | null}
PUT /api/v1/playlists/{playlist_id}/items/{position}/feedback
    body: {"value": "up" | "down" | "less_artist" | null}
```

Üçü de aynı gövdeyi döndürüyor:

```json
{
  "playlist": "up",
  "items": { "3": "down", "7": "less_artist" }
}
```

`items` anahtarları **position** (JSON nesne anahtarı olduğu için string). PUT'un
tam durumu döndürmesi bilinçli: istemci yazdıktan sonra ikinci bir GET atmıyor,
optimistik güncellemenin doğrulaması aynı yanıttan geliyor.

### 4.2 MVP §10'dan iki sapma

MVP §10 şunu yazıyor:

```text
POST /api/v1/playlists/{playlist_id}/feedback
POST /api/v1/playlists/{playlist_id}/tracks/{track_id}/feedback
```

**POST değil PUT.** Geri bildirim bir olay değil, bir durum: aynı isteği iki kez
göndermek ikinci bir kayıt üretmemeli. PUT idempotent ve `value: null` ile geri
alınabiliyor; POST'la kaldırma için ayrı bir DELETE ucu gerekirdi.

**`tracks/{track_id}` değil `items/{position}`.** `track_id` iki şeyi kastediyor
olabilir ve ikisi de sorunlu: `provider_track_id` **null olabiliyor** (katalogda
eşleşmemiş parçalar) ve Spotify kimliği ima ediyor; item UUID'si ise API
şemasında hiç açık değil — açmak `Playlist` şemasını, `_to_playlist` eşleyicisini
ve geçmiş listesinin okuma yolunu değiştirmek demekti. `position` zaten yanıtta
var ve `uq_playlist_position` ile kararlı; üretimden sonra item sırası hiç
değişmiyor (`save_resolutions` yalnızca `provider_track_id` yazıyor).

Yani **`Playlist` şeması ve okuma yolu bu işte hiç değişmiyor** — geçmiş
ekranındaki liste sorgusuna N+1 riski girmiyor.

### 4.3 Uç davranışları

| Durum | Yanıt |
|---|---|
| Playlist başkasınınki ya da yok | 404 `Playlist bulunamadı` (403 varlığı sızdırır — mevcut desen) |
| `position` o listede yok | 404 |
| Geçersiz `value` | 422 (pydantic `Literal`) |
| Playlist düzeyinde `less_artist` | 422 |
| Başarılı yazma / silme | 200 + tam durum |

Kredi **gerektirmiyor**: geri bildirim LLM çağırmıyor, maliyeti yok ve ücretlendirmek
kullanıcıyı susturur. Ayrı rate limit de yok — yazma ucuz ve tekil indeks başına
satır sayısı zaten sabit.

`DELETE /api/v1/me` için ek iş yok: `user_id` FK'si CASCADE.

---

## 5. Motora bağlanma

### 5.1 Nereye giriyor

`TasteProfile`'a yeni alan:

```python
avoided_artists: list[str] = field(default_factory=list)   # gösterim adları
```

`generations.py` üretim yolunda `build_taste_profile(stored)` çağrısına repo'dan
okunan liste veriliyor (en yeniden eskiye, **üst sınır 50**).

Neden `TasteProfile` içinde ve `run_llm_pipeline_v2`'ye ayrı parametre değil:
`ArtistPicker` protokolü `pick(prompt, profile, count)` imzasına sahip ve protokole
dokunmak hem gerçek istemciyi hem testlerdeki sahteleri kırardı. Profil zaten
"kullanıcı hakkında bildiğimiz şey"in taşıyıcısı; kaçınılan sanatçı da o. Hat da
aynı nesneden okuyor, ikinci bir yol açılmıyor.

Dosyanın başlığındaki "saf: ağ yok, DB yok" ilkesi korunuyor — veriyi çağıran
okuyor, `taste_profile.py` yalnızca biçimlendiriyor.

### 5.2 İki katman

**İstem katmanı.** `as_prompt_block()` yeni bir bölüm yazıyor:

```text
KAÇINILACAK SANATÇILAR (kullanıcı bunlardan daha az istedi)
- ...
```

ve pass 1'in sistem istemi bu bölümü seçim dışı bırakmakla yükümlü kılınıyor.
Liste boşsa bölüm hiç basılmıyor (boş başlık token israfı ve modele gürültü).

**Sunucu katmanı.** `llm_pipeline_v2`, pass 1 çıktısını `normalize()` ile
karşılaştırıp kaçınılan adları **düşürüyor**, düşen ad varsa `logger.info` ile
yazıyor.

İkinci katman şart: modelin itaatine güvenmek, dosyanın kendi ilkesine aykırı —
"deterministik kurallar öneri algoritması değil, kalite kontrolü". Ve süzmenin
sessiz olmaması eski motorun `source_cap_relaxed` dersinin gereği: kısıt gevşer ya
da devreye girerse görünür olmalı.

### 5.3 Açlık durumu

Süzme sonrası sanatçı sayısı 12'nin altına düşerse `logger.warning` ve tur **yine
de koşuyor**. 12, `MAX_PER_ARTIST = 2` altında 25 parçalık liste için gereken
alt sınır (`llm_artists.py`'nin kendi hesabı: en az 13 tekil sanatçı, 24 seçim iki
kat pay). Turu düşürmek daha kötü olurdu: kullanıcı krediyi harcadı ve "çok fazla
sanatçıyı reddettin" ona anlamlı bir hata değil.

Pass 1'in tamamı süzülürse mevcut `PlaylistGenerationFailed("pass 1 hiç sanatçı
döndürmedi")` yolu zaten devrede.

---

## 6. Mobil arayüz

### 6.1 Parça satırı

Seçilen düzen (sohbette önizlemeyle onaylandı): sürenin sağında `⋯`, dokununca
sayfa altı menü.

```text
  [■]  Ojos del Salado          3:58  ⋯
       Sacred Tapestry
```

`TrackRow` iki opsiyonel prop alıyor: `feedback` ve `onMenu`. `onMenu` verilmezse
satır bugünkü hâliyle kalıyor — bileşen geçmiş/diğer ekranlarda değişmiyor.
Geri bildirim varsa satırda küçük bir işaret (`♥` / `✕` / `↓`): verdiği şeyi
görmeden kullanıcı ne verdiğini hatırlamak zorunda kalır.

`⋯` seçildi, satır içi iki ikon değil: 25 satırlık listede 50 ikon görsel gürültü
yaratıyor ve "bu sanatçıdan daha az" için yer bırakmıyor. Üstteki playlist menüsü
de `⋯` — aynı dil.

`TrackFeedbackSheet` (Modal): Beğendim / Beğenmedim / Bu sanatçıdan daha az öner /
*(geri bildirim varsa)* Geri bildirimi kaldır / Vazgeç.

### 6.2 Playlist düzeyi

Aksiyon düğmelerinin altında bir satır: **"Bu liste nasıldı?"** + iki seçim düğmesi,
seçili olan vurgulu. İkinci dokunuş seçimi kaldırıyor (toggle).

### 6.3 Önbellek

Ayrı sorgu anahtarı: `userKey(userId, 'playlist-feedback', playlistId)`.

Üretim önbelleğinin (`userKey(userId, 'generation', id)`) içindeki iç içe playlist
nesnesini yamalamak yerine ayrı anahtar seçildi: optimistik güncelleme küçük ve düz
bir nesnede çok daha basit, ve `Playlist` şeması (§4.2) hiç değişmediği için başka
seçenek de yok. `userKey` sarmalayıcısı kullanıcılar arası önbellek sızıntısı
düzeltmesinin deseni — yeni anahtar da ona uyuyor.

Mutation `onMutate`'te önbelleği yazıyor, hata olursa geri alıyor, başarıda PUT'un
döndürdüğü tam durumu koyuyor.

### 6.4 İstemci

`lib/api.ts`: `getPlaylistFeedback`, `setPlaylistFeedback`, `setTrackFeedback`.
`lib/types.ts`: `PlaylistFeedback` ve `FeedbackValue` tipleri.

---

## 7. Dosya yapısı

**Yeni:**

```text
apps/api/migrations/versions/0012_user_feedback.py
apps/api/app/models/feedback.py
apps/api/app/schemas/feedback.py
apps/api/app/api/v1/feedback.py
apps/api/app/services/feedback/service.py
apps/api/tests/test_feedback_api.py
apps/api/tests/sql/test_feedback_repo.py
apps/mobile/src/components/TrackFeedbackSheet.tsx
```

**Değişen:**

```text
apps/api/app/repositories/protocols.py     FeedbackRepo protokolü
apps/api/app/repositories/sql.py           SqlFeedbackRepository
apps/api/app/repositories/memory.py        InMemoryFeedbackRepository
apps/api/app/api/dependencies.py           FeedbackRepoDep
apps/api/app/api/v1/router.py              yeni router
apps/api/app/api/v1/generations.py         kaçınılan sanatçıları profile geçir
apps/api/app/services/generation/taste_profile.py   avoided_artists alanı + bölüm
apps/api/app/services/generation/llm_artists.py     sistem isteminde kural
apps/api/app/services/generation/llm_pipeline_v2.py süzgeç + log
apps/mobile/src/components/ui/TrackRow.tsx  feedback + onMenu prop'ları
apps/mobile/src/app/result/[id].tsx         menü, playlist düzeyi, mutation'lar
apps/mobile/src/lib/api.ts, types.ts        üç çağrı + tipler
```

Endpoint'ler `playlists.py`'ye değil ayrı `feedback.py`'ye giriyor: o dosya Spotify
export'unun taşıyıcısı (transport sahteleme, token yönetimi, altı ayrı hata dalı) ve
geri bildirimin bunlarla hiçbir ilişkisi yok. Prefix yine `/playlists`.

---

## 8. Test stratejisi

Bu spec, kredi sisteminin süreç dersiyle yazılıyor: **bir testin yeşil olması,
koruduğu şey silindiğinde kırmızıya döndüğü gösterilmeden hiçbir şey kanıtlamıyor.**
Plandaki her test adımı mutasyonla doğrulanacak.

### 8.1 SQL entegrasyon (`tests/sql/test_feedback_repo.py`)

Artık gerçek Postgres var (`undertone_test`, bkz. `apps/api/.env.example`), yani bu
testler ilk günden koşuyor:

- Kısmi tekil indeksler gerçekten tek satır bırakıyor mu — aynı hedefe iki farklı
  değer yazınca satır sayısı 1, değer sonuncusu. **Mutasyon:** indeksi `WHERE`siz
  yapınca test kırmızı.
- Aynı değere tekrar yazınca satır siliniyor mu.
- `less_artist` → `down` geçişinde `artist_key` temizleniyor mu (CHECK'i tetikler).
- Playlist düzeyinde `less_artist` şema tarafından reddediliyor mu.
- `avoided_artists` yalnızca o kullanıcının satırlarını getiriyor mu; aynı sanatçının
  iki satırı tek ada iniyor mu; sınır uygulanıyor mu.
- Kullanıcı silinince satırlar CASCADE ile gidiyor mu.

### 8.2 Endpoint (`tests/test_feedback_api.py`)

Başkasının listesine 404; olmayan `position` 404; geçersiz `value` 422; playlist
düzeyinde `less_artist` 422; PUT'un döndürdüğü durum GET ile birebir aynı;
toggle kaldırma.

### 8.3 Repo davranış eşitliği

Bellek içi ve SQL repo aynı senaryoda aynı sonucu vermeli — `tests/test_repositories.py`
içindeki mevcut desen genişletiliyor. Bellek içi repo kısmi indeksleri taklit
etmezse endpoint testleri (bellek içi repo ile koşuyor) yanlış bir dünyayı
doğrulamış olur.

### 8.4 Motor

- Kaçınılan sanatçı pass 1 çıktısından düşüyor ve log basılıyor mu.
- İstem bloğunda bölüm var mı; liste boşken bölüm **yok** mu.
- 12 altına düşünce uyarı basılıyor ama tur koşuyor mu.

### 8.5 Mobil

Mevcut mobil test altyapısı placeholder (`docs/ROADMAP.md` Faz 6). Bu iş onu
kurmuyor; arayüz elle doğrulanıyor. Plan bu boşluğu açıkça yazacak — sessiz
atlanan test, atlanmadığı sanılan testtir.

---

## 9. Kabul kriterleri

1. `alembic upgrade head` 0012'yi uyguluyor, `downgrade` geri alıyor.
2. Kullanıcı sonuç ekranında playlisti beğenip beğenmediğini işaretleyebiliyor;
   uygulamayı kapatıp açınca işaret duruyor.
3. Kullanıcı bir parçada üç seçenekten birini verebiliyor ve geri alabiliyor.
4. "Bu sanatçıdan daha az öner" verilmiş bir sanatçı, sonraki üretimin pass 1
   seçiminde yer almıyor (log ile doğrulanabilir).
5. Başkasının playlist'ine geri bildirim yazılamıyor.
6. `tests/sql` dahil bütün testler yeşil; her yeni test mutasyonla kırmızıya
   döndürülmüş.

Bu maddeler tamamlandığında `docs/MVP.md §12`'nin **bütün** kabul kriterleri
karşılanmış olacak.

---

## 10. Kapsam dışı

| Madde | Neden |
|---|---|
| Yeniden üretme seçenekleri (MVP §6.6: daha tanıdık / keşif / enerjik / karanlık) ve `POST /generations/{id}/retry` | Ayrı iş; prompt varyasyonu geri bildirimden bağımsız |
| Parça beğenilerinin motora bağlanması | Ölçülmemiş kalite iddiası; veri birikince ayrı iş |
| Playlist beğenisinin motora bağlanması | Aynı gerekçe |
| Geri bildirim tarihçesi / analitik | Bugün tüketicisi yok |
| Profil ve ayarlar ekranı (MVP §6.8) | Ayrı iş |
| Mobil test altyapısı | Faz 6 stabilizasyon kalemi |
