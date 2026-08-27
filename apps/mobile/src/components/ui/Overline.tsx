/**
 * Overline etiketi (spec: arayuz-yenileme §5, §3.4).
 *
 * "undertone", "üretiliyor", "ruh hâli eşleştiriliyor".
 *
 * **2026-08-27: KÜÇÜK harf.** Arayüzün kendi sesi küçük harf — marka karakteri
 * kararı. Çevirmeyi `textTransform` DEĞİL bu bileşen yapıyor: CSS/JS'in İngilizce
 * kuralı Türkçe "İ"yi "i̇" (i + birleşen nokta) yapıyor (bkz. `lowerTr`). Çağıran
 * metni normal yazımıyla veriyor.
 *
 * `letterSpacing: 3` küçük harfle de duruyor: harf aralığı overline'ı bir etiket
 * olarak okutan şey, büyük harf değildi.
 */

import { Text } from 'react-native';
import type { StyleProp, TextStyle } from 'react-native';

import { lowerTr } from '@/lib/format';
import { useTheme } from '@/theme/ThemeProvider';
import { type } from '@/theme/typography';

interface OverlineProps {
  children: string;
  /** Varsayılan `textFaint`; vurgulanması gereken yerde `muted` verilebilir. */
  tone?: 'faint' | 'muted';
  style?: StyleProp<TextStyle>;
}

export function Overline({ children, tone = 'faint', style }: OverlineProps) {
  const { palette } = useTheme();
  const color = tone === 'muted' ? palette.textMuted : palette.textFaint;

  return <Text style={[type.overline, { color }, style]}>{lowerTr(children)}</Text>;
}
