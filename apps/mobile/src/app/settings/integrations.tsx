import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ActivityIndicator,
  Linking,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';

import { api } from '@/lib/api';
import { connectSpotify, SpotifyCancelledError } from '@/lib/spotify';

// MVP.md §6.3: kullanıcı hangi verilere erişildiğini görmeli. Scope adları teknik,
// bu yüzden her biri Türkçe bir cümleye eşleniyor.
const SCOPE_LABELS: Record<string, string> = {
  'user-read-email': 'Spotify hesabının e-posta adresi',
  'user-top-read': 'En çok dinlediğin şarkı ve sanatçılar',
  'user-read-recently-played': 'Son dinlediklerin',
  'user-library-read': 'Kaydettiğin şarkılar',
  'playlist-modify-public': 'Senin adına herkese açık playlist oluşturma',
  'playlist-modify-private': 'Senin adına gizli playlist oluşturma',
};

const SPOTIFY_APPS_URL = 'https://www.spotify.com/account/apps/';

export default function IntegrationsScreen() {
  const queryClient = useQueryClient();

  const status = useQuery({ queryKey: ['spotify-status'], queryFn: api.spotifyStatus });

  const connect = useMutation({
    mutationFn: connectSpotify,
    onSuccess: (next) => queryClient.setQueryData(['spotify-status'], next),
  });

  const disconnect = useMutation({
    mutationFn: api.spotifyDisconnect,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['spotify-status'] }),
  });

  if (status.isLoading) {
    return (
      <View style={styles.center}>
        <ActivityIndicator />
      </View>
    );
  }

  if (status.data && !status.data.configured) {
    return (
      <View style={styles.center}>
        <Text style={styles.muted}>Spotify entegrasyonu bu sunucuda yapılandırılmamış.</Text>
      </View>
    );
  }

  const connected = status.data?.connected ?? false;

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.heading}>Spotify</Text>

      {connected ? (
        <>
          <Text style={styles.connected}>Bağlı — {status.data?.provider_user_id}</Text>
          <Text style={styles.muted}>
            Uygulamanın Spotify yetkisini tamamen kaldırmak için Spotify hesap ayarlarını da
            kullanabilirsin.
          </Text>
          <Pressable onPress={() => void Linking.openURL(SPOTIFY_APPS_URL)}>
            <Text style={styles.link}>Spotify hesap ayarlarını aç</Text>
          </Pressable>
          <Pressable
            style={[styles.button, styles.danger, disconnect.isPending && styles.buttonDisabled]}
            disabled={disconnect.isPending}
            onPress={() => disconnect.mutate()}
          >
            <Text style={styles.buttonText}>Bağlantıyı kaldır</Text>
          </Pressable>
        </>
      ) : (
        <>
          <Text style={styles.muted}>
            Playlist üretebilmek için Spotify hesabını bağlaman gerekiyor. Uygulama şu izinleri
            isteyecek:
          </Text>
          <View style={styles.scopes}>
            {Object.values(SCOPE_LABELS).map((label) => (
              <Text key={label} style={styles.scopeText}>
                • {label}
              </Text>
            ))}
          </View>
          <Pressable
            style={[styles.button, connect.isPending && styles.buttonDisabled]}
            disabled={connect.isPending}
            onPress={() => connect.mutate()}
          >
            {connect.isPending ? (
              <ActivityIndicator color="#fff" />
            ) : (
              <Text style={styles.buttonText}>Spotify hesabını bağla</Text>
            )}
          </Pressable>
        </>
      )}

      {connect.isError && !(connect.error instanceof SpotifyCancelledError) && (
        <Text style={styles.error}>Bağlanamadı: {String(connect.error)}</Text>
      )}
      {disconnect.isError && (
        <Text style={styles.error}>Kaldırılamadı: {String(disconnect.error)}</Text>
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 20, gap: 16 },
  center: { flex: 1, justifyContent: 'center', alignItems: 'center', padding: 20 },
  heading: { fontSize: 22, fontWeight: '700' },
  connected: { fontSize: 16, fontWeight: '600', color: '#1a7f37' },
  scopes: { gap: 6 },
  scopeText: { color: '#57606a', fontSize: 14 },
  button: {
    backgroundColor: '#1f6feb',
    paddingVertical: 14,
    borderRadius: 12,
    alignItems: 'center',
  },
  danger: { backgroundColor: '#cf222e' },
  buttonDisabled: { opacity: 0.5 },
  buttonText: { color: '#fff', fontWeight: '700', fontSize: 16 },
  muted: { color: '#8b949e' },
  link: { color: '#1f6feb' },
  error: { color: '#cf222e' },
});
