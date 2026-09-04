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
import { relativeTime, swatchIndexFor } from '@/lib/format';
import { goBackOr } from '@/lib/navigation';
import { userKey } from '@/lib/query';
import { useTheme } from '@/theme/ThemeProvider';
import { SWATCH_COUNT, radius, space } from '@/theme/tokens';
import { type } from '@/theme/typography';

// result/[id].tsx'tekiyle aynı metin ve akış; route dosyaları arası import
// expo-router'da kirli bir desen olduğu için kopya bilinçli.
const DELETE_CONFIRM_MESSAGE =
  "Bu playlist uygulamadan silinecek. Spotify'a aktardıysan oradaki kopyası durur.";

function confirmDelete(onConfirm: () => void) {
  if (Platform.OS === 'web') {
    // RN Web'de Alert.alert butonları desteklemiyor; window.confirm tek seçenek.
    if (window.confirm(DELETE_CONFIRM_MESSAGE)) onConfirm();
    return;
  }
  Alert.alert('Playlist silinsin mi?', DELETE_CONFIRM_MESSAGE, [
    { text: 'Vazgeç', style: 'cancel' },
    { text: 'Sil', style: 'destructive', onPress: onConfirm },
  ]);
}

export default function ArchiveScreen() {
  useGradientOrigin('top');
  const session = useAuth((s) => s.session);
  const userId = session?.user?.id ?? null;
  const router = useRouter();
  const { palette } = useTheme();
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const history = useQuery({
    queryKey: userKey(userId, 'generations'),
    queryFn: api.listGenerations,
    enabled: !!session,
  });

  const removeGeneration = useMutation({
    mutationFn: api.deleteGeneration,
    onSuccess: () => {
      setDeleteError(null);
      void history.refetch();
    },
    onError: (err) => {
      // Zaten silinmişse (404) sessizce tazele; başarı ile aynı sonuç.
      if (err instanceof ApiError && err.status === 404) {
        setDeleteError(null);
        void history.refetch();
        return;
      }
      setDeleteError('Silinemedi, tekrar dene.');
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
            accessibilityLabel="Geri"
            onPress={() => goBackOr(router)}
            style={styles.iconButton}
          >
            <Icon name="back" color={palette.text} />
          </Pressable>
          <Overline>Arşiv</Overline>
          {/* Sağda boş kutu: overline ortada kalsın. */}
          <View style={styles.iconButton} />
        </View>

        {history.isLoading && (
          <View style={styles.state}>
            <ActivityIndicator color={palette.textMuted} />
            {/* Göstergenin yanına metin: tek başına dönen bir daire ekran
                okuyucuya donmuş bir sayfa gibi geliyor. */}
            <Text style={[type.small, { color: palette.textMuted }]}>arşiv yükleniyor</Text>
          </View>
        )}
        {history.isError && (
          <Text style={[type.body, { color: palette.danger }]}>
            Arşiv yüklenemedi. Bağlantını kontrol edip tekrar dene.
          </Text>
        )}
        {/* Boş durum SEBEBİ ve SIRADAKİ EYLEMİ yazıyor, "veri yok" demiyor. */}
        {history.data?.length === 0 && (
          <Text style={[type.body, { color: palette.textMuted }]}>
            Henüz üretim yok. Ana ekranda nasıl bir şey dinlemek istediğini yaz, ilk listen buraya
            düşecek.
          </Text>
        )}
        {deleteError !== null && (
          <Text style={[type.small, { color: palette.danger }]}>{deleteError}</Text>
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
                    {`${gen.playlist?.items.length ?? 0} şarkı · ${relativeTime(gen.created_at)}`}
                  </Text>
                </View>
              </Pressable>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="Playlist'i sil"
                disabled={removeGeneration.isPending}
                onPress={() => confirmDelete(() => removeGeneration.mutate(gen.id))}
                style={styles.deleteButton}
              >
                <Text style={[type.small, { color: palette.danger }]}>sil</Text>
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
