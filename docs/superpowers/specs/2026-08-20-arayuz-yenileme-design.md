# Arayüz Yenileme — Tasarım Belgesi

> Tarih: 2026-08-20
> Kapsam: mobil istemcinin görsel dili, tema katmanı (light + dark), dört ana
> ekranın yeniden tasarımı, Arşiv ekranı ve bunu mümkün kılan tek küçük backend
> eklemesi (`duration_ms`).

## 1. Amaç ve gerekçe

Mobil istemci Faz 1'den beri "çalışan ama tasarlanmamış" durumda: bütün renkler
ekran dosyalarına gömülü hex sabitleri, tipografi sistem varsayılanı, tema kavramı
yok. Kullanıcının hazırladığı mockup'lar dört ekranlık tutarlı bir görsel dil
tanımlıyor (yumuşak gradyan zemin, serif italik display tipografisi, pastel
vurgular, sakin ve az elemanlı kompozisyon). Bu belge o dili kalıcı bir token
katmanına oturtuyor ve mockup'ta olmayan koyu tema varyantını da aynı katmandan
türetiyor.

Bu iş öneri motorunun kalitesini değiştirmez. Motor tarafındaki açık işler
(`docs/ONERI_MOTORU_DURUM.md` §5) bu işten bağımsız durmaya devam eder.

### 1.1 Neden "architectural"

Salt boya işi değil, üç sebeple:

1. Bugün **hiç tema katmanı yok**; bu iş yeni bir alt sistem (token + provider +
   tipografi ölçeği) kuruyor ve bütün ekranların bağımlı olacağı bir arayüz
   tanımlıyor.
2. Mockup iki yeni ekran durumu getiriyor ("Üretiliyor", "Gönderildi") ve bir
   ekran ayırıyor (Arşiv).
3. Mockup'ın gösterdiği bir veri API'de yok: parça süresi. Şema + kolon +
   migration gerektiriyor.

## 2. Kararlar (bu belgeyi yazmadan önce onaylandı)

| Karar | Seçim | Gerekçe |
|---|---|---|
| Display fontu | `Instrument Serif` (regular + italic), `@expo-google-fonts` | Mockup'a en yakın modern display serif; tek ağırlık, küçük dosya |
| Gradyan tekniği | `expo-linear-gradient` | Tek resmi Expo paketi; renkleri token'dan aldığı için dark mode ek kod istemiyor |
| "Üretiliyor" ilerlemesi | Şimdi UI, gerçek ilerleme ertelendi | Gerçek `16/25` üretim hattını asenkron işe çevirmeyi gerektirir; sözleşme ve golden paketini etkiler |

## 3. Tema katmanı

> ### ⚠️ §3 GEÇERSİZ (2026-09-04)
>
> Palet, yarıçap ve gradyan kararları `2026-09-04-arayuz-pastel-design.md` ile
> değişti: iki çekirdek renk + bir vurgu (lila, elma yeşili, kil), renk kâğıdın
> kendisinde, yarıçap bir hiyerarşi aracı, koyu temada yüzeyler opak, metin
> tonları en kötü zemine karşı AA geçiyor. Aşağıdaki §3.2 tablosu ve §3.3
> yıkama tanımı **tarihsel kayıt**; güncel değerler `theme/tokens.ts`te ve
> yönü `DESIGN.md`de. §3.1'in değişmezi (bileşenler hex görmez) ve §3.4
> tipografisi geçerliliğini koruyor.


### 3.1 Yapı

```
src/theme/tokens.ts         palet + semantik token haritası (light & dark)
src/theme/ThemeProvider.tsx context, useTheme(), sistem/manuel mod
src/theme/typography.ts     font ölçeği + Instrument Serif yükleme
```

- `ThemeProvider` `useColorScheme()` ile sistem temasını izler.
- Manuel geçersiz kılma (`system` | `light` | `dark`) mevcut
  `src/lib/secure-storage.ts` üzerinden kalıcı saklanır.
- **Ekran dosyaları hex görmez.** Bütün renkler `useTheme()` üzerinden gelir. Bu,
  koyu tema varyantının "ikinci bir stil sayfası" olmadan çalışmasının tek yolu ve
  belgenin en önemli değişmezi.

### 3.2 Semantik token'lar

| Token | Light | Dark | Kullanım |
|---|---|---|---|
| `bg` | `#FBFAF9` | `#0E0E12` | sayfa zemini |
| `surface` | `#FFFFFF` | `rgba(255,255,255,.045)` | prompt kartı, liste satırı |
| `surfaceElevated` | `#FFFFFF` + gölge | `rgba(255,255,255,.07)` | yükseltilmiş kart |
| `border` | `#ECE9E6` | `rgba(255,255,255,.09)` | kart/buton kenarı |
| `text` | `#1B1A20` | `#F2F0EE` | birincil metin |
| `textMuted` | `#6E6A75` | `#A7A3AD` | ikincil metin, sanatçı adı |
| `textFaint` | `#A29EA8` | `#6E6A75` | overline, mikro not, süre |
| `inkButtonBg` | `#22212A` | `#EDEBE8` | birincil CTA zemini |
| `inkButtonText` | `#FBFAF9` | `#141318` | birincil CTA yazısı |
| `spotify` | `#1DB954` | `#1ED760` | Spotify eylem butonu |
| `warnBg` / `warn` | `#FDF3DA` / `#8A6A18` | `#2A2412` / `#D9BE72` | "henüz Spotify'da yok" rozeti |
| `danger` | `#CF222E` | `#FF6B6B` | silme, hata |
| `success` | `#1F9254` | `#4ED88A` | ✓ dairesi |
| `gradientA/B/C` | `#C9BFE8` / `#C7E3CE` / `#F3D9D4` | `#2A2440` / `#1E3028` / `#33262A` | zemin blob'ları |
| `chipBg[n]` / `chipText` | pastel set | doygunluğu düşürülmüş set | öneri chip'leri |
| `swatch[n]` | pastel set (6 renk) | doygunluğu düşürülmüş set (6 renk) | parça satırı karesi |

**Birincil CTA koyu temada ters çevrilir.** Light'ta koyu lacivert bir buton
(`#22212A`) açık zeminde güçlü bir çapa; koyu temada aynı buton neredeyse siyah
zemine gömülür ve tıklanabilirlik sinyali kaybolur. Bu yüzden `inkButtonBg` koyu
temada açık, `inkButtonText` koyu olur. İkincil butonlar ("Yenile", "Arşive dön")
her iki temada şeffaf zemin + `border`.

**Spotify yeşili iki temada da yeşildir.** Marka rengi; ton koyu temada bir
kademe açılır (`#1ED760` — Spotify'ın kendi koyu tema değeri) ama hue korunur.

### 3.3 Gradyan zemin

`src/components/Gradient.tsx`: üst üste bindirilmiş üç `expo-linear-gradient`,
her biri farklı açıda, şeffaf duraklarla. Renkler `gradientA/B/C` token'larından.
Gerçek radyal blob değil; kabul edilen yaklaşım (bkz. §2). Ekran başına yoğunluk
parametresi alır — prompt ekranı üstten, "Üretiliyor" ekranı ortadan, "Gönderildi"
ekranı alttan yayılır.

### 3.4 Tipografi

| Rol | Font | Ölçü | Kullanım |
|---|---|---|---|
| `display` | Instrument Serif Italic | 28/34 | "Ne hissediyorsun?", "Spotify'a gönderildi" |
| `quote` | Instrument Serif Italic | 22/30 | "Üretiliyor" ekranındaki alıntı |
| `sectionTitle` | Instrument Serif (düz) | 20/26 | ekran içi bölüm başlığı — "Hesap", "Spotify", "Görünüm", "Veri ve gizlilik" |
| `titleBold` | sistem, 700 | 24/30 | playlist başlığı |
| `bodyL` / `body` / `small` / `micro` | sistem | 16 / 15 / 13 / 11 | |
| `overline` | sistem, 500 | 11, letterSpacing 3, uppercase | "UNDERTONE", "ÜRETİLİYOR", "RUH HÂLİ EŞLEŞTİRİLİYOR" |

Gövde metni sistem fontunda kalır (SF / Roboto): Türkçe diakritik kapsamı sorunsuz
ve ek font dosyası maliyeti yok.

**2026-08-27 güncellemesi.** Kural önce "serif YALNIZCA display rolünde"ydi ve
ayarlar ekranı bu yüzden tamamen sistem fontundaydı; ekranda görüldüğünde
uygulamanın kimliğinden kopuk duruyordu (kullanıcı gözlemi). `sectionTitle`
eklendi: serif ama **italik değil** — italik `display` rolüne ait ve o rolün
tekilliği korunuyor. Instrument Serif tek ağırlıklı (400), yani bu başlık kalın
olamaz; 20px düz serif 24px sans-bold'dan daha sakin duruyor. Kuralın ASIL amacı
(gövde metninde serif yok) değişmedi.

## 4. Ekranlar

`_layout.tsx`: native header **kapatılıyor** (`headerShown: false`). Mockup'ın her
ekranı kendi başlığını ve gezinme kontrolünü taşıyor; native başlık çubuğu hem
fazlalık hem gradyan zemini kesiyor. `ThemeProvider`, font yükleme ve
`SafeAreaView` bu dosyada kurulur. `StatusBar` stili aktif temadan türer.

### 4.1 Prompt ekranı — `src/app/index.tsx` (yeniden yazım)

- Üst satır: `UNDERTONE` overline (sol) · ayarlar ikonu · arşiv ikonu (sağ).
  **2026-08-27 güncellemesi:** önce "● bağlı" metni ve `Arşiv` metin bağlantısı
  vardı; ikisi de ikona döndü (`⚙` ve `▤`). Bağlantı durumu KAYBOLMADI — ayarlar
  ikonunun sağ üstünde renkli bir rozet olarak duruyor, çünkü Spotify bağlı
  değilse üretim çalışmıyor ve bu bilgi görünür kalmalı. Erişilebilirlik etiketi
  durumu yazıyor ("Ayarlar — Spotify bağlı"), ekran okuyucu için tek kaynak o.
  Glifler emoji değil (Geometric Shapes / Miscellaneous Symbols): renkli emoji bu
  tipografik dilin içinde yabancı durur ve tema rengini almaz.
- `display` italik: "Ne hissediyorsun?"
- `surfaceElevated` kart içinde çok satırlı `TextInput`, iki satırlık placeholder.
- Öneri **chip'leri**: kısa ifadeler ("gece yürüyüşü", "tanımadığım şarkılar",
  "sonlara doğru yoğunlaşan", "pazar sabahı"), her biri `chipBg[n]`'den farklı bir
  pastel. **Chip'e basmak prompt'a ekler**, tamamını ezmez — bugünkü davranış tam
  cümleleri değiştiriyordu; chip'ler cümle parçası olduğu için ekleme doğru
  semantik.
- Altta CTA "Playlist oluştur" (`inkButton`) + altında `micro` not: "Son 4
  haftalık dinleme geçmişiyle harmanlanır".
- **Geçmiş listesi bu ekrandan kalkar** → §4.5 Arşiv. Mockup'ın sakinliği ana
  ekranda tek bir eylem bırakmayı gerektiriyor.
- Çıkış yap `settings/integrations`'a taşınır.

### 4.2 Üretiliyor — `src/components/GeneratingScreen.tsx` (yeni)

**Ayrı route değil.** `index.tsx` içinde `create.isPending` iken tam ekran
render edilir. Gerekçe: mutation durumu başka bir route'ta yaşamaz; ayrı ekran
yapmak üretim durumunu global bir store'a taşımayı, geri tuşu ve derin bağlantı
hallerini de çözmeyi gerektirirdi. Bileşen ayrı dosyada durur, `index.tsx`
şişmez.

- Overline "ÜRETİLİYOR", ortada gradyan.
- `quote` italik: **kullanıcının kendi prompt'u**. LLM'in yorumu senkron
  `POST /generations` bitene kadar mevcut değil; mockup'ın alıntı kompozisyonu
  korunur ama uydurma metin yazılmaz.
- Altında: "Dinleme geçmişindeki N şarkı bu ruh hâliyle karşılaştırılıyor" —
  N zaten `ListeningOverview`'dan geliyor (`top_tracks` + `recently_played_count`),
  ekran açılmadan önce cache'te.
- En altta overline "RUH HÂLİ EŞLEŞTİRİLİYOR" + **belirsiz (indeterminate)
  ilerleme çubuğu** ve **değişen aşama etiketi**: "isteğin okunuyor" (0–3 sn) → "adaylar
  toplanıyor" (3–12 sn) → "liste sıralanıyor" (12 sn+). Mockup'ın `16 / 25` sayacı
  **yazılmaz** — sahte sayı olurdu. Etiketler yalnızca geçen süreye bağlı ve öyle
  oldukları gizlenmez: hiçbiri sayısal ölçüm ya da backend durumu gibi sunulmaz.
  Eşikler üretim hattının gözlenen tipik süresine göre seçilir; kesin değerler
  uygulama sırasında canlı bir üretimle ayarlanır.

### 4.3 Playlist — `src/app/result/[id].tsx` (yeniden yazım)

- Üst satır: `←` geri, `⋯` menü (menüde: Playlist'i sil — mevcut onay diyaloğu ve
  metni aynen korunur).
- `titleBold` başlık = `playlist.title`.
- Meta satırı: "25 şarkı · 1 sa 34 dk · isteğinden üretildi". Süre bilgisi yoksa
  (eski playlist'ler, `duration_ms = null`) orta parça düşer: "25 şarkı ·
  isteğinden üretildi".
- Yan yana iki buton: yeşil pill "Spotify'a gönder" (zaten aktarılmışsa "Spotify'da
  güncelle"; bağlı değilse pasif + mevcut ipucu metni korunur) ve outline "Yenile"
  (aynı prompt'la yeni üretim başlatır → §4.2 ekranı).
- Rozet: `provider_playlist_id` yoksa `warnBg`/`warn` ile "Bu liste henüz
  Spotify'da yok"; varsa `textFaint` ile sakin bir "Spotify'da bir kopyası var".
  İkinci hâl bir uyarı değil, durum bilgisi — bu yüzden amber değil.
- Liste satırı: `swatch[hash(artist_name)]` kare · parça adı (`body`) · sanatçı
  (`small`, `textMuted`) · sağda süre (`micro`, `textFaint`, tabular-nums).

### 4.4 Gönderildi — `src/components/ExportSuccess.tsx` (yeni)

Ayrı route değil; `result` ekranında export başarılı olduğunda tam ekran render
edilir (export sonucu o ekranın mutation'ında yaşıyor).

- `success` renginde ✓ dairesi, `display` italik "Spotify'a gönderildi".
- Açıklama: N şarkının hangi listeye yazıldığı + "Buradan yaptığın her yenileme
  oradaki listeyi de değiştirir".
- `inkButton` "Spotify'da aç" (`Linking.openURL`), outline "Arşive dön".
- **Mockup'ta olmayan ama kaybedilmeyecek bilgi** — bugünkü ekranın taşıdığı iki
  şey buraya iner:
  - Atlanan parçalar: "3 şarkı Spotify'da bulunamadı" özeti + açılır detay
    (mevcut `SKIP_REASONS` metinleri korunur).
  - "Spotify playlist'i herkese açık oluşturuyor" uyarısı ve gizleme talimatı.

### 4.5 Arşiv — `src/app/archive.tsx` (yeni)

`index.tsx`'ten taşınan geçmiş üretim listesi, yeni stille: kart + swatch +
"25 şarkı · 2 gün önce". Silme akışı (onay diyaloğu, 404'ü sessiz tazeleme) aynen
taşınır — davranış değişmez, yalnızca yer ve stil değişir.

### 4.6 Yeniden tasarlanmayan ekranlar

`src/app/login.tsx` ve `src/app/settings/integrations.tsx` **yeniden
tasarlanmıyor**, yalnızca tema token'larına geçiriliyor. Gerekçe: kapsamı
büyütmemek, ama iki ekranın eski hex paletiyle kalıp koyu temada bozuk
görünmesini de engellemek. `settings/integrations` ek olarak tema seçicisini
(sistem / açık / koyu) ve "Çıkış yap"ı barındırır.

## 5. Paylaşılan bileşenler

```
src/components/Gradient.tsx            katmanlı gradyan zemin
src/components/ui/Button.tsx           ink | spotify | outline varyantları
src/components/ui/Chip.tsx
src/components/ui/Card.tsx
src/components/ui/Badge.tsx
src/components/ui/Overline.tsx
src/components/ui/ProgressBar.tsx      belirsiz (indeterminate)
src/components/ui/TrackRow.tsx
src/lib/format.ts                      formatDuration, totalDuration, swatchIndexFor
```

Her biri tek işli ve token'lardan beslenir. `src/lib/format.ts` **saf** tutulur:
`formatDuration(ms)` → `"3:44"`, `totalDuration(items)` → `"1 sa 34 dk"`,
`swatchIndexFor(name, paletteSize)` → deterministik indeks.

## 6. Backend eklemesi: `duration_ms`

Mockup'ın istediği `3:44` ve `1 sa 34 dk` için gereken tek veri. `duration_ms`
sağlayıcıdan alınıp öneri motoruna kadar taşınıyor
(`services/recommendation/models.py`, `generation/pipeline.py`) ama
`generated_playlist_items` tablosuna yazılmıyor.

Değişiklikler:

1. `app/models/generation.py` → `GeneratedPlaylistItem.duration_ms: int | None`
2. **Migration 0009** — nullable kolon ekleme, veri taşıma yok
3. `app/schemas/generation.py` → `PlaylistItem.duration_ms: int | None = None`
4. `app/services/generation/pipeline.py` → seçilen parçanın `duration_ms`'ini
   playlist öğesine yazması
5. `apps/mobile/src/lib/types.ts` → `PlaylistItem.duration_ms`

Geriye dönük: eski playlist'lerde `null` kalır, arayüz süreyi gizler (§4.3).
Başka backend değişikliği **yok**.

## 7. Doğrulama

- Mobilde test paketi yok (`package.json`: "mobil testleri Faz 6'da"). Bu iş için
  test altyapısı **kurulmuyor** — kapsamı ikiye katlardı. Bunun yerine saf mantık
  (`src/lib/format.ts`, token seçimi) saf fonksiyonlarda tutulur ki Faz 6'da
  test edilebilsin.
- Kapı: `pnpm -r typecheck` ve `pnpm -r lint` sıfır hata.
- Backend: `duration_ms` için mevcut pytest paketine şema alanı testi + migration
  `upgrade`/`downgrade` testi. `uv run pyright` sıfır hata (doğru komut budur;
  bkz. `docs/ONERI_MOTORU_DURUM.md` §6).
- Görsel kanıt: dört ekranın **light ve dark** ekran görüntüleri expo web'den
  alınıp kullanıcıya sunulur. Tema doğruluğu gözle onaylanmadan iş bitmiş
  sayılmaz.

## 8. Kapsam dışı / ertelenen

- **Asenkron üretim ve gerçek ilerleme.** `POST /generations` senkron kalır;
  gerçek `16/25` sayacı ve canlı yorum metni asenkron iş + polling/SSE gerektirir.
  Ayrı bir iş olarak alınacak.
- **LLM yorumunun ekranda gösterilmesi.** `parsed_intent` API yanıtında zaten var
  ama mockup'ta yeri yok; `⋯` menüsüne "Nasıl yorumlandı?" olarak sonra eklenir.
- **Animasyon ve geçişler.** Reanimated projede var; bu iş statik kompozisyonu
  ve temayı kuruyor. Ekran geçiş animasyonları ve gradyan hareketi ayrı iş.
- **Erişilebilirlik denetimi.** `accessibilityRole`/`accessibilityLabel` mevcut
  yerlerde korunur ve yeni butonlara eklenir, ama kontrast oranlarının sistematik
  WCAG denetimi bu işin parçası değil.
- **Öneri motoru açık işleri.** `wildcard`/`deep_cut` sıfır verimi, betimleme
  doldurması vb. bu işten tamamen bağımsız (`docs/ONERI_MOTORU_DURUM.md` §5).

## 9. Riskler

| Risk | Karşılık |
|---|---|
| `expo-linear-gradient` mesh taklidi mockup'ın yumuşaklığını tutmayabilir | Katman sayısı ve durak opaklıkları ayarlanabilir; tutmazsa `react-native-svg` radyal blob'a geçiş token katmanını değiştirmez, yalnızca `Gradient.tsx`'i |
| Koyu temada pastel swatch ve chip renkleri okunabilirliği düşürebilir | Ayrı bir doygunluğu düşürülmüş set; görsel kanıt adımında (§7) gözle doğrulanır |
| Native header'ın kapatılması `login` / `integrations` gezinmesini bozabilir | Bu iki ekran kendi geri kontrolünü alır; token geçişiyle aynı adımda yapılır |
| Instrument Serif Türkçe diakritiklerinde eksik olabilir | Font yüklendikten sonra "ş ğ ı İ â" ekran görüntüsüyle doğrulanır; eksikse Playfair Display'e geçilir (karar §2'de alternatif olarak duruyor) |
