/**
 * Arayüzün saf biçimlendirme yardımcıları (spec: arayuz-yenileme §5, §7).
 *
 * Bu dosya KASITLA saf: React, tema, platform ya da çeviri importu yok. Mobilde
 * test paketi Faz 6'da kurulacak; o zaman test edilebilecek mantık burada
 * toplanıyor.
 *
 * **Yerelleştirme sonrası ayrım (2026-09-05):** burada MANTIK var, SÖZ yok.
 * "2 gün önce" gibi metinler artık sözlüklerde; bu dosya `{ unit: 'days',
 * count: 2 }` döndürüyor ve sözü `lib/labels.ts` kuruyor. Gerekçe: bir tarihin
 * hangi birime yuvarlandığı dilden bağımsız, nasıl söylendiği ise değil
 * (İngilizce'de "1 day" / "2 days", Türkçe'de ikisi de "gün").
 *
 * `AppLocale` yalnızca TİP olarak import ediliyor; derlemede siliniyor, yani
 * dosyanın saflığı bozulmuyor.
 */

import type { AppLocale } from './i18n';

/**
 * Arayüzün kendi metinlerini küçük harfe indirir.
 *
 * Türkçe'de `toLowerCase()` noktalı "İ"yi "i̇" (i + birleşen nokta) yapıyor ve
 * "I"yı "i"ye çeviriyor; ikisi de yanlış. Önce noktalı İ elle "i"ye, noktasız I
 * "ı"ya çevriliyor. İngilizce'de bu eşlemeler YANLIŞ olurdu ("I" → "ı"), o
 * yüzden dil parametresi zorunlu.
 *
 * `toLocaleLowerCase('tr')` doğru sonucu verir ama Hermes'in Intl kapsamı
 * platforma göre değişiyor ve eksik olduğunda sessizce İngilizce'ye düşüyor.
 *
 * Yalnızca UYGULAMANIN metinleri buradan geçer; şarkı/sanatçı adları,
 * kullanıcının prompt'u ve LLM'in yazdığı başlıklar GEÇMEZ — özel adı küçültmek
 * üslup değil hata olur.
 */
export function lowerFor(locale: AppLocale, value: string): string {
  if (locale === 'tr') return value.replace(/İ/g, 'i').replace(/I/g, 'ı').toLowerCase();
  return value.toLowerCase();
}

/** Bir öğenin süre alanı; `PlaylistItem`'ın ilgilendiğimiz tek parçası. */
export interface HasDuration {
  duration_ms: number | null;
}

const MS_PER_SECOND = 1000;
const SECONDS_PER_MINUTE = 60;
const MINUTES_PER_HOUR = 60;
const HOURS_PER_DAY = 24;
const DAYS_PER_MONTH = 30;
const MONTHS_PER_YEAR = 12;

/**
 * `224_000` → `"3:44"`. Süre yoksa `null` — çağıran o parçayı hiç göstermez
 * (spec §4.3: "süre bilgisi yoksa orta parça düşer").
 *
 * Dilden bağımsız: `3:44` her iki dilde de aynı yazılıyor, o yüzden bu
 * fonksiyon metin döndürmeye devam ediyor.
 *
 * Negatif ve NaN de `null`: sağlayıcıdan bozuk değer gelirse "-1:-4" yazmak
 * uydurma bir süre göstermekten daha kötü.
 */
export function formatDuration(ms: number | null | undefined): string | null {
  if (ms === null || ms === undefined || !Number.isFinite(ms) || ms < 0) return null;

  const totalSeconds = Math.round(ms / MS_PER_SECOND);
  const minutes = Math.floor(totalSeconds / SECONDS_PER_MINUTE);
  const seconds = totalSeconds % SECONDS_PER_MINUTE;
  return `${minutes}:${String(seconds).padStart(2, '0')}`;
}

/**
 * Playlist toplam süresi, SAYI olarak: `{ hours: 1, minutes: 34 }`.
 *
 * Süresi olan öğelerin toplamı alınır; hiçbirinde süre yoksa `null`. Kısmi veri
 * durumunda (bazı öğeler `null`) toplam yine döndürülür: eksik parçalar toplamı
 * olduğundan kısa yapar ama "toplam yok" demekten daha bilgilendirici — 0009
 * öncesi kayıtlarda ya hep ya hiç durumu geçerli.
 */
export function totalDurationParts(
  items: readonly HasDuration[],
): { hours: number; minutes: number } | null {
  let sum = 0;
  let counted = 0;
  for (const item of items) {
    if (item.duration_ms !== null && Number.isFinite(item.duration_ms) && item.duration_ms > 0) {
      sum += item.duration_ms;
      counted += 1;
    }
  }
  if (counted === 0) return null;

  const totalMinutes = Math.round(sum / (MS_PER_SECOND * SECONDS_PER_MINUTE));
  return {
    hours: Math.floor(totalMinutes / MINUTES_PER_HOUR),
    minutes: totalMinutes % MINUTES_PER_HOUR,
  };
}

/**
 * Ada göre deterministik palet indeksi: aynı sanatçı her yerde aynı kareyi alır.
 *
 * FNV-1a (32 bit) — kriptografik değil, dağılımı bu boyda yeterli. `>>> 0` her
 * adımda işaretsize zorluyor çünkü JS bit işlemleri işaretli 32 bit üretir ve
 * negatif bir hash modülüsten negatif indeks çıkarırdı.
 */
export function swatchIndexFor(name: string, paletteSize: number): number {
  if (paletteSize <= 0) return 0;

  let hash = 0x811c9dc5;
  for (let i = 0; i < name.length; i += 1) {
    hash ^= name.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193) >>> 0;
  }
  return hash % paletteSize;
}

/** `relativeParts`ın döndürdüğü birim; `time.*` sözlük anahtarlarıyla birebir. */
export type RelativeUnit = 'justNow' | 'minutes' | 'hours' | 'days' | 'months' | 'years';

/**
 * "2 gün önce" etiketinin SAYISAL hâli: `{ unit: 'days', count: 2 }`.
 *
 * `Intl.RelativeTimeFormat` yerine elle: RN Hermes'te Intl kapsamı platforma
 * göre değişiyor ve eksik olduğunda sessizce İngilizce'ye düşüyor — yani tam da
 * yerelleştirmenin çözmesi gereken sorunu geri getiriyor.
 *
 * Geçersiz tarih `null`: çağıran o satırı hiç yazmaz.
 */
export function relativeParts(
  isoDate: string,
  now: Date = new Date(),
): { unit: RelativeUnit; count: number } | null {
  const then = new Date(isoDate).getTime();
  if (!Number.isFinite(then)) return null;

  const seconds = Math.max(0, Math.floor((now.getTime() - then) / MS_PER_SECOND));
  if (seconds < SECONDS_PER_MINUTE) return { unit: 'justNow', count: 0 };

  const minutes = Math.floor(seconds / SECONDS_PER_MINUTE);
  if (minutes < MINUTES_PER_HOUR) return { unit: 'minutes', count: minutes };

  const hours = Math.floor(minutes / MINUTES_PER_HOUR);
  if (hours < HOURS_PER_DAY) return { unit: 'hours', count: hours };

  const days = Math.floor(hours / HOURS_PER_DAY);
  if (days < DAYS_PER_MONTH) return { unit: 'days', count: days };

  const months = Math.floor(days / DAYS_PER_MONTH);
  if (months < MONTHS_PER_YEAR) return { unit: 'months', count: months };

  return { unit: 'years', count: Math.floor(months / MONTHS_PER_YEAR) };
}

/**
 * `"2026-09-01T00:00:00+03:00"` → `{ day: 1, monthIndex: 8, year: 2026 }`.
 *
 * Dizgenin ÖNEKİ okunuyor, `Date`e çevrilmiyor: tarih backend'de UTC+03'e göre
 * üretiliyor ve cihaz başka bir dilimdeyse "1 Eylül" yine doğru gün olmalı.
 * Ay adı ve sıra (Türkçe "1 Eylül", İngilizce "September 1") sözlüklerde.
 */
export function dateParts(iso: string): { day: number; monthIndex: number; year: number } | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (!match) return null;
  const month = Number(match[2]);
  if (month < 1 || month > MONTHS_PER_YEAR) return null;
  return { day: Number(match[3]), monthIndex: month - 1, year: Number(match[1]) };
}

/**
 * `dateParts` + cihazın YEREL saati: "son senkron" bir an, kullanıcının saatiyle
 * okunması gerekiyor (kredi yenileme tarihinin tersine, o bir takvim günü).
 */
export function dateTimeParts(
  iso: string,
): { day: number; monthIndex: number; year: number; hours: number; minutes: number } | null {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  return {
    day: date.getDate(),
    monthIndex: date.getMonth(),
    year: date.getFullYear(),
    hours: date.getHours(),
    minutes: date.getMinutes(),
  };
}
