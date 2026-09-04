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
    // `textMuted`, `textFaint` DEĞİL (2026-08-29 ölçümü): 11px'te `textFaint`
    // koyu temada 3,65:1, açık temada 2,52:1 kontrast veriyor — ikisi de WCAG AA
    // küçük metin eşiğinin (4,5:1) altında. Rozet sessiz bir ton taşıyor ama
    // DURUM BİLGİSİ veriyor ("Spotify'da bir kopyası var", "daha karanlık olarak
    // yeniden üretildi"); okunamayan bilgi, sessiz değil yok demektir.
    // `textMuted` koyu temada 7,78:1, açık temada 5,06:1.
    return <Text style={[type.micro, { color: palette.textMuted }]}>{label}</Text>;
  }

  return (
    <View style={[styles.pill, { backgroundColor: palette.warnBg }]}>
      <Text style={[type.micro, { color: palette.warn }]}>{label}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  // `sm` yarıçap, pill DEĞİL (`DESIGN.md` §3): pill "buna basılır" demek ve rozet
  // basılabilir değil. Rozeti balona çevirmek de onu metin boyutunda bir nesne
  // olmaktan çıkarıyordu.
  pill: {
    alignSelf: 'flex-start',
    paddingVertical: space.xs + 2,
    paddingHorizontal: space.md,
    borderRadius: radius.sm,
  },
});
