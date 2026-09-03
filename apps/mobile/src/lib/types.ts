// Backend (app/schemas) ile eşleşen tipler. Faz 1'de elle tutulur; ileride
// packages/api-client altında OpenAPI'den üretilecektir (bkz. TECH_STACK §2.3).

export type GenerationStatus = 'pending' | 'processing' | 'completed' | 'failed';

export interface PlaylistItem {
  position: number;
  track_name: string;
  artist_name: string;
  album_name: string | null;
  provider_track_id: string | null;
  /** Migration 0009 öncesi üretimlerde `null`; arayüz o durumda süreyi gizler. */
  duration_ms: number | null;
  /** Migration 0010 öncesi üretimlerde `null`; satır o durumda renk karesine düşer. */
  album_image_url: string | null;
  relevance_score: number | null;
  explanation: string | null;
}

export interface Playlist {
  id: string;
  title: string;
  description: string;
  items: PlaylistItem[];
  provider_playlist_id: string | null;
  /** `provider_playlist_id`'den türüyor; backend hesaplıyor (Faz 2D). */
  provider_playlist_url: string | null;
  /** Katalogda eşleşmiş parça sayısı. */
  resolved_count: number;
}

/** Yeniden üretme seçenekleri (MVP §4.5). Sunucudaki `RetryVariant` ile aynı küme. */
export type RetryVariant = 'familiar' | 'discovery' | 'energetic' | 'darker';

export interface Generation {
  id: string;
  status: GenerationStatus;
  prompt: string;
  created_at: string;
  completed_at: string | null;
  playlist: Playlist | null;
  is_stub: boolean;
  /** Bu üretim bir yeniden üretimse kaynağın kimliği. Kaynak silinirse `null`a düşer. */
  retry_of: string | null;
  /** Kaynak silinse de kalır: "bu bir yeniden üretimdi" bilgisi kaynağa bağlı değil. */
  retry_variant: RetryVariant | null;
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

export type SnapshotType = 'top_tracks' | 'top_artists' | 'recently_played';
export type TimeRange = 'short_term' | 'medium_term' | 'long_term';

export interface SnapshotSummary {
  snapshot_type: SnapshotType;
  time_range: TimeRange | null;
  item_count: number;
  ok: boolean;
}

export interface SyncResult {
  synced: boolean;
  skipped: boolean;
  last_synced_at: string | null;
  snapshots: SnapshotSummary[];
}

export interface OverviewArtist {
  provider_artist_id: string;
  name: string;
  rank: number;
  image_url: string | null;
}

export interface OverviewTrack {
  provider_track_id: string;
  name: string;
  artist_name: string | null;
  rank: number;
}

/** Sanatçıların metadata zenginleştirme durumu (Faz 2C). */
export interface EnrichmentStatus {
  total: number;
  enriched: number;
  pending: number;
  failed: number;
}

/**
 * Gösterim amaçlı zevk etiketi, `[0, 1]` aralığında.
 *
 * Faz 4'ün skorlama vektörü değil; kullanıcıya zenginleştirmenin ne bulduğunu
 * gösteriyor.
 */
export interface TasteTag {
  value: string;
  weight: number;
}

export interface ListeningOverview {
  last_synced_at: string | null;
  top_artists: OverviewArtist[];
  top_tracks: OverviewTrack[];
  recently_played_count: number;
  enrichment: EnrichmentStatus;
  taste_tags: TasteTag[];
}

/** Faz 2D: Spotify'a aktarma sonucu. */
export interface ExportedTrack {
  position: number;
  track_name: string;
  artist_name: string;
  provider_track_id: string;
}

export type SkipReason = 'no_match' | 'low_confidence' | 'deadline' | 'provider_error';

export interface SkippedTrack {
  position: number;
  track_name: string;
  artist_name: string;
  reason: SkipReason;
  best_score: number | null;
}

export interface PlaylistExportResult {
  provider_playlist_id: string;
  provider_playlist_url: string;
  /** `false` ise mevcut playlist'in içeriği değiştirildi. */
  created: boolean;
  exported: ExportedTrack[];
  skipped: SkippedTrack[];
}

export interface PlaylistExportInput {
  public?: boolean;
}

export interface CreditBalance {
  free_balance: number;
  paid_balance: number;
  total: number;
  next_refresh_at: string;
}

/** `POST /generations` 402 gövdesi (backend `detail` alanında gönderiyor). */
export interface InsufficientCreditsDetail {
  code: 'insufficient_credits';
  free_balance: number;
  paid_balance: number;
  next_refresh_at: string;
}

/** Parça düzeyinde üç seçenek tek eksende: menüde de birbirini dışlıyorlar. */
export type FeedbackValue = 'up' | 'down' | 'less_artist';
/** Playlist düzeyinde `less_artist` anlamsız: hangi sanatçı? */
export type PlaylistVerdict = 'up' | 'down';

/**
 * `down` sinyalinin sebebi (spec 2026-09-03). Kodlar katman adı değil BELİRTİ:
 * kullanıcı hattın katmanlarını bilemez ama "sanatçı doğru, şarkı yanlış"
 * diyebilir. Motor bunları OKUMUYOR — bu bir ölçüm alanı.
 */
export type ItemDownReason =
  | 'wrong_stance'
  | 'wrong_track'
  | 'too_familiar'
  | 'too_random'
  | 'not_for_me';
/** Playlist düzeyi = aynı set eksi `wrong_track` (bir liste için anlamsız). */
export type PlaylistDownReason = Exclude<ItemDownReason, 'wrong_track'>;

export interface PlaylistFeedback {
  playlist: PlaylistVerdict | null;
  playlist_reason: PlaylistDownReason | null;
  /** Anahtar `position` (JSON nesne anahtarı olduğu için string). */
  items: Record<string, FeedbackValue>;
  /**
   * Sebepler AYRI sözlükte: `items`in şekli değişmedi, dolayısıyla onu okuyan
   * çağrı yerleri de değişmedi.
   */
  item_reasons: Record<string, ItemDownReason>;
}

/**
 * Yeniden üretme seçimi: ya hazır bir varyant ya kullanıcının kendi cümlesi.
 *
 * Ayrık birleşim (`|`), iki opsiyonel alan taşıyan tek bir nesne DEĞİL: "ikisi
 * birden" ya da "hiçbiri" durumları tipte temsil edilemesin. Sunucu da aynı
 * kuralı uyguluyor.
 */
export type RegenerateChoice = { variant: RetryVariant } | { note: string };

// --- Aylık dinleme raporu (spec 2026-08-30) ---------------------------------

export interface ReportTag {
  value: string;
  artist_count: number;
  /** Ekranda GÖSTERİLMİYOR; teşhis için taşınıyor (spec §3). */
  sources: string[];
}

export interface ReportArtist {
  name: string;
  rank: number;
  image_url: string | null;
}

export interface ReportTrack {
  name: string;
  rank: number;
  artist_name: string | null;
}

export interface ReportPhrase {
  text: string;
  /** İfadenin dayandığı etiketler; sunucu doğruluyor. */
  basis: string[];
}

export interface ReportFacts {
  top_artists: ReportArtist[];
  top_tracks: ReportTrack[];
  genre_tags: ReportTag[];
  mood_tags: ReportTag[];
}

export interface ListeningReport {
  /** `false` hata değil: henüz anlık görüntü yok. */
  has_data: boolean;
  facts: ReportFacts;
  phrases: ReportPhrase[];
  source_captured_at: string | null;
  generated_at: string | null;
}
