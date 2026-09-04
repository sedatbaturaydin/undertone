/**
 * Dört varyantlı buton (spec: arayuz-yenileme §5, yön: `DESIGN.md` §3).
 *
 * `ink` birincil CTA — koyu temada TERS çevrilir, `inkButtonBg`/`inkButtonText`
 * token'ları bunu kendiliğinden yapıyor (spec §3.2).
 * `spotify` marka rengi, `outline` ikincil eylem (şeffaf zemin + kenar).
 * `danger` yıkıcı eylem (hesap silme onayı) — kırmızı zemin, kullanıcı ne
 * yaptığını butona bakarak anlasın.
 *
 * **Şekil hiyerarşi taşıyor:** DOLU butonlar (birincil eylem) `pill`, `outline`
 * (ikincil) `md`. Eskiden hepsi pill'di; her şey pill olunca şekil hiçbir şey
 * söylemiyor (`DESIGN.md` §3).
 *
 * `outline`ın kenarı `borderStrong`: bu kenar butonun VAR OLDUĞUNU söyleyen tek
 * şey, yani zemine karşı 3:1 tutmak zorunda (WCAG 1.4.11). `border` tonu kart
 * ayırıcısı için doğru, basılabilir bir sınır için fazla soluk.
 */

import { useState } from 'react';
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
  const [focused, setFocused] = useState(false);
  const off = disabled || loading;

  const surface: ViewStyle =
    variant === 'ink'
      ? { backgroundColor: palette.inkButtonBg }
      : variant === 'spotify'
        ? { backgroundColor: palette.spotify }
        : variant === 'danger'
          ? { backgroundColor: palette.danger }
          : {
              backgroundColor: 'transparent',
              borderWidth: 1,
              borderColor: palette.borderStrong,
              borderRadius: radius.md,
            };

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
      // Klavyeyle gezen kullanıcı için TEMAYA AİT bir odak halkası. Tarayıcının
      // kendi halkası da görünür olurdu ama temanın dışında duruyor; kaldırmak
      // ise klavyeyle gezeni kör bırakır (R-32), o yüzden yerine bu kondu.
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
      style={({ pressed }) => [
        styles.base,
        surface,
        // Basılı hâl: dokunuşun karşılık verdiği tek görsel sinyal. Uygulamada
        // başka hareket yok (HAREKET 1), bu yüzden bunun olması gerekiyor.
        pressed && styles.pressed,
        // `outlineStyle` ŞART: RN Web taban stilinde `outline-style: none` var,
        // yani yalnızca genişlik ve renk vermek hiçbir şey çizmiyor (2026-09-04'te
        // tarayıcıda ölçüldü: `outlineWidth: 3px` ama `outlineStyle: none`).
        focused && {
          outlineStyle: 'solid',
          outlineWidth: 2,
          outlineColor: palette.borderStrong,
          outlineOffset: 2,
        },
        off && styles.off,
        style,
      ]}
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
  pressed: { opacity: 0.82 },
  off: { opacity: 0.45 },
});
