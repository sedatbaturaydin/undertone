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

// Ontology etiketleri (packages/domain-data/music_ontology.v2.json) İngilizce ve
// snake_case; kullanıcıya gösterilen metin Türkçe. Listede olmayan etiket ham haliyle
// gösteriliyor — ontology büyüdüğünde ekran boş kalmasın.
const TAG_LABELS: Record<string, string> = {
  // genre
  indie_folk: 'indie folk',
  folk: 'folk',
  slowcore: 'slowcore',
  shoegaze: 'shoegaze',
  dream_pop: 'dream pop',
  indie_rock: 'indie rock',
  indie_pop: 'indie pop',
  alternative: 'alternatif',
  art_rock: 'art rock',
  psychedelic_rock: 'psychedelic rock',
  progressive_rock: 'progressive rock',
  grunge: 'grunge',
  punk: 'punk',
  metal: 'metal',
  hard_rock: 'hard rock',
  rock: 'rock',
  pop: 'pop',
  synth_pop: 'synth pop',
  electronic: 'elektronik',
  house: 'house',
  ambient: 'ambient',
  lo_fi: 'lo-fi',
  hip_hop: 'hip hop',
  rnb: 'R&B',
  soul: 'soul',
  funk: 'funk',
  jazz: 'jazz',
  blues: 'blues',
  country: 'country',
  classical: 'klasik',
  // mood
  melancholic: 'melankolik',
  hopeful: 'umutlu',
  intimate: 'içten',
  dark: 'karanlık',
  uplifting: 'moral veren',
  aggressive: 'sert',
  dreamy: 'rüyalı',
  nostalgic: 'nostaljik',
  romantic: 'romantik',
  tense: 'gergin',
  // energy
  calm: 'sakin',
  mellow: 'yumuşak',
  driving: 'sürükleyici',
  energetic: 'enerjik',
  intense: 'yoğun',
};

export default function IntegrationsScreen() {
  const queryClient = useQueryClient();

  const status = useQuery({ queryKey: ['spotify-status'], queryFn: api.spotifyStatus });

  const connect = useMutation({
    mutationFn: connectSpotify,
    onSuccess: (next) => {
      queryClient.setQueryData(['spotify-status'], next);
      queryClient.invalidateQueries({ queryKey: ['listening-overview'] });
    },
  });

  const disconnect = useMutation({
    mutationFn: api.spotifyDisconnect,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['spotify-status'] }),
  });

  const overview = useQuery({
    queryKey: ['listening-overview'],
    queryFn: api.listeningOverview,
    enabled: status.data?.connected ?? false,
    // Zenginleştirme arka planda ve MusicBrainz 1 istek/sn ile sınırlı, yani sayaç
    // dakikalar içinde ilerliyor. İşi biten kuyruk için poll etmeye devam etmek boşuna;
    // sıradaki iş varsa yenile, yoksa dur.
    refetchInterval: (query) =>
      (query.state.data?.enrichment.pending ?? 0) > 0 ? 5000 : false,
  });

  // force: kullanıcı bilerek bastıysa tazelik korumasına takılmamalı.
  const sync = useMutation({
    mutationFn: () => api.syncSpotify(true),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['listening-overview'] }),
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

          <View style={styles.divider} />

          <Text style={styles.subheading}>Dinleme verilerin</Text>
          <Text style={styles.muted}>
            {overview.data?.last_synced_at
              ? `Son senkron: ${new Date(overview.data.last_synced_at).toLocaleString('tr-TR')}`
              : 'Henüz senkron yapılmadı.'}
          </Text>

          <Pressable
            style={[styles.button, styles.secondary, sync.isPending && styles.buttonDisabled]}
            disabled={sync.isPending}
            onPress={() => sync.mutate()}
          >
            {sync.isPending ? (
              <ActivityIndicator color="#fff" />
            ) : (
              <Text style={styles.buttonText}>Verileri yenile</Text>
            )}
          </Pressable>

          {sync.isError && <Text style={styles.error}>Yenilenemedi: {String(sync.error)}</Text>}

          {overview.data && overview.data.top_artists.length > 0 && (
            <>
              <Text style={styles.subheading}>En çok dinlediğin sanatçılar</Text>
              {overview.data.top_artists.slice(0, 5).map((a) => (
                <Text key={a.provider_artist_id} style={styles.listItem}>
                  {a.rank}. {a.name}
                </Text>
              ))}
            </>
          )}

          {overview.data && overview.data.top_tracks.length > 0 && (
            <>
              <Text style={styles.subheading}>En çok dinlediğin şarkılar</Text>
              {overview.data.top_tracks.slice(0, 5).map((t) => (
                <Text key={t.provider_track_id} style={styles.listItem}>
                  {t.rank}. {t.name}
                  {t.artist_name ? ` — ${t.artist_name}` : ''}
                </Text>
              ))}
            </>
          )}

          {overview.data && overview.data.recently_played_count > 0 && (
            <Text style={styles.muted}>
              Son {overview.data.recently_played_count} dinleme kaydedildi.
            </Text>
          )}

          {overview.data && overview.data.enrichment.total > 0 && (
            <>
              <Text style={styles.subheading}>Zevk profilin</Text>
              {overview.data.taste_tags.length > 0 ? (
                <Text style={styles.listItem}>
                  {overview.data.taste_tags.map((t) => TAG_LABELS[t.value] ?? t.value).join(' · ')}
                </Text>
              ) : (
                <Text style={styles.muted}>
                  Sanatçıların türleri hazırlanıyor; birkaç dakika sürebilir.
                </Text>
              )}
              <Text style={styles.muted}>
                {overview.data.enrichment.enriched} / {overview.data.enrichment.total} sanatçı
                işlendi
                {overview.data.enrichment.pending > 0
                  ? `, ${overview.data.enrichment.pending} sırada`
                  : ''}
                {overview.data.enrichment.failed > 0
                  ? `, ${overview.data.enrichment.failed} bulunamadı`
                  : ''}
                .
              </Text>
            </>
          )}

          <View style={styles.divider} />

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
  secondary: { backgroundColor: '#57606a' },
  subheading: { fontSize: 16, fontWeight: '600', marginTop: 8 },
  listItem: { fontSize: 14, color: '#24292f' },
  divider: { height: 1, backgroundColor: '#eaeef2', marginVertical: 8 },
  buttonDisabled: { opacity: 0.5 },
  buttonText: { color: '#fff', fontWeight: '700', fontSize: 16 },
  muted: { color: '#8b949e' },
  link: { color: '#1f6feb' },
  error: { color: '#cf222e' },
});
