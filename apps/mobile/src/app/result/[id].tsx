import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useLocalSearchParams, useRouter } from 'expo-router';
import {
  ActivityIndicator,
  Alert,
  Linking,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';

import { api, ApiError } from '@/lib/api';
import type { PlaylistExportResult, SkipReason } from '@/lib/types';

// index.tsx'tekiyle aynı metin ve akış; route dosyaları arası import expo-router'da
// kirli bir desen olduğu için kopya bilinçli (plan: "result kendi kopyasını alır").
const DELETE_CONFIRM_MESSAGE =
  "Bu playlist uygulamadan silinecek. Spotify'a aktardıysan oradaki kopyası durur.";

function confirmDelete(onConfirm: () => void) {
  if (Platform.OS === 'web') {
    if (window.confirm(DELETE_CONFIRM_MESSAGE)) onConfirm();
    return;
  }
  Alert.alert('Playlist silinsin mi?', DELETE_CONFIRM_MESSAGE, [
    { text: 'Vazgeç', style: 'cancel' },
    { text: 'Sil', style: 'destructive', onPress: onConfirm },
  ]);
}

export default function ResultScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const router = useRouter();
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ['generation', id],
    queryFn: () => api.getGeneration(id),
    enabled: !!id,
  });

  const queryClient = useQueryClient();

  const removeMutation = useMutation({
    mutationFn: () => api.deleteGeneration(id as string),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['generations'] });
      router.replace('/');
    },
  });
  const spotify = useQuery({ queryKey: ['spotify-status'], queryFn: api.spotifyStatus });

  const playlistId = data?.playlist?.id;
  const exportMutation = useMutation<PlaylistExportResult, Error>({
    mutationFn: () => api.exportPlaylistToSpotify(playlistId as string),
    onSuccess: () => {
      // Playlist artık provider_playlist_id taşıyor: düğme "güncelle"ye dönsün.
      void queryClient.invalidateQueries({ queryKey: ['generation', id] });
    },
  });

  if (isLoading) {
    return (
      <View style={styles.center}>
        <ActivityIndicator />
      </View>
    );
  }

  if (isError || !data?.playlist) {
    return (
      <View style={styles.center}>
        <Text style={styles.error}>Playlist yüklenemedi: {String(error ?? 'bilinmiyor')}</Text>
      </View>
    );
  }

  const { playlist } = data;
  const connected = spotify.data?.connected === true;
  const exported = exportMutation.data;
  const busy = exportMutation.isPending;

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.title}>{playlist.title}</Text>
      <Text style={styles.description}>{playlist.description}</Text>
      {/* Metin ifade olarak veriliyor: JSX gövdesinde çıplak kesme işareti
          react/no-unescaped-entities kuralını ihlal ediyor. */}
      {data.is_stub && (
        <Text style={styles.stubBadge}>{"Taslak sonuç — gerçek öneri motoru Faz 5'te."}</Text>
      )}

      <View style={styles.exportBox}>
        {!connected && (
          <Text style={styles.exportHint}>
            {'Spotify’a aktarmak için hesabını Ayarlar > Entegrasyonlar’dan bağla.'}
          </Text>
        )}
        <Pressable
          accessibilityRole="button"
          disabled={!connected || busy || !playlistId}
          onPress={() => exportMutation.mutate()}
          style={[styles.exportButton, (!connected || busy) && styles.exportButtonOff]}
        >
          <Text style={styles.exportButtonText}>
            {busy
              ? 'Aktarılıyor…'
              : playlist.provider_playlist_id
                ? 'Spotify’da güncelle'
                : 'Spotify’a aktar'}
          </Text>
        </Pressable>

        {playlist.provider_playlist_id && !exported && (
          <Text style={styles.exportHint}>
            {'Güncelleme, Spotify’daki playlist’in içeriğini bu listeyle değiştirir.'}
          </Text>
        )}

        {exportMutation.isError && (
          <Text style={styles.exportError}>{exportErrorMessage(exportMutation.error)}</Text>
        )}

        {exported && (
          <View style={styles.exportResult}>
            <Text style={styles.exportSummary}>
              {`${exported.exported.length}/${
                exported.exported.length + exported.skipped.length
              } parça aktarıldı.`}
            </Text>
            <Pressable
              accessibilityRole="link"
              onPress={() => void Linking.openURL(exported.provider_playlist_url)}
            >
              <Text style={styles.exportLink}>{'Spotify’da aç'}</Text>
            </Pressable>
            {/* Spotify Web API'sinde "public" alanı erişim denetimi değil, yalnızca
                profilde yayınlanma tercihi — gizli playlist oluşturmanın API yolu yok.
                Sessiz kalmak kullanıcıyı yanıltırdı. */}
            <Text style={styles.exportHint}>
              {'Spotify playlist’i herkese açık oluşturuyor. Gizlemek için Spotify uygulamasında playlist’e uzun bas → “Gizli yap”.'}
            </Text>
            {exported.skipped.map((skipped) => (
              <Text key={skipped.position} style={styles.exportSkipped}>
                {`${skipped.track_name} — ${SKIP_REASONS[skipped.reason]}`}
              </Text>
            ))}
          </View>
        )}
      </View>

      <Pressable
        accessibilityRole="button"
        disabled={removeMutation.isPending}
        onPress={() => confirmDelete(() => removeMutation.mutate())}
        style={styles.deleteRow}
      >
        <Text style={styles.deleteText}>
          {removeMutation.isPending ? 'Siliniyor…' : "Playlist'i sil"}
        </Text>
      </Pressable>
      {removeMutation.isError && (
        <Text style={styles.error}>Silinemedi, tekrar dene.</Text>
      )}

      <View style={styles.list}>
        {playlist.items.map((item) => (
          <View key={item.position} style={styles.item}>
            <Text style={styles.position}>{item.position}</Text>
            <View style={styles.itemBody}>
              <Text style={styles.track}>{item.track_name}</Text>
              <Text style={styles.artist}>
                {item.artist_name}
                {item.album_name ? ` · ${item.album_name}` : ''}
              </Text>
            </View>
          </View>
        ))}
      </View>
    </ScrollView>
  );
}

const SKIP_REASONS: Record<SkipReason, string> = {
  no_match: 'katalogda bulunamadı',
  low_confidence: 'eşleşme güvenilir değil',
  deadline: 'süre doldu, denenmedi',
  provider_error: 'Spotify yanıt vermedi',
};

function exportErrorMessage(error: Error): string {
  if (error instanceof ApiError) {
    // 403 kalıcı bir erişim reddi (Spotify uç kısıtı); "tekrar dene" dememek kasıtlı.
    if (error.status === 403) return 'Spotify bu işleme izin vermiyor. Tekrar denemek işe yaramaz.';
    if (error.status === 409) return 'Spotify hesabını Ayarlar > Entegrasyonlar’dan bağla.';
    if (error.status === 422) return 'Bu playlist’teki hiçbir parça Spotify’da bulunamadı.';
    if (error.status === 502) return 'Spotify şu anda yanıt vermiyor, sonra tekrar dene.';
  }
  return 'Aktarma başarısız oldu.';
}

const styles = StyleSheet.create({
  center: { flex: 1, justifyContent: 'center', alignItems: 'center', padding: 24 },
  container: { padding: 20, gap: 6 },
  title: { fontSize: 24, fontWeight: '800' },
  description: { fontSize: 14, color: '#57606a', marginBottom: 8 },
  stubBadge: { fontSize: 12, color: '#9a6700', marginBottom: 8 },
  error: { color: '#cf222e', textAlign: 'center' },
  exportBox: { gap: 8, marginTop: 12 },
  exportButton: {
    backgroundColor: '#1db954',
    paddingVertical: 12,
    borderRadius: 24,
    alignItems: 'center',
  },
  exportButtonOff: { backgroundColor: '#8b949e' },
  exportButtonText: { color: '#ffffff', fontWeight: '700', fontSize: 15 },
  exportHint: { fontSize: 12, color: '#57606a' },
  exportError: { fontSize: 13, color: '#cf222e' },
  exportResult: { gap: 4 },
  exportSummary: { fontSize: 14, fontWeight: '600' },
  exportLink: { fontSize: 14, color: '#0969da', fontWeight: '600' },
  exportSkipped: { fontSize: 12, color: '#9a6700' },
  deleteRow: { alignItems: 'center', paddingVertical: 8 },
  deleteText: { color: '#cf222e', fontSize: 13 },
  list: { gap: 10, marginTop: 8 },
  item: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  position: { width: 24, textAlign: 'right', color: '#8b949e', fontVariant: ['tabular-nums'] },
  itemBody: { flex: 1 },
  track: { fontSize: 16, fontWeight: '600' },
  artist: { fontSize: 13, color: '#57606a' },
});
