import * as AuthSession from 'expo-auth-session';

import { api } from './api';
import type { SpotifyStatus } from './types';

// Backend allowlist'iyle birebir eşleşmeli (apps/api/.env SPOTIFY_REDIRECT_URIS).
// Web'de makeRedirectUri origin + path döndürür, native'de scheme + path.
const CALLBACK_PATH = 'spotify-callback';

/** Kullanıcı Spotify onay ekranını kapattığında atılır; hata olarak gösterilmemeli. */
export class SpotifyCancelledError extends Error {
  constructor() {
    super('Spotify bağlantısı iptal edildi');
  }
}

export function spotifyRedirectUri(): string {
  return AuthSession.makeRedirectUri({ scheme: 'theneedledrop', path: CALLBACK_PATH });
}

/**
 * PKCE akışı: code_verifier burada üretilir ve cihazdan çıkmaz; yalnızca alınan
 * authorization code ile birlikte kendi backend'imize gider. client_secret hiçbir
 * zaman istemcide bulunmaz (TECH_STACK §7.2).
 */
export async function connectSpotify(): Promise<SpotifyStatus> {
  const config = await api.spotifyConnectConfig();
  const redirectUri = spotifyRedirectUri();

  const request = new AuthSession.AuthRequest({
    clientId: config.client_id,
    scopes: config.scopes,
    redirectUri,
    responseType: AuthSession.ResponseType.Code,
    usePKCE: true,
  });

  const result = await request.promptAsync({
    authorizationEndpoint: config.authorize_endpoint,
  });

  if (result.type !== 'success') {
    throw new SpotifyCancelledError();
  }
  if (!request.codeVerifier) {
    throw new Error('PKCE verifier üretilemedi');
  }

  const status = await api.spotifyCallback({
    code: result.params.code,
    code_verifier: request.codeVerifier,
    redirect_uri: redirectUri,
  });

  // Bağlantı kurulur kurulmaz dinleme verisini çek: kullanıcı zaten ekranda ve sonucu
  // görecek. Sunucu tarafı BackgroundTasks kullanılmadı çünkü FastAPI 0.106'dan beri
  // yield'li dependency'ler background task'lardan önce kapatılıyor ve arka plan işi
  // istek session'ını kullanamıyor.
  try {
    await api.syncSpotify();
  } catch {
    // Yutuluyor: bağlantı kuruldu, senkron sonradan "Verileri yenile" ile denenebilir.
  }

  return status;
}
