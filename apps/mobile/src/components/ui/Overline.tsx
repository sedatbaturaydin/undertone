/**
 * Overline etiketi (spec: arayuz-yenileme §5, §3.4).
 *
 * "undertone", "üretiliyor", "ruh hâli eşleştiriliyor".
 *
 * **KÜÇÜK harf.** Arayüzün kendi sesi küçük harf, bir marka karakteri kararı
 * (`DESIGN.md` §5). Çevirmeyi `textTransform` DEĞİL `lowerFor` yapıyor: CSS ve
 * `toLowerCase()` İngilizce kuralını uyguluyor ve Türkçe "İ"yi "i̇" (i +
 * birleşen nokta) yapıyor. Küçültme DİLE bağlı olduğu için aktif dil
 * `useT()`den geliyor: İngilizce'de "I → ı" eşlemesi yanlış olurdu.
 *
 * `letterSpacing: 3` küçük harfle de duruyor: harf aralığı overline'ı bir etiket
 * olarak okutan şey, büyük harf değildi.
 */

import { Text } from 'react-native';
import type { StyleProp, TextStyle } from 'react-native';

import { lowerFor } from '@/lib/format';
import { useT } from '@/lib/i18n';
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
  const { locale } = useT();
  const color = tone === 'muted' ? palette.textMuted : palette.textFaint;

  return (
    <Text style={[type.overline, { color }, style]}>{lowerFor(locale, children)}</Text>
  );
}
