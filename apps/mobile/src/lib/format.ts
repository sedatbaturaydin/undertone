/**
 * Arayüzün saf biçimlendirme yardımcıları (spec: arayuz-yenileme §5, §7).
 *
 * Bu dosya KASITLA saf: React, tema ya da platform importu yok. Mobilde test paketi
 * Faz 6'da kurulacak; o zaman test edilebilecek mantık burada toplanıyor.
 */

/**
 * Türkçe büyük harf çevirisi.
 *
 * CSS `text-transform: uppercase` ve `String.toUpperCase()` İngilizce kuralını
 * uyguluyor: "üretiliyor" → "ÜRETILIYOR" (noktasız I). Spec §3.4 overline'ları
 * "ÜRETİLİYOR" ve "RUH HÂLİ EŞLEŞTİRİLİYOR" olarak yazıyor, yani noktalı İ şart.
 *
 * `toLocaleUpperCase('tr')` doğru sonucu verir ama Hermes'in Intl kapsamı platforma
 * göre değişiyor ve eksik olduğunda sessizce İngilizce'ye düşüyor. Tek istisna olan
 * `i → İ` eşlemesi elle yapılıp gerisi standart çeviriye bırakılıyor: `ı → I` zaten
 * doğru, `â → Â` de öyle.
 */
export function upperTr(value: string): string {
  return value.replace(/i/g, 'İ').toUpperCase();
}

/**
 * Türkçe küçük harf. `toLowerCase()` noktalı "İ"yi "i̇" (i + birleşen nokta)
 * yapıyor ve "I"yı "i"ye çeviriyor — ikisi de yanlış. Önce noktalı İ elle "i"ye,
 * noktasız I "ı"ya çevriliyor.
 *
 * Arayüzün KENDİ metinleri küçük harfe iniyor (marka adı, başlıklar, düğmeler);
 * şarkı/sanatçı adları, kullanıcının prompt'u ve LLM'in yazdığı playlist
 * başlıkları bu fonksiyondan GEÇMEZ — özel adı küçültmek üslup değil hata olur.
 */
export function lowerTr(value: string): string {
  return value.replace(/İ/g, 'i').replace(/I/g, 'ı').toLowerCase();
}

/** Bir öğenin süre alanı; `PlaylistItem`'ın ilgilendiğimiz tek parçası. */
export interface HasDuration {
  duration_ms: number | null;
}

const MS_PER_SECOND = 1000;
const SECONDS_PER_MINUTE = 60;
const MINUTES_PER_HOUR = 60;

/**
 * `224_000` → `"3:44"`. Süre yoksa `null` — çağıran o parçayı hiç göstermez
 * (spec §4.3: "süre bilgisi yoksa orta parça düşer").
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
 * Playlist toplam süresi: `"1 sa 34 dk"`, bir saatin altında `"34 dk"`.
 *
 * Süresi olan öğelerin toplamı alınır; hiçbirinde süre yoksa `null`. Kısmi veri
 * durumunda (bazı öğeler `null`) toplam yine gösterilir: eksik parçalar toplamı
 * olduğundan kısa yapar ama "toplam yok" demekten daha bilgilendirici — 0009
 * öncesi kayıtlarda ya hep ya hiç durumu geçerli.
 */
export function totalDuration(items: readonly HasDuration[]): string | null {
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
  const hours = Math.floor(totalMinutes / MINUTES_PER_HOUR);
  const minutes = totalMinutes % MINUTES_PER_HOUR;
  if (hours === 0) return `${minutes} dk`;
  return `${hours} sa ${minutes} dk`;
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

/**
 * "2 gün önce" — arşiv kartının zaman etiketi.
 *
 * `Intl.RelativeTimeFormat` yerine elle: RN Hermes'te Intl kapsamı platforma göre
 * değişiyor ve eksik olduğunda sessizce İngilizce'ye düşüyor.
 */
export function relativeTime(isoDate: string, now: Date = new Date()): string {
  const then = new Date(isoDate).getTime();
  if (!Number.isFinite(then)) return '';

  const diffSeconds = Math.max(0, Math.floor((now.getTime() - then) / MS_PER_SECOND));
  if (diffSeconds < 60) return 'az önce';

  const minutes = Math.floor(diffSeconds / SECONDS_PER_MINUTE);
  if (minutes < 60) return `${minutes} dk önce`;

  const hours = Math.floor(minutes / MINUTES_PER_HOUR);
  if (hours < 24) return `${hours} saat önce`;

  const days = Math.floor(hours / 24);
  if (days < 30) return `${days} gün önce`;

  const months = Math.floor(days / 30);
  if (months < 12) return `${months} ay önce`;

  return `${Math.floor(months / 12)} yıl önce`;
}

const MONTHS_TR = [
  'Ocak', 'Şubat', 'Mart', 'Nisan', 'Mayıs', 'Haziran',
  'Temmuz', 'Ağustos', 'Eylül', 'Ekim', 'Kasım', 'Aralık',
];

/**
 * `"2026-09-01T00:00:00+03:00"` → `"1 Eylül"`.
 *
 * `Intl.DateTimeFormat` yerine elle, `relativeTime` ile aynı gerekçe: Hermes'in
 * Intl kapsamı platforma göre değişiyor ve eksik olduğunda sessizce İngilizce'ye
 * düşüyor — "1 September" yazan bir Türkçe arayüz.
 *
 * Tarih backend'de UTC+03'e göre üretiliyor; burada yerel saate çevirmiyoruz,
 * çünkü cihaz başka bir dilimdeyse "1 Eylül" yine doğru gün olmalı.
 */
export function nextRefreshLabel(iso: string): string | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (!match) return null;
  const month = Number(match[2]);
  if (month < 1 || month > 12) return null;
  return `${Number(match[3])} ${MONTHS_TR[month - 1]}`;
}
