/**
 * Bir slaytın 9:16 kabuğu (spec 2026-08-30-rapor-slayt §2, §5).
 *
 * **Kendi OPAK zeminini boyuyor** ve bunun sebebi export: uygulamanın gradyanı
 * `_layout`ta, kartın DIŞINDA duruyor ve koyu temada `surfaceElevated` yarı
 * saydam (`Card`ın kendi belgesi söylüyor). Bu kart öylece yakalansaydı PNG'nin
 * zemini delik çıkardı ve Instagram'da arkasındaki her şey görünürdü. `sheetBg`
 * tam olarak "yarı saydam kartın düz zemin üstündeki bileşkesi" diye tanımlı;
 * doğru token o.
 *
 * Üstündeki düşük opaklıklı gradyan kozmetik değil: paylaşılan kare bağlamsız
 * gezecek ve düz bir dikdörtgen uygulamanın dilini taşımaz.
 *
 * İmza kartın İÇİNDE: ekranın üstündeki "son dört hafta" başlığı kartın dışında
 * kaldığı için export'a girmiyor, dönem bilgisi burada tekrarlanıyor.
 */

import { LinearGradient } from 'expo-linear-gradient';
import { StyleSheet, View } from 'react-native';

import { Overline } from '@/components/ui/Overline';
import { useT } from '@/lib/i18n';
import { useTheme } from '@/theme/ThemeProvider';
import { radius, space } from '@/theme/tokens';

/** Story oranı. Ekran oranı DEĞİL — export bu ölçüde olmak zorunda. */
export const SLIDE_ASPECT = 9 / 16;

interface SlideCardProps {
  width: number;
  height: number;
  children: React.ReactNode;
}

export function SlideCard({ width, height, children }: SlideCardProps) {
  const { palette } = useTheme();
  const { t } = useT();

  return (
    <View
      style={[
        styles.card,
        { width, height, backgroundColor: palette.sheetBg, borderColor: palette.border },
      ]}
    >
      <LinearGradient
        colors={[palette.gradientA, palette.gradientB]}
        start={{ x: 0, y: 0 }}
        end={{ x: 1, y: 1 }}
        style={[StyleSheet.absoluteFill, styles.wash]}
      />
      <View style={styles.body}>{children}</View>
      <Overline>{t('report.cardFooter')}</Overline>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    borderWidth: 1,
    borderRadius: radius.lg,
    padding: space.xl,
    justifyContent: 'space-between',
    overflow: 'hidden',
  },
  // Gradyan zeminin ÜSTÜNDE ama içeriğin altında; düşük opaklık, çünkü bu bir
  // doku, bir renk alanı değil.
  wash: { opacity: 0.35 },
  body: { flex: 1, justifyContent: 'center', gap: space.md },
});
