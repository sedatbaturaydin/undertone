/**
 * "Spotify'a gönderildi" tam ekran durumu (spec: arayuz-yenileme §4.4).
 *
 * AYRI ROUTE DEĞİL: export sonucu `result` ekranının mutation'ında yaşıyor.
 *
 * Mockup'ta olmayan ama KAYBEDİLMEYECEK iki bilgi buraya indi — atlanan parçalar
 * özeti/detayı ve "Spotify playlist'i herkese açık oluşturuyor" uyarısı. İkisi de
 * bugünkü ekranın taşıdığı ve kullanıcının bilmek zorunda olduğu şeyler.
 */

import { useState } from 'react';
import { Linking, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';

import { useGradientOrigin } from '@/components/Gradient';
import { Button } from '@/components/ui/Button';
import { Icon } from '@/components/ui/Icon';
import { useT, type TxKey } from '@/lib/i18n';
import { useLabels } from '@/lib/labels';
import { useTheme } from '@/theme/ThemeProvider';
import type { PlaylistExportResult, SkipReason } from '@/lib/types';
import { radius, space } from '@/theme/tokens';
import { type } from '@/theme/typography';

const SKIP_REASON_KEY: Record<SkipReason, TxKey> = {
  no_match: 'export.skipReasons.noMatch',
  low_confidence: 'export.skipReasons.lowConfidence',
  deadline: 'export.skipReasons.deadline',
  provider_error: 'export.skipReasons.providerError',
};

interface ExportSuccessProps {
  result: PlaylistExportResult;
  playlistTitle: string;
  onBackToArchive: () => void;
}

export function ExportSuccess({ result, playlistTitle, onBackToArchive }: ExportSuccessProps) {
  useGradientOrigin('bottom');
  const { palette } = useTheme();
  const { t } = useT();
  const labels = useLabels();
  const [showSkipped, setShowSkipped] = useState(false);

  const skippedCount = result.skipped.length;

  return (
    <View style={styles.root}>
      <ScrollView contentContainerStyle={styles.container}>
        <View style={styles.hero}>
          <View style={[styles.check, { borderColor: palette.success }]}>
            <Icon name="check" size={30} color={palette.success} />
          </View>
          <Text style={[type.display, styles.centered, { color: palette.text }]}>
            {t('export.title')}
          </Text>
          <Text style={[type.body, styles.centered, { color: palette.textMuted }]}>
            {t('export.body', {
              songs: labels.songs(result.exported.length),
              playlist: playlistTitle,
            })}
          </Text>
        </View>

        {skippedCount > 0 && (
          <View style={[styles.panel, { borderColor: palette.border }]}>
            {/* Açılır başlık: yön ikonla anlatılıyor, metnin içine tire
                koymakla değil (`DESIGN.md` §5). */}
            <Pressable
              accessibilityRole="button"
              accessibilityState={{ expanded: showSkipped }}
              onPress={() => setShowSkipped((open) => !open)}
              style={styles.panelHead}
            >
              <Text style={[type.small, styles.panelTitle, { color: palette.text }]}>
                {t('export.skipped', { count: skippedCount })}
              </Text>
              <Icon
                name={showSkipped ? 'chevronUp' : 'chevronDown'}
                size={18}
                color={palette.textMuted}
              />
            </Pressable>
            {showSkipped &&
              result.skipped.map((skipped) => (
                <Text
                  key={skipped.position}
                  style={[type.micro, { color: palette.textFaint }]}
                >
                  {`${skipped.track_name}: ${t(SKIP_REASON_KEY[skipped.reason])}`}
                </Text>
              ))}
          </View>
        )}

        {/* Spotify Web API'sinde "public" alanı erişim denetimi değil, yalnızca
            profilde yayınlanma tercihi — gizli playlist oluşturmanın API yolu yok.
            Sessiz kalmak kullanıcıyı yanıltırdı. */}
        <Text style={[type.micro, styles.centered, { color: palette.textFaint }]}>
          {t('export.publicWarning')}
        </Text>

        <View style={styles.actions}>
          <Button
            label={t('export.open')}
            onPress={() => void Linking.openURL(result.provider_playlist_url)}
          />
          <Button label={t('export.backToArchive')} variant="outline" onPress={onBackToArchive} />
        </View>
      </ScrollView>
    </View>
  );
}

const CHECK_SIZE = 64;

const styles = StyleSheet.create({
  root: { flex: 1 },
  container: {
    flexGrow: 1,
    paddingHorizontal: space.xl,
    paddingVertical: space.xl,
    gap: space.lg,
  },
  hero: { flex: 1, justifyContent: 'center', alignItems: 'center', gap: space.lg },
  check: {
    width: CHECK_SIZE,
    height: CHECK_SIZE,
    borderRadius: radius.pill,
    borderWidth: 1.5,
    alignItems: 'center',
    justifyContent: 'center',
  },
  centered: { textAlign: 'center' },
  panel: { borderWidth: 1, borderRadius: radius.md, padding: space.md, gap: space.xs },
  // 44pt: açılır başlık bir dokunma hedefi, satır yüksekliği kadar değil (R-03).
  panelHead: { flexDirection: 'row', alignItems: 'center', gap: space.sm, minHeight: 44 },
  panelTitle: { flex: 1 },
  actions: { gap: space.md },
});
