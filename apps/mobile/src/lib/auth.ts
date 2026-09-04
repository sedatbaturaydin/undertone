import type { AuthError, Session } from '@supabase/supabase-js';
import { create } from 'zustand';

import type { TxKey } from './i18n';
import { queryClient } from './query';
import { supabase } from './supabase';

/**
 * Oturum durumu. Tek doğruluk kaynağı supabase-js'tir; bu store yalnızca onun
 * yayınladığı session'ı React'e taşır (bkz. docs/TECH_STACK.md §2.5 — sunucu state'i
 * Zustand'da tutulmaz).
 *
 * Faz 1'de yalnızca e-posta + şifre destekleniyor. Google/Apple, Faz 2'de Spotify
 * OAuth için EAS development build kurulurken eklenecek.
 */

interface AuthState {
  session: Session | null;
  isLoading: boolean;
  setSession: (session: Session | null) => void;
  signIn: (email: string, password: string) => Promise<void>;
  signUp: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
}

export const useAuth = create<AuthState>((set) => ({
  session: null,
  // Başlangıçta true: SecureStore'dan oturum okunana kadar login ekranını göstermemek
  // için _layout bu bayrağı bekliyor.
  isLoading: true,
  setSession: (session) => set({ session, isLoading: false }),

  signIn: async (email, password) => {
    const { error } = await supabase.auth.signInWithPassword({ email, password });
    if (error) throw error;
  },

  signUp: async (email, password) => {
    const { error } = await supabase.auth.signUp({ email, password });
    if (error) throw error;
  },

  // Kardeşleriyle aynı sözleşme: hata sessizce yutulmaz. Bu kontrol eksikken
  // başarısız bir çıkış ekranda hiçbir iz bırakmıyordu (2026-08-20).
  signOut: async () => {
    const { error } = await supabase.auth.signOut();
    if (error) throw error;
  },
}));

/** Oturum aboneliğini başlatır. Döndürdüğü fonksiyon aboneliği kapatır. */
export function initAuth(): () => void {
  // Hangi kullanıcının verisinin cache'te olduğunu izliyoruz. `queryClient` modül
  // seviyesinde singleton, yani oturum değişince ÖNCEKİ kullanıcının verisi
  // `staleTime: 30_000` boyunca taze sayılıp render ediliyor. Canlı gözlem
  // (2026-08-20): yeni açılan hesapta eski hesabın 4 playlist'i göründü. Kredi
  // bakiyesi de bir sorgu anahtarı olacağı için bu, para gösteren bir hataya döner.
  let cachedUserId: string | null = null;

  const apply = (session: Session | null): void => {
    const nextUserId = session?.user?.id ?? null;
    if (nextUserId !== cachedUserId) {
      queryClient.clear();
      cachedUserId = nextUserId;
    }
    useAuth.getState().setSession(session);
  };

  void supabase.auth.getSession().then(({ data }) => {
    apply(data.session);
  });

  const { data } = supabase.auth.onAuthStateChange((_event, session) => {
    apply(session);
  });

  return () => data.subscription.unsubscribe();
}

/** Supabase hata kodundan çeviri ANAHTARINA; metnin kendisi sözlüklerde. */
const ERROR_KEYS: Record<string, TxKey> = {
  invalid_credentials: 'authErrors.invalidCredentials',
  email_not_confirmed: 'authErrors.emailNotConfirmed',
  user_already_exists: 'authErrors.userExists',
  email_exists: 'authErrors.userExists',
  weak_password: 'authErrors.weakPassword',
  over_request_rate_limit: 'authErrors.rateLimit',
  validation_failed: 'authErrors.validationFailed',
};

/**
 * Supabase hata kodunu bir çeviri ANAHTARINA çevirir; metni ekran `t()` ile
 * kuruyor.
 *
 * Anahtar döndürmek metin döndürmekten daha doğru: hata `useState`te duruyor ve
 * kullanıcı bu arada dili değiştirirse ekranda bayat dilde bir cümle kalırdı.
 *
 * Tanınmayan kod için Supabase'in HAM mesajı YAZILMIYOR (eskiden "Bir hata
 * oluştu: <message>" yazıyordu): o metin İngilizce ve teknik, yani ne çevrilmiş
 * ne de kullanıcıya yararlı.
 */
export function authErrorKey(error: unknown): TxKey {
  const code = (error as AuthError | null)?.code;
  return (code && ERROR_KEYS[code]) || 'authErrors.unknown';
}
