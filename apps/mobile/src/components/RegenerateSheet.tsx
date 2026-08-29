/**
 * Yeniden üretme seçenekleri (MVP §6.6, spec 2026-08-29 §8).
 *
 * `TrackFeedbackSheet` ile AYNI desen: karartılmış zemin + `Card`. Yeni bir
 * etkileşim dili öğretilmiyor — kullanıcı bu hareketi zaten parça menüsünden
 * biliyor.
 *
 * Kredi maliyeti sayfada AÇIKÇA yazıyor. Bu düğmenin eski hâli ("yenile") ücreti
 * hiç söylemiyordu; dört seçeneğe çıkarmak, ücreti görünmez bırakınca daha da
 * kötü olurdu — kullanıcı dört kez deneyip dört kredi harcayabilir.
 */

import { Modal, Pressable, StyleSheet, Text, View } from 'react-native';

import { Card } from '@/components/ui/Card';
import type { RetryVariant } from '@/lib/types';
import { useTheme } from '@/theme/ThemeProvider';
import { radius, space } from '@/theme/tokens';
import { type } from '@/theme/typography';

interface RegenerateSheetProps {
  visible: boolean;
  onSelect: (variant: RetryVariant) => void;
  onClose: () => void;
}

/**
 * Etiketler küçük harf arayüz sesiyle; açıklamalar seçeneğin NE YAPTIĞINI
 * söylüyor, sıfatı tekrarlamıyor ("daha tanıdık — daha tanıdık" bilgi taşımaz).
 */
const OPTIONS: { value: RetryVariant; label: string; hint: string }[] = [
  { value: 'familiar', label: 'daha tanıdık', hint: 'bildiğin sulara yakın' },
  { value: 'discovery', label: 'daha keşif odaklı', hint: 'hiç duymadıkların' },
  { value: 'energetic', label: 'daha enerjik', hint: 'temposu yüksek' },
  { value: 'darker', label: 'daha karanlık', hint: 'daha loş bir ton' },
];

export function RegenerateSheet({ visible, onSelect, onClose }: RegenerateSheetProps) {
  const { palette } = useTheme();

  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={onClose}>
      {/* Zeminde `accessibilityRole="button"` YOK (2026-08-29'da web'de görüldü):
          RN Web onu `<button>` olarak çiziyor ve seçenekler de `<button>` olduğu
          için iç içe düğmeler oluşuyor. Bu geçersiz HTML; tarayıcı hydration
          hatası veriyor ve tıklamalar güvenilmez hale geliyor (menü bir açılıp
          bir açılmıyordu). Kapatma erişilebilirliği kayb olmadı: aşağıdaki
          "vazgeç" satırı gerçek bir düğme ve `onRequestClose` geri tuşunu/ESC'i
          zaten karşılıyor. */}
      <Pressable
        style={[styles.backdrop, { backgroundColor: palette.scrim }]}
        onPress={onClose}
      >
        {/* İç kartta dokunuş yukarı sızmasın. */}
        <Pressable style={styles.sheet} onPress={() => {}}>
          <Card elevated sheet>
            <Text style={[type.body, { color: palette.text }]}>nasıl yeniden üretelim?</Text>
            <Text style={[type.small, styles.subtitle, { color: palette.textMuted }]}>
              aynı istek, farklı bir yorum — her seçenek 1 kredi
            </Text>

            {OPTIONS.map((option) => (
              <Pressable
                key={option.value}
                accessibilityRole="button"
                accessibilityLabel={`${option.label}, ${option.hint}`}
                style={styles.option}
                onPress={() => onSelect(option.value)}
              >
                <View style={styles.optionText}>
                  <Text style={[type.body, { color: palette.text }]}>{option.label}</Text>
                  {/* `textMuted`: ipucu seçeneğin NE YAPTIĞINI söylüyor ve her
                      seçenek 1 krediye mal oluyor — okunamayan bir ipucu
                      kullanıcıyı yanlış seçime iter. `textFaint` 11px'te AA
                      eşiğinin altında kalıyor (bkz. Badge.tsx notu). */}
                  <Text style={[type.micro, { color: palette.textMuted }]}>{option.hint}</Text>
                </View>
              </Pressable>
            ))}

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
  // 48: dört seçenek alt alta duruyor ve yanlış olana basmak 1 krediye mal
  // oluyor. `TrackFeedbackSheet`in 44'ü geri alınabilir bir işaret için yeterli,
  // burada değil.
  option: { justifyContent: 'center', minHeight: 48 },
  optionText: { gap: 2 },
});
