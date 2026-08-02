// Backend (app/schemas) ile eşleşen tipler. Faz 1'de elle tutulur; ileride
// packages/api-client altında OpenAPI'den üretilecektir (bkz. TECH_STACK §2.3).

export type GenerationStatus = 'pending' | 'processing' | 'completed' | 'failed';

export interface PlaylistItem {
  position: number;
  track_name: string;
  artist_name: string;
  album_name: string | null;
  provider_track_id: string | null;
  relevance_score: number | null;
  explanation: string | null;
}

export interface Playlist {
  id: string;
  title: string;
  description: string;
  items: PlaylistItem[];
  provider_playlist_id: string | null;
}

export interface Generation {
  id: string;
  status: GenerationStatus;
  prompt: string;
  created_at: string;
  completed_at: string | null;
  playlist: Playlist | null;
  is_stub: boolean;
}

export interface User {
  id: string;
  email: string | null;
}

export interface SpotifyConnectConfig {
  client_id: string;
  scopes: string[];
  scope_version: number;
  authorize_endpoint: string;
}

export interface SpotifyCapability {
  allowed: boolean;
  status: number;
}

export interface SpotifyStatus {
  configured: boolean;
  connected: boolean;
  provider_user_id: string | null;
  scopes: string[];
  scope_version: number | null;
  connected_at: string | null;
  capabilities: Record<string, SpotifyCapability>;
}

export interface SpotifyCallbackInput {
  code: string;
  code_verifier: string;
  redirect_uri: string;
}
