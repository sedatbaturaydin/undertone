/**
 * "Üretiliyor" tam ekran durumu (spec: arayuz-yenileme §4.2).
 *
 * AYRI ROUTE DEĞİL: mutation durumu başka bir route'ta yaşamaz. Ayrı ekran yapmak
 * üretim durumunu global bir store'a taşımayı, geri tuşu ve derin bağlantı hallerini
 * de çözmeyi gerektirirdi. Bileşen ayrı dosyada durduğu için `index.tsx` şişmiyor.
 */

import { useEffect, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { useGradientOrigin } from '@/components/Gradient';
import { Mascot } from '@/components/Mascot';
import { Overline } from '@/components/ui/Overline';
import { ProgressBar } from '@/components/ui/ProgressBar';
import { useTheme } from '@/theme/ThemeProvider';
import { space } from '@/theme/tokens';
import { type } from '@/theme/typography';

/**
 * Aşama etiketleri YALNIZCA geçen süreye bağlı ve bu gizlenmiyor: hiçbiri sayısal
 * ölçüm ya da backend durumu gibi sunulmuyor (spec §4.2). Eşikler üretim hattının
 * gözlenen tipik süresine göre seçildi — istek okuması saniyeler, aday toplama
 * onlarca Spotify çağrısı, sıralama saf hesap.
 */
const STAGES: readonly { after: number; label: string }[] = [
  { after: 0, label: 'isteğin okunuyor' },
  { after: 3, label: 'adaylar toplanıyor' },
  { after: 12, label: 'liste sıralanıyor' },
];

function stageLabel(elapsedSeconds: number): string {
  let label = STAGES[0].label;
  for (const stage of STAGES) {
    if (elapsedSeconds >= stage.after) label = stage.label;
  }
  return label;
}

interface GeneratingScreenProps {
  /**
   * Kullanıcının kendi prompt'u. LLM'in yorumu senkron `POST /generations` bitene
   * kadar mevcut değil; mockup'ın alıntı kompozisyonu korunuyor ama uydurma metin
   * yazılmıyor (spec §4.2).
   */
  prompt: string;
  /** Karşılaştırılacak şarkı sayısı; bilinmiyorsa cümle hiç yazılmaz. */
  trackCount: number | null;
}

export function GeneratingScreen({ prompt, trackCount }: GeneratingScreenProps) {
  useGradientOrigin('center');
  const { palette } = useTheme();
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    const timer = setInterval(() => setElapsed((value) => value + 1), 1000);
    return () => clearInterval(timer);
  }, []);

  // Göz kırpma: 3,4 sn'de bir 180 ms. Tek `setInterval` yerine iki zamanlayıcı
  // kurmak yerine sayaç üzerinden türetmek de mümkündü ama o zaman kırpma 1 sn
  // sürerdi -- göz kırpması 1 saniye sürmez.
  const [blink, setBlink] = useState(false);
  useEffect(() => {
    const timer = setInterval(() => {
      setBlink(true);
      setTimeout(() => setBlink(false), 180);
    }, 3400);
    return () => clearInterval(timer);
  }, []);

  return (
    <View style={[styles.root, { backgroundColor: palette.bg }]}>
      <View style={styles.body}>
        {/* Bekleme ~10-16 sn: maskot o sürede birkaç kez göz kırpıyor. Yüz LCD'de
            olduğu için ifade değişimi cihaz için de doğal. */}
        <Mascot size={104} variant="detailed" mood={blink ? 'blink' : 'listening'} />
        <Overline>Üretiliyor</Overline>

        <Text style={[type.quote, styles.quote, { color: palette.text }]}>
          {`“${prompt}”`}
        </Text>

        {trackCount !== null && (
          <Text style={[type.small, styles.centered, { color: palette.textMuted }]}>
            {`Dinleme geçmişindeki ${trackCount} şarkı bu ruh hâliyle karşılaştırılıyor`}
          </Text>
        )}
      </View>

      <View style={styles.footer}>
        <Overline>Ruh hâli eşleştiriliyor</Overline>
        <ProgressBar />
        <Text style={[type.micro, { color: palette.textFaint }]}>{stageLabel(elapsed)}</Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, paddingHorizontal: space.xl },
  body: { flex: 1, justifyContent: 'center', alignItems: 'center', gap: space.lg },
  quote: { textAlign: 'center' },
  centered: { textAlign: 'center' },
  footer: { paddingBottom: space.xxl, gap: space.md, alignItems: 'center' },
});
