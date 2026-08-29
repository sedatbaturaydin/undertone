/**
 * Parça geri bildirim menüsü (spec: geri-bildirim §6.1).
 *
 * Satır sonundaki `⋯` bunu açıyor. Üç seçenek birbirini dışlıyor — veri modeli de
 * öyle: bir parçada ya beğeni ya sanatçı işareti var.
 *
 * `Alert.alert` KULLANILMIYOR: modal diyaloglar oturumu bloklar ve seçenek sayısı
 * platformlar arasında tutarsız çiziliyor. `Modal` + `Card` hem koyu temada doğru
 * görünüyor hem de seçili değeri vurgulayabiliyor.
 */

import { Modal, Pressable, StyleSheet, Text } from 'react-native';

import { Card } from '@/components/ui/Card';
import type { FeedbackValue } from '@/lib/types';
import { useTheme } from '@/theme/ThemeProvider';
import { radius, space } from '@/theme/tokens';
import { type } from '@/theme/typography';

interface TrackFeedbackSheetProps {
  visible: boolean;
  trackName: string;
  artistName: string;
  current: FeedbackValue | null;
  onSelect: (value: FeedbackValue | null) => void;
  onClose: () => void;
}

const OPTIONS: { value: FeedbackValue; label: string }[] = [
  { value: 'up', label: 'beğendim' },
  { value: 'down', label: 'beğenmedim' },
  { value: 'less_artist', label: 'bu sanatçıdan daha az öner' },
];

export function TrackFeedbackSheet({
  visible,
  trackName,
  artistName,
  current,
  onSelect,
  onClose,
}: TrackFeedbackSheetProps) {
  const { palette } = useTheme();

  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={onClose}>
      {/* Karartılmış zemine dokunmak kapatıyor: sayfa altı menülerin beklenen davranışı.
          `accessibilityRole="button"` KALDIRILDI (2026-08-29): RN Web zemini
          `<button>` olarak çiziyordu ve içindeki seçenek düğmeleri iç içe
          `<button>` oluşturuyordu — geçersiz HTML, hydration hatası ve
          güvenilmez tıklama. Aynı düzeltme `RegenerateSheet`te de var; kapatma
          erişilebilirliğini "vazgeç" satırı ve `onRequestClose` taşıyor. */}
      <Pressable
        style={[styles.backdrop, { backgroundColor: palette.scrim }]}
        onPress={onClose}
      >
        {/* İç kartta dokunuş yukarı sızmasın: kart üstüne basmak menüyü kapatmamalı. */}
        <Pressable style={styles.sheet} onPress={() => {}}>
          <Card elevated sheet>
            <Text numberOfLines={1} style={[type.body, { color: palette.text }]}>
              {trackName}
            </Text>
            <Text numberOfLines={1} style={[type.small, styles.subtitle, { color: palette.textMuted }]}>
              {artistName}
            </Text>

            {OPTIONS.map((option) => {
              const selected = current === option.value;
              return (
                <Pressable
                  key={option.value}
                  accessibilityRole="button"
                  accessibilityState={{ selected }}
                  style={styles.option}
                  // Seçili seçeneğe tekrar dokunmak `null` gönderiyor: toggle kararı
                  // burada, çünkü o an hangi değerin seçili olduğunu bilen taraf bu.
                  // Sunucuda toggle olsaydı PUT idempotent olmazdı.
                  onPress={() => onSelect(selected ? null : option.value)}
                >
                  <Text
                    style={[type.body, { color: selected ? palette.text : palette.textMuted }]}
                  >
                    {option.label}
                  </Text>
                  {selected && (
                    <Text style={[type.body, { color: palette.text }]}>✓</Text>
                  )}
                </Pressable>
              );
            })}

            <Pressable accessibilityRole="button" style={styles.option} onPress={onClose}>
              <Text style={[type.small, { color: palette.textFaint }]}>vazgeç</Text>
            </Pressable>
          </Card>
        </Pressable>
      </Pressable>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: { flex: 1, justifyContent: 'flex-end', padding: space.lg },
  sheet: { borderRadius: radius.lg },
  subtitle: { marginBottom: space.md },
  option: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    minHeight: 44,
  },
});
