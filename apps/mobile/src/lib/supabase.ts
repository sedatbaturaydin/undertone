import 'react-native-url-polyfill/auto';

import { createClient } from '@supabase/supabase-js';
import { AppState, Platform } from 'react-native';

import { chunkedSecureStorage } from './secure-storage';

const url = process.env.EXPO_PUBLIC_SUPABASE_URL;
const anonKey = process.env.EXPO_PUBLIC_SUPABASE_ANON_KEY;

export const isSupabaseConfigured = Boolean(url && anonKey);

if (!isSupabaseConfigured) {
  // Sessizce başarısız olmak yerine erken uyarı: anahtar yoksa giriş ekranı hiçbir şey
  // yapmıyormuş gibi görünür ve teşhisi zorlaşır.
  console.warn(
    'EXPO_PUBLIC_SUPABASE_URL / EXPO_PUBLIC_SUPABASE_ANON_KEY tanımlı değil. ' +
      'apps/mobile/.env dosyasını .env.example üzerinden oluştur.',
  );
}

export const supabase = createClient(url ?? 'http://localhost', anonKey ?? 'anon', {
  auth: {
    storage: chunkedSecureStorage,
    autoRefreshToken: true,
    persistSession: true,
    // Mobilde OAuth redirect URL'i yok; URL'de session aramak gereksiz iş.
    detectSessionInUrl: false,
  },
});

// Uygulama arka plandayken token yenilemeyi durdurup öne gelince yeniden başlatmak
// Supabase'in Expo için önerdiği yaşam döngüsü; aksi halde arka planda boşa istek atar.
if (Platform.OS !== 'web') {
  AppState.addEventListener('change', (state) => {
    if (state === 'active') {
      void supabase.auth.startAutoRefresh();
    } else {
      void supabase.auth.stopAutoRefresh();
    }
  });
}
