/**
 * Yeniden üretme seçenekleri (MVP §6.6, spec 2026-08-29 §8).
 *
 * Kredi maliyeti sayfada AÇIKÇA yazıyor. Bu düğmenin eski hâli ("yenile") ücreti
 * hiç söylemiyordu; beş seçeneğe çıkarmak, ücreti görünmez bırakınca daha da
 * kötü olurdu — kullanıcı beş kez deneyip beş kredi harcayabilir.
 *
 * **İÇ İÇE BASILABİLİR KATMAN YOK (2026-08-29).** Sayfanın eski hâli şuydu:
 *
 *     Pressable (zemin, kapat)
 *       Pressable (kart, onPress={() => {}})   <- "dokunuş sızmasın" hilesi
 *         Pressable (seçenek) x5
 *
 * Ortadaki boş `Pressable` bir hileydi ve bedeli vardı: RN onu `accessible`
 * bir öğe yapıyor, Android erişilebilirlik ağacında kart `clickable="true"`
 * çıkıyor ve başlık metinlerini kendi `content-desc`ine yutuyordu
 * (`"nasıl yeniden üretelim?, aynı istek..."` — cihazda ölçüldü). Seçeneklere
 * dokunmak ARA SIRA hiç kaydedilmiyordu. Aynı desen web'de de iç içe `<button>`
 * üretip tıklamaları güvenilmez yapmıştı (dosyanın eski notu).
 *
 * Yeni yapı iç içeliği tamamen kaldırıyor: kapatma alanı kartın ÜSTÜNDEKİ
 * boşluğu tutan ayrı bir kardeş (`flex: 1`). Kartın alanında rakip bir dokunma
 * hedefi kalmıyor, dolayısıyla "kart üstüne basmak kapatmasın" kuralı yapı
 * gereği sağlanıyor — bir hileye gerek yok.
 *
 * Ara adım olarak `StyleSheet.absoluteFill`li bir kapatma katmanı denendi ve
 * YETMEDİ: kartın ALTINDAN geçen tam ekran bir basılabilir katman, dokunuşun
 * hangi kardeşe gideceğini belirsiz bırakıyor ve seçeneğe basmak sayfayı
 * kapatıyordu (cihazda ölçüldü). Kapatma alanı kartla HİÇ çakışmamalı.
 */

import { useState } from 'react';
import {
  Keyboard,
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';

import { Card } from '@/components/ui/Card';
import type { RetryVariant } from '@/lib/types';
import { useTheme } from '@/theme/ThemeProvider';
import { radius, space } from '@/theme/tokens';
import { type } from '@/theme/typography';

/** Kullanıcının seçimi: ya hazır bir varyant ya da kendi cümlesi. */
export type RegenerateChoice = { variant: RetryVariant } | { note: string };

interface RegenerateSheetProps {
  visible: boolean;
  onSelect: (choice: RegenerateChoice) => void;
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

/**
 * Serbest not için üst sınır. Sunucudaki sınırla (`GenerationRetry.note`) aynı
 * olmalı: istemcide kesip sunucuda reddetmek, kullanıcıya sebebi görünmeyen bir
 * hata verirdi.
 */
export const NOTE_MAX = 200;

export function RegenerateSheet({ visible, onSelect, onClose }: RegenerateSheetProps) {
  const { palette } = useTheme();
  const [note, setNote] = useState('');

  const trimmed = note.trim();

  const close = () => {
    setNote('');
    onClose();
  };

  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={close}>
      <View style={[styles.root, { backgroundColor: palette.scrim }]}>
        {/* Kapatma alanı kartın ÜSTÜNDEKİ boşluk; kartı NE sarıyor NE de altından
            geçiyor. `absoluteFill` denendi ve yetmedi: kartın altında duran tam
            ekran bir basılabilir katman, dokunuşun hangi kardeşe gittiğini
            belirsiz bırakıyordu (cihazda ölçüldü — seçeneğe basmak sayfayı
            kapatıyordu). Şimdi kartın alanında rakip bir dokunma hedefi YOK.

            `accessibilityRole="button"` YOK: RN Web onu `<button>` olarak
            çiziyor ve seçenekler de düğme olduğu için geçersiz iç içe HTML
            çıkıyordu. Kapatma erişilebilirliğini "vazgeç" satırı ve
            `onRequestClose` (geri tuşu / ESC) taşıyor. */}
        <Pressable style={styles.closeArea} onPress={close} />

        <KeyboardAvoidingView
          behavior={Platform.OS === 'ios' ? 'padding' : undefined}
          style={styles.sheetWrap}
        >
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
                onPress={() => onSelect({ variant: option.value })}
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

            {/* Beşinci yol: kullanıcının kendi cümlesi. Hazır seçenekler
                KALIYOR — ikisi (tanıdık/keşif) motorda deterministik kollara
                bağlı ve serbest metin o kolları çeviremez, yalnızca isteme
                cümle ekler. Onları kaldırmak gerçek bir yetenek kaybı olurdu. */}
            <View style={[styles.divider, { backgroundColor: palette.border }]} />

            <Text style={[type.small, styles.noteLabel, { color: palette.textMuted }]}>
              ya da kendin tarif et
            </Text>
            <TextInput
              value={note}
              onChangeText={setNote}
              placeholder="örn. daha az gitar olsun"
              placeholderTextColor={palette.textFaint}
              maxLength={NOTE_MAX}
              multiline
              accessibilityLabel="yeniden üretme notu"
              style={[
                type.body,
                styles.noteInput,
                { color: palette.text, borderColor: palette.border },
              ]}
              onSubmitEditing={Keyboard.dismiss}
            />
            <Pressable
              accessibilityRole="button"
              accessibilityState={{ disabled: !trimmed }}
              disabled={!trimmed}
              style={[
                styles.noteButton,
                {
                  backgroundColor: trimmed ? palette.text : palette.border,
                },
              ]}
              onPress={() => onSelect({ note: trimmed })}
            >
              <Text style={[type.body, { color: trimmed ? palette.bg : palette.textFaint }]}>
                bu notla yeniden üret
              </Text>
            </Pressable>

            <Pressable accessibilityRole="button" style={styles.option} onPress={close}>
              <Text style={[type.small, { color: palette.textFaint }]}>vazgeç</Text>
            </Pressable>
          </Card>
        </KeyboardAvoidingView>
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
  // 48: seçenekler alt alta duruyor ve yanlış olana basmak 1 krediye mal
  // oluyor. `TrackFeedbackSheet`in 44'ü geri alınabilir bir işaret için yeterli,
  // burada değil.
  option: { justifyContent: 'center', minHeight: 48 },
  optionText: { gap: 2 },
  divider: { height: StyleSheet.hairlineWidth, marginVertical: space.md },
  noteLabel: { marginBottom: space.xs },
  noteInput: {
    borderWidth: 1,
    borderRadius: radius.md,
    paddingHorizontal: space.md,
    paddingVertical: space.sm,
    minHeight: 72,
    textAlignVertical: 'top',
  },
  noteButton: {
    marginTop: space.sm,
    minHeight: 48,
    borderRadius: radius.md,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
