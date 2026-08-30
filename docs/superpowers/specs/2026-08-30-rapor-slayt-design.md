# Aylık rapor — slayt biçimi ve paylaşılabilir kare

> 2026-08-30 · durum: uygulandı ve emülatörde doğrulandı (§10)
> Öncülü: [`2026-08-30-aylik-rapor-design.md`](./2026-08-30-aylik-rapor-design.md)

Rapor ekranı kaydırmalı bir sayfa olmaktan çıkıp yatay geçilen slaytlara
dönüşüyor ve her slayt tek dokunuşla paylaşılabilir bir kareye çevriliyor.

**Kullanıcının koyduğu sınır:** *"bence şu an ürettiğimiz güzel, bunun sunumu
değiştirmek lazım sadece."* Yani üretilen içerik — olgular, sayımlar, LLM
ifadeleri — aynen duruyor. Bu spec **yalnızca sunum katmanını** tarif ediyor.

Öncül spec §9 "paylaşılabilir görsel / Instagram karesi"ni bilinçli olarak
kapsam dışı bırakmıştı. Gerekçe geçerliydi ve şimdi ortadan kalktı: *"ilk başta
bilerek bıraktık, çünkü şu hâlini görmek lazımdı önce."* Rapor görüldü, içerik
onaylandı, sıra sunumda.

---

## 1. Verilen kararlar

Dördü de kullanıcının, tasarım tartışması sırasında.

| Karar | Seçim | Ne düştü |
|---|---|---|
| Slideshow ne demek | Ekranın kendisi slaytlara dönüşüyor ve **aynı slayt** dışa aktarılıyor | Ekranı olduğu gibi bırakıp görünmeyen ayrı bir kare üretmek; export'u sonraya bırakmak |
| Kaç slayt | **5** — bugünkü beş bölüm birebir | 3 (yoğun), 7 (kapak + kapanış) |
| Paylaşım yolu | `react-native-view-shot` + `expo-sharing` | Galeriye kaydetme; görselsiz metin paylaşımı |
| İçerik | **Değişmiyor** | Yeni veri, yeni istem, yeni uç |

**"Gördüğün = paylaştığın" bu tasarımın tek sert sözü.** Ekranda bakılan şeyle
paylaşılan şeyin ayrı iki tasarım olduğu her düzende ikisi zamanla ayrışır ve
kullanıcı paylaşmadan önce sonucu göremez. Aşağıdaki çerçeve bu sözü **yapı
gereği** tutuyor: kontroller kartın dışında, export kartın kendisi.

---

## 2. Slayt çerçevesi

**Kart sabit 9:16.** Genişlik = ekran genişliği, yükseklik = `genişlik × 16/9`,
dikey ortalanmış. Telefon ekranı 9:16 DEĞİL (Pixel 7: 1080×2400, yani 9:20);
kartı tam ekran yapmak "gördüğün = paylaştığın" sözünü daha ilk cihazda
bozardı — export 9:16 olmak zorunda (story oranı), ekran değil.

Kalan boşluk (Pixel 7'de ~480 piksel, alta ve üste bölünür) **kontrollerin
yeri**:

```
┌──────────────────────────┐
│  ←     son dört hafta    │   üst boşluk: geri + dönem
├──────────────────────────┤
│                          │
│   bu dönem               │
│                          │
│   melancholic haze       │   KART — 9:16
│   slowcore nights        │   export tam olarak bu
│   intimate echoes        │
│                          │
│   'di                    │
│                          │
│   undertone · son 4 hafta│   imza (kartın İÇİNDE)
├──────────────────────────┤
│      ● ○ ○ ○ ○           │   alt boşluk: noktalar
│        [ paylaş ]        │   + paylaş
└──────────────────────────┘
```

Kontroller kartın dışında olduğu için `captureRef` onları **alamaz**. Bu bir
kırpma ayarı değil, bileşen ağacının şekli: paylaş düğmesinin kendi görüntüsüne
sızması diye bir hata sınıfı kalmıyor.

**Geçiş yatay kaydırma**, altta 5 nokta. **Otomatik ilerleme YOK:** story'lerde
var ama bu okunacak bir rapor ve sekiz satırlık bir tür listesini sayaçla
yarıştırmak, kullanıcıyı okumadan koparır.

Uygulamanın gradyanı üst ve alt boşlukta görünmeye devam ediyor (`_layout`ta,
kartın arkasında) — ekran o zemine oturuyor, kart onun üstünde duruyor. Slayt
kartının kendi zemini ayrı ve opak; gerekçesi §5'te.

---

## 3. Beş slayt

| # | Slayt | İçerik | Bugünkü karşılığı |
|---|---|---|---|
| 1 | İfadeler | `bu dönem` + ifadeler + `'di` | ekranın en üstü |
| 2 | Türler | `bu dönemde çok` + 8 satır (`slowcore · 5 sanatçı`) | `genre_tags` |
| 3 | Ruh hâli | `ruh hâli` + 8 satır | `mood_tags` |
| 4 | Sanatçılar | `ilk beş sanatçı`, avatarlı | `top_artists` |
| 5 | Şarkılar | `ilk beş şarkı`, sıra numaralı metin | `top_tracks` |

### 3.1 `bu dönem … 'di`

Kullanıcının çizdiği biçim birebir uygulanıyor — ek **asılı duruyor**, son
ifadeye yapışmıyor:

```
bu dönem

melancholic haze
slowcore nights
intimate echoes
dream pop drift
mellow nostalgia

'di
```

**Neden yapışmıyor.** Yapıştırmak İngilizce sözcüklere Türkçe ünlü uyumu
uygulamak demek: `haze` → `haze'ydi`, `nights` → `nights'tı`, `drift` →
`drift'ti`. Kural son SESE bakıyor, son harfe değil, ve ifadeler her turda
değişiyor — yani kod her turda yeni bir sözcüğün telaffuzunu tahmin etmek
zorunda kalırdı ve sessizce yanlış yazardı. Asılı `'di` sorunu tamamen ortadan
kaldırıyor: tek bir sabit dize, hiçbir çekim yok.

`bu dönem` ve `'di` **overline değil gövde** ölçeğinde, ifadelerden küçük: cümleyi
kuran onlar ama okunması istenen şey ifadeler.

### 3.2 İmza

Her kartın altında küçük bir satır: **`undertone` + `son dört hafta`**.

Paylaşılan görsel bağlamsız geziyor — X'te ya da story'de gören kişi ne
olduğunu, hangi dönemi anlattığını ve nereden geldiğini yalnızca kartın
kendisinden öğrenebilir. Ekranın üstündeki "son dört hafta" başlığı kartın
DIŞINDA kaldığı için export'a girmiyor; bu yüzden dönem bilgisi imzada
tekrarlanıyor.

---

## 4. Deste kurma kuralları

Saf fonksiyon: `ListeningReport` → gösterilecek slayt listesi.

- **Verisi olmayan slayt desteden düşer.** İfade yoksa deste 4 slayt olur.
  Boş bir "ifadeler" slaytı paylaşılabilir bir kare değil, boş bir kare.
- **Hiç veri yoksa** (`has_data === false`) deste hiç kurulmuyor; bugünkü
  "henüz yeterli dinleme verisi yok" cümlesi olduğu gibi kalıyor, slayt ve
  paylaş düğmesi görünmüyor.
- **409 (Spotify bağlı değil)** bugünkü kartıyla aynı kalıyor.
- Nokta sayısı desteyle birlikte değişiyor: dört slaytlık destede dört nokta.

Fonksiyon `src/lib/` altında duruyor (ekran dosyasında değil): mobilde test
altyapısı yok ama saf mantık Faz 6'da test edilmeye hazır olmalı — projenin
`format.ts` için verdiği kararın aynısı.

---

## 5. Dışa aktarma

**Akış:** `captureRef(kartRef)` → PNG → `Sharing.shareAsync(uri)` → işletim
sisteminin paylaşım sayfası. Instagram story, X, WhatsApp, "kaydet" — hepsi
oradan çıkıyor ve hiçbiri için ayrı entegrasyon yazılmıyor.

**Çıktı 1080×1920.** `captureRef` `width`/`height` alıyor; cihaz yoğunluğundan
bağımsız sabit bir çıktı, story'nin beklediği ölçü.

**Kart KENDİ opak zeminini boyamak zorunda.** Uygulamanın gradyanı `_layout`ta,
kartın dışında (2026-08-29'daki gradyan düzeltmesinin sonucu) ve koyu temada
`surfaceElevated` **yarı saydam** — `Card`ın kendi belgesi bunu söylüyor.
Öylece yakalanırsa PNG'nin zemini delik çıkar ve Instagram'da arkasındaki her
şey görünür. Slayt kartı bu yüzden `Card` bileşeninin `sheet` yolunu kullanıyor
(`sheetBg`, "yarı saydam kartın düz zemin üstündeki bileşkesi" olarak zaten
tanımlı) ve üstüne paletin `gradientA`/`gradientB` renklerinden düşük opaklıkta
bir `LinearGradient` koyuyor — `expo-linear-gradient` zaten bağımlılıklarda.
Böylece paylaşılan kare uygulamanın diline benziyor, düz bir dikdörtgen değil.

**Web'de paylaş düğmesi gizleniyor** (`Platform.OS === 'web'`).
`react-native-view-shot`ın web desteği kısıtlı; çalışmayan bir düğme
göstermektense hiç göstermemek doğru. Web modu doğrulama aracı, kullanıcı
yüzeyi değil.

**Sürümler `npx expo install` ile alınacak**, elle sabitlenmeyecek: SDK 57 ile
uyumlu sürümü Expo'nun kendi tablosu biliyor.

---

## 6. Dokunulmayanlar

Bu turda **backend'e hiç dokunulmuyor**: `ReportFacts`, parmak izi, LLM istemi,
`GET /listening/report`, `listening_reports` tablosu — hepsi olduğu gibi.
Değişen dosyalar `apps/mobile/src` altında.

Ana ekrandaki `◷` ikonu ve rota (`/report`) aynı kalıyor.

---

## 7. Doğrulama

Mobilde test yok (proje kararı); doğrulama emülatörde, elle:

- Beş slayt yatay geçiliyor, noktalar doğru slaytı gösteriyor.
- Açık ve koyu temada okunuyor; kart iki temada da **opak**.
- Paylaş bir PNG üretiyor; **üretilen dosyaya bakılıyor** — zemin delik değil,
  kontroller karede yok, ölçü 1080×1920.
- Avatarlı slaytta görseller karede görünüyor.
- İfadesiz bir raporda deste dört slayt oluyor (ifadeler `[]` verilerek
  denenir).

Saf deste fonksiyonu Faz 6'da test edilecek; şimdilik yalnızca ayrı bir dosyada
duruyor.

---

## 8. Kapsam dışı — bilinçli

- **Video / animasyonlu story.** Ayrı bir üretim hattı ve yeni bir bağımlılık
  sınıfı; kare isteği bunu gerektirmiyor.
- **Instagram'a doğrudan gönderme** (`instagram-stories://`). İşletim
  sisteminin paylaşım sayfası zaten oraya çıkıyor; doğrudan şema ile gitmek
  platforma özel bir yol açar ve tek kazancı bir dokunuş.
- **Bütün slaytları tek seferde dışa aktarma.** Kullanıcı ne paylaşacağına
  bakarak karar veriyor; beş kareyi birden üretmek onun görmediği dört kare
  demek.
- **Kareyi kullanıcının düzenlemesi** (renk, sıra, hangi etiketler).
- Öncül spec'in kapsam dışıları aynen geçerli.

---

## 9. Riskler

- **Uzak görseller yakalanma anında yüklenmemiş olabilir.** Sanatçı avatarları
  ağdan geliyor; `captureRef` yüklenmeden koşarsa karede boş daireler kalır.
  Pratikte kullanıcı slayta bakarken paylaşıyor, yani görseller yüklenmiş
  oluyor; yine de ilk üretilen karede kontrol edilmeli. Görsel yoksa bugünkü
  boş daire zaten çiziliyor, yani kırılma değil eksiklik.
- **Sekiz satır 9:16'ya sığmalı.** Kart 1080×1920 → yoğunluk 3'te ~640dp;
  sekiz satır + başlık + imza sığıyor ama **ölçülmedi**, ilk turda bakılacak.
  Sığmazsa çare satır sayısını düşürmek (8 → 6), yazıyı küçültmek değil:
  paylaşılan kare uzaktan okunmalı.
- **`'di` bazı ifadelerde tuhaf durabilir.** Asılı ek, ifadelerin dilbilgisel
  olarak bir liste oluşturduğunu varsayıyor. LLM tek kelimelik ifadeler
  üretirse ("nostalgia") cümle yine kuruluyor; ama bir gün cümle biçiminde bir
  ifade gelirse ek yamalı durur. İfade uzunluğu istemde zaten sınırlı (2-3
  kelime), risk düşük.

---

## 10. Uygulama sonrası — 2026-08-30

Plan: `docs/superpowers/plans/2026-08-30-rapor-slayt.md`. Emülatörde (AVD
`undertone`, gerçek hesap ve gerçek rapor) doğrulandı.

**Uygulama sırasında verilen iki ek karar (kullanıcı):**

- **Etiket satırlarında sayı YOK.** "5 sanatçı" neyin içinde 5 olduğunu
  söylemiyordu. Sorulan şey "o etikette kaç saat geçirdiği"ydi ve o
  **yazılamaz**: `top_artists` yalnızca sıra taşıyor (çalma sayısı yok,
  `played_at` yok), `recently_played` 50 kayıtla sınırlı — taze veride 14 Ağustos
  17:43 → 15 Ağustos 15:36, yani ~22 saat; raporun penceresi dört hafta. Süre
  yazmak o dilimi 28 güne çarpmak, yani uydurmak olurdu. `artist_count` veride
  duruyor: sıralamayı ve dönemin adını o kuruyor.
- **Özet slaytı** destenin sonunda (kasten tekrar; tek kare paylaşacak kişinin
  karesi o) ve **dönemin adı**: dayanaklarının toplam sanatçı sayısı en yüksek
  ifade. Ad yalnızca özet kartının içinde — ekranın üst başlığı dönem etiketi
  olarak kaldı.

**Doğrulananlar:** altı slayt yatay geçiliyor ve noktalar doğru; sekiz etiket
satırı karta rahat sığıyor (risk kapandı, satır azaltmaya gerek olmadı); açık ve
koyu temada okunuyor; paylaşım sayfası açılıyor ve önizlemede kontroller yok.

**Üretilen PNG ölçüldü** (dosya cihazdan çekilip çözüldü):

| | Açık tema | Koyu tema |
|---|---|---|
| Ölçü | 1080×1920 | 1080×1920 |
| Gövde | opak (alfa 255) | opak (alfa 255) |
| Saydam piksel | %0,16 | %0,71 |

Saydam kalan kısım yalnızca **yuvarlatılmış köşeler** ve kenar çizgisi; gövdenin
tamamı opak, yani `sheetBg` kararı tuttu. Köşelerin saydam olması story'de
kasıtlı görünüyor (alttaki zemin köşelerden geçiyor); istenirse köşeler de
doldurulabilir.

**Uygulama sırasında bulunan iki gerçek kusur — ikisi de DÜZELTİLDİ:**

1. **Deste beşinci slayttan açılıyordu.** Rapor ağdan geliyor, ilk render'da
   deste boş ve slaytlar sonra beliriyor; Android'in yatay kaydırma görünümü o
   sırada konumunu koruyordu. Deste artık kendi durumunu taşıyan ayrı bir bileşen
   (`SlideDeck`) ve çağıran `key={slides.length}` veriyor — yeniden kurulunca
   yeniden mount oluyor, konum ve gösterge sıfırlanıyor.
2. **Kenardan başlayan kaydırma** Android'in geri hareketiyle çakışınca momentum
   olayı hiç gelmiyor ve nokta göstergesi yanlış slaytta kalıyordu;
   `onScrollEndDrag` de bağlandı.

**Ölçülmeyen, bilerek:** paylaşılan karenin gerçek Instagram/X akışında nasıl
göründüğü. Kare 1080×1920 ve opak; kalan şey zevk kararı ve ancak kullanıcı kendi
hesabından paylaşarak görebilir.

`DENENMEDİ:` iOS. `react-native-view-shot` ve `expo-sharing` iOS'ta da çalışıyor
ama bu turda yalnızca Android emülatöründe koşuldu (iPhone'da Expo Go engeli
sürüyor).
