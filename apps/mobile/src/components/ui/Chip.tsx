/**
 * Öneri chip'i (spec: arayuz-yenileme §5, §4.1; yön: `DESIGN.md` §2).
 *
 * **TEK TON.** Eskiden her chip `chipBg[n]`'den farklı bir pastel alıyordu.
 * Renk bu uygulamada kimlik anlatıyor (sanatçı karesi), chip'ler ise bir kimlik
 * taşımıyor: o yüzden farklı renkler bilgi değil gürültüydü ve aktif paleti altı
 * hue'ya çıkarıyordu. Chip'i chip yapan şey rengi değil, pill şekli ve boyutu.
 */

import { Pressable, StyleSheet, Text } from 'react-native';

import { useT } from '@/lib/i18n';
import { useTheme } from '@/theme/ThemeProvider';
import { radius, space } from '@/theme/tokens';
import { type } from '@/theme/typography';

interface ChipProps {
  label: string;
  onPress: () => void;
}

export function Chip({ label, onPress }: ChipProps) {
  const { palette } = useTheme();
  const { t } = useT();

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={t('a11y.suggestionChip', { phrase: label })}
      onPress={onPress}
      style={({ pressed }) => [
        styles.chip,
        { backgroundColor: palette.chipBg },
        pressed && styles.pressed,
      ]}
    >
      <Text style={[type.small, { color: palette.chipText }]}>{label}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  chip: {
    // 36pt: pill şekli korunuyor ama dokunma hedefi parmak için yeterli.
    minHeight: 36,
    justifyContent: 'center',
    paddingVertical: space.sm,
    paddingHorizontal: space.md + 2,
    borderRadius: radius.pill,
  },
  pressed: { opacity: 0.75 },
});
