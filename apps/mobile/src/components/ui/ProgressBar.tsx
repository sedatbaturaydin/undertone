/**
 * Belirsiz (indeterminate) ilerleme çubuğu (spec: arayuz-yenileme §5, §4.2).
 *
 * KASITLA belirsiz: `POST /generations` senkron ve gerçek ilerleme yok. Mockup'ın
 * `16 / 25` sayacı sahte bir sayı olurdu (spec §4.2), o yüzden çubuk yalnızca
 * "çalışıyor" diyor, ne kadar kaldığını iddia etmiyor.
 *
 * `Animated` (RN çekirdeği) kullanılıyor, Reanimated değil: tek bir sonsuz döngü
 * için worklet kurulumu gereksiz ağırlık ve animasyonlar zaten kapsam dışı (spec §8).
 */

import { useEffect, useState } from 'react';
import { Animated, Easing, StyleSheet, View } from 'react-native';

import { useT } from '@/lib/i18n';
import { useTheme } from '@/theme/ThemeProvider';
import { radius } from '@/theme/tokens';

const TRACK_HEIGHT = 3;
/** Koşan parçanın oluğa oranı. */
const THUMB_RATIO = 0.35;
const CYCLE_MS = 1400;

export function ProgressBar() {
  const { palette } = useTheme();
  const { t } = useT();
  // `useRef(...).current` yerine lazy `useState`: değer render sırasında
  // `interpolate` ile okunuyor ve React Compiler ref okumasını render'da yasaklıyor.
  const [progress] = useState(() => new Animated.Value(0));
  const [width, setWidth] = useState(0);

  useEffect(() => {
    const loop = Animated.loop(
      Animated.timing(progress, {
        toValue: 1,
        duration: CYCLE_MS,
        easing: Easing.inOut(Easing.ease),
        useNativeDriver: true,
      })
    );
    loop.start();
    // Ekran kapanınca döngü durdurulmalı: aksi halde üretim bitip bileşen
    // sökülse de animasyon sürücüsü çalışmaya devam ediyor.
    return () => loop.stop();
  }, [progress]);

  const thumbWidth = width * THUMB_RATIO;
  const translateX = progress.interpolate({
    inputRange: [0, 1],
    outputRange: [-thumbWidth, width],
  });

  return (
    <View
      accessibilityRole="progressbar"
      // Değer verilmiyor: belirsiz olduğu ekran okuyucuya da böyle bildirilmeli.
      accessibilityLabel={t('a11y.generating')}
      onLayout={(event) => setWidth(event.nativeEvent.layout.width)}
      style={[styles.track, { backgroundColor: palette.border }]}
    >
      {width > 0 && (
        <Animated.View
          style={[
            styles.thumb,
            { backgroundColor: palette.textMuted, width: thumbWidth, transform: [{ translateX }] },
          ]}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  track: {
    height: TRACK_HEIGHT,
    borderRadius: radius.pill,
    overflow: 'hidden',
    width: '100%',
  },
  thumb: {
    height: TRACK_HEIGHT,
    borderRadius: radius.pill,
  },
});
