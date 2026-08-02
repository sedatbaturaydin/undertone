import { useQuery } from '@tanstack/react-query';
import { useLocalSearchParams } from 'expo-router';
import { ActivityIndicator, ScrollView, StyleSheet, Text, View } from 'react-native';

import { api } from '@/lib/api';

export default function ResultScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ['generation', id],
    queryFn: () => api.getGeneration(id),
    enabled: !!id,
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

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.title}>{playlist.title}</Text>
      <Text style={styles.description}>{playlist.description}</Text>
      {/* Metin ifade olarak veriliyor: JSX gövdesinde çıplak kesme işareti
          react/no-unescaped-entities kuralını ihlal ediyor. */}
      {data.is_stub && (
        <Text style={styles.stubBadge}>{"Taslak sonuç — gerçek öneri motoru Faz 5'te."}</Text>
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

const styles = StyleSheet.create({
  center: { flex: 1, justifyContent: 'center', alignItems: 'center', padding: 24 },
  container: { padding: 20, gap: 6 },
  title: { fontSize: 24, fontWeight: '800' },
  description: { fontSize: 14, color: '#57606a', marginBottom: 8 },
  stubBadge: { fontSize: 12, color: '#9a6700', marginBottom: 8 },
  error: { color: '#cf222e', textAlign: 'center' },
  list: { gap: 10, marginTop: 8 },
  item: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  position: { width: 24, textAlign: 'right', color: '#8b949e', fontVariant: ['tabular-nums'] },
  itemBody: { flex: 1 },
  track: { fontSize: 16, fontWeight: '600' },
  artist: { fontSize: 13, color: '#57606a' },
});
