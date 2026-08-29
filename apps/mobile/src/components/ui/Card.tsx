/**
 * Kart yüzeyi (spec: arayuz-yenileme §5).
 *
 * `elevated` light temada gölge ekler (`surfaceElevated` = "#FFFFFF + gölge",
 * spec §3.2); koyu temada `shadowOpacity` 0 olduğu için gölge kaybolur ve
 * yükseklik yalnızca zemin opaklığıyla anlatılır — siyah üstünde siyah gölge
 * görünmez, orada elevation'ı taklit etmek kirli bir hile olurdu.
 */

import { StyleSheet, View } from 'react-native';
import type { StyleProp, ViewStyle } from 'react-native';

import { useTheme } from '@/theme/ThemeProvider';
import { radius, space } from '@/theme/tokens';

interface CardProps {
  children: React.ReactNode;
  elevated?: boolean;
  /**
   * `Modal` içindeki sayfalar için OPAK yüzey (`sheetBg`).
   *
   * Koyu temada `surfaceElevated` yarı saydam ve uygulamanın kendi gradyanı
   * üstünde doğru duruyor; bir modal'ın içindeyse altındaki liste kartın
   * İÇİNDEN geçiyor ve seçenekler okunamıyor (2026-08-29'da görüldü). Açık
   * temada fark yok — orada iki token da `#FFFFFF`.
   */
  sheet?: boolean;
  style?: StyleProp<ViewStyle>;
}

export function Card({ children, elevated = false, sheet = false, style }: CardProps) {
  const { palette } = useTheme();

  return (
    <View
      style={[
        styles.card,
        {
          backgroundColor: sheet
            ? palette.sheetBg
            : elevated
              ? palette.surfaceElevated
              : palette.surface,
          borderColor: palette.border,
        },
        elevated && {
          shadowColor: palette.shadow,
          shadowOpacity: palette.shadowOpacity,
          shadowRadius: 18,
          shadowOffset: { width: 0, height: 8 },
          // Android gölgeyi shadow* ile değil elevation ile çiziyor.
          elevation: palette.shadowOpacity > 0 ? 3 : 0,
        },
        style,
      ]}
    >
      {children}
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    borderWidth: 1,
    borderRadius: radius.lg,
    padding: space.lg,
  },
});
