import { QueryClientProvider } from '@tanstack/react-query';
import { Stack } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { useEffect } from 'react';
import { ActivityIndicator, StyleSheet, View } from 'react-native';

import { initAuth, useAuth } from '@/lib/auth';
import { queryClient } from '@/lib/query';

export default function RootLayout() {
  const isLoading = useAuth((s) => s.isLoading);

  useEffect(() => initAuth(), []);

  // Oturum SecureStore'dan okunana kadar bekle: aksi halde her açılışta bir an login
  // ekranı görünüp ana ekrana atlıyor.
  if (isLoading) {
    return (
      <View style={styles.splash}>
        <ActivityIndicator />
      </View>
    );
  }

  return (
    <QueryClientProvider client={queryClient}>
      <StatusBar style="auto" />
      <Stack screenOptions={{ headerShown: true }}>
        <Stack.Screen name="index" options={{ title: 'theneedledrop' }} />
        <Stack.Screen name="login" options={{ title: 'Giriş' }} />
        <Stack.Screen name="result/[id]" options={{ title: 'Playlist' }} />
        <Stack.Screen name="settings/integrations" options={{ title: 'Bağlantılar' }} />
        <Stack.Screen name="spotify-callback" options={{ headerShown: false }} />
      </Stack>
    </QueryClientProvider>
  );
}

const styles = StyleSheet.create({
  splash: { flex: 1, justifyContent: 'center', alignItems: 'center' },
});
