/**
 * Sebep kodlarının arayüz etiketleri (spec 2026-09-03 §3).
 *
 * TEK KAYNAK: iki çağıran var (parça menüsü ve playlist satırı) ve etiketler
 * kodun kendisi kadar sabit — değiştirmek toplanmış veriyi böler. İki yerde iki
 * liste tutmak birinin sessizce eskimesiyle sonuçlanırdı; backend tarafında aynı
 * gerekçeyle `ALL_REASONS` tek kaynak.
 *
 * Saf veri, bileşen değil: `src/lib`e konuyor çünkü tema/render bilmiyor.
 */

import type { TxKey } from './i18n';
import type { ItemDownReason, PlaylistDownReason } from './types';

export interface ReasonOption<R extends string> {
  value: R;
  /**
   * Görünen metnin ANAHTARI, metnin kendisi değil (2026-09-05): bu dosya saf
   * veri ve dil bilmiyor; çeviriyi çağıran bileşen `t()` ile yapıyor.
   */
  labelKey: TxKey;
}

/**
 * Sıra rastgele değil: en sık beklenen ikisi başta, "kusur değil" kaçış kapısı
 * sonda.
 */
export const ITEM_REASONS: ReasonOption<ItemDownReason>[] = [
  { value: 'wrong_stance', labelKey: 'feedback.reasons.wrongStance' },
  { value: 'wrong_track', labelKey: 'feedback.reasons.wrongTrack' },
  { value: 'too_familiar', labelKey: 'feedback.reasons.tooFamiliar' },
  { value: 'too_random', labelKey: 'feedback.reasons.tooRandom' },
  { value: 'not_for_me', labelKey: 'feedback.reasons.notForMe' },
];

/**
 * Playlist düzeyi = aynı set eksi `wrong_track`: bir liste için "sanatçı doğru,
 * şarkı yanlış" anlamsız. Kural tek yerde duruyor ki iki liste bakımı gerekmesin.
 */
export const PLAYLIST_REASONS: ReasonOption<PlaylistDownReason>[] = ITEM_REASONS.filter(
  (option): option is ReasonOption<PlaylistDownReason> => option.value !== 'wrong_track',
);

/** Sebep kodundan çeviri anahtarına; seçilmiş sebebi göstermek için. */
export const REASON_LABEL_KEY = Object.fromEntries(
  ITEM_REASONS.map((option) => [option.value, option.labelKey]),
) as Record<ItemDownReason, TxKey>;
