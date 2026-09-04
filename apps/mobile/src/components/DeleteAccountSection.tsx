/**
 * Hesap silme (MVP §6.8 "veri ve gizlilik").
 *
 * İKİ ADIMLI, `Alert.alert` DEĞİL. Bu kod tabanında zaten not var: RN Web'de
 * `Alert.alert` butonları desteklemiyor ve `result/[id].tsx` bu yüzden
 * `window.confirm`e düşüyor. Geri alınamaz bir silme için platforma göre değişen
 * ve web'de çirkin bir kaçışa muhtaç bir onay kabul edilemez; ekran içi ikinci
 * adım her yerde aynı çalışıyor ve NE silineceğini gerçek sayıyla yazabiliyor.
 *
 * Ayrı dosyada çünkü `settings/integrations.tsx` zaten 438 satır ve bu akışın
 * kendi durumu (onay adımı), kendi hata dili ve kendi yönlendirmesi var.
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useRouter } from 'expo-router';
import { useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { api, ApiError } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { useT, type TxKey } from '@/lib/i18n';
import { useLabels } from '@/lib/labels';
import { userKey } from '@/lib/query';
import { useTheme } from '@/theme/ThemeProvider';
import { space } from '@/theme/tokens';
import { type } from '@/theme/typography';

/**
 * Backend uygulama verisini silip auth kaydında takılırsa 500 dönüyor. O durumda
 * kullanıcının verisi GERÇEKTEN silinmiş oluyor; "bir hata oldu, tekrar dene"
 * demek onu duran bir hesabı olduğuna inandırırdı.
 */
function deleteErrorKey(error: Error): TxKey {
  if (error instanceof ApiError && error.status === 500) return 'deleteAccount.partial';
  return 'deleteAccount.failed';
}

export function DeleteAccountSection() {
  const { palette } = useTheme();
  const { t } = useT();
  const labels = useLabels();
  const router = useRouter();
  const queryClient = useQueryClient();
  const signOut = useAuth((s) => s.signOut);
  const userId = useAuth((s) => s.session?.user?.id ?? null);
  const [confirming, setConfirming] = useState(false);

  // Ne silineceğini SAYIYLA yazmak için. Bu sorgu geçmiş ekranında zaten
  // kullanılıyor, yani çoğu zaman önbellekten geliyor -- ek ağ turu değil.
  const generations = useQuery({
    queryKey: userKey(userId, 'generations'),
    queryFn: api.listGenerations,
  });
  const count = generations.data?.length ?? null;

  /**
   * Silme başarılı da olsa 500 de dönse ÇIKIŞ YAPILIYOR: iki durumda da
   * uygulama verisi gitmiş durumda ve kullanıcıyı boş bir arayüzde oturur
   * bırakmak, silmenin işe yaramadığı izlenimi verirdi.
   */
  const remove = useMutation({
    mutationFn: api.deleteAccount,
    onSettled: async () => {
      try {
        await signOut();
      } finally {
        queryClient.clear();
      }
    },
    onSuccess: () => router.replace('/login'),
  });

  if (remove.isPending) {
    return (
      <Text style={[type.body, { color: palette.textMuted }]}>{t('deleteAccount.deleting')}</Text>
    );
  }

  if (!confirming) {
    return (
      <>
        <Pressable
          accessibilityRole="button"
          onPress={() => setConfirming(true)}
          style={styles.trigger}
        >
          <Text style={[type.body, { color: palette.danger }]}>{t('deleteAccount.trigger')}</Text>
        </Pressable>
        {remove.isError && (
          <Text style={[type.small, { color: palette.danger }]}>
            {t(deleteErrorKey(remove.error))}
          </Text>
        )}
      </>
    );
  }

  return (
    <Card style={styles.confirm}>
      <Text style={[type.body, { color: palette.text }]}>{t('deleteAccount.confirmTitle')}</Text>
      <Text style={[type.small, { color: palette.textMuted }]}>
        {count === null
          ? t('deleteAccount.whatGoesUnknown')
          : t('deleteAccount.whatGoes', { playlists: labels.playlists(count) })}
      </Text>
      {/* Spotify'daki kopyalar BİZİM veritabanımızda değil; sildiğimizi iddia
          etmemek dürüstlük meselesi. */}
      <Text style={[type.small, { color: palette.textMuted }]}>
        {t('deleteAccount.spotifyStays')}
      </Text>
      <View style={styles.actions}>
        <Button
          style={styles.action}
          variant="outline"
          label={t('common.cancel')}
          onPress={() => setConfirming(false)}
        />
        <Button
          style={styles.action}
          variant="danger"
          label={t('deleteAccount.confirmYes')}
          onPress={() => remove.mutate()}
        />
      </View>
    </Card>
  );
}

const styles = StyleSheet.create({
  trigger: { minHeight: 44, justifyContent: 'center' },
  confirm: { gap: space.sm },
  actions: { flexDirection: 'row', gap: space.md, marginTop: space.sm },
  action: { flex: 1 },
});
