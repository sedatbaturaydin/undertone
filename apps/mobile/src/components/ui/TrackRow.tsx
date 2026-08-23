/**
 * Playlist parça satırı (spec: arayuz-yenileme §5, §4.3).
 *
 * `swatch[hash(artist_name)]` kare · parça adı · sanatçı · sağda süre. Kare rengi
 * sanatçı adından türüyor (`swatchIndexFor`), böylece aynı sanatçı listede her
 * yerde aynı rengi alıyor ve göz grupları kendiliğinden yakalıyor.
 */

import { Image, StyleSheet, Text, View } from 'react-native';

import { formatDuration, swatchIndexFor } from '@/lib/format';
import { useTheme } from '@/theme/ThemeProvider';
import { SWATCH_COUNT, radius, space } from '@/theme/tokens';
import { type } from '@/theme/typography';

interface TrackRowProps {
  trackName: string;
  artistName: string;
  durationMs: number | null;
  albumImageUrl: string | null;
}

const SWATCH_SIZE = 38;

export function TrackRow({ trackName, artistName, durationMs, albumImageUrl }: TrackRowProps) {
  const { palette } = useTheme();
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
  swatch: {
    width: SWATCH_SIZE,
    height: SWATCH_SIZE,
    borderRadius: radius.sm,
  },
  body: { flex: 1, gap: 2 },
  // tabular-nums: süreler sağda hizalı kalsın, rakam genişliği değişmesin.
  duration: { fontVariant: ['tabular-nums'] },
});
