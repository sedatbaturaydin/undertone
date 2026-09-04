/**
 * Aylık dinleme raporu — slayt destesi (spec 2026-08-30-rapor-slayt).
 *
 * Bu dosya veri çekmeyi ve KABUĞU tutuyor (geri, dönem başlığı, hata ve "veri
 * yok" yolları); destenin kendisi `SlideDeck`te. Ayrım export'un gereği:
 * kontroller kartın DIŞINDA kalmak zorunda, `captureRef` yalnızca kart
 * görünümünü alıyor ve paylaş düğmesinin kendi görüntüsüne sızması diye bir hata
 * sınıfı böylece kalmıyor -- kırpma ayarıyla değil, bileşen ağacının şekliyle.
 *
 * Veri çekme, 409 ve "veri yok" yolları slayt öncesi sürümden AYNEN geldi: bu
 * tur yalnızca sunumu değiştiriyor (spec: "içerik değişmiyor").
 */

import { useQuery } from '@tanstack/react-query';
import { Redirect, useRouter } from 'expo-router';
import {
  ActivityIndicator,
  Pressable,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from 'react-native';

import { useGradientOrigin } from '@/components/Gradient';
import { SLIDE_ASPECT } from '@/components/report/SlideCard';
import { SlideDeck } from '@/components/report/SlideDeck';
import { Card } from '@/components/ui/Card';
import { Icon } from '@/components/ui/Icon';
import { Overline } from '@/components/ui/Overline';
import { api, ApiError } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { useT } from '@/lib/i18n';
import { goBackOr } from '@/lib/navigation';
import { userKey } from '@/lib/query';
import { buildSlides } from '@/lib/report-slides';
import { useTheme } from '@/theme/ThemeProvider';
import { space } from '@/theme/tokens';
import { type } from '@/theme/typography';

/** Kontrollerin (üst başlık + noktalar + paylaş) ihtiyaç duyduğu dikey pay. */
const CHROME_HEIGHT = 210;

export default function ReportScreen() {
  useGradientOrigin('top');
  const session = useAuth((s) => s.session);
  const userId = session?.user?.id ?? null;
  const router = useRouter();
  const { palette } = useTheme();
  const { t } = useT();
  const { width: screenWidth, height: screenHeight } = useWindowDimensions();

  const report = useQuery({
    queryKey: userKey(userId, 'listening-report'),
    queryFn: api.listeningReport,
    enabled: !!session,
    // Rapor sunucuda saklanıyor ve dinleme penceresi değişmedikçe aynı gövde
    // dönüyor; ekrana her girişte tazelemek boşuna istek olurdu.
    staleTime: 5 * 60_000,
  });

  if (!session) {
    return <Redirect href="/login" />;
  }

  const notConnected = report.error instanceof ApiError && report.error.status === 409;
  const slides = buildSlides(report.data);

  // Kart iki kısıtı birden karşılıyor: 9:16 VE kontrollere yer bırakmak. Yalnızca
  // ekran genişliğini almak uzun ekranlarda kontrolleri kartın altında ezerdi.
  // Sığdırma YÜKSEKLİĞİ değil GENİŞLİĞİ kısıyor: "gördüğün = paylaştığın" sözü
  // ancak kart her cihazda tam 9:16 kalırsa tutuyor.
  const cardWidth = Math.min(
    screenWidth - space.lg * 2,
    (screenHeight - CHROME_HEIGHT) * SLIDE_ASPECT,
  );

  return (
    <View style={styles.root}>
      <View style={styles.topRow}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={t('a11y.back')}
          onPress={() => goBackOr(router)}
          style={styles.iconButton}
        >
          <Icon name="back" color={palette.text} />
        </Pressable>
        {/* Ekranın başlığı DÖNEM etiketi olarak kalıyor (2026-08-30 düzeltmesi).
            Dönemin adı (`periodName`) yalnızca özet slaytının içinde duruyor:
            orası paylaşılan kare ve ada asıl orada ihtiyaç var. Buradaki
            başlığın işi kullanıcıya hangi pencereye baktığını söylemek. */}
        <Overline>{t('report.period')}</Overline>
        {/* Sağda boş kutu: overline ortada kalsın. */}
        <View style={styles.iconButton} />
      </View>

      {/* Göstergenin yanına NE yüklendiği: tek başına dönen bir daire ekran
          okuyucuya donmuş bir sayfa gibi geliyor. */}
      {report.isLoading && (
        <View style={styles.loading}>
          <ActivityIndicator color={palette.textMuted} />
          <Text style={[type.small, { color: palette.textMuted }]}>{t('report.loading')}</Text>
        </View>
      )}

      {notConnected && (
        <Card style={styles.message}>
          <Text style={[type.body, { color: palette.text }]}>
            {t('report.needSpotify')}
          </Text>
          <Pressable
            accessibilityRole="button"
            onPress={() => router.push('/settings/integrations')}
            style={styles.linkButton}
          >
            {/* Marka yeşili METİN olarak kullanılamıyor: #1DB954 kart zemininde
                2,2:1 veriyor (AA 4,5:1). Bağlantı metni okunur olmak zorunda,
                o yüzden kendi yeşilimiz (`success`, 5,75:1). */}
            <Text style={[type.body, { color: palette.success }]}>{t('report.connectSpotify')}</Text>
          </Pressable>
        </Card>
      )}

      {report.isError && !notConnected && (
        <Text style={[type.body, styles.messageText, { color: palette.danger }]}>
          {t('report.failed')}
        </Text>
      )}

      {report.data?.has_data === false && (
        <Text style={[type.body, styles.messageText, { color: palette.textMuted }]}>
          {t('report.noData')}
        </Text>
      )}

      {/* `key`: deste yeniden kurulunca (rapor geldi, ifade sayısı değişti)
          `SlideDeck` yeniden mount olsun -- konum ve gösterge sıfırlansın.
          Gerekçesi `SlideDeck`in başında. */}
      {slides.length > 0 && (
        <SlideDeck
          key={slides.length}
          slides={slides}
          screenWidth={screenWidth}
          cardWidth={cardWidth}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, paddingTop: space.sm, gap: space.md },
  topRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: space.xl,
  },
  iconButton: { minWidth: 44, minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  loading: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.md,
    paddingHorizontal: space.xl,
  },
  message: { marginHorizontal: space.xl, gap: space.md },
  messageText: { paddingHorizontal: space.xl },
  // 44pt: dokunma hedefi parmak için yeterli olmalı (R-03).
  linkButton: { minHeight: 44, justifyContent: 'center' },
});
