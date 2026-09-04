/**
 * Playlist parça satırı (spec: arayuz-yenileme §5, §4.3).
 *
 * `swatch[hash(artist_name)]` kare · parça adı · sanatçı · sağda süre. Kare rengi
 * sanatçı adından türüyor (`swatchIndexFor`), böylece aynı sanatçı listede her
 * yerde aynı rengi alıyor ve göz grupları kendiliğinden yakalıyor.
 */

import { Image, Pressable, StyleSheet, Text, View } from 'react-native';

import { Icon, type IconName } from '@/components/ui/Icon';
import { formatDuration, swatchIndexFor } from '@/lib/format';
import type { FeedbackValue } from '@/lib/types';
import { useT } from '@/lib/i18n';
import { useTheme } from '@/theme/ThemeProvider';
import { SWATCH_COUNT, radius, space } from '@/theme/tokens';
import { type } from '@/theme/typography';

interface TrackRowProps {
  trackName: string;
  artistName: string;
  durationMs: number | null;
  albumImageUrl: string | null;
  /** Verilmişse satırın sonunda ⋯ çıkıyor. Verilmezse satır bugünkü hâlinde kalır. */
  onMenu?: () => void;
  feedback?: FeedbackValue | null;
}

/** Verilen geri bildirimin satırdaki karşılığı. */
const MARK: Record<FeedbackValue, IconName> = {
  up: 'heart',
  down: 'cross',
  less_artist: 'arrowDown',
};

const SWATCH_SIZE = 38;

export function TrackRow({
  trackName,
  artistName,
  durationMs,
  albumImageUrl,
  onMenu,
  feedback,
}: TrackRowProps) {
  const { palette } = useTheme();
  const { t } = useT();
  const swatch = palette.swatch[swatchIndexFor(artistName, SWATCH_COUNT)];
  const duration = formatDuration(durationMs);

  return (
    <View style={styles.row}>
      {/* Kapak yoksa renk karesi kalıyor: sanatçı adından türediği için aynı
          sanatçı listede her yerde aynı rengi alır (spec: arayuz-yenileme §5). */}
      {albumImageUrl !== null ? (
        // Kapak URL'si ölü çıkabilir: renk karesi arka planda kalırsa yükleme
        // sırasında ve yükleme başarısız olduğunda boşluk değil, swatch görünür
        // (spec 2026-08-22: llm-playlist-uretimi final inceleme Bulgu 7).
        <Image
          source={{ uri: albumImageUrl }}
          style={[styles.swatch, { backgroundColor: swatch }]}
        />
      ) : (
        <View style={[styles.swatch, { backgroundColor: swatch }]} />
      )}
      <View style={styles.body}>
        <Text numberOfLines={1} style={[type.body, { color: palette.text }]}>
          {trackName}
        </Text>
        <Text numberOfLines={1} style={[type.small, { color: palette.textMuted }]}>
          {artistName}
        </Text>
      </View>
      {/* Süre yoksa hiçbir şey yazılmıyor; "—" bir değer iddiası olurdu. */}
      {duration !== null && (
        <Text style={[type.micro, styles.duration, { color: palette.textFaint }]}>{duration}</Text>
      )}
      {/* Verilen geri bildirim satırda görünüyor: kullanıcı ne verdiğini
          hatırlamak zorunda kalmamalı. Kalp DOLU çiziliyor: 15px'te boş kalp
          küçük bir lekeye dönüyor ve ✕ ile ayırt edilmiyor. */}
      {feedback != null && (
        <Icon name={MARK[feedback]} size={15} color={palette.textMuted} filled />
      )}
      {onMenu !== undefined && (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={t('a11y.trackFeedback', { track: trackName })}
          onPress={onMenu}
          hitSlop={8}
          style={styles.menuButton}
        >
          <Icon name="more" size={18} color={palette.textFaint} />
        </Pressable>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.md,
    paddingVertical: space.sm,
  },
  // `xs` yarıçap: kare yapıştırılmış bir renk etiketi gibi okunsun (`DESIGN.md`
  // §3). Yumuşak köşe onu genel bir "avatar" yapıyordu.
  swatch: {
    width: SWATCH_SIZE,
    height: SWATCH_SIZE,
    borderRadius: radius.xs,
  },
  body: { flex: 1, gap: 2 },
  // tabular-nums: süreler sağda hizalı kalsın, rakam genişliği değişmesin.
  duration: { fontVariant: ['tabular-nums'] },
  // 44pt: asgari dokunma hedefi (R-03). Satır zaten kare (38) + dolgu ile 54pt,
  // yani 44'lük hedef satırı büyütmüyor; `hitSlop` web'de güvenilir değil.
  menuButton: { minWidth: 44, minHeight: 44, alignItems: 'flex-end', justifyContent: 'center' },
});
