/**
 * Overline etiketi (spec: arayuz-yenileme §5, §3.4).
 *
 * "UNDERTONE", "ÜRETİLİYOR", "RUH HÂLİ EŞLEŞTİRİLİYOR". `textTransform` ölçekten
 * geliyor; çağıran metni büyük harfle yazmak zorunda değil.
 */

import { Text } from 'react-native';
import type { StyleProp, TextStyle } from 'react-native';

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

  return <Text style={[type.overline, { color }, style]}>{children}</Text>;
}
