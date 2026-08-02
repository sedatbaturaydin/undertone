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
