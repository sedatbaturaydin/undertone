/**
 * Tema context'i (spec: arayuz-yenileme §3.1).
 *
 * Sistem temasını `useColorScheme()` izler; kullanıcı `system` | `light` | `dark`
 * seçimini `settings/integrations` ekranından geçersiz kılabilir ve seçim
 * `chunkedSecureStorage` üzerinden kalıcı saklanır.
 *
 * Seçim okunana kadar UI BLOKLANMAZ: cihaz teması geçici olarak kullanılır. Aksi
 * halde her açılışta bir kare boş ekran olurdu ve `_layout` zaten oturum okuması
 * için bir bekleme yapıyor.
 */

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { useColorScheme } from 'react-native';

import { chunkedSecureStorage } from '@/lib/secure-storage';

import { palettes, type Palette, type ThemeMode, type ThemeName } from './tokens';

const STORAGE_KEY = 'undertone.themeMode';

function isThemeMode(value: string | null): value is ThemeMode {
  return value === 'system' || value === 'light' || value === 'dark';
}

export interface ThemeContextValue {
  /** Aktif palet. Ekranlar rengi YALNIZCA buradan alır. */
  palette: Palette;
  /** Çözümlenmiş tema — `StatusBar` ve gradyan yoğunluğu bunu kullanıyor. */
  name: ThemeName;
  /** Kullanıcının seçimi; `system` cihazı izler. */
  mode: ThemeMode;
  setMode: (mode: ThemeMode) => void;
}

const ThemeContext = createContext<ThemeContextValue | null>(null);

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const systemScheme = useColorScheme();
  const [mode, setModeState] = useState<ThemeMode>('system');

  useEffect(() => {
    let cancelled = false;
    void chunkedSecureStorage.getItem(STORAGE_KEY).then((stored) => {
      // Ekran açıldıktan sonra dönerse yine uygula; kullanıcı bu arada seçim
      // yaptıysa `cancelled` onu ezmeyi engeller.
      if (!cancelled && isThemeMode(stored)) setModeState(stored);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const setMode = useCallback((next: ThemeMode) => {
    setModeState(next);
    // Yazma beklenmiyor: tema anında değişmeli, kalıcılık en iyi çaba.
    void chunkedSecureStorage.setItem(STORAGE_KEY, next);
  }, []);

  const value = useMemo<ThemeContextValue>(() => {
    const name: ThemeName = mode === 'system' ? (systemScheme === 'dark' ? 'dark' : 'light') : mode;
    return { palette: palettes[name], name, mode, setMode };
  }, [mode, systemScheme, setMode]);

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme(): ThemeContextValue {
  const value = useContext(ThemeContext);
  // Sessiz varsayılan yerine hata: token'sız render edilen bir ekran ancak
  // gözle fark edilirdi ve tam da bu belgenin engellemek istediği şey.
  if (value === null) throw new Error('useTheme, ThemeProvider dışında kullanıldı');
  return value;
}
