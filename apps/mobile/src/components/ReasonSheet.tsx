/**
 * "Neden beğenmedin?" sayfası (spec 2026-09-03 §6).
 *
 * `TrackFeedbackSheet` sebebi KENDİ `Modal`ının ikinci adımı olarak soruyor —
 * orada zaten bir sayfa açık ve iç içe `Modal` bu bileşen ailesinde bir kez
 * ısırdı. Playlist satırı ise satır içi iki ikon; ortada açık bir sayfa yok, o
 * yüzden sebep kendi `Modal`ıyla geliyor. Ortak olan liste ve etiketler
 * (`lib/feedback.ts`), kabuk değil.
 *
 * Zemin deseni `TrackFeedbackSheet`in aynısı ve gerekçesi de orada: karartılmış
 * alan kartı SARMIYOR, `accessibilityRole` taşımıyor.
 */

import { Modal, Pressable, StyleSheet, Text, View } from 'react-native';

import { Card } from '@/components/ui/Card';
import type { ReasonOption } from '@/lib/feedback';
import { useT } from '@/lib/i18n';
import { useTheme } from '@/theme/ThemeProvider';
import { radius, space } from '@/theme/tokens';
import { type } from '@/theme/typography';

interface ReasonSheetProps<R extends string> {
  visible: boolean;
  /** Neyin sebebi soruluyor: parça adı ya da "bu liste". */
  subject: string;
  reasons: ReasonOption<R>[];
  /** `null` = kullanıcı sebep belirtmeden geçti; işaret yine yazılıyor. */
  onSelect: (reason: R | null) => void;
  onClose: () => void;
}

export function ReasonSheet<R extends string>({
  visible,
  subject,
  reasons,
  onSelect,
  onClose,
}: ReasonSheetProps<R>) {
  const { palette } = useTheme();
  const { t } = useT();

  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={onClose}>
      <View style={[styles.root, { backgroundColor: palette.scrim }]}>
        <Pressable style={styles.closeArea} onPress={onClose} />

        <View style={styles.sheetWrap}>
          <Card elevated sheet>
            <Text numberOfLines={1} style={[type.body, { color: palette.text }]}>
              {subject}
            </Text>
            <Text style={[type.small, styles.subtitle, { color: palette.textMuted }]}>
              {t('feedback.whyNot')}
            </Text>

            {reasons.map((reason) => (
              <Pressable
                key={reason.value}
                accessibilityRole="button"
                style={styles.option}
                onPress={() => onSelect(reason.value)}
              >
                <Text style={[type.body, { color: palette.textMuted }]}>{t(reason.labelKey)}</Text>
              </Pressable>
            ))}

            {/* Sebep OPSİYONEL: zorunlu olsaydı kullanıcı ya vazgeçer ya rastgele
                seçerdi ve veri kirlenirdi (spec §5). */}
            <Pressable accessibilityRole="button" style={styles.option} onPress={() => onSelect(null)}>
              <Text style={[type.small, { color: palette.textFaint }]}>
                {t('feedback.skipReason')}
              </Text>
            </Pressable>
          </Card>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1 },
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
