import { QueryClientProvider } from '@tanstack/react-query';
import { Stack } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { useEffect } from 'react';
import { ActivityIndicator, StyleSheet, View } from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';

import { initAuth, useAuth } from '@/lib/auth';
import { queryClient } from '@/lib/query';
import { ThemeProvider, useTheme } from '@/theme/ThemeProvider';
import { useAppFonts } from '@/theme/typography';

export default function RootLayout() {
  return (
    // ThemeProvider en dışta: splash göstergesi de temanın zeminini kullanıyor,
    // aksi halde koyu temada açılışta beyaz bir kare parlıyor.
    <ThemeProvider>
      <SafeAreaProvider>
        <QueryClientProvider client={queryClient}>
          <AppShell />
        </QueryClientProvider>
      </SafeAreaProvider>
    </ThemeProvider>
  );
}

function AppShell() {
  const { palette, name } = useTheme();
  const isLoading = useAuth((s) => s.isLoading);
  const [fontsLoaded, fontError] = useAppFonts();

  useEffect(() => initAuth(), []);

  // Oturum SecureStore'dan okunana kadar bekle: aksi halde her açılışta bir an login
  // ekranı görünüp ana ekrana atlıyor.
  //
  // Font da beklenir ama HATASI beklenmez: yükleme başarısızsa serif başlıklar sistem
  // fontuna düşer — uygulamayı kilitlemek yerine kötü görünmek doğru takas.
  const ready = !isLoading && (fontsLoaded || fontError !== null);

  return (
    <View style={[styles.root, { backgroundColor: palette.bg }]}>
      {/* StatusBar stili aktif temadan türer; "auto" manuel geçersiz kılmayı görmez. */}
      <StatusBar style={name === 'dark' ? 'light' : 'dark'} />
      <SafeAreaView style={styles.root} edges={['top', 'bottom']}>
        {ready ? (
          // Native header KAPALI (spec §4): her ekran kendi başlığını ve gezinme
          // kontrolünü taşıyor; native çubuk hem fazlalık hem gradyan zemini kesiyor.
          <Stack
            screenOptions={{
              headerShown: false,
              contentStyle: { backgroundColor: palette.bg },
              // Gradyan zemin ekran geçişinde beyaz bir dilim göstermesin.
              animation: 'fade',
            }}
          />
        ) : (
          <View style={styles.splash}>
            <ActivityIndicator color={palette.textMuted} />
          </View>
        )}
      </SafeAreaView>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1 },
  splash: { flex: 1, justifyContent: 'center', alignItems: 'center' },
});
