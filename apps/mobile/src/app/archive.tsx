/**
 * Arşiv ekranı (spec: arayuz-yenileme §4.5).
 *
 * `index.tsx`'ten taşınan geçmiş üretim listesi. Silme akışı (onay diyaloğu,
 * 404'ü sessiz tazeleme) AYNEN taşındı — davranış değişmiyor, yalnızca yer ve
 * stil değişiyor.
 */

import { useMutation, useQuery } from '@tanstack/react-query';
import { Redirect, useRouter } from 'expo-router';
import { useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';

import { useGradientOrigin } from '@/components/Gradient';
import { Card } from '@/components/ui/Card';
import { Icon } from '@/components/ui/Icon';
import { Overline } from '@/components/ui/Overline';
import { api, ApiError } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { swatchIndexFor } from '@/lib/format';
import { useT, type TFunction } from '@/lib/i18n';
import { useLabels } from '@/lib/labels';
import { goBackOr } from '@/lib/navigation';
import { userKey } from '@/lib/query';
import { useTheme } from '@/theme/ThemeProvider';
import { SWATCH_COUNT, radius, space } from '@/theme/tokens';
import { type } from '@/theme/typography';

// result/[id].tsx'tekiyle aynı akış ve aynı sözlük anahtarları; route dosyaları
// arası import expo-router'da kirli bir desen olduğu için fonksiyon kopya.
function confirmDelete(t: TFunction, onConfirm: () => void) {
  const body = t('result.deleteConfirmBody');
  if (Platform.OS === 'web') {
    // RN Web'de Alert.alert butonları desteklemiyor; window.confirm tek seçenek.
    if (window.confirm(body)) onConfirm();
    return;
  }
  Alert.alert(t('result.deleteConfirmTitle'), body, [
    { text: t('common.cancel'), style: 'cancel' },
    { text: t('result.deleteConfirmYes'), style: 'destructive', onPress: onConfirm },
  ]);
}

export default function ArchiveScreen() {
  useGradientOrigin('top');
  const session = useAuth((s) => s.session);
  const userId = session?.user?.id ?? null;
  const router = useRouter();
  const { palette } = useTheme();
  const { t } = useT();
  const labels = useLabels();
  // Hata METNİ değil VARLIĞI tutuluyor: metin render sırasında çevriliyor, yani
  // kullanıcı bu arada dili değiştirirse cümle bayat dilde kalmıyor.
  const [deleteFailed, setDeleteFailed] = useState(false);

  const history = useQuery({
    queryKey: userKey(userId, 'generations'),
    queryFn: api.listGenerations,
    enabled: !!session,
  });

  const removeGeneration = useMutation({
    mutationFn: api.deleteGeneration,
    onSuccess: () => {
      setDeleteFailed(false);
      void history.refetch();
    },
    onError: (err) => {
      // Zaten silinmişse (404) sessizce tazele; başarı ile aynı sonuç.
      if (err instanceof ApiError && err.status === 404) {
        setDeleteFailed(false);
        void history.refetch();
        return;
      }
      setDeleteFailed(true);
    },
  });

  if (!session) {
    return <Redirect href="/login" />;
  }

  return (
    <View style={styles.root}>
      <ScrollView contentContainerStyle={styles.container}>
        <View style={styles.topRow}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={t('a11y.back')}
            onPress={() => goBackOr(router)}
            style={styles.iconButton}
          >
            <Icon name="back" color={palette.text} />
          </Pressable>
          <Overline>{t('archive.title')}</Overline>
          {/* Sağda boş kutu: overline ortada kalsın. */}
          <View style={styles.iconButton} />
        </View>

        {history.isLoading && (
          <View style={styles.state}>
            <ActivityIndicator color={palette.textMuted} />
            {/* Göstergenin yanına metin: tek başına dönen bir daire ekran
                okuyucuya donmuş bir sayfa gibi geliyor. */}
            <Text style={[type.small, { color: palette.textMuted }]}>{t('archive.loading')}</Text>
          </View>
        )}
        {history.isError && (
          <Text style={[type.body, { color: palette.danger }]}>
            {t('archive.loadFailed')}
          </Text>
        )}
        {/* Boş durum SEBEBİ ve SIRADAKİ EYLEMİ yazıyor, "veri yok" demiyor. */}
        {history.data?.length === 0 && (
          <Text style={[type.body, { color: palette.textMuted }]}>
            {t('archive.empty')}
          </Text>
        )}
        {deleteFailed && (
          <Text style={[type.small, { color: palette.danger }]}>{t('archive.deleteFailed')}</Text>
        )}

        {/* Liste kendi kabında: kartlar arası boşluk (sm), başlıkla liste arası
            boşluktan (lg) daha küçük. Tek bir gap değeri sayfayı düz bir şerit
            gibi okutuyordu (`DESIGN.md` §1, RİTİM 2). */}
        <View style={styles.list}>
          {history.data?.map((gen) => (
            <Card key={gen.id} style={styles.card}>
              <Pressable
                accessibilityRole="button"
                onPress={() => router.push(`/result/${gen.id}`)}
                style={styles.cardBody}
              >
                <View
                  style={[
                    styles.swatch,
                    { backgroundColor: palette.swatch[swatchIndexFor(gen.id, SWATCH_COUNT)] },
                  ]}
                />
                <View style={styles.cardText}>
                  <Text numberOfLines={2} style={[type.body, { color: palette.text }]}>
                    {gen.prompt}
                  </Text>
                  <Text style={[type.small, { color: palette.textFaint }]}>
                    {[labels.songs(gen.playlist?.items.length ?? 0), labels.relativeTime(gen.created_at)]
                      .filter((part): part is string => part !== null)
                      .join(' · ')}
                  </Text>
                </View>
              </Pressable>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={t('a11y.deletePlaylist')}
                disabled={removeGeneration.isPending}
                onPress={() => confirmDelete(t, () => removeGeneration.mutate(gen.id))}
                style={styles.deleteButton}
              >
                <Text style={[type.small, { color: palette.danger }]}>{t('archive.delete')}</Text>
              </Pressable>
            </Card>
          ))}
        </View>
      </ScrollView>
    </View>
  );
}

const SWATCH_SIZE = 44;

const styles = StyleSheet.create({
  root: { flex: 1 },
  container: {
    paddingHorizontal: space.xl,
    paddingTop: space.sm,
    paddingBottom: space.xxl,
    gap: space.lg,
  },
  topRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  iconButton: { minWidth: 44, minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  state: { flexDirection: 'row', alignItems: 'center', gap: space.md },
  list: { gap: space.sm },
  card: { flexDirection: 'row', alignItems: 'center', gap: space.md, padding: space.md },
  cardBody: { flex: 1, flexDirection: 'row', alignItems: 'center', gap: space.md },
  cardText: { flex: 1, gap: space.xs },
  swatch: { width: SWATCH_SIZE, height: SWATCH_SIZE, borderRadius: radius.xs },
  // 44pt: yıkıcı bir eylemin dokunma hedefi parmak için yeterli olmalı (R-03).
  deleteButton: {
    minWidth: 44,
    minHeight: 44,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: space.sm,
  },
});
