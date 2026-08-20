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
  style?: StyleProp<ViewStyle>;
}

export function Card({ children, elevated = false, style }: CardProps) {
  const { palette } = useTheme();

  return (
    <View
      style={[
        styles.card,
        {
          backgroundColor: elevated ? palette.surfaceElevated : palette.surface,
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
