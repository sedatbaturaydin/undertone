/**
 * Parça geri bildirim menüsü (spec: geri-bildirim §6.1).
 *
 * Satır sonundaki `⋯` bunu açıyor. Üç seçenek birbirini dışlıyor — veri modeli de
 * öyle: bir parçada ya beğeni ya sanatçı işareti var.
 *
 * `Alert.alert` KULLANILMIYOR: modal diyaloglar oturumu bloklar ve seçenek sayısı
 * platformlar arasında tutarsız çiziliyor. `Modal` + `Card` hem koyu temada doğru
 * görünüyor hem de seçili değeri vurgulayabiliyor.
 *
 * "beğenmedim" seçilince AYNI `Modal` sebep adımına geçiyor (spec 2026-09-03 §6).
 * İç içe `Modal` YOK: bu bileşende o sınıf hata bir kez ısırdı (aşağıdaki zemin
 * notu), ve ikinci bir `Modal` katmanı Android'de aynı türden dokunuş
 * kayıplarına açık. Adım değişimi bileşenin kendi state'i.
 */

import { useState } from 'react';
import { Modal, Pressable, StyleSheet, Text, View } from 'react-native';

import { Card } from '@/components/ui/Card';
import type { FeedbackValue, ItemDownReason } from '@/lib/types';
import { useTheme } from '@/theme/ThemeProvider';
import { radius, space } from '@/theme/tokens';
import { type } from '@/theme/typography';

interface TrackFeedbackSheetProps {
  visible: boolean;
  trackName: string;
  artistName: string;
  current: FeedbackValue | null;
  /** Seçili `down`un sebebi; menüde yalnızca GÖSTERİLİYOR, değiştirilmiyor. */
  currentReason: ItemDownReason | null;
  onSelect: (value: FeedbackValue | null, reason?: ItemDownReason | null) => void;
  onClose: () => void;
}

const OPTIONS: { value: FeedbackValue; label: string }[] = [
  { value: 'up', label: 'beğendim' },
  { value: 'down', label: 'beğenmedim' },
  { value: 'less_artist', label: 'bu sanatçıdan daha az öner' },
];

/**
 * Sebep kodları. Etiketler kodun kendisi kadar SABİT: değiştirmek toplanmış
 * veriyi böler (spec §3). Sıra da rastgele değil — en sık beklenen ikisi başta,
 * "kusur değil" kaçış kapısı sonda.
 */
const REASONS: { value: ItemDownReason; label: string }[] = [
  { value: 'wrong_stance', label: 'isteğime uymadı' },
  { value: 'wrong_track', label: 'sanatçı doğru, şarkı yanlış' },
  { value: 'too_familiar', label: 'bunu zaten dinliyorum' },
  { value: 'too_random', label: 'alakasız geldi' },
  { value: 'not_for_me', label: 'sadece sevmedim' },
];

const REASON_LABEL = Object.fromEntries(REASONS.map((r) => [r.value, r.label])) as Record<
  ItemDownReason,
  string
>;

export function TrackFeedbackSheet({
  visible,
  trackName,
  artistName,
  current,
  currentReason,
  onSelect,
  onClose,
}: TrackFeedbackSheetProps) {
  const { palette } = useTheme();
  // Sebep adımı bileşenin kendi durumu: dışarısı tek bir PUT görüyor.
  const [askReason, setAskReason] = useState(false);

  // Adım, sayfadan ÇIKAN her yolda sıfırlanıyor. Bugünkü çağıran bileşeni
  // koşullu çiziyor (`{sheetTrack && ...}`), yani her açılışta yeniden monte
  // oluyor ve state kendiliğinden temizleniyor — ama buna güvenmek, bileşeni
  // monte tutup `visible={false}` geçen bir çağıranda sessizce kırılırdı:
  // bir sonraki parçanın menüsü sebep adımında açılırdı. `useEffect` ile
  // `visible`ı izlemek de aynı işi yapardı ama effect içinde senkron setState
  // kademeli render tetikliyor (eslint kuralı).
  const close = () => {
    setAskReason(false);
    onClose();
  };
  const choose = (value: FeedbackValue | null, reason?: ItemDownReason | null) => {
    setAskReason(false);
    onSelect(value, reason);
  };

  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={close}>
      {/* Karartılmış zemine dokunmak kapatıyor: sayfa altı menülerin beklenen
          davranışı. Kapatma alanı kartın ÜSTÜNDEKİ boşluk; kartı NE sarıyor NE
          de altından geçiyor.

          Eski hâli kartı bir `Pressable`la SARIYORDU (`onPress={() => {}}`,
          "dokunuş sızmasın" hilesi) ve bedeli vardı: RN o sarmalayıcıyı
          `accessible` bir öğe yapıyor, Android ağacında kart `clickable="true"`
          çıkıyor ve başlık metinlerini kendi `content-desc`ine yutuyordu.
          Seçeneklere dokunmak ARA SIRA hiç kaydedilmiyordu — cihazda ölçüldü,
          `⋯` menüsü arka arkaya iki kez açılmadı. Aynı düzeltme
          `RegenerateSheet`te de var; gerekçenin tamamı orada.

          `accessibilityRole="button"` YOK: RN Web zemini `<button>` olarak
          çiziyordu ve içindeki seçenekler iç içe `<button>` oluşturuyordu. */}
      <View style={[styles.root, { backgroundColor: palette.scrim }]}>
        <Pressable style={styles.closeArea} onPress={close} />

        <View style={styles.sheetWrap}>
          <Card elevated sheet>
            <Text numberOfLines={1} style={[type.body, { color: palette.text }]}>
              {trackName}
            </Text>
            <Text numberOfLines={1} style={[type.small, styles.subtitle, { color: palette.textMuted }]}>
              {artistName}
            </Text>

            {askReason ? (
              <>
                {REASONS.map((reason) => (
                  <Pressable
                    key={reason.value}
                    accessibilityRole="button"
                    style={styles.option}
                    onPress={() => choose('down', reason.value)}
                  >
                    <Text style={[type.body, { color: palette.textMuted }]}>{reason.label}</Text>
                  </Pressable>
                ))}
                {/* Sebep OPSİYONEL: zorunlu olsaydı kullanıcı ya vazgeçer ya
                    rastgele seçerdi ve veri kirlenirdi (spec §5). */}
                <Pressable
                  accessibilityRole="button"
                  style={styles.option}
                  onPress={() => choose('down', null)}
                >
                  <Text style={[type.small, { color: palette.textFaint }]}>
                    sebep belirtmeden geç
                  </Text>
                </Pressable>
              </>
            ) : (
              <>
                {OPTIONS.map((option) => {
                  const selected = current === option.value;
                  return (
                    <Pressable
                      key={option.value}
                      accessibilityRole="button"
                      accessibilityState={{ selected }}
                      style={styles.option}
                      onPress={() => {
                        // Seçili seçeneğe tekrar dokunmak `null` gönderiyor: toggle
                        // kararı burada, çünkü o an hangi değerin seçili olduğunu
                        // bilen taraf bu. Sunucuda toggle olsaydı PUT idempotent
                        // olmazdı. Sebebi DEĞİŞTİRMEK için kaldır-yeniden ekle:
                        // "seçiliye dokunmak sebebi sorsun" toggle'ı bozardı.
                        if (selected) {
                          choose(null);
                          return;
                        }
                        // Yalnızca `down` sebep soruyor; diğer ikisi doğrudan yazıyor.
                        if (option.value === 'down') {
                          setAskReason(true);
                          return;
                        }
                        choose(option.value);
                      }}
                    >
                      <Text
                        style={[type.body, { color: selected ? palette.text : palette.textMuted }]}
                      >
                        {selected && option.value === 'down' && currentReason
                          ? `${option.label} · ${REASON_LABEL[currentReason]}`
                          : option.label}
                      </Text>
                      {selected && <Text style={[type.body, { color: palette.text }]}>✓</Text>}
                    </Pressable>
                  );
                })}

                <Pressable accessibilityRole="button" style={styles.option} onPress={close}>
                  <Text style={[type.small, { color: palette.textFaint }]}>vazgeç</Text>
                </Pressable>
              </>
            )}
          </Card>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1 },
  // Kartın üstünde kalan boşluk: dokununca kapatıyor.
  closeArea: { flex: 1 },
  sheetWrap: { padding: space.lg, borderRadius: radius.lg },
  subtitle: { marginBottom: space.md },
  option: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    minHeight: 44,
  },
});
