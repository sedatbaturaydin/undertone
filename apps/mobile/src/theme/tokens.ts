/**
 * Semantik renk token'ları (yön: `DESIGN.md`, spec: arayuz-yenileme §3.2,
 * arayuz-pastel §2).
 *
 * Bu dosya ve `ThemeProvider` dışında hiçbir yerde renk sabiti YOK. Bu, koyu tema
 * varyantının "ikinci bir stil sayfası" olmadan çalışmasının tek yolu ve tasarım
 * belgesinin en önemli değişmezi (spec §3.1).
 *
 * Palet nesneleri değil, `Palette` arayüzünün iki örneği: yeni bir token eklemek
 * her iki temada da doldurulmasını zorunlu kılıyor.
 *
 * **Palet iki çekirdek + bir vurgu** (`DESIGN.md` §2): lila (yapı), elma yeşili
 * (olumlu), kil (dikkat). Nötr mürekkep bunlara ek. Eskiden chip'ler ve kareler
 * altı ayrı hue taşıyordu; renk artık yalnızca KİMLİK anlatıyor (sanatçı karesi),
 * o yüzden chip'ler tek tonda ve kare seti bu üç rengin iki tonundan kurulu.
 */

/** Sanatçı karesi dizisinin uzunluğu; `swatchIndexFor` modülüsü bunu kullanır. */
export const SWATCH_COUNT = 6;

export interface Palette {
  /** sayfa zemini: lila kırıklı kâğıt */
  bg: string;
  /** liste satırı, sayfa üstünde duran düz yüzey */
  surface: string;
  /** yükseltilmiş kart (prompt kartı) */
  surfaceElevated: string;
  /** modal sayfa yüzeyi */
  sheetBg: string;
  /**
   * Kart/yüzey kenarı. Yalnızca AYIRICI: bilgi taşımıyor, o yüzden 3:1 aranmıyor.
   * Basılabilir bir sınır (outline buton, odak) `borderStrong` kullanır.
   */
  border: string;
  /**
   * Basılabilir sınır ve odak göstergesi. Zemine karşı **en kötü noktada 3:1**
   * (WCAG 1.4.11): outline butonun kenarı o butonun var olduğunu söyleyen tek
   * şey, `border` tonu bunun için fazla soluk.
   */
  borderStrong: string;
  /** birincil metin */
  text: string;
  /** ikincil metin, sanatçı adı */
  textMuted: string;
  /**
   * Üçüncül metin: overline, mikro not, süre.
   *
   * 11px'te de bilgi taşıyor, o yüzden AA'yı **en kötü zeminde** geçmek zorunda:
   * iki gradyan katmanının üst üste bindiği yer dâhil (ölçüm spec arayuz-pastel
   * §2). Eski değer (`#A29EA8` / `#6E6A75`) düz zeminde bile AA'nın altındaydı.
   */
  textFaint: string;
  /** birincil CTA zemini */
  inkButtonBg: string;
  /** birincil CTA yazısı */
  inkButtonText: string;
  /** Spotify eylem butonu */
  spotify: string;
  /**
   * Spotify butonunun yazısı. Spec §3.2 tablosunda yok ama gerekli: aksi halde
   * `Button` içinde tek bir `#FFFFFF` kalırdı ve "hiçbir bileşen hex görmez"
   * değişmezi delinirdi.
   *
   * İKİ TEMADA DA KOYU: `#FFFFFF` Spotify yeşilinin üstünde 2,3:1 veriyor, yani
   * açık temada da AA'nın altındaydı (2026-09-04 ölçümü). Koyu yeşil yazı 6,4:1.
   */
  spotifyText: string;
  /** Yıkıcı butonun yazısı; `spotifyText` ile aynı gerekçe. */
  dangerText: string;
  /** vurgu: dikkat isteyen tek durum ("henüz Spotify'da yok") */
  warnBg: string;
  warn: string;
  /** silme, hata */
  danger: string;
  /** ✓ dairesi, "bağlı" noktası */
  success: string;
  /**
   * Zemin yıkaması: iki katman, iki ÇEKİRDEK renk (lila + elma yeşili).
   *
   * Üçüncü katman (`gradientC`, pembe) KALDIRILDI: üç hue'lu tam sayfa bir mesh,
   * amacı yazılamayan bir dekordu ve paleti gökkuşağına çeviriyordu. Kalan iki
   * katmanın işi ekranın AĞIRLIK MERKEZİNİ göstermek (bkz. `Gradient.tsx`).
   */
  gradientA: string;
  gradientB: string;
  /**
   * Yıkama katmanlarının ÜST SINIRI. Temaya bağlı, çünkü koyu zeminde aynı
   * opaklık görünmüyor, açık zeminde ise metnin altındaki tonu AA sınırının
   * altına indiriyor. Katmanlar bu değeri bir AĞIRLIKLA çarpıyor, yani iki
   * katman üst üste binse bile en kötü zemin bu değerle sınırlı ve ölçülmüş
   * (spec arayuz-pastel §2).
   */
  washOpacity: number;
  /** öneri chip'i: tek ton, çünkü chip bir kimlik taşımıyor (`DESIGN.md` §2) */
  chipBg: string;
  chipText: string;
  /**
   * Sanatçı karesi: üç çekirdek rengin iki tonu (uzunluk `SWATCH_COUNT`).
   *
   * Zemine karşı 3:1 ARANMIYOR: kare bilgi taşımıyor, yanındaki sanatçı adı
   * taşıyor. Kare yalnızca aynı sanatçıyı listede tanınır kılıyor.
   */
  swatch: readonly string[];
  /** Yükseltilmiş yüzeyin gölgesi. */
  shadow: string;
  /** Gölge yoğunluğu; koyu temada 0 (siyah üstünde siyah gölge görünmez). */
  shadowOpacity: number;
  /**
   * Maskot (discman) renkleri. Bileşen hex görmüyor (§3.1 değişmezi) ve maskot
   * temayla birlikte değişiyor. LCD ekranı ÇEKİRDEK 2'nin tonunda: 90'ların yeşil
   * sıvı kristali zaten elma yeşilinin komşusu, yani maskot palete bağlanıyor.
   */
  deviceBody: string;
  deviceEdge: string;
  screenBg: string;
  screenInk: string;
  cable: string;
  /** Modal arkasındaki karartma. */
  scrim: string;
}

export const lightPalette: Palette = {
  bg: '#F4F1F8',
  surface: '#FCFBFE',
  surfaceElevated: '#FFFFFF',
  sheetBg: '#FFFFFF',
  border: '#E4DEEF',
  borderStrong: '#7C7591',
  text: '#221F2B',
  textMuted: '#544F66',
  textFaint: '#66607A',
  inkButtonBg: '#241F33',
  inkButtonText: '#F7F4FB',
  spotify: '#1DB954',
  spotifyText: '#08240F',
  dangerText: '#FFFFFF',
  warnBg: '#F7E4D4',
  warn: '#7E4620',
  danger: '#B3243A',
  success: '#2E6B33',
  gradientA: '#CFC0EE',
  gradientB: '#CDE3B4',
  washOpacity: 0.3,
  chipBg: '#E8E0F7',
  chipText: '#3A3450',
  swatch: ['#CFC0EE', '#B3A0DE', '#D7E9BE', '#B6D493', '#F2DCC8', '#E2BC9C'],
  shadow: '#241F33',
  shadowOpacity: 0.07,
  deviceBody: '#DAD3E4',
  deviceEdge: '#7C7591',
  screenBg: '#2E3F33',
  screenInk: '#CDE8BC',
  cable: '#4A4458',
  scrim: 'rgba(34, 31, 43, 0.38)',
};

/**
 * Koyu tema.
 *
 * **Yüzeyler OPAK** (eskiden `rgba(255,255,255,.045)` idi). İki gerekçe:
 * saydam kart + altındaki renkli zemin birleşince metnin gerçek zemini
 * hesaplanamıyor ve `textFaint` AA'nın altına düşüyordu (2026-09-04 ölçümü,
 * en kötü nokta 3,28:1); ayrıca saydam yüzey kartı cam yapıyor, kimlik ise
 * kâğıt istiyor (`DESIGN.md` §1). `sheetBg`in opak olması zaten 2026-08-29'da
 * bu yüzden zorunlu olmuştu, kural şimdi bütün yüzeylere yayıldı.
 *
 * Birincil CTA TERS ÇEVRİLİR (spec §3.2): light'ta koyu buton açık zeminde güçlü
 * bir çapa, koyu temada aynı buton neredeyse siyah zemine gömülür ve
 * tıklanabilirlik sinyali kaybolur.
 *
 * Spotify yeşili iki temada da yeşil; ton bir kademe açılıyor (#1ED760,
 * Spotify'ın kendi koyu tema değeri) ama hue korunuyor.
 *
 * `swatch` ayrı ve doygunluğu düşürülmüş set: light pastelleri koyu zeminde
 * parlıyor ve listenin sakinliğini bozuyor.
 */
export const darkPalette: Palette = {
  bg: '#141019',
  surface: '#1C1825',
  surfaceElevated: '#232030',
  sheetBg: '#262232',
  border: '#302B3D',
  borderStrong: '#807A94',
  text: '#F1EEF7',
  textMuted: '#ABA4B9',
  textFaint: '#928BA2',
  inkButtonBg: '#EDE9F5',
  inkButtonText: '#1A1622',
  spotify: '#1ED760',
  spotifyText: '#08240F',
  // Koyu temanın `danger`ı açılmış bir kırmızı; üstünde beyaz kontrastı düşük
  // kalıyor, koyu yazı okunur (`spotifyText` ile aynı gerekçe).
  dangerText: '#2A0A11',
  warnBg: '#33251A',
  warn: '#E4B78F',
  danger: '#FF7A85',
  success: '#7FCB7C',
  gradientA: '#2E2549',
  gradientB: '#243620',
  washOpacity: 0.45,
  chipBg: '#2B2440',
  chipText: '#DDD6EE',
  swatch: ['#5A4C82', '#43356B', '#4C6640', '#3A5232', '#7A5C44', '#5F4432'],
  shadow: '#000000',
  shadowOpacity: 0,
  deviceBody: '#3B3546',
  deviceEdge: '#928BA2',
  screenBg: '#101A12',
  screenInk: '#8FDC93',
  cable: '#9A93A8',
  scrim: 'rgba(0, 0, 0, 0.62)',
};

/** Çözümlenmiş tema adı — sistem modu her zaman bu ikisinden birine düşer. */
export type ThemeName = 'light' | 'dark';

/** Kullanıcının seçimi; `system` cihazı izler. */
export type ThemeMode = 'system' | ThemeName;

export const palettes: Record<ThemeName, Palette> = {
  light: lightPalette,
  dark: darkPalette,
};

/**
 * Yarıçap ölçeği. Süs değil **hiyerarşi aracı** (`DESIGN.md` §3): her şey pill
 * olursa şekil hiçbir şey söylemiyor.
 *
 * `pill` YALNIZCA dolu buton ve chip'te. Outline buton `md` alıyor: pill "buna
 * basılır" demek, ve birincil eylemin ikincilden şekille de ayrılması gerekiyor.
 */
export const radius = {
  /** sanatçı karesi, ilerleme çubuğu: yapıştırılmış bir renk etiketi */
  xs: 4,
  /** rozet */
  sm: 8,
  /** menü, ikincil buton, sayfa satırı */
  md: 12,
  /** kart */
  lg: 18,
  /** dolu buton ve chip */
  pill: 999,
} as const;

/**
 * Boşluk ölçeği. Ritim bir araç: bölümler arası boşluk (`xxxl`) ile bölüm içi
 * boşluk (`md`) aynı olursa sayfa tek düz bir şerit gibi okunuyor.
 */
export const space = {
  xs: 4,
  sm: 8,
  md: 12,
  lg: 16,
  xl: 24,
  xxl: 32,
  /** bölüm ayıracı: başlık bloğu ile eylemler, eylemler ile liste arası */
  xxxl: 40,
} as const;
