/**
 * Tipografi ölçeği (spec: arayuz-yenileme §3.4).
 *
 * Serif display ve BÖLÜM BAŞLIĞI rollerinde (`display`, `quote`, `sectionTitle`).
 * GÖVDE metni sistem fontunda kalıyor (SF / Roboto): Türkçe diakritik kapsamı
 * sorunsuz ve ek font dosyası maliyeti yok. Kuralın asıl amacı buydu; başlıklarda
 * serif kullanmak onu delmiyor (2026-08-27, spec §3.4 güncellendi).
 *
 * Renk burada YOK — ölçek ve ağırlık temadan bağımsız. Renk çağıran taraftan
 * `useTheme().palette` ile gelir.
 */

import {
  InstrumentSerif_400Regular,
  InstrumentSerif_400Regular_Italic,
} from '@expo-google-fonts/instrument-serif';
import { useFonts } from 'expo-font';
import type { TextStyle } from 'react-native';

export const fontFamily = {
  serif: 'InstrumentSerif_400Regular',
  serifItalic: 'InstrumentSerif_400Regular_Italic',
} as const;

/**
 * Instrument Serif'i yükler. `[loaded, error]` döner; `_layout` yükleme bitene
 * kadar bekler, aksi halde serif başlıklar sistem fontunda bir kare parlıyor.
 */
export function useAppFonts(): [boolean, Error | null] {
  return useFonts({
    [fontFamily.serif]: InstrumentSerif_400Regular,
    [fontFamily.serifItalic]: InstrumentSerif_400Regular_Italic,
  });
}

export const type = {
  /** "Ne hissediyorsun?", "Spotify'a gönderildi" */
  display: {
    fontFamily: fontFamily.serifItalic,
    fontSize: 28,
    lineHeight: 34,
  },
  /** "Üretiliyor" ekranındaki alıntı */
  quote: {
    fontFamily: fontFamily.serifItalic,
    fontSize: 22,
    lineHeight: 30,
  },
  /**
   * Ekran içi bölüm başlığı: "Hesap", "Spotify", "Görünüm", "Veri ve gizlilik".
   *
   * Serif ama İTALİK DEĞİL: italik `display` rolüne ait ve o rolün tekilliğini
   * korumak istiyoruz. Instrument Serif'in tek ağırlığı 400, yani bu başlık kalın
   * olamaz -- 20px düz serif, 24px sans-bold'dan daha sakin duruyor ve ayarlar
   * ekranını uygulamanın kimliğine bağlıyor (2026-08-27 kararı, spec §3.4 notu).
   */
  sectionTitle: {
    fontFamily: fontFamily.serif,
    fontSize: 20,
    lineHeight: 26,
  },
  /** playlist başlığı */
  titleBold: {
    fontSize: 24,
    lineHeight: 30,
    fontWeight: '700',
  },
  bodyL: {
    fontSize: 16,
    lineHeight: 23,
  },
  body: {
    fontSize: 15,
    lineHeight: 21,
  },
  small: {
    fontSize: 13,
    lineHeight: 18,
  },
  micro: {
    fontSize: 11,
    lineHeight: 16,
  },
  /**
   * "UNDERTONE", "ÜRETİLİYOR", "RUH HÂLİ EŞLEŞTİRİLİYOR".
   *
   * `textTransform: 'uppercase'` KASITLA YOK: İngilizce kuralı uyguluyor ve Türkçe
   * "i"yi noktasız "I" yapıyor ("ÜRETILIYOR"). Çeviriyi `Overline` bileşeni
   * `upperTr` ile yapıyor.
   */
  overline: {
    fontSize: 11,
    lineHeight: 16,
    fontWeight: '500',
    letterSpacing: 3,
  },
} as const satisfies Record<string, TextStyle>;
