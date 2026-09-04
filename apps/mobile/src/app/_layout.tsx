import { QueryClientProvider } from '@tanstack/react-query';
import { DarkTheme, DefaultTheme, Stack, ThemeProvider as NavThemeProvider } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { useEffect } from 'react';
import { ActivityIndicator, StyleSheet, View } from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';

import { Gradient } from '@/components/Gradient';
import { initAuth, useAuth } from '@/lib/auth';
import { LocaleProvider } from '@/lib/i18n';
import { queryClient } from '@/lib/query';
import { ThemeProvider, useTheme } from '@/theme/ThemeProvider';
import { useAppFonts } from '@/theme/typography';

export default function RootLayout() {
  return (
    // ThemeProvider en dışta: splash göstergesi de temanın zeminini kullanıyor,
    // aksi halde koyu temada açılışta beyaz bir kare parlıyor.
    <ThemeProvider>
      {/* Dil sağlayıcısı temanın İÇİNDE: açılış göstergesi tema zeminini
          kullanıyor ve henüz metin yazmıyor, yani sıra bu. */}
      <LocaleProvider>
        <SafeAreaProvider>
          <QueryClientProvider client={queryClient}>
            <AppShell />
          </QueryClientProvider>
        </SafeAreaProvider>
      </LocaleProvider>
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
      {/* Zemin `SafeAreaView`in DIŞINDA (2026-08-29): içinde render edilirse
          durum çubuğunun altına uzanamıyor ve orada düz `bg` renginde bir şerit
          kalıyordu — Android'de gözle görülür bir dikiş. Web'de inset'ler sıfır
          olduğu için aylarca görünmedi. Ekranlar yönü `useGradientOrigin` ile
          bildiriyor. */}
      <Gradient />
      <SafeAreaView style={styles.root} edges={['top', 'bottom']}>
        {ready ? (
          // Navigasyonun KENDİ tema zemini de şeffaflaştırılıyor: `contentStyle`
          // tek başına yetmiyor. expo-router'ın vendor'ladığı react-navigation
          // varsayılan teması `rgb(242,242,242)` boyuyor ve o gri, kökteki
          // gradyanı web'de tamamen örtüyordu (2026-08-29'da ölçüldü; Android'de
          // görünmüyordu, orada native ekran konteyneri o zemini boyamıyor).
          <NavThemeProvider
            value={{
              ...(name === 'dark' ? DarkTheme : DefaultTheme),
              colors: {
                ...(name === 'dark' ? DarkTheme : DefaultTheme).colors,
                background: 'transparent',
              },
            }}
          >
            {/* Native header KAPALI (spec §4): her ekran kendi başlığını ve gezinme
                kontrolünü taşıyor; native çubuk hem fazlalık hem gradyan zemini kesiyor. */}
            <Stack
              screenOptions={{
                headerShown: false,
                // ŞEFFAF: zemin artık kökte ve bu ekran arkaplanı onu örterdi.
                contentStyle: { backgroundColor: 'transparent' },
                // Gradyan zemin ekran geçişinde beyaz bir dilim göstermesin.
                animation: 'fade',
              }}
            />
          </NavThemeProvider>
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
