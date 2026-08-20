/**
 * Durum rozeti (spec: arayuz-yenileme §5, §4.3).
 *
 * İki ton: `warn` bir eksikliği bildirir ("Bu liste henüz Spotify'da yok"),
 * `quiet` yalnızca durum bilgisi ("Spotify'da bir kopyası var"). İkincisi bir
 * uyarı olmadığı için amber DEĞİL — spec §4.3'ün açık kararı.
 */

import { StyleSheet, Text, View } from 'react-native';

import { useTheme } from '@/theme/ThemeProvider';
import { radius, space } from '@/theme/tokens';
import { type } from '@/theme/typography';

export type BadgeTone = 'warn' | 'quiet';

export function Badge({ label, tone = 'warn' }: { label: string; tone?: BadgeTone }) {
  const { palette } = useTheme();

  if (tone === 'quiet') {
    return <Text style={[type.micro, { color: palette.textFaint }]}>{label}</Text>;
  }

  return (
    <View style={[styles.pill, { backgroundColor: palette.warnBg }]}>
      <Text style={[type.micro, { color: palette.warn }]}>{label}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  pill: {
    alignSelf: 'flex-start',
    paddingVertical: space.xs + 2,
    paddingHorizontal: space.md,
    borderRadius: radius.pill,
  },
});
