# Yerelleştirme: Türkçe ve İngilizce (2026-09-05)

Statü: **UYGULANDI ve tarayıcıda iki dilde doğrulandı.**

Uygulama Türkçe yazılmıştı ve metinler ekran dosyalarının içindeydi. Bu tur
mobil arayüzün tamamını iki dile açıyor: **Türkçe ve İngilizce**, cihaz dilini
izleyen bir `sistem` seçeneğiyle.

## 1. Kütüphane: `i18n-js` + `expo-localization`

Kütüphane seçimi kullanıcının kararı (2026-09-05). Üç seçenek sunuldu: elde
yazılmış tipli bir çözüm, `i18n-js`, `react-i18next`. Seçilen **`i18n-js`**
(~5KB, Expo'nun belgelediği yol) artı cihaz dilini okumak için
`expo-localization`.

**Kütüphanenin tek zayıf noktası kapatıldı.** `i18n.t('home.headng')` gibi bir
yazım hatası `i18n-js`de çalışma zamanında "missing translation" olarak görünür.
`lib/i18n.tsx` Türkçe sözlükten bir anahtar birleşimi TÜRETİYOR:

```ts
type TxKey = Leaves<typeof tr>;              // 254 yaprak anahtar
export function t(key: TxKey, options?): string
```

Yani anahtar güvenliği elde yazılmış bir çözümdeki kadar (`tsc` yakalıyor),
çoğulluk ve enterpolasyon ise kütüphaneden geliyor. Çoğul biçim nesneleri
(`{ one, other }`) yaprak sayılıyor, o yüzden çağıran `t('units.songs', { count })`
yazıyor.

**Sözlükler JSON değil TS.** İki gerekçe: JSON yorum taşımıyor (bu kod tabanının
her kararı yorumlu) ve JSON `en`in şeklini `tr`ye bağlayamıyor. `en: typeof tr`
sayesinde **eksik ya da fazla bir anahtar derleme hatası**: yarı çevrilmiş bir
ekran gönderilemiyor.

**Tek dinamik anahtar noktası** `labels.tag()`: ontology etiketleri sunucudan
geliyor, yani anahtar derlemede bilinemiyor. Listede olmayan etiket ham hâlinin
okunur biçimine düşüyor (`indie_folk` → `indie folk`), ekranda "missing
translation" görünmüyor.

## 2. Katmanlar

```
src/locales/tr.ts        şeklin tek kaynağı; TxKey buradan türüyor
src/locales/en.ts        typeof tr ile tipli
src/lib/i18n.tsx         i18n örneği, tipli t(), LocaleProvider, useT()
src/lib/labels.ts        SAYIları SÖZle birleştiren katman (useLabels)
src/lib/format.ts        saf mantık: sayı üretiyor, metin üretmiyor
```

**`format.ts` artık söz üretmiyor.** Eskiden "2 gün önce" ve "1 sa 34 dk" gibi
metinler oradaydı. Şimdi `relativeParts()` `{ unit: 'days', count: 2 }`
döndürüyor, sözü sözlük kuruyor. Gerekçe: bir tarihin hangi birime yuvarlandığı
dilden bağımsız, nasıl söylendiği ise değil. Dosyanın saflığı (React/tema/dil
importu yok) da böylece korunuyor; `AppLocale` yalnızca TİP olarak giriyor.

**Dile bağlı üç şey daha var, üçü de kod:**

1. **Küçük harf çevirisi.** `lowerTr` → `lowerFor(locale, value)`. Türkçe'de
   `toLowerCase()` noktalı "İ"yi "i̇" (i + birleşen nokta) yapıyor ve "I"yı
   "i"ye çeviriyor; İngilizce'de ise Türkçe eşlemesi ("I" → "ı") yanlış olurdu.
   Overline'ın küçük harf sesi bu fonksiyondan geçiyor (`DESIGN.md` §4).
2. **Tarih sırası.** Türkçe "1 Eylül", İngilizce "September 1". Sözlükte kalıp
   olarak: `date.dayMonth` = `%{day} %{month}` / `%{month} %{day}`.
   `Intl.DateTimeFormat` KULLANILMIYOR, gerekçesi eskisiyle aynı: Hermes'in Intl
   kapsamı platforma göre değişiyor ve eksik olduğunda sessizce İngilizce'ye
   düşüyor, yani tam da yerelleştirmenin çözmesi gereken sorunu geri getiriyor.
3. **Çoğul uyumu.** İngilizce sayıdan sonra uyum istiyor ("1 song" / "2 songs",
   "1 song wasn't found" / "2 songs weren't found"), Türkçe istemiyor. Türkçe
   sözlükte iki kategori aynı metni taşıyor: kopya değil, dilin kuralı.

**Metin değil ANAHTAR saklanıyor.** Hata durumları `useState`te yaşıyor
(`login.tsx`in sunucu hatası, `SlideDeck`in paylaşım hatası, `auth.ts`in
`authErrorKey`i, `feedback.ts`in `labelKey`i). Metin saklamak, kullanıcı bu arada
dili değiştirdiğinde ekranda bayat dilde bir cümle bırakırdı.

## 3. Dil değişimi ve React Compiler

`LocaleProvider` `ThemeProvider`ın kardeşi: `system | tr | en`, seçim
`chunkedSecureStorage`da (`undertone.locale`), cihaz dili
`expo-localization.getLocales()`ten.

**Tekilin `locale`ı render sırasında YAZILMIYOR.** İlk sürüm `useMemo` içinde
`i18n.locale = locale` yapıyordu ve React Compiler haklı olarak reddetti:
modül düzeyi bir değeri render'da değiştirmek eşzamanlı render altında kırılır.
Çözüm, dili SEÇENEK olarak geçirmek:

```ts
t: (key, options) => i18n.t(key, { locale, ...options })
```

Böylece ilk kare de doğru dilde çiziliyor. Tekil yine güncel tutuluyor ama bir
`useEffect`te: React dışındaki iki çağıran (`lib/spotify.ts`in hata metinleri)
modül düzeyi `t`yi kullanıyor ve bu çağrılar kullanıcı eylemiyle, mount'tan çok
sonra oluyor.

`tagLabel` dili PARAMETRE alıyor, tekilden okumuyor: effect bir kare geç kaldığı
için etiketler dil değişiminden sonraki ilk karede (ve ilk mount'ta,
kütüphanenin varsayılanı 'en' iken) yanlış dilde parlıyordu.

**Bileşenler `useT()` kullanıyor**, modül düzeyi `t`yi değil: context aboneliği
olmadan dil değişince yeniden render edilmezlerdi. `useLabels()` de aynı
gerekçeyle hook.

## 4. Dil seçicisi

Ayarlar ekranında, tema seçicisinin hemen altında ve **aynı bileşenle**:
`SegmentPicker` iki yerde kullanılıyor (tema ve dil), çünkü ikisi de aynı
görünmek ve aynı davranmak zorunda. `ThemePicker` bu tura kadar kendi kopyasıydı.

## 5. Tarayıcıda doğrulama (2026-09-05)

Web modunda, gerçek oturumla, beş ekran (prompt, arşiv, sonuç, rapor, ayarlar):

- **Dil değişimi canlı çalışıyor**, yeniden yükleme gerekmiyor: seçiciye
  basıldığında "ayarlar → settings", "Üyelik: 2 Ağustos 2026 → Member since
  August 2, 2026" (tarih sırası dâhil) anında değişiyor ve seçim kalıcı.
- **Üç mod da doğru**: `tr`, `en` ve `sistem` (tarayıcı `en-US` olduğu için
  İngilizce'ye çözüldü).
- **Eksik çeviri YOK**: beş ekranın hiçbirinde `[missing ... translation]` yok.
- **İngilizce ekranda Türkçe kalıntı yok** (tek istisna dil seçicisindeki
  "Türkçe", ki bir dil kendi adıyla yazılır).
- **Çoğul ve biçim doğru**: "25 songs · 1 hr 42 min · from your request",
  "25 songs · 1 day ago" (tekil "1 day", çoğul değil).
- **Kullanıcı içeriği çevrilmiyor**: kendi prompt'u, playlist başlığı, şarkı ve
  sanatçı adları olduğu gibi kalıyor.
- **Yatay taşma yok** ve **kontrast denetimi iki dilde de 0 başarısız** (metin
  uzunlukları değişti, satır kırılmaları değişti; renkler aynı kaldı).
- `tsc` + `eslint` temiz; sözlükte kullanılmayan anahtar yok (254 anahtar
  tarandı, tek ölü anahtar `common.retry` bulundu ve silindi).

## 6. Kapsam dışı (bilinçli)

- **Backend Türkçe konuşmaya devam ediyor.** `HTTPException(detail=...)` metinleri
  Türkçe. Arayüz artık bu metinleri BİRİNCİL mesaj olarak GÖSTERMİYOR: durum
  koduna göre kendi çevrilmiş cümlesini yazıyor (`exportErrorKey`,
  `authErrorKey`, "Bağlanamadı, tekrar dene."). Ham `detail` yalnızca sonuç
  ekranının yükleme hatasında, küçük ve sessiz bir teşhis satırında görünüyor.
  Tam çözüm `Accept-Language` + sunucu tarafı çeviri; ayrı bir tur.
- **Spotify'a yazılan playlist açıklaması Türkçe** (`"<istek>" isteğinden
  üretildi.`). Kullanıcının kendi Spotify hesabında görünüyor, yani gerçekten
  çevrilmesi gereken bir metin, ama sunucu tarafında ve kullanıcının dilini
  bilmesi gerekiyor. Backend turuyla birlikte.
- **Rapor ifadeleri ve etiketleri İngilizce kalıyor** (LLM üretiyor,
  `report/phrases.py` §Gerekçe: şemayı Türkçeleştirmek modele iki dil birden
  konuşturmak olurdu). Bu, İngilizce arayüzde bir kazanç, Türkçe arayüzde ise
  önceden verilmiş bir karar.
- **LLM istemleri zaten İngilizce** ve kullanıcının isteği hangi dilde
  yazıldıysa o dilde gidiyor (`llm_familiarity`: "The request may be in any
  language, most often Turkish or English"). Yani üretim iki dilde de çalışıyor,
  bu turda dokunulmadı.
- **Cihazda görülmedi**: `expo-localization` native bir modül, yani Android dev
  build'inin yeniden derlenmesi gerekiyor. Web modu dilin kendisini ve
  yerleşimi ölçüyor; cihazda ek olarak görülecek şey `getLocales()`in sistem
  dilini doğru okuması.
