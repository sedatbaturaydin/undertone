/**
 * Zemin yıkaması (yön: `DESIGN.md` §2, spec: arayuz-yenileme §3.3).
 *
 * **İki katman, üç değil.** Eskiden üç `expo-linear-gradient` üst üste biniyordu
 * (lila + yeşil + pembe) ve sonuç tam sayfa bir mesh gradyandı: amacı
 * yazılamayan bir dekor, üstelik paleti üç hue'ya çıkarıyordu. Kalan iki katman
 * iki ÇEKİRDEK renk ve tek bir iş yapıyor: ekranın ağırlık merkezini göstermek.
 *
 * **Renk artık kâğıdın kendisinde.** Sayfa zemini (`bg`) lila kırıklı; yıkama
 * onun üstünde bir kat daha, tam sayfayı boyayan bir perde değil. `fade` bu
 * yüzden 0,45'i geçmiyor: rengin bittiği yer ekranın yarısı, alt yarı düz kâğıt.
 *
 * Katman opaklığı `palette.washOpacity` ile SINIRLI ve bu bilinçli: metnin
 * altındaki en kötü zemin ölçülebilir kalıyor ve `textFaint` orada da AA'yı
 * geçiyor (ölçüm spec arayuz-pastel §2). İki katman üst üste binse bile tavan
 * aynı.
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
  /** Rengin tamamen kaybolduğu yer; 0,45 tavanı "alt yarı düz kâğıt" demek. */
  fade: number;
  /** `washOpacity` tavanının kaçı: ikinci katman her zaman daha sessiz. */
  weight: number;
}

/**
 * İki katmanın origin'e göre yerleşimi: lila (`gradientA`) ağırlığı taşıyor,
 * elma yeşili (`gradientB`) karşı köşeden daha sessiz giriyor. İkinci katmanın
 * işi rengi tek yönlü bir dilim olmaktan çıkarıp yüzeye yaymak.
 */
const LAYERS: Record<GradientOrigin, [Layer, Layer]> = {
  top: [
    { start: { x: 0.1, y: 0 }, end: { x: 0.85, y: 0.7 }, fade: 0.42, weight: 1 },
    { start: { x: 1, y: 0 }, end: { x: 0.15, y: 0.8 }, fade: 0.34, weight: 0.7 },
  ],
  center: [
    { start: { x: 0, y: 0.2 }, end: { x: 1, y: 0.8 }, fade: 0.45, weight: 0.9 },
    { start: { x: 1, y: 0.25 }, end: { x: 0, y: 0.75 }, fade: 0.4, weight: 0.65 },
  ],
  bottom: [
    { start: { x: 0.1, y: 1 }, end: { x: 0.85, y: 0.3 }, fade: 0.42, weight: 1 },
    { start: { x: 1, y: 1 }, end: { x: 0.15, y: 0.2 }, fade: 0.34, weight: 0.7 },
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
 * Ekranın yıkama yönünü bildirir. `<Gradient origin="..." />` render etmenin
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
  const colors = [palette.gradientA, palette.gradientB];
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
          style={[styles.layer, { opacity: layer.weight * palette.washOpacity }]}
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
