# Arayüz: pastel kimlik ve yapay zekâ tortusunun temizlenmesi (2026-09-04)

Statü: **UYGULANDI ve tarayıcıda doğrulandı.**

Bu tur `2026-08-20-arayuz-yenileme-design.md` §3'ün (tema katmanı) yerini alır.
Ekranların ne yaptığı değişmedi; nasıl göründüğü değişti. Tasarımın yönü artık
kökte `DESIGN.md`de duruyor: kimlik, palet, şekil, ses ve her kararın tek satır
gerekçesi orada.

İstek: "pastel renkler, lila ve açık elma yeşili; yapay zekâ tortusundan
çıkaralım." Filtre olarak antislop kullanıldı (Claude Code eklentisi): teknik
yasak değil, **amacı yazılamayan teknik** yasak.

## 1. Neyi düzelttik (denetim)

Kod disiplinliydi (her renk token'dan geliyordu, her kararın gerekçesi
yazılmıştı). Görsel dilde ise altı somut sorun vardı:

| Bulgu | Neden sorun | Ne yapıldı |
|---|---|---|
| **Steril varsayılan** | Zemin `#FBFAF9` (kırık beyaz) + gri kenarlar; pasteller yalnızca %30-55 opaklıkta zemin lekesi ve chip'lerdeydi. Yani palet "beyaz uygulama + üstüne serpilmiş renk"ti. | Renk **kâğıdın kendisine** taşındı: zemin lila kırıklı (`#F4F1F8` / `#141019`). |
| **Tam sayfa mesh gradyan** | Üç katman, üç hue (lila + yeşil + pembe) bütün sayfayı boyuyordu. Bu, üretilmiş arayüzlerin en tanınmış imzası ve amacı yazılamıyordu. | İki katmana ve **iki çekirdek renge** indi; `fade` ≤ 0,45, yani rengin bittiği yer ekranın yarısı. Katman opaklığı `washOpacity` tavanıyla sınırlı. |
| **Altı hue'lu aktif palet** | `chipBg` 6 renk + `swatch` 6 renk: bir sayfada 6+ hue, hiçbiri bilgi taşımıyor. | **İki çekirdek + bir vurgu.** Kural: *renk kimlik anlatır*. Renkli kare = sanatçı kimliği; chip'ler bir kimlik taşımadığı için **tek ton**. |
| **Her şey pill** | Buton, chip, rozet, kart hep aynı yuvarlaklıkta: şekil hiçbir şey söylemiyordu. | Yarıçap hiyerarşi aracı: `xs` 4 (sanatçı karesi), `sm` 8 (rozet), `md` 12 (menü, **outline buton**), `lg` 18 (kart), `pill` yalnızca **dolu buton ve chip**. |
| **Tek düze boşluk** | Bütün bölümler `gap: md` ile ayrılıyordu; sonuç ekranı aynı ağırlıkta sekiz satır gibi okunuyordu. | Başlık blokları kendi kabında (`sm`), bölümler arası `lg`/`xl`, sonuç ekranında içerikten önce gerçek bir ayırıcı çizgi. |
| **Metin glifi ikonlar** | `⚙ ▤ ◷ ⋯ ♥ ✕ ↓` yazı tipinden geliyordu: platforma göre farklı çizilir, satır içinde farklı hizalanır, renkli emoji varyantına düşebilir. | Kendi SVG setimiz (`components/ui/Icon.tsx`), 11 ikon, 1,7 çizgi, dikdörtgen geometri. İkisi üründen türüyor: **arşiv** = üst üste kılıflar, **rapor** = bir dilimi dolu disk. |

Ayrıca gölge sıkıldı (18/8 → 12/4) ve `elevated` yalnızca iki yerde kaldı
(prompt kartı, modal sayfalar): her şey gölge taşırsa yükseklik bir şey
anlatmıyor.

## 2. Kontrast: ölçüm, tahmin değil

Bu makinede python yok (antislop'un `contrast-check.py`si ve MCP sunucusu bu
yüzden çalışmıyor), WCAG 2.x formülü Node ile koşuldu. **En kötü zemine karşı**
ölçüldü, tek noktaya karşı değil: sayfa zemini, kart, modal yüzeyi ve iki yıkama
katmanının üst üste bindiği bileşke dâhil.

En kötü zeminler (yıkama tavanı: açık 0,30 / koyu 0,45):

| Tema | Zeminler |
|---|---|
| Açık | `#F4F1F8`, `#FCFBFE`, `#FFFFFF`, yıkama A `#E9E2F5`, yıkama B `#E8EDE4`, **ikisi birden `#E1E2E2`** |
| Koyu | `#141019`, `#1C1825`, `#232030`, `#262232`, yıkama A `#20192F`, yıkama B `#1B211C`, **ikisi birden `#222628`** |

Sonuç (hedef: normal metin 4,5:1, basılabilir sınır 3:1):

| Token | Açık, en kötü | Koyu, en kötü |
|---|---|---|
| `text` | 12,46 | 13,31 |
| `textMuted` | 6,02 | 6,35 |
| `textFaint` | **4,60** | **4,68** |
| `danger` | 5,01 | 6,09 |
| `success` | 4,95 | 7,80 |
| `borderStrong` (3:1) | 3,36 | 3,73 |

Üç şey bu ölçüm yüzünden değişti:

1. **`textFaint` artık AA geçiyor.** Eski değerler (`#A29EA8` / `#6E6A75`) düz
   zeminde bile altındaydı (2026-08-29'da not edilmiş ama düzeltilmemişti) ve
   11px'te süre, mikro not, overline taşıyordu. Yeni: `#66607A` / `#928BA2`.
2. **Koyu temada yüzeyler OPAK oldu.** Saydam beyaz yüzey (`rgba(255,255,255,.045)`)
   renkli zeminin üstüne binince metnin gerçek zemini hesaplanamıyor ve en kötü
   noktada `textFaint` 3,28:1'e düşüyordu. Opak yüzey aynı zamanda kartı cam
   değil kâğıt yapıyor, kimlik de bunu istiyor.
3. **`borderStrong` eklendi.** `border` yalnızca ayırıcı (bilgi taşımıyor, 3:1
   aranmıyor); outline buton, girdi alanı ve odak halkası gibi **basılabilir
   sınırlar** 3:1 tutmak zorunda (WCAG 1.4.11) ve `border` tonu bunun için
   fazla soluktu.

Bir de eski bir hata çıktı: **Spotify butonunun beyaz yazısı** marka yeşili
üstünde 2,3:1 veriyordu, yani açık temada da AA'nın altındaydı. Yazı iki temada
da koyu yeşil (`#08240F`, 6,4:1). `report.tsx`te marka yeşili metin rengi olarak
da kullanılıyordu (kart üstünde 2,2:1); kendi yeşilimize çevrildi.

## 3. Tarayıcıda doğrulama (2026-09-04)

Web modunda (Chrome, 412x915 @2,625 dpr, gerçek oturum) koşuldu.

- **Gerçek render üstünde kontrast denetimi**: her görünür metnin rengi ve
  saydam ataları yürünerek bulunan gerçek zemini hesaplanıp oran çıkarıldı.
  Beş ekran (prompt, arşiv, sonuç, rapor, ayarlar) × iki tema = **0 başarısız**.
  Bu denetim §2'nin yerine geçmiyor, onu tamamlıyor: §2 yıkamayı da hesaba
  katıyor (yıkama kardeş bir katman, ata değil).
- **Yatay taşma yok** (412px'te `scrollWidth == clientWidth`). Sayfa 2,2 kat
  büyütüldüğünde (≈%220, yerleşim 187px'e düşüyor) da taşma yok.
- **Modal ESC ile kapanıyor** (üç sayfanın hepsinde `onRequestClose`); ölçüldü.
- **Odak halkası çalışıyor**: `outline: 2px solid borderStrong`, 2px offset,
  odak dışında yok. Klavyeyle erişilebilir (`tabindex="0"`).
- **Dokunma hedefleri 44pt'ye çıkarıldı** (ölçümde 32-40 arasındaydılar).
  `hitSlop` native'de büyütüyordu ama web'de güvenilir değil ve ikon 20pt olduğu
  için kutuyu büyütmek görünümü değiştirmiyor.

### Tarayıcıda öğrenilen iki şey (kod yorumlarına da yazıldı)

1. `outlineWidth: 0` Chrome'un odak halkasını **kaldırmıyor**: `outline-style: auto`
   halkası genişlikten bağımsız çiziliyor ve prompt kartının içinde keskin köşeli
   bir dikdörtgen olarak görünüyordu. Kaldırmanın tipli yolu `outlineColor:
   'transparent'` (RN'in `outlineStyle` tipi yalnızca `solid|dotted|dashed`
   kabul ediyor, `none` yok).
2. Tersi de doğru: bir halka **çizmek** için `outlineStyle: 'solid'` şart. RN Web
   taban stilinde `outline-style: none` var, yani yalnızca genişlik ve renk
   vermek hiçbir şey çizmiyor. İlk sürümde buton odak halkası tam bu yüzden
   sessizce görünmüyordu.

## 4. Doğrulanmayanlar

- **"Üretiliyor" ve "Spotify'a gönderildi" tam ekran durumları canlı
  görülmedi.** İlki 1 kredi harcamayı, ikincisi kullanıcının gerçek Spotify
  hesabına herkese açık bir playlist yazmayı gerektiriyor; ikisi de bu turda
  bilinçle yapılmadı. Değişenleri token, ikon (`check`, `chevron`) ve yarıçap
  düzeyinde; iki ekranın da metni ve akışı aynı kaldı.
- **Cihazda (Android emülatörü) görülmedi.** Web modu yerleşimi ve kontrastı
  ölçüyor ama gölge, gradyan ve SVG çizgi kalınlığı native'de bir tık farklı
  çıkabilir. Emülatörde giriş yapılamıyor (parola gerekiyor), o yüzden kimlik
  isteyen ekranlar orada ancak kullanıcı giriş yaparsa görülebilir.

## 5. Değişen dosyalar

```
DESIGN.md                                  yeni: tasarımın yönü (kimlik, palet, şekil, ses)
apps/mobile/src/theme/tokens.ts            palet, yarıçap ölçeği, washOpacity, borderStrong
apps/mobile/src/components/Gradient.tsx    üç katman -> iki katman, sınırlı yıkama
apps/mobile/src/components/ui/Icon.tsx     yeni: 11 ikonluk kendi setimiz
apps/mobile/src/components/ui/Button.tsx   şekil hiyerarşisi, borderStrong, odak halkası, basılı hâl
apps/mobile/src/components/ui/Chip.tsx     tek ton, index prop kaldırıldı
apps/mobile/src/components/ui/Card.tsx     gölge sıkıldı
apps/mobile/src/components/ui/Badge.tsx    pill -> sm
apps/mobile/src/components/ui/TrackRow.tsx kare xs, ikonlar, 44pt hedef
apps/mobile/src/app/index.tsx              ikonlar, başlık bloğu, rozet çapası, odak halkası
apps/mobile/src/app/result/[id].tsx        başlık bloğu, ayırıcı, ikon düğmeler, ritim
apps/mobile/src/app/archive.tsx            ikon, durum metinleri, liste ritmi
apps/mobile/src/app/report.tsx             ikon, yükleniyor metni, yeşil metin düzeltmesi
apps/mobile/src/app/settings/integrations.tsx  ikon, segment yarıçapı ve kenarı
apps/mobile/src/app/login.tsx              girdi kenarı + odak göstergesi
apps/mobile/src/components/ExportSuccess.tsx   check ikonu, açılır başlık
apps/mobile/src/components/report/SlideBody.tsx  yer tutucu avatar -> sanatçı karesi
```

## 6. Metin (R-02) temizliği

Arayüz metnindeki uzun tireler (—) kaldırıldı: "Kredin bitti. 12 Eylül tarihinde
yenilenecek.", "Bağlı: …", "Taslak sonuç: …", "Ayarlar (Spotify bağlı)".
Değeri olmayan alanlarda tire bir yer tutucuydu ("e-posta bilinmiyor" oldu).
Kod yorumlarındaki tirelere dokunulmadı: kural arayüz metni için.

Boş, yükleniyor ve hata durumları da sebebi ve sıradaki eylemi yazıyor artık:
"Henüz üretim yok. Ana ekranda nasıl bir şey dinlemek istediğini yaz, ilk listen
buraya düşecek." / "arşiv yükleniyor" / "Playlist yüklenemedi. Bağlantını
kontrol edip tekrar dene."
