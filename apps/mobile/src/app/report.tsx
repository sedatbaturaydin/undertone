/**
 * Aylık dinleme raporu — slayt destesi (spec 2026-08-30-rapor-slayt).
 *
 * **"Gördüğün = paylaştığın".** Kart 9:16, kontroller kartın DIŞINDA: geri ve
 * dönem başlığı üstte, noktalar ve paylaş altta. `captureRef` yalnızca kart
 * görünümünü alıyor, yani paylaş düğmesinin kendi görüntüsüne sızması diye bir
 * hata sınıfı yok -- kırpma ayarıyla değil, bileşen ağacının şekliyle.
 *
 * Otomatik ilerleme YOK: story'lerde var ama bu okunacak bir rapor ve sekiz
 * satırlık bir listeyi sayaçla yarıştırmak kullanıcıyı okumadan koparır.
 *
 * Veri çekme, 409 ve "veri yok" yolları önceki sürümden AYNEN geldi: bu tur
 * yalnızca sunumu değiştiriyor (spec: "içerik değişmiyor").
 */

import { useQuery } from '@tanstack/react-query';
import { Redirect, useRouter } from 'expo-router';
import * as Sharing from 'expo-sharing';
import { useRef, useState } from 'react';
import {
  ActivityIndicator,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from 'react-native';
import type { NativeScrollEvent, NativeSyntheticEvent } from 'react-native';
import { captureRef } from 'react-native-view-shot';

import { useGradientOrigin } from '@/components/Gradient';
import { SlideBody } from '@/components/report/SlideBody';
import { SLIDE_ASPECT, SlideCard } from '@/components/report/SlideCard';
import { Card } from '@/components/ui/Card';
import { Overline } from '@/components/ui/Overline';
import { api, ApiError } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { goBackOr } from '@/lib/navigation';
import { userKey } from '@/lib/query';
import { buildSlides, periodName, slideId } from '@/lib/report-slides';
import { useTheme } from '@/theme/ThemeProvider';
import { radius, space } from '@/theme/tokens';
import { type } from '@/theme/typography';

/** Story çıktısı; cihaz yoğunluğundan bağımsız sabit ölçü. */
const EXPORT_WIDTH = 1080;
const EXPORT_HEIGHT = 1920;

/** Kontrollerin (üst başlık + noktalar + paylaş) ihtiyaç duyduğu dikey pay. */
const CHROME_HEIGHT = 210;

export default function ReportScreen() {
  useGradientOrigin('top');
  const session = useAuth((s) => s.session);
  const userId = session?.user?.id ?? null;
  const router = useRouter();
  const { palette } = useTheme();
  const { width: screenWidth, height: screenHeight } = useWindowDimensions();
  const [index, setIndex] = useState(0);
  const [shareError, setShareError] = useState<string | null>(null);
  const cardRefs = useRef<(View | null)[]>([]);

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
        setShareError('bu cihazda paylaşım açık değil.');
        return;
      }
      setShareError(null);
      await Sharing.shareAsync(uri, {
        mimeType: 'image/png',
        dialogTitle: 'raporu paylaş',
        UTI: 'public.png',
      });
    } catch {
      // Paylaşım bir kalite katmanı: başarısız olması ekranı bozmamalı.
      setShareError('kare üretilemedi, tekrar dene.');
    }
  };

  return (
    <View style={styles.root}>
      <View style={styles.topRow}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Geri"
          onPress={() => goBackOr(router)}
          style={styles.iconButton}
        >
          <Text style={[styles.icon, { color: palette.text }]}>←</Text>
        </Pressable>
        {/* Başlık dönemin ADI: dayanaklarının toplam sanatçı sayısı en yüksek
            ifade (`periodName`). İfade yoksa dönem etiketine düşüyor.

            "son dört hafta" böylece yalnızca kartın içindeki imzada kalıyor ve
            bu bir kayıp değil: paylaşılan karede dönem bilgisi zaten orada.
            Aynı yuva, aynı yükseklik — kart ölçüsü değişmiyor. */}
        <Overline>{periodName(report.data) ?? 'Son dört hafta'}</Overline>
        {/* Sağda boş kutu: overline ortada kalsın. */}
        <View style={styles.iconButton} />
      </View>

      {report.isLoading && <ActivityIndicator color={palette.textMuted} />}

      {notConnected && (
        <Card style={styles.message}>
          <Text style={[type.body, { color: palette.text }]}>
            rapor için spotify bağlantısı gerekiyor.
          </Text>
          <Pressable
            accessibilityRole="button"
            onPress={() => router.push('/settings/integrations')}
            style={styles.linkButton}
          >
            <Text style={[type.body, { color: palette.spotify }]}>spotify&apos;ı bağla</Text>
          </Pressable>
        </Card>
      )}

      {report.isError && !notConnected && (
        <Text style={[type.body, styles.messageText, { color: palette.danger }]}>
          rapor alınamadı, sonra tekrar dene.
        </Text>
      )}

      {report.data?.has_data === false && (
        <Text style={[type.body, styles.messageText, { color: palette.textMuted }]}>
          henüz yeterli dinleme verisi yok. birkaç gün dinledikten sonra buraya dön.
        </Text>
      )}

      {slides.length > 0 && (
        <>
          <ScrollView
            horizontal
            pagingEnabled
            showsHorizontalScrollIndicator={false}
            onMomentumScrollEnd={onScrollEnd}
            style={styles.deck}
          >
            {slides.map((slide, i) => (
              <View key={slideId(slide)} style={[styles.page, { width: screenWidth }]}>
                {/* `collapsable={false}`: Android boş görünen sarmalayıcıları
                    yerleştirme ağacından siliyor ve silinen bir düğüm
                    yakalanamıyor. */}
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
              <Text style={[type.body, { color: palette.text }]}>paylaş</Text>
            </Pressable>
          )}

          {shareError !== null && (
            <Text style={[type.small, styles.messageText, { color: palette.danger }]}>
              {shareError}
            </Text>
          )}
        </>
      )}
    </View>
  );
}

const DOT_SIZE = 6;

const styles = StyleSheet.create({
  root: { flex: 1, paddingTop: space.sm, gap: space.md },
  topRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: space.xl,
  },
  iconButton: { minWidth: 40, minHeight: 40, justifyContent: 'center' },
  icon: { fontSize: 22, lineHeight: 26 },
  message: { marginHorizontal: space.xl, gap: space.md },
  messageText: { paddingHorizontal: space.xl },
  linkButton: { paddingVertical: space.xs },
  deck: { flexGrow: 0 },
  page: { alignItems: 'center', justifyContent: 'center' },
  dots: { flexDirection: 'row', justifyContent: 'center', gap: space.sm },
  dot: { width: DOT_SIZE, height: DOT_SIZE, borderRadius: radius.pill },
  shareButton: { alignSelf: 'center', paddingHorizontal: space.xl, paddingVertical: space.sm },
});
