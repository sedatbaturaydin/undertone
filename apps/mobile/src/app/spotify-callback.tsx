import * as WebBrowser from 'expo-web-browser';
import { ActivityIndicator, StyleSheet, View } from 'react-native';

import { useTheme } from '@/theme/ThemeProvider';

// Web'de promptAsync bir popup açıyor ve popup bu route'a düşüyor;
// maybeCompleteAuthSession sonucu açan pencereye geri gönderip popup'ı kapatır.
// Native'de deep link'i openAuthSessionAsync yakaladığı için bu ekran hiç görünmez.
WebBrowser.maybeCompleteAuthSession();

export default function SpotifyCallbackScreen() {
  const { palette } = useTheme();

  return (
    <View style={[styles.container, { backgroundColor: palette.bg }]}>
      <ActivityIndicator color={palette.textMuted} />
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, justifyContent: 'center', alignItems: 'center' },
});
