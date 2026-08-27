/**
 * Üç varyantlı buton (spec: arayuz-yenileme §5).
 *
 * `ink` birincil CTA — koyu temada TERS çevrilir, `inkButtonBg`/`inkButtonText`
 * token'ları bunu kendiliğinden yapıyor (spec §3.2).
 * `spotify` marka rengi, `outline` ikincil eylem (şeffaf zemin + kenar).
 * `danger` yıkıcı eylem (hesap silme onayı) — kırmızı zemin, kullanıcı ne
 * yaptığını butona bakarak anlasın.
 */

import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import type { StyleProp, ViewStyle } from 'react-native';

import { useTheme } from '@/theme/ThemeProvider';
import { radius, space } from '@/theme/tokens';
import { type } from '@/theme/typography';

export type ButtonVariant = 'ink' | 'spotify' | 'outline' | 'danger';

interface ButtonProps {
  label: string;
  onPress: () => void;
  variant?: ButtonVariant;
  disabled?: boolean;
  loading?: boolean;
  accessibilityLabel?: string;
  style?: StyleProp<ViewStyle>;
}

export function Button({
  label,
  onPress,
  variant = 'ink',
  disabled = false,
  loading = false,
  accessibilityLabel,
  style,
}: ButtonProps) {
  const { palette } = useTheme();
  const off = disabled || loading;

  const surface: ViewStyle =
    variant === 'ink'
      ? { backgroundColor: palette.inkButtonBg }
      : variant === 'spotify'
        ? { backgroundColor: palette.spotify }
        : variant === 'danger'
          ? { backgroundColor: palette.danger }
          : { backgroundColor: 'transparent', borderWidth: 1, borderColor: palette.border };

  // Renk yine token'dan: bu bileşen de hex görmüyor (spec §3.1 değişmezi).
  const labelColor =
    variant === 'ink'
      ? palette.inkButtonText
      : variant === 'spotify'
        ? palette.spotifyText
        : variant === 'danger'
          ? palette.dangerText
          : palette.text;

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel ?? label}
      accessibilityState={{ disabled: off }}
      disabled={off}
      onPress={onPress}
      style={[styles.base, surface, off && styles.off, style]}
    >
      {loading ? (
        <ActivityIndicator color={labelColor} />
      ) : (
        // Sarmalayıcı View: `numberOfLines` olmadan uzun etiket butonu şişiriyor.
        <View style={styles.labelBox}>
          <Text numberOfLines={1} style={[type.body, styles.label, { color: labelColor }]}>
            {label}
          </Text>
        </View>
      )}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  base: {
    minHeight: 48,
    paddingHorizontal: space.lg,
    borderRadius: radius.pill,
    alignItems: 'center',
    justifyContent: 'center',
  },
  labelBox: { flexDirection: 'row', alignItems: 'center' },
  label: { fontWeight: '600' },
  off: { opacity: 0.45 },
});
