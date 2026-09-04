# Undertone: tasarım yönü

Bu belge arayüzün **ruhunu** tutar: kimlik, karakter, palet, tipografi, ritim.
`docs/superpowers/specs/2026-08-20-arayuz-yenileme-design.md` ekranların ne
yaptığını anlatır; burada neden öyle GÖRÜNDÜĞÜ yazılıdır. Renk, şekil veya
tipografi kararı verecek her iş önce buraya bakar.

UI işlerinde ayrıca antislop filtresi uygulanıyor (Claude Code eklentisi):
teknik yasak değil, **amacı yazılamayan teknik** yasak. Aşağıdaki her kararın
yanında tek satır gerekçesi var; gerekçesi olmayan karar bu belgeye girmez.

## 1. Kimlik

Undertone bir **dinleme günlüğü**. Kullanıcı ruh hâlini yazıyor, uygulama ona
bir liste çıkarıyor ve o liste arşivde kalıyor. Yani ekranda duran şey bir
dashboard değil, bir **kâğıt**: üstüne bir şey yazılan, sonra saklanan bir yüzey.

Maskot 90'lardan bir **discman** ve yüzü cihazın LCD ekranında (referans Sony
D-13x, ifade BMO'dan). Bu iki şeyi birlikte söylüyor: müzik bir cihazla, tek tek,
bilerek dinleniyordu; ve uygulama kendini fazla ciddiye almıyor.

Adın kendisi de yönü veriyor: **undertone**, altta duran ton. Rengin sayfanın
ÜSTÜNDE bir süs olarak değil, kâğıdın KENDİSİNDE olmasının gerekçesi bu.

**Tasarım okuması:** kişisel bir dinleme günlüğü, kendi müzik zevkini ciddiye
alan ama kendini ciddiye almayan biri için; 90'lar cihaz nostaljisi + renkli
kâğıt etiket dili. Kadran: **ENERJİ 2 / RİTİM 2 / HAREKET 1.**

- ENERJİ 2: sayfa renkli ama bağırmıyor. Tek eylem, tek odak.
- RİTİM 2: tutarlı bir iskelet, birkaç bilinçli kırılma (başlık bloğu, liste
  başlığı, sayfanın altına yapışan CTA).
- HAREKET 1: geçiş ve durum değişimi dışında hareket yok. Tek istisna üretim
  ekranı: orada bekleme gerçek, o yüzden hareket de gerçek (belirsiz ilerleme
  çubuğu + maskotun göz kırpması). Sonsuz döngü, süs animasyonu yok.

## 2. Palet: iki çekirdek + bir vurgu

Pastel, ama pastel blok değil: renk **kâğıdın tonu**, kartların üstüne serpilen
bir dekor değil.

| Rol | Renk | Neden bu renk |
|---|---|---|
| Çekirdek 1 | **lila** | Uygulamanın kendi rengi. Sayfa zemini lila kırıklı bir kâğıt; adın ("alt ton") görsel karşılığı bu. |
| Çekirdek 2 | **elma yeşili** | "Oldu / canlı / gönderildi" rengi. Spotify yeşiliyle aynı aileden, o yüzden marka rengi ekranda yabancı durmuyor. |
| Vurgu | **kil** (yanık turuncu-bej) | YALNIZCA dikkat isteyen tek durum: "bu liste henüz Spotify'da yok". Tek yerde durduğu için vurgu olarak çalışıyor. |
| Nötr | **mürekkep** (mor kırıklı siyah) | Tek birincil eylem. Nötr sayıldığı için çekirdek sayısına girmiyor. |

Nötr siyah değil, mor kırıklı (`#221F2B`): saf siyah lila kâğıdın üstünde
soğuk bir delik gibi duruyor.

### Rengin kuralı: renk kimliği anlatır, süs değildir

Renkli kare = **sanatçı kimliği** (`swatchIndexFor(artist)`, aynı sanatçı
uygulamanın her yerinde aynı kare). Bu, arayüzün tekrarlanan tek motifi ve
üründen türüyor: gözün listede grupları kendiliğinden yakalaması için.

Bunun sonucu: **öneri chip'leri renkli DEĞİL.** Eskiden her chip farklı bir
pasteldi; bir kimlik taşımadıkları için o renkler bilgi değil gürültüydü ve
paleti altı renge çıkarıyordu. Chip'ler tek sakin lila tonda.

Kare seti üç çekirdeğin iki tonu (6 kare): liste bir aile gibi okunuyor,
gökkuşağı gibi değil.

### Kontrast

Bütün metin tonları WCAG AA'yı **en kötü zeminde** geçiyor, tek noktada değil:
sayfa zemini, kart, sayfa (sheet) ve iki gradyan katmanının üst üste bindiği yer
dâhil. Ölçüm `docs/superpowers/specs/2026-09-04-arayuz-pastel-design.md` §2'de.

Bu yüzden **koyu temada yüzeyler opak** (saydam beyaz değil): saydam kart +
altındaki renkli zemin birleşince metnin altındaki gerçek renk hesaplanamaz hâle
geliyordu ve `textFaint` AA'nın altına düşüyordu. Opak yüzey aynı zamanda kartı
cam değil kâğıt yapıyor, ki kimlik de bunu istiyor.

## 3. Şekil: yarıçap bir hiyerarşi aracı

| Yarıçap | Nerede | Neden |
|---|---|---|
| `xs` 4 | sanatçı karesi, albüm kapağı | Kare bir **etiket**; köşesi keskin olunca yapıştırılmış bir renk kâğıdı gibi duruyor. |
| `sm` 8 | rozet, küçük yüzey | Rozet metin boyutunda bir nesne; büyük yarıçap onu balona çeviriyor. |
| `md` 12 | menü, ikincil buton, sayfa satırı | Gövde. |
| `lg` 18 | kart | Kâğıt yaprağı. |
| `pill` | **yalnızca dolu buton ve chip** | Pill = "buna basılır". Her şey pill olursa şekil hiçbir şey söylemiyor; dolu buton (birincil eylem) pill, outline buton (ikincil) `md`. |

İlerleme çubuğu ve ✓ dairesi bu ölçeğin dışında: ikisi de geometrik olarak
yuvarlak nesneler (3pt yüksekliğinde bir çizginin ucu, bir daire), yarıçapları
bir hiyerarşi kararı değil.

Gölge de aynı disiplinde: **yalnızca sayfanın üstünde YÜZEN iki şey** gölge
taşıyor (prompt kartı ve modal sayfalar). Liste kartları zeminde duruyor,
kenarlıkla ayrılıyor. Her şey gölge taşırsa yükseklik bir şey anlatmıyor.

## 4. Tipografi

- **Instrument Serif** display ve bölüm başlığı rollerinde. Gerekçe: 90'lar
  cihaz nostaljisi tipografide bir *dergi* sesi istiyor, sistem fontu onu
  vermiyor. Tek ağırlığı (400) olması kısıt değil, kalın başlık zaten
  istemiyoruz: 20px düz serif, 24px sans-bold'dan sakin.
- **Gövde sistem fontunda** (SF / Roboto): Türkçe diakritik kapsamı sorunsuz, ek
  font dosyası maliyeti yok.
- Overline **küçük harf** ve `letterSpacing: 3`. Büyük harf değil çünkü arayüzün
  sesi küçük harf; harf aralığı onu etiket olarak okutan şey, büyük harf değildi.
  Çeviriyi `textTransform` yapmıyor, `lowerTr` yapıyor: CSS'in İngilizce kuralı
  Türkçe "İ"yi bozuyor.

## 5. Ses (arayüz metni)

Küçük harf, kısa, ilk tekil kişiye seslenen. "playlist oluştur", "yeniden üret",
"bu liste nasıldı?".

- Uzun tire (—) **kullanılmıyor**: virgül, nokta, iki nokta veya parantez.
- Uydurma sayı, uydurma durum yok. Süre bilinmiyorsa yazılmıyor; ilerleme
  bilinmiyorsa sayaç değil belirsiz çubuk; aşama etiketleri ölçülmüş faz
  sürelerinden geliyor ve ölçüm olduğu gizlenmiyor.
- Boş, yükleniyor ve hata durumları **sebebi ve sıradaki eylemi** yazıyor;
  "veri yok" yazmıyor.

## 6. İkonlar

Kendi çizdiğimiz küçük SVG seti (`components/ui/Icon.tsx`), `react-native-svg`
üstünde. Hazır ikon kütüphanesi yok ve metin glifi (`⚙ ▤ ◷ ⋯ ♥`) de yok:
glifler platforma göre farklı çiziliyor, hizalanmıyor ve tipografik dilin içinde
yabancı duruyor.

Dil: 1.6px çizgi, köşeleri hafif yuvarlatılmış **dikdörtgen geometri**, maskotun
gövdesiyle aynı. İki ikon üründen türüyor, genel bir glif değil:

- **arşiv** = üst üste iki kılıf (arşiv gerçekten üst üste duran listeler).
- **rapor** = bir dilimi dolu disk (ayın bir "payı", ve disk uygulamanın nesnesi).

## 7. İki dil

Arayüz Türkçe ve İngilizce konuşuyor (spec:
`docs/superpowers/specs/2026-09-05-yerellestirme-design.md`). Ekran dosyaları
metin taşımıyor, tıpkı hex taşımadıkları gibi: bütün sözler
`src/locales/tr.ts` ve `en.ts`te.

**Küçük harf sesi iki dilde de korunuyor:** etiketler, başlıklar ve düğmeler
küçük ("playlist oluştur" / "create playlist"), gövde cümleleri normal yazımda.
Öneri chip'leri İngilizce'de de küçük harf ("sunday morning"), çünkü onlar
kullanıcının kendi cümlesine düşen parçalar ve satırın tek bir ses gibi okunması
gerekiyor.

Küçültmenin kendisi de dile bağlı: Türkçe'de "İ → i" ve "I → ı" elle yapılıyor,
İngilizce'de standart çeviri. Aynı şekilde tarih sırası ("1 Eylül" /
"September 1") ve çoğul uyumu (İngilizce'de var, Türkçe'de yok) sözlüklerde
kalıp olarak duruyor, kodda değil.
