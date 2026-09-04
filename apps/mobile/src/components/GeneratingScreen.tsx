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
import { useT, type TxKey } from '@/lib/i18n';
import { useTheme } from '@/theme/ThemeProvider';
import { space } from '@/theme/tokens';
import { type } from '@/theme/typography';

/**
 * Aşama etiketleri YALNIZCA geçen süreye bağlı ve bu gizlenmiyor: hiçbiri sayısal
 * ölçüm ya da backend durumu gibi sunulmuyor (spec §4.2).
 *
 * **Eşikler ölçülmüş faz sürelerinden geliyor** (7 tur, 2026-09-03, llm_v2):
 * pass 0 tanıdıklık okuması ~1 sn, pass 1 sanatçı seçimi medyan 10,4 sn (hattın
 * EN UZUN fazı), katalog araması 2,2 sn, pass 2 kürasyon 2,3 sn, pass 3 duruş
 * denetimi 4,9 sn. Toplam medyan 22,3 sn (19,2 – 39,6).
 *
 * İlk hâli 0-3-12 idi ve iki yerde yanlıştı: son etiket toplamın yarısını tek
 * başına taşıyordu (12. sn'den 22. sn'ye), ve "adaylar toplanıyor" V1 puanlama
 * motorunu anlatıyordu — llm_v2'de katalog araması toplamın onda biri, uzun
 * bekleyen faz sanatçı seçimi.
 *
 * Son aşama kuyruğu da taşımak zorunda: 39,6 sn'lik tur `pass1_ms: 25656`
 * yüzünden uzadı, yani model kaynaklı ve önceden bilinemiyor. Alternatifi sahte
 * bir ilerleme sayacı olurdu; spec §4.2 onu bilinçli olarak reddediyor.
 */
const STAGES: readonly { after: number; key: TxKey }[] = [
  { after: 0, key: 'generating.stages.reading' },
  { after: 2, key: 'generating.stages.artists' },
  { after: 12, key: 'generating.stages.tracks' },
  { after: 17, key: 'generating.stages.ordering' },
];

function stageKey(elapsedSeconds: number): TxKey {
  let key = STAGES[0].key;
  for (const stage of STAGES) {
    if (elapsedSeconds >= stage.after) key = stage.key;
  }
  return key;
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
  const { t } = useT();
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
        {/* Bekleme medyan 22 sn (ölçüm 2026-09-03): maskot o sürede altı-yedi kez
            göz kırpıyor. Yüz LCD'de
            olduğu için ifade değişimi cihaz için de doğal. */}
        <Mascot size={104} variant="detailed" mood={blink ? 'blink' : 'listening'} />
        <Overline>{t('generating.overline')}</Overline>

        <Text style={[type.quote, styles.quote, { color: palette.text }]}>
          {`“${prompt}”`}
        </Text>

        {trackCount !== null && (
          <Text style={[type.small, styles.centered, { color: palette.textMuted }]}>
            {t('generating.comparing', { count: trackCount })}
          </Text>
        )}
      </View>

      <View style={styles.footer}>
        <Overline>{t('generating.matching')}</Overline>
        <ProgressBar />
        <Text style={[type.micro, { color: palette.textFaint }]}>{t(stageKey(elapsed))}</Text>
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
