/**
 * Katmanlı gradyan zemin (spec: arayuz-yenileme §3.3).
 *
 * Üst üste bindirilmiş üç `expo-linear-gradient`, her biri farklı açıda ve şeffaf
 * duraklarla. Gerçek radyal blob DEĞİL; kabul edilen yaklaşım (spec §2). Renkler
 * `gradientA/B/C` token'larından geldiği için koyu tema ek kod istemiyor.
 *
 * Tutmazsa `react-native-svg` radyal blob'a geçiş yalnızca bu dosyayı değiştirir,
 * token katmanını değiştirmez (spec §9).
 */

import { LinearGradient } from 'expo-linear-gradient';
import { useEffect } from 'react';
import { StyleSheet, View } from 'react-native';
import { create } from 'zustand';

import { useTheme } from '@/theme/ThemeProvider';

/** Yoğunluğun yayıldığı yer: prompt üstten, "Üretiliyor" ortadan, "Gönderildi" alttan. */
export type GradientOrigin = 'top' | 'center' | 'bottom';

interface Layer {
  /** Gradyanın başlangıç köşesi (0-1 birim kare). */
  start: { x: number; y: number };
  end: { x: number; y: number };
  /** Rengin nerede tamamen kaybolduğu; küçük değer = dar, yoğun leke. */
  fade: number;
  opacity: number;
}

/**
 * Üç katmanın origin'e göre yerleşimi. Katman sırası A → B → C; renkler paletten.
 *
 * `fade` ve `opacity` elle ayarlandı: tek katmanlı lineer gradyan mockup'ın
 * yumuşaklığını tutmuyordu, üç dar durak üst üste binince mesh izlenimi doğuyor.
 */
const LAYERS: Record<GradientOrigin, [Layer, Layer, Layer]> = {
  top: [
    { start: { x: 0, y: 0 }, end: { x: 0.9, y: 0.75 }, fade: 0.5, opacity: 0.55 },
    { start: { x: 1, y: 0 }, end: { x: 0.1, y: 0.85 }, fade: 0.45, opacity: 0.45 },
    { start: { x: 0.35, y: 0 }, end: { x: 0.65, y: 1 }, fade: 0.35, opacity: 0.3 },
  ],
  center: [
    { start: { x: 0, y: 0.15 }, end: { x: 1, y: 0.85 }, fade: 0.6, opacity: 0.45 },
    { start: { x: 1, y: 0.1 }, end: { x: 0, y: 0.9 }, fade: 0.6, opacity: 0.4 },
    { start: { x: 0.5, y: 1 }, end: { x: 0.5, y: 0 }, fade: 0.55, opacity: 0.3 },
  ],
  bottom: [
    { start: { x: 0, y: 1 }, end: { x: 0.9, y: 0.2 }, fade: 0.5, opacity: 0.5 },
    { start: { x: 1, y: 1 }, end: { x: 0.1, y: 0.15 }, fade: 0.45, opacity: 0.45 },
    { start: { x: 0.5, y: 1 }, end: { x: 0.5, y: 0 }, fade: 0.4, opacity: 0.3 },
  ],
};

interface GradientState {
  origin: GradientOrigin;
  setOrigin: (origin: GradientOrigin) => void;
}

const useGradientStore = create<GradientState>((set) => ({
  origin: 'top',
  setOrigin: (origin) => set({ origin }),
}));

/**
 * Ekranın gradyan yönünü bildirir. `<Gradient origin="..." />` render etmenin
 * yerini aldı (2026-08-29).
 *
 * **Neden bir hook, neden bileşen değil:** zemin artık `_layout`ta, kök `View`in
 * içinde ve `SafeAreaView`in DIŞINDA render ediliyor. Ekranların kendi içinde
 * render etmesi mümkün değil — `react-native-screens` ekran konteynerini
 * kırpıyor, yani oradan durum çubuğunun altına uzanmanın yolu yok (mutlak
 * konumlandırma ve negatif offset denendi, `top: -200` bile dikişi
 * oynatmadı: Android emülatöründe ölçüldü).
 *
 * Ayrılışta `top`a dönülüyor: `GeneratingScreen`/`ExportSuccess` gibi geçici
 * durumlar kapandığında zemin kendiliğinden ekranın varsayılanına dönmeli.
 */
export function useGradientOrigin(origin: GradientOrigin = 'top'): void {
  useEffect(() => {
    useGradientStore.getState().setOrigin(origin);
    return () => useGradientStore.getState().setOrigin('top');
  }, [origin]);
}

/** Zemin. YALNIZCA `_layout` render eder; ekranlar `useGradientOrigin` kullanır. */
export function Gradient() {
  const { palette } = useTheme();
  const colors = [palette.gradientA, palette.gradientB, palette.gradientC];
  const origin = useGradientStore((s) => s.origin);
  const layers = LAYERS[origin];

  return (
    // pointerEvents: zemin dokunmayı yutmamalı, altındaki kartlar basılabilir kalmalı.
    // `props.pointerEvents` RN 0.86'da deprecated; stil üzerinden veriliyor.
    <View style={styles.root} accessible={false}>
      {layers.map((layer, index) => (
        <LinearGradient
          key={index}
          // `transparent` yerine aynı rengin sıfır alfası kullanılamıyor: token'lar
          // düz hex ve hex'e alfa eklemek burada renk aritmetiği yapmak olurdu.
          colors={[colors[index], 'transparent']}
          locations={[0, layer.fade]}
          start={layer.start}
          end={layer.end}
          style={[styles.layer, { opacity: layer.opacity }]}
        />
      ))}
    </View>
  );
}

// `StyleSheet.absoluteFillObject` RN 0.86'da tip yüzeyinde yok; dört kenar elle.
const fill = { position: 'absolute', top: 0, right: 0, bottom: 0, left: 0 } as const;

const styles = StyleSheet.create({
  root: { ...fill, pointerEvents: 'none' },
  layer: fill,
});
