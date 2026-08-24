import { QueryClient } from '@tanstack/react-query';

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      staleTime: 30_000,
    },
  },
});

/**
 * Sorgu anahtarını kullanıcıya kapsamlar: `userKey(id, 'generations')`.
 *
 * `queryClient.clear()` (auth.ts) birinci savunma; bu ikincisi. Temizlik bir
 * yarışta geç kalırsa bile farklı kullanıcının anahtarı farklı olduğu için
 * önceki kullanıcının verisi okunmaz.
 */
export function userKey(userId: string | null, ...parts: readonly string[]): readonly unknown[] {
  return [userId ?? 'anon', ...parts];
}
