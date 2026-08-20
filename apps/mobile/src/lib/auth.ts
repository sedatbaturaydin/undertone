import type { AuthError, Session } from '@supabase/supabase-js';
import { create } from 'zustand';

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
  void supabase.auth.getSession().then(({ data }) => {
    useAuth.getState().setSession(data.session);
  });

  const { data } = supabase.auth.onAuthStateChange((_event, session) => {
    useAuth.getState().setSession(session);
  });

  return () => data.subscription.unsubscribe();
}

const ERROR_MESSAGES: Record<string, string> = {
  invalid_credentials: 'E-posta veya şifre hatalı.',
  email_not_confirmed: 'E-posta adresin henüz doğrulanmamış.',
  user_already_exists: 'Bu e-posta ile bir hesap zaten var. Giriş yapmayı dene.',
  email_exists: 'Bu e-posta ile bir hesap zaten var. Giriş yapmayı dene.',
  weak_password: 'Şifre çok zayıf. En az 8 karakter kullan.',
  over_request_rate_limit: 'Çok fazla deneme yaptın. Biraz bekleyip tekrar dene.',
  validation_failed: 'Girdiğin bilgileri kontrol et.',
};

/** Supabase hata kodlarını kullanıcıya gösterilecek Türkçe mesaja çevirir. */
export function translateAuthError(error: unknown): string {
  const code = (error as AuthError | null)?.code;
  if (code && ERROR_MESSAGES[code]) return ERROR_MESSAGES[code];
  const message = (error as Error | null)?.message;
  return message ? `Bir hata oluştu: ${message}` : 'Bilinmeyen bir hata oluştu.';
}
