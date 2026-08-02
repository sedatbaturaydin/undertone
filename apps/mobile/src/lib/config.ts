import { Platform } from 'react-native';

/**
 * Backend base URL. Faz 1'de yerel FastAPI'ye bağlanır.
 * - Web / iOS simülatör: localhost
 * - Android emülatör: 10.0.2.2 (emülatörden host makineye köprü)
 * Gerçek cihazda test için EXPO_PUBLIC_API_URL ile host IP'si verilebilir.
 */
function resolveApiBaseUrl(): string {
  const fromEnv = process.env.EXPO_PUBLIC_API_URL;
  if (fromEnv) return fromEnv;
  const host = Platform.OS === 'android' ? '10.0.2.2' : 'localhost';
  return `http://${host}:8000`;
}

export const API_BASE_URL = resolveApiBaseUrl();
export const API_V1 = `${API_BASE_URL}/api/v1`;
