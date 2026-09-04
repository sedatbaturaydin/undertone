/**
 * Sözü kuran katman: `lib/format.ts`in SAYILARINI sözlüklerin METNİYLE
 * birleştiriyor (spec: 2026-09-05-yerellestirme).
 *
 * Neden ayrı bir dosya: `format.ts` saf kalmak zorunda (test edilebilirlik) ve
 * sözlükler metin tutmak zorunda (çevrilebilirlik). İkisini birleştiren yer bu.
 *
 * **Hook olarak veriliyor, düz fonksiyon olarak değil.** Düz bir fonksiyon aktif
 * dili `i18n` tekilinden okurdu ve çağıran bileşen dil değişince yeniden render
 * EDİLMEZDİ (context'e abone olmadığı için). `useLabels()` `useT()`yi kullanıyor,
 * yani abonelik kendiliğinden kuruluyor.
 */

import { useMemo } from 'react';

import {
  dateParts,
  dateTimeParts,
  relativeParts,
  totalDurationParts,
  type HasDuration,
} from '@/lib/format';
import { i18n, useT, type AppLocale, type TxKey } from '@/lib/i18n';

/**
 * Ay adlarının anahtarları; `dateParts`in `monthIndex`i bu diziye giriyor.
 * `TxKey` olarak tiplendiği için bir ay adını sözlükten silmek derleme hatası.
 */
const MONTH_KEYS = [
  'date.months.january',
  'date.months.february',
  'date.months.march',
  'date.months.april',
  'date.months.may',
  'date.months.june',
  'date.months.july',
  'date.months.august',
  'date.months.september',
  'date.months.october',
  'date.months.november',
  'date.months.december',
] as const satisfies readonly TxKey[];

/**
 * Ontology etiketinin görünen adı.
 *
 * **Tek dinamik anahtar noktası.** Etiketler sunucudan geliyor, yani anahtar
 * derleme zamanında bilinemiyor ve tipli `t()` kullanılamıyor; `i18n.t`
 * doğrudan çağrılıyor. Listede olmayan bir etiket ham hâlinin okunur biçimine
 * düşüyor (`indie_folk` → `indie folk`), böylece ontology büyüdüğünde ekranda
 * boşluk ya da "missing translation" görünmüyor.
 *
 * Dil PARAMETRE, tekilden okunmuyor: `i18n.locale` bir effect'te güncelleniyor,
 * yani dil değişiminden sonraki ilk karede bir tık bayat kalıyor ve ilk mount'ta
 * kütüphanenin varsayılanı ('en') geçerli. Etiketler o karede yanlış dilde
 * parlardı.
 */
export function tagLabel(locale: AppLocale, tag: string): string {
  return i18n.t(`tags.${tag}`, { locale, defaultValue: tag.replace(/_/g, ' ') });
}

export interface Labels {
  /** "25 şarkı" / "25 songs" */
  songs: (count: number) => string;
  /** "502 kredi" / "502 credits" */
  credits: (count: number) => string;
  /** "3 playlist" / "3 playlists" */
  playlists: (count: number) => string;
  /** "1 sa 34 dk" / "1 hr 34 min"; süre yoksa `null` */
  totalDuration: (items: readonly HasDuration[]) => string | null;
  /** "2 gün önce" / "2 days ago"; tarih geçersizse `null` */
  relativeTime: (iso: string) => string | null;
  /** "1 Eylül" / "September 1"; tarih geçersizse `null` */
  dayMonth: (iso: string) => string | null;
  /** "2 Ağustos 2026" / "August 2, 2026"; tarih geçersizse `null` */
  dayMonthYear: (iso: string) => string | null;
  /** "2 Ağustos 2026, 14:05"; tarih geçersizse `null` */
  dateTime: (iso: string) => string | null;
  /** Ontology etiketi; `tagLabel`in hook üzerinden hâli. */
  tag: (tag: string) => string;
  /**
   * "Kredin bitti" cümlesi (402 gövdesinden gelen tarihle).
   *
   * Tarih okunamıyorsa AYRI bir cümle kullanılıyor, cümlenin içine "yenileme
   * tarihinde" gibi bir yer tutucu gömülmüyor: o kalıp İngilizce'de bozuk bir
   * cümle veriyordu. İki ekran da (prompt ve sonuç) aynı cümleyi yazıyor.
   */
  outOfCredits: (iso: string) => string;
}

export function useLabels(): Labels {
  const { t, locale } = useT();

  return useMemo<Labels>(
    () => ({
      songs: (count) => t('units.songs', { count }),
      credits: (count) => t('units.credits', { count }),
      playlists: (count) => t('units.playlists', { count }),

      totalDuration: (items) => {
        const parts = totalDurationParts(items);
        if (parts === null) return null;
        if (parts.hours === 0) return t('duration.minutes', { minutes: parts.minutes });
        return t('duration.hoursMinutes', { hours: parts.hours, minutes: parts.minutes });
      },

      relativeTime: (iso) => {
        const parts = relativeParts(iso);
        if (parts === null) return null;
        if (parts.unit === 'justNow') return t('time.justNow');
        return t(`time.${parts.unit}`, { count: parts.count });
      },

      dayMonth: (iso) => {
        const parts = dateParts(iso);
        if (parts === null) return null;
        return t('date.dayMonth', { day: parts.day, month: t(MONTH_KEYS[parts.monthIndex]) });
      },

      dayMonthYear: (iso) => {
        const parts = dateParts(iso);
        if (parts === null) return null;
        return t('date.dayMonthYear', {
          day: parts.day,
          month: t(MONTH_KEYS[parts.monthIndex]),
          year: parts.year,
        });
      },

      dateTime: (iso) => {
        const parts = dateTimeParts(iso);
        if (parts === null) return null;
        const date = t('date.dayMonthYear', {
          day: parts.day,
          month: t(MONTH_KEYS[parts.monthIndex]),
          year: parts.year,
        });
        const clock = `${String(parts.hours).padStart(2, '0')}:${String(parts.minutes).padStart(2, '0')}`;
        return `${date}, ${clock}`;
      },

      tag: (tag) => tagLabel(locale, tag),

      outOfCredits: (iso) => {
        const parts = dateParts(iso);
        if (parts === null) return t('home.outOfCreditsNoDate');
        return t('home.outOfCreditsShort', {
          date: t('date.dayMonth', { day: parts.day, month: t(MONTH_KEYS[parts.monthIndex]) }),
        });
      },
    }),
    // `t` sağlayıcıda dile BAĞLANARAK üretiliyor (bkz. i18n.tsx), yani dil
    // değişince kimliği de değişiyor; `locale` ise `tagLabel`a doğrudan
    // geçiyor ve o yüzden ayrıca bağımlılıkta.
    [t, locale],
  );
}
