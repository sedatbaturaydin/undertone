/**
 * Öneri chip'i (spec: arayuz-yenileme §5, §4.1).
 *
 * `index` paletten pastel seçer — sıra bilinçli: aynı ekranda yan yana duran
 * chip'ler farklı renk alsın diye çağıran sırayı veriyor, ada göre hash DEĞİL.
 */

import { Pressable, StyleSheet, Text } from 'react-native';

import { useTheme } from '@/theme/ThemeProvider';
import { CHIP_COUNT, radius, space } from '@/theme/tokens';
import { type } from '@/theme/typography';

interface ChipProps {
  label: string;
  index: number;
  onPress: () => void;
}

export function Chip({ label, index, onPress }: ChipProps) {
  const { palette } = useTheme();
  const background = palette.chipBg[index % CHIP_COUNT];

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${label} ifadesini isteğe ekle`}
      onPress={onPress}
      style={[styles.chip, { backgroundColor: background }]}
    >
      <Text style={[type.small, { color: palette.chipText }]}>{label}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  chip: {
    paddingVertical: space.sm,
    paddingHorizontal: space.md,
    borderRadius: radius.pill,
  },
});
