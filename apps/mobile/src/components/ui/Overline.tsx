/**
 * Overline etiketi (spec: arayuz-yenileme §5, §3.4).
 *
 * "UNDERTONE", "ÜRETİLİYOR", "RUH HÂLİ EŞLEŞTİRİLİYOR". Büyük harfe çevirmeyi bu
 * bileşen yapıyor, `textTransform` DEĞİL: CSS/JS'in İngilizce kuralı Türkçe "i"yi
 * noktasız "I" yapıp "ÜRETILIYOR" üretiyordu (bkz. `upperTr`). Çağıran metni normal
 * yazımıyla veriyor.
 */

import { Text } from 'react-native';
import type { StyleProp, TextStyle } from 'react-native';

import { upperTr } from '@/lib/format';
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

  return <Text style={[type.overline, { color }, style]}>{upperTr(children)}</Text>;
}
