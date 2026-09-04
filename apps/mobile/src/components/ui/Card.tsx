/**
 * Kart yüzeyi (spec: arayuz-yenileme §5).
 *
 * `elevated` light temada gölge ekler; koyu temada `shadowOpacity` 0 olduğu için
 * gölge kaybolur ve yükseklik bir kademe AÇIK bir yüzeyle anlatılır: siyah
 * üstünde siyah gölge görünmez, orada elevation'ı taklit etmek kirli bir hile
 * olurdu.
 *
 * Gölge yalnızca gerçekten YÜZEN iki şeyde var (prompt kartı, modal sayfalar);
 * liste kartları zeminde durup kenarla ayrılıyor. Her şey gölge taşırsa
 * yükseklik bir şey anlatmıyor (`DESIGN.md` §3).
 */

import { StyleSheet, View } from 'react-native';
import type { StyleProp, ViewStyle } from 'react-native';

import { useTheme } from '@/theme/ThemeProvider';
import { radius, space } from '@/theme/tokens';

interface CardProps {
  children: React.ReactNode;
  elevated?: boolean;
  /**
   * `Modal` içindeki sayfalar için bir kademe daha açık yüzey (`sheetBg`).
   *
   * 2026-08-29'da bu prop SAYDAMLIK yüzünden gerekmişti: koyu temada
   * `surfaceElevated` yarı saydamdı ve modal'ın altındaki liste kartın İÇİNDEN
   * geçiyordu. Yüzeyler 2026-09-04'te tamamen opak oldu, yani o hata sınıfı
   * kapandı; prop kalıyor çünkü modal her şeyin ÜSTÜNDE duruyor ve bir kademe
   * daha açık yüzey bunu söylüyor.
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
          // Daha SIKI gölge (eskiden 18 yarıçap / 8 offset): geniş yumuşak gölge
          // kartı sayfanın üstünde yüzdürüyordu ve `elevated` yalnızca iki yerde
          // var (prompt kartı, modal sayfalar). Yükseklik bir işaret olmalı, bir
          // his değil (`DESIGN.md` §3).
          shadowRadius: 12,
          shadowOffset: { width: 0, height: 4 },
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
