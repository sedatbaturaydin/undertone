import { API_V1 } from './config';
import { supabase } from './supabase';
import type {
  Generation,
  ListeningOverview,
  Playlist,
  PlaylistExportInput,
  PlaylistExportResult,
  SpotifyCallbackInput,
  SpotifyConnectConfig,
  SpotifyStatus,
  SyncResult,
} from './types';

class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function accessToken(): Promise<string | null> {
  const { data } = await supabase.auth.getSession();
  return data.session?.access_token ?? null;
}

function send(path: string, token: string | null, init?: RequestInit): Promise<Response> {
  return fetch(`${API_V1}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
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
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = body?.detail ?? detail;
    } catch {
      // gövde JSON değil
    }
    throw new ApiError(res.status, detail);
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

  getPlaylist: (playlistId: string) => request<Playlist>(`/playlists/${playlistId}`),
  exportPlaylistToSpotify: (playlistId: string, input: PlaylistExportInput = {}) =>
    request<PlaylistExportResult>(`/playlists/${playlistId}/export/spotify`, {
      method: 'POST',
      body: JSON.stringify(input),
    }),
};

export { ApiError };
