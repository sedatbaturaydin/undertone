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
  TextInput,
  View,
} from 'react-native';

import { api, ApiError } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import type { Generation, SpotifyStatus } from '@/lib/types';

// result/[id].tsx aynı metin ve akışın kendi kopyasını taşıyor; route dosyaları
// arası import expo-router'da kirli bir desen olduğu için paylaşılmıyor.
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

const EXAMPLE_PROMPTS = [
  'Gece yürürken dinlemelik, hüzünlü ama tamamen karanlık olmayan bir şey.',
  'Son zamanlarda dinlediklerime yakın ama çoğunu bilmediğim şarkılar.',
  'Yavaş başlayıp sonlara doğru yoğunlaşan bir playlist.',
];

function spotifyLabel(status: SpotifyStatus | undefined): string {
  if (!status) return 'kontrol ediliyor…';
  if (!status.configured) return 'yapılandırılmamış';
  return status.connected ? 'bağlı' : 'bağlı değil';
}

export default function HomeScreen() {
  const session = useAuth((s) => s.session);
  const signOut = useAuth((s) => s.signOut);
  const router = useRouter();
  const [prompt, setPrompt] = useState('');

  const history = useQuery({
    queryKey: ['generations'],
    queryFn: api.listGenerations,
    enabled: !!session,
  });

  const spotify = useQuery({
    queryKey: ['spotify-status'],
    queryFn: api.spotifyStatus,
    enabled: !!session,
  });

  const create = useMutation({
    mutationFn: () => api.createGeneration({ prompt }),
    onSuccess: (gen: Generation) => {
      setPrompt('');
      history.refetch();
      router.push(`/result/${gen.id}`);
    },
  });

  const [deleteError, setDeleteError] = useState<string | null>(null);
  const removeGeneration = useMutation({
    mutationFn: api.deleteGeneration,
    onSuccess: () => {
      setDeleteError(null);
      history.refetch();
    },
    onError: (err) => {
      // Zaten silinmişse (404) sessizce tazele; başarı ile aynı sonuç.
      if (err instanceof ApiError && err.status === 404) {
        setDeleteError(null);
        history.refetch();
        return;
      }
      setDeleteError('Silinemedi, tekrar dene.');
    },
  });

  if (!session) {
    return <Redirect href="/login" />;
  }

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.heading}>Nasıl bir playlist istersin?</Text>

      <Pressable style={styles.spotifyRow} onPress={() => router.push('/settings/integrations')}>
        <Text style={styles.muted}>Spotify: {spotifyLabel(spotify.data)}</Text>
        <Text style={styles.link}>Yönet</Text>
      </Pressable>

      <TextInput
        style={styles.input}
        value={prompt}
        onChangeText={setPrompt}
        placeholder="Ruh hâlini ya da istediğin playlisti yaz..."
        placeholderTextColor="#9aa0a6"
        multiline
      />

      <View style={styles.examples}>
        {EXAMPLE_PROMPTS.map((ex) => (
          <Pressable key={ex} onPress={() => setPrompt(ex)}>
            <Text style={styles.exampleText}>• {ex}</Text>
          </Pressable>
        ))}
      </View>

      <Pressable
        style={[styles.button, (!prompt.trim() || create.isPending) && styles.buttonDisabled]}
        disabled={!prompt.trim() || create.isPending}
        onPress={() => create.mutate()}
      >
        {create.isPending ? (
          <ActivityIndicator color="#fff" />
        ) : (
          <Text style={styles.buttonText}>Playlist oluştur</Text>
        )}
      </Pressable>

      {create.isError && (
        <Text style={styles.error}>Üretim başarısız: {String(create.error)}</Text>
      )}

      <Text style={styles.subheading}>Son üretimler</Text>
      {history.isLoading && <ActivityIndicator />}
      {history.data?.length === 0 && <Text style={styles.muted}>Henüz üretim yok.</Text>}
      {deleteError && <Text style={styles.error}>{deleteError}</Text>}
      {history.data?.map((gen) => (
        <View key={gen.id} style={styles.historyRow}>
          <Pressable
            style={[styles.historyItem, styles.historyBody]}
            onPress={() => router.push(`/result/${gen.id}`)}
          >
            <Text style={styles.historyPrompt} numberOfLines={1}>
              {gen.prompt}
            </Text>
            <Text style={styles.muted}>{gen.playlist?.items.length ?? 0} şarkı</Text>
          </Pressable>
          <Pressable
            accessibilityLabel="Playlist'i sil"
            style={styles.deleteButton}
            disabled={removeGeneration.isPending}
            onPress={() => confirmDelete(() => removeGeneration.mutate(gen.id))}
          >
            <Text style={styles.deleteButtonText}>Sil</Text>
          </Pressable>
        </View>
      ))}

      <Pressable style={styles.signOut} onPress={() => void signOut()}>
        <Text style={styles.signOutText}>Çıkış yap</Text>
      </Pressable>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 20, gap: 16 },
  heading: { fontSize: 22, fontWeight: '700' },
  subheading: { fontSize: 18, fontWeight: '600', marginTop: 12 },
  input: {
    minHeight: 90,
    borderWidth: 1,
    borderColor: '#d0d7de',
    borderRadius: 12,
    padding: 12,
    fontSize: 16,
    textAlignVertical: 'top',
  },
  examples: { gap: 6 },
  exampleText: { color: '#57606a', fontSize: 13 },
  button: {
    backgroundColor: '#1f6feb',
    paddingVertical: 14,
    borderRadius: 12,
    alignItems: 'center',
  },
  buttonDisabled: { opacity: 0.5 },
  buttonText: { color: '#fff', fontWeight: '700', fontSize: 16 },
  error: { color: '#cf222e' },
  muted: { color: '#8b949e' },
  spotifyRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  link: { color: '#1f6feb' },
  historyItem: {
    borderWidth: 1,
    borderColor: '#eaeef2',
    borderRadius: 10,
    padding: 12,
    gap: 4,
  },
  historyRow: { flexDirection: 'row', alignItems: 'stretch', gap: 8 },
  historyBody: { flex: 1 },
  deleteButton: { justifyContent: 'center', paddingHorizontal: 8 },
  deleteButtonText: { color: '#cf222e', fontSize: 13 },
  historyPrompt: { fontSize: 15, fontWeight: '500' },
  signOut: { marginTop: 24, alignItems: 'center' },
  signOutText: { color: '#8b949e' },
});
