import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';

/**
 * supabase-js için storage adapter.
 *
 * expo-secure-store değer başına 2048 byte sınırı uyarır ve Android'de bunu aşan
 * değerlerde hata verebilir. Supabase session'ı (access token + refresh token + user
 * objesi) bu sınırı aşabildiği için değerler parçalara bölünüp parça sayısı ayrı bir
 * anahtarda tutulur.
 *
 * Parça boyutu karakter cinsinden ölçülüyor; saklanan değerler JWT ve base64 olduğu
 * için karakter ≈ byte. Web'de SecureStore yok, localStorage'a düşülür.
 */

const CHUNK_SIZE = 1800;
const chunkKey = (key: string, index: number) => `${key}__${index}`;
const countKey = (key: string) => `${key}__chunkCount`;

const isWeb = Platform.OS === 'web';

async function rawGet(key: string): Promise<string | null> {
  if (isWeb) return globalThis.localStorage?.getItem(key) ?? null;
  return SecureStore.getItemAsync(key);
}

async function rawSet(key: string, value: string): Promise<void> {
  if (isWeb) {
    globalThis.localStorage?.setItem(key, value);
    return;
  }
  await SecureStore.setItemAsync(key, value);
}

async function rawDelete(key: string): Promise<void> {
  if (isWeb) {
    globalThis.localStorage?.removeItem(key);
    return;
  }
  await SecureStore.deleteItemAsync(key);
}

async function clearAll(key: string): Promise<void> {
  const countRaw = await rawGet(countKey(key));
  if (countRaw !== null) {
    const count = Number(countRaw);
    for (let i = 0; i < count; i += 1) {
      await rawDelete(chunkKey(key, i));
    }
    await rawDelete(countKey(key));
  }
  await rawDelete(key);
}

export const chunkedSecureStorage = {
  getItem: async (key: string): Promise<string | null> => {
    const countRaw = await rawGet(countKey(key));
    if (countRaw === null) {
      return rawGet(key);
    }

    const count = Number(countRaw);
    const parts: string[] = [];
    for (let i = 0; i < count; i += 1) {
      const part = await rawGet(chunkKey(key, i));
      // Eksik parça, yarım yazılmış kayıt demek: bozuk oturumu döndürmek yerine
      // temizleyip yok say — kullanıcı yeniden giriş yapar.
      if (part === null) {
        await clearAll(key);
        return null;
      }
      parts.push(part);
    }
    return parts.join('');
  },

  setItem: async (key: string, value: string): Promise<void> => {
    await clearAll(key);
    if (value.length <= CHUNK_SIZE) {
      await rawSet(key, value);
      return;
    }
    const count = Math.ceil(value.length / CHUNK_SIZE);
    for (let i = 0; i < count; i += 1) {
      await rawSet(chunkKey(key, i), value.slice(i * CHUNK_SIZE, (i + 1) * CHUNK_SIZE));
    }
    await rawSet(countKey(key), String(count));
  },

  removeItem: async (key: string): Promise<void> => {
    await clearAll(key);
  },
};
