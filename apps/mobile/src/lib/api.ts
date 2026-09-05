import { API_V1 } from './config';
import { i18n } from './i18n';
import { supabase } from './supabase';
import type {
  CreditBalance,
  FeedbackValue,
  Generation,
  InsufficientCreditsDetail,
  ItemDownReason,
  ListeningOverview,
  ListeningReport,
  Playlist,
  PlaylistExportInput,
  PlaylistExportResult,
  PlaylistDownReason,
  PlaylistFeedback,
  PlaylistVerdict,
  RegenerateChoice,
  SpotifyCallbackInput,
  SpotifyConnectConfig,
  SpotifyStatus,
  SyncResult,
} from './types';

class ApiError extends Error {
  status: number;
  /**
   * `detail` alanının ham hâli. 402 gövdesi bir nesne (bakiye + yenileme tarihi);
   * `message`'a stringify edilseydi arayüz tarihi geri ayrıştırmak zorunda kalırdı.
   */
  body: unknown;
  constructor(status: number, message: string, body?: unknown) {
    super(message);
    this.status = status;
    this.body = body;
  }
}

async function accessToken(): Promise<string | null> {
  const { data } = await supabase.auth.getSession();
  return data.session?.access_token ?? null;
}

/**
 * `Accept-Language` HER istekte gidiyor (spec: 2026-09-05-yerellestirme §7).
 *
 * Sunucunun kullanıcıya dönen metinleri (hata `detail`i ve Spotify'a yazılan
 * playlist açıklaması) bu başlığa bakıyor. Dil `i18n` tekilinden okunuyor:
 * bu bir bileşen değil ve API çağrıları kullanıcı eylemiyle, tekil bir kere
 * kurulduktan sonra oluyor (bkz. `lib/i18n.tsx`).
 */
function send(path: string, token: string | null, init?: RequestInit): Promise<Response> {
  return fetch(`${API_V1}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      'Accept-Language': i18n.locale,
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init?.headers ?? {}),
    },
  });
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res = await send(path, await accessToken(), init);

  // 401, süresi dolmuş access token olabilir. Bir kez yenilemeyi dene; yine 401 gelirse
  // oturum gerçekten geçersiz ve çağıran hatayı görsün.
  if (res.status === 401) {
    const { data, error } = await supabase.auth.refreshSession();
    if (!error && data.session) {
      res = await send(path, data.session.access_token, init);
    }
  }

  if (!res.ok) {
    let detail: unknown = res.statusText;
    try {
      const body = await res.json();
      detail = body?.detail ?? res.statusText;
    } catch {
      // gövde JSON değil
    }
    const message = typeof detail === 'string' ? detail : 'İstek başarısız oldu.';
    throw new ApiError(res.status, message, detail);
  }

  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export interface CreateGenerationInput {
  prompt: string;
  playlist_length?: number;
}

export const api = {
  createGeneration: (input: CreateGenerationInput) =>
    request<Generation>('/generations', {
      method: 'POST',
      body: JSON.stringify(input),
    }),
  /**
   * Aynı promptu bir varyantla yeniden üretir (MVP §4.5).
   *
   * Prompt GÖNDERİLMİYOR: sunucu kaynaktan okuyor. Bu ÜCRETLİ bir eylem
   * (1 kredi) ve düz üretimle aynı hata yüzeyine sahip — 402 dahil.
   */
  // Gövde ya `{variant}` ya `{note}` taşıyor, ikisi birden değil: sunucu da
  // tam olarak birini istiyor. İki yönlendirmeyi birleştirmek ("daha karanlık"
  // + "daha neşeli olsun") çelişebilir ve hangi kolun işi yaptığı ölçülemezdi.
  retryGeneration: (id: string, choice: RegenerateChoice) =>
    request<Generation>(`/generations/${id}/retry`, {
      method: 'POST',
      body: JSON.stringify(choice),
    }),
  getGeneration: (id: string) => request<Generation>(`/generations/${id}`),
  listGenerations: () => request<Generation[]>('/generations'),
  deleteGeneration: (id: string) => request<void>(`/generations/${id}`, { method: 'DELETE' }),

  spotifyConnectConfig: () => request<SpotifyConnectConfig>('/integrations/spotify/connect'),
  spotifyCallback: (input: SpotifyCallbackInput) =>
    request<SpotifyStatus>('/integrations/spotify/callback', {
      method: 'POST',
      body: JSON.stringify(input),
    }),
  spotifyStatus: () => request<SpotifyStatus>('/integrations/spotify/status'),
  spotifyDisconnect: () => request<void>('/integrations/spotify', { method: 'DELETE' }),

  syncSpotify: (force = false) =>
    request<SyncResult>(`/integrations/spotify/sync${force ? '?force=true' : ''}`, {
      method: 'POST',
    }),
  listeningOverview: () => request<ListeningOverview>('/listening'),
  // Son dört haftanın raporu. Kredi harcamıyor; sunucu dinleme penceresi
  // değişmedikçe saklanan raporu döndürüyor (spec §5).
  listeningReport: () => request<ListeningReport>('/listening/report'),

  getPlaylist: (playlistId: string) => request<Playlist>(`/playlists/${playlistId}`),
  exportPlaylistToSpotify: (playlistId: string, input: PlaylistExportInput = {}) =>
    request<PlaylistExportResult>(`/playlists/${playlistId}/export/spotify`, {
      method: 'POST',
      body: JSON.stringify(input),
    }),

  getPlaylistFeedback: (playlistId: string) =>
    request<PlaylistFeedback>(`/playlists/${playlistId}/feedback`),
  // PUT saf "bu değere ayarla": `null` geri bildirimi kaldırıyor. Toggle kararı
  // ekranın işi -- o an hangi değerin seçili olduğunu zaten biliyor.
  setPlaylistFeedback: (
    playlistId: string,
    value: PlaylistVerdict | null,
    reason?: PlaylistDownReason | null,
  ) =>
    request<PlaylistFeedback>(`/playlists/${playlistId}/feedback`, {
      method: 'PUT',
      // `reason` YALNIZCA `down` ile gönderiliyor: sunucu aksini 422 ile
      // reddediyor (sessizce düşürmüyor), yani alanı her zaman göndermek
      // "beğendim"i kırardı.
      body: JSON.stringify(value === 'down' && reason ? { value, reason } : { value }),
    }),
  setTrackFeedback: (
    playlistId: string,
    position: number,
    value: FeedbackValue | null,
    reason?: ItemDownReason | null,
  ) =>
    request<PlaylistFeedback>(`/playlists/${playlistId}/items/${position}/feedback`, {
      method: 'PUT',
      body: JSON.stringify(value === 'down' && reason ? { value, reason } : { value }),
    }),

  getCredits: () => request<CreditBalance>('/credits'),

  /**
   * Hesabı ve bütün uygulama verisini siler (204).
   *
   * Backend önce uygulama verisini, sonra Supabase auth kaydını siliyor. Auth
   * kaydı silinemezse 500 dönüyor ama UYGULAMA VERİSİ ZATEN GİTMİŞ oluyor --
   * çağıran bunu "hiçbir şey olmadı" diye ele almamalı (bkz. DeleteAccountSection).
   */
  deleteAccount: () => request<void>('/me', { method: 'DELETE' }),
};

/**
 * 402 mı ve gövdesi beklediğimiz şekilde mi?
 *
 * Durum koduna değil `code` alanına bakıyoruz: backend başka koşullarda da 402
 * dönebiliyor, bu yüzden yalnızca durum kodu yeterli bir ayırt edici değil.
 */
export function insufficientCredits(error: unknown): InsufficientCreditsDetail | null {
  if (!(error instanceof ApiError) || error.status !== 402) return null;
  const body = error.body;
  if (typeof body !== 'object' || body === null) return null;
  const detail = body as Partial<InsufficientCreditsDetail>;
  return detail.code === 'insufficient_credits' ? (detail as InsufficientCreditsDetail) : null;
}

export { ApiError };
