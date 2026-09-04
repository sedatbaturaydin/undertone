/**
 * Slayt destesi: yatay kaydırma, nokta göstergesi, paylaş (spec §2, §5).
 *
 * Kendi durumunu (hangi slayttayız) ve kart referanslarını TAŞIYOR, çünkü
 * `captureRef` o an bakılan kartın düğümüne ihtiyaç duyuyor. Ekran dosyası veri
 * çekmeyi ve kabuğu tutuyor, deste kendi işini.
 *
 * **Çağıran taraf `key={slides.length}` veriyor.** Rapor ağdan geliyor: ilk
 * render'da deste boş, slaytlar sonra beliriyor ve Android'in yatay kaydırma
 * görünümü o sırada konumunu koruyup ekranı beşinci slaytta açıyordu
 * (emülatörde tekrarlanabilir biçimde görüldü, 2026-08-30). Deste yeniden
 * kurulduğunda bu bileşen yeniden mount oluyor; konum da gösterge de doğal
 * olarak sıfırlanıyor -- efekt içinde state kurmadan.
 */

import * as Sharing from 'expo-sharing';
import { useRef, useState } from 'react';
import { Platform, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import type { NativeScrollEvent, NativeSyntheticEvent } from 'react-native';
import { captureRef } from 'react-native-view-shot';

import { SlideBody } from '@/components/report/SlideBody';
import { SLIDE_ASPECT, SlideCard } from '@/components/report/SlideCard';
import type { Slide } from '@/lib/report-slides';
import { slideId } from '@/lib/report-slides';
import { useT, type TxKey } from '@/lib/i18n';
import { useTheme } from '@/theme/ThemeProvider';
import { radius, space } from '@/theme/tokens';
import { type } from '@/theme/typography';

/** Story çıktısı; cihaz yoğunluğundan bağımsız sabit ölçü. */
const EXPORT_WIDTH = 1080;
const EXPORT_HEIGHT = 1920;

const DOT_SIZE = 6;

interface SlideDeckProps {
  slides: Slide[];
  screenWidth: number;
  cardWidth: number;
}

export function SlideDeck({ slides, screenWidth, cardWidth }: SlideDeckProps) {
  const { palette } = useTheme();
  const { t } = useT();
  const [index, setIndex] = useState(0);
  // Metin değil ANAHTAR: çeviri render sırasında yapılıyor (bkz. login.tsx).
  const [shareError, setShareError] = useState<TxKey | null>(null);
  const cardRefs = useRef<(View | null)[]>([]);

  const cardHeight = cardWidth / SLIDE_ASPECT;

  const onScrollEnd = (event: NativeSyntheticEvent<NativeScrollEvent>) => {
    setIndex(Math.round(event.nativeEvent.contentOffset.x / screenWidth));
  };

  const share = async () => {
    const target = cardRefs.current[index];
    if (!target) return;
    try {
      const uri = await captureRef(target, {
        format: 'png',
        quality: 1,
        width: EXPORT_WIDTH,
        height: EXPORT_HEIGHT,
        result: 'tmpfile',
      });
      if (!(await Sharing.isAvailableAsync())) {
        setShareError('report.shareUnavailable');
        return;
      }
      setShareError(null);
      await Sharing.shareAsync(uri, {
        mimeType: 'image/png',
        dialogTitle: t('report.shareDialogTitle'),
        UTI: 'public.png',
      });
    } catch {
      // Paylaşım bir kalite katmanı: başarısız olması ekranı bozmamalı.
      setShareError('report.shareFailed');
    }
  };

  return (
    <>
      <ScrollView
        horizontal
        pagingEnabled
        showsHorizontalScrollIndicator={false}
        // İKİ olay da bağlı ve bu gereksiz tekrar DEĞİL: sürükleme sistem
        // tarafından yarıda alınırsa (ekranın kenarından başlayan bir kaydırma
        // Android'in geri hareketiyle çakışıyor) momentum olayı hiç gelmiyor ve
        // gösterge yanlış slaytı işaretli bırakıyordu. Emülatörde görüldü.
        onMomentumScrollEnd={onScrollEnd}
        onScrollEndDrag={onScrollEnd}
        style={styles.deck}
      >
        {slides.map((slide, i) => (
          <View key={slideId(slide)} style={[styles.page, { width: screenWidth }]}>
            {/* `collapsable={false}`: Android boş görünen sarmalayıcıları
                yerleştirme ağacından siliyor ve silinen bir düğüm yakalanamıyor. */}
            <View
              ref={(node) => {
                cardRefs.current[i] = node;
              }}
              collapsable={false}
            >
              <SlideCard width={cardWidth} height={cardHeight}>
                <SlideBody slide={slide} />
              </SlideCard>
            </View>
          </View>
        ))}
      </ScrollView>

      <View style={styles.dots}>
        {slides.map((slide, i) => (
          <View
            key={slideId(slide)}
            style={[
              styles.dot,
              { backgroundColor: i === index ? palette.text : palette.textFaint },
            ]}
          />
        ))}
      </View>

      {/* Web'de gizli: react-native-view-shot'ın web desteği kısıtlı ve
          çalışmayan bir düğme göstermektense hiç göstermemek doğru. */}
      {Platform.OS !== 'web' && (
        <Pressable accessibilityRole="button" onPress={share} style={styles.shareButton}>
          <Text style={[type.body, { color: palette.text }]}>{t('report.share')}</Text>
        </Pressable>
      )}

      {shareError !== null && (
        <Text style={[type.small, styles.error, { color: palette.danger }]}>{t(shareError)}</Text>
      )}
    </>
  );
}

const styles = StyleSheet.create({
  deck: { flexGrow: 0 },
  page: { alignItems: 'center', justifyContent: 'center' },
  dots: { flexDirection: 'row', justifyContent: 'center', gap: space.sm },
  dot: { width: DOT_SIZE, height: DOT_SIZE, borderRadius: radius.pill },
  shareButton: { alignSelf: 'center', paddingHorizontal: space.xl, paddingVertical: space.sm },
  error: { paddingHorizontal: space.xl },
});
