/**
 * Semantik renk token'ları (spec: arayuz-yenileme §3.2).
 *
 * Bu dosya ve `ThemeProvider` dışında hiçbir yerde renk sabiti YOK. Bu, koyu tema
 * varyantının "ikinci bir stil sayfası" olmadan çalışmasının tek yolu ve tasarım
 * belgesinin en önemli değişmezi (spec §3.1).
 *
 * Palet nesneleri değil, `Palette` arayüzünün iki örneği: yeni bir token eklemek
 * her iki temada da doldurulmasını zorunlu kılıyor.
 */

/** Chip ve swatch dizilerinin uzunluğu; `swatchIndexFor` modülüsü bunu kullanır. */
export const SWATCH_COUNT = 6;
export const CHIP_COUNT = 6;

export interface Palette {
  /** sayfa zemini */
  bg: string;
  /** prompt kartı, liste satırı */
  surface: string;
  /** yükseltilmiş kart */
  surfaceElevated: string;
  /**
   * Modal sayfa yüzeyi — **opak olmak zorunda** (2026-08-29'da koyu temada
   * görüldü).
   *
   * `surfaceElevated` koyu temada `rgba(255,255,255,0.07)`: uygulamanın kendi
   * gradyanı üstünde duran satır içi kartlar için doğru, ama bir `Modal` içinde
   * altındaki parça listesi kartın İÇİNDEN geçiyor ve seçenekler okunamıyor.
   * Açık temada sorun görünmüyordu çünkü orada `surfaceElevated` zaten `#FFFFFF`.
   *
   * Koyu değer, saydam kartın düz zemin (`bg`) üstündeki bileşkesi: görünüm
   * korunuyor, saydamlık kalkıyor.
   */
  sheetBg: string;
  /** kart/buton kenarı */
  border: string;
  /** birincil metin */
  text: string;
  /** ikincil metin, sanatçı adı */
  textMuted: string;
  /** overline, mikro not, süre */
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
   * değişmezi delinirdi. `inkButtonText`'in Spotify karşılığı.
   */
  spotifyText: string;
  /**
   * Yıkıcı butonun yazısı. `spotifyText` ile aynı gerekçe: `danger` zemininin
   * üstüne bir renk gerekiyor ve bileşenin hex görmemesi gerekiyor.
   */
  dangerText: string;
  /** "henüz Spotify'da yok" rozeti zemini */
  warnBg: string;
  /** "henüz Spotify'da yok" rozeti yazısı */
  warn: string;
  /** silme, hata */
  danger: string;
  /** ✓ dairesi */
  success: string;
  /** zemin blob'ları */
  gradientA: string;
  gradientB: string;
  gradientC: string;
  /** öneri chip'leri — uzunluk `CHIP_COUNT` */
  chipBg: readonly string[];
  chipText: string;
  /** parça satırı karesi — uzunluk `SWATCH_COUNT` */
  swatch: readonly string[];
  /**
   * `surfaceElevated`'in light temadaki gölgesi (spec §3.2: "#FFFFFF + gölge").
   * Koyu temada gölge görünmez; orada yükseklik zemin opaklığıyla anlatılıyor.
   */
  shadow: string;
  /** Yükseltilmiş yüzeyin gölge yoğunluğu; koyu temada 0. */
  shadowOpacity: number;
  /**
   * Maskot (discman) renkleri. Bileşen hex görmüyor (§3.1 değişmezi) ve maskot
   * temayla birlikte değişiyor: açık temada gümüş bir cihaz, koyu temada koyu
   * gövde. LCD ekranı iki tonu 90'ların yeşil sıvı kristalini taklit ediyor —
   * yüzün orada yaşaması BMO göndermesinin da taşıyıcısı.
   */
  deviceBody: string;
  deviceEdge: string;
  screenBg: string;
  screenInk: string;
  cable: string;
  /**
   * Modal arkasındaki karartma. Koyu temada daha yoğun: zaten koyu bir zeminin
   * üstünde ince bir perde, altındaki ekranı hâlâ okunur bırakır ve menünün
   * odağı ele aldığı anlaşılmaz.
   */
  scrim: string;
}

export const lightPalette: Palette = {
  bg: '#FBFAF9',
  surface: '#FFFFFF',
  surfaceElevated: '#FFFFFF',
  sheetBg: '#FFFFFF',
  border: '#ECE9E6',
  text: '#1B1A20',
  textMuted: '#6E6A75',
  textFaint: '#A29EA8',
  inkButtonBg: '#22212A',
  inkButtonText: '#FBFAF9',
  spotify: '#1DB954',
  spotifyText: '#FFFFFF',
  dangerText: '#FFFFFF',
  warnBg: '#FDF3DA',
  warn: '#8A6A18',
  danger: '#CF222E',
  success: '#1F9254',
  gradientA: '#C9BFE8',
  gradientB: '#C7E3CE',
  gradientC: '#F3D9D4',
  chipBg: ['#EDE7F8', '#E2F0E6', '#FBEAE4', '#E6EEF8', '#F8F0DC', '#F4E6F1'],
  chipText: '#3A3646',
  swatch: ['#C9BFE8', '#C7E3CE', '#F3D9D4', '#CBD9EC', '#EFE0B8', '#E5CFE2'],
  shadow: '#1B1A20',
  shadowOpacity: 0.06,
  deviceBody: '#D9D5D1',
  deviceEdge: '#8F8A85',
  screenBg: '#33453A',
  screenInk: '#CFE8C4',
  cable: '#4A4750',
  scrim: 'rgba(27, 26, 32, 0.35)',
};

/**
 * Koyu tema.
 *
 * Birincil CTA TERS ÇEVRİLİR (spec §3.2): light'ta koyu lacivert buton açık zeminde
 * güçlü bir çapa, koyu temada aynı buton neredeyse siyah zemine gömülür ve
 * tıklanabilirlik sinyali kaybolur.
 *
 * Spotify yeşili iki temada da yeşil; ton bir kademe açılıyor (#1ED760 — Spotify'ın
 * kendi koyu tema değeri) ama hue korunuyor.
 *
 * `chipBg` ve `swatch` ayrı, doygunluğu düşürülmüş setler: light pastelleri koyu
 * zeminde üzerindeki metni okunamaz hale getiriyor (spec §9 riski).
 */
export const darkPalette: Palette = {
  bg: '#0E0E12',
  surface: 'rgba(255,255,255,0.045)',
  surfaceElevated: 'rgba(255,255,255,0.07)',
  sheetBg: '#1F1F23',
  border: 'rgba(255,255,255,0.09)',
  text: '#F2F0EE',
  textMuted: '#A7A3AD',
  textFaint: '#6E6A75',
  inkButtonBg: '#EDEBE8',
  inkButtonText: '#141318',
  spotify: '#1ED760',
  // Açılmış yeşilin üstünde beyaz kontrastı düşürüyor; koyu yazı okunur kalıyor.
  spotifyText: '#0B1F12',
  // Koyu temanın `danger`ı açılmış bir kırmızı (#FF6B6B); üstünde beyaz kontrastı
  // düşük kalıyor, koyu yazı okunur -- `spotifyText` ile aynı gerekçe.
  dangerText: '#2A0F0F',
  warnBg: '#2A2412',
  warn: '#D9BE72',
  danger: '#FF6B6B',
  success: '#4ED88A',
  gradientA: '#2A2440',
  gradientB: '#1E3028',
  gradientC: '#33262A',
  chipBg: ['#2C2740', '#1F2E26', '#33262A', '#222C38', '#332E20', '#2F2530'],
  chipText: '#DCD8E2',
  swatch: ['#5A4E7A', '#3E5C48', '#6B4A44', '#44536B', '#6B5C34', '#5E4658'],
  shadow: '#000000',
  shadowOpacity: 0,
  deviceBody: '#3A3740',
  deviceEdge: '#8C8794',
  screenBg: '#0E1A12',
  screenInk: '#7ED9A0',
  cable: '#9A94A2',
  scrim: 'rgba(0, 0, 0, 0.6)',
};

/** Çözümlenmiş tema adı — sistem modu her zaman bu ikisinden birine düşer. */
export type ThemeName = 'light' | 'dark';

/** Kullanıcının seçimi; `system` cihazı izler. */
export type ThemeMode = 'system' | ThemeName;

export const palettes: Record<ThemeName, Palette> = {
  light: lightPalette,
  dark: darkPalette,
};

/** Ortak yerleşim ölçüleri; renk gibi bunlar da tek yerden gelmeli. */
export const radius = {
  sm: 8,
  md: 14,
  lg: 20,
  pill: 999,
} as const;

export const space = {
  xs: 4,
  sm: 8,
  md: 12,
  lg: 16,
  xl: 24,
  xxl: 32,
} as const;
