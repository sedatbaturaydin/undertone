/**
 * Dil katmanı (spec: 2026-09-05-yerellestirme).
 *
 * `i18n-js` + `expo-localization`. Sözlükler `src/locales/tr.ts` ve `en.ts`;
 * ekran dosyaları hiç düz metin taşımıyor, tıpkı hiç hex taşımadıkları gibi
 * (`theme/tokens.ts` ile aynı değişmez).
 *
 * **`i18n-js`'in tek zayıf noktası kapatıldı.** `i18n.t('home.headng')` gibi bir
 * yazım hatası kütüphanede çalışma zamanında "missing translation" olarak
 * görünür; burada `TxKey` birleşimi Türkçe sözlükten TÜRETİLDİĞİ için aynı hata
 * `tsc`de yakalanıyor. Yani anahtar güvenliği elde yazılmış bir çözümdeki kadar,
 * çoğulluk ve enterpolasyon ise kütüphaneden geliyor.
 *
 * Sözlükler JSON değil TS: JSON yorum taşımıyor ve `en`in şeklini `tr`ye
 * bağlayamıyor. `en: typeof tr` sayesinde eksik ya da fazla bir anahtar
 * derlemede hata veriyor, çeviri unutulmuş bir ekranla karşılaşmıyoruz.
 */

import { getLocales } from 'expo-localization';
import { I18n, type TranslateOptions } from 'i18n-js';
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';

import { chunkedSecureStorage } from '@/lib/secure-storage';
import en from '@/locales/en';
import tr from '@/locales/tr';

/** Uygulamanın konuştuğu diller. */
export type AppLocale = 'tr' | 'en';

/** Kullanıcının seçimi; `system` cihazı izler. */
export type LocaleMode = 'system' | AppLocale;

const STORAGE_KEY = 'undertone.locale';

/** Ürün Türkçe yazıldı; başlıksız ya da henüz çözülmemiş her durum Türkçe. */
const DEFAULT_LOCALE: AppLocale = 'tr';

export const i18n = new I18n({ tr, en });
// Eksik bir anahtar İngilizce'ye değil Türkçe'ye düşsün (tam sözlük o).
i18n.defaultLocale = 'tr';
i18n.enableFallback = true;
// Tekilin dili MODÜL AÇILIŞINDA da doğru olmalı, yalnızca sağlayıcının
// effect'inde değil: React'te ÇOCUKLARIN effect'i ebeveynden ÖNCE koşuyor, yani
// bir ekranın mount sorgusu `LocaleProvider`ın effect'inden önce istek atabilir.
// Kütüphanenin varsayılanı 'en'; bu satır olmasaydı o ilk istekler yanlış
// `Accept-Language` taşırdı (bkz. `lib/api.ts`).
i18n.locale = DEFAULT_LOCALE;

/** Çoğul biçim nesnesini yaprak sayan kategoriler (i18n-js sözleşmesi). */
type PluralCategory = 'zero' | 'one' | 'two' | 'few' | 'many' | 'other';

/**
 * Sözlükten türetilen noktalı anahtar birleşimi. Çoğul biçim nesneleri
 * (`{ one, other }`) yaprak sayılıyor: çağıran `t('home.credits', { count })`
 * yazar, `t('home.credits.one')` yazmaz.
 */
type Leaves<T> = T extends string
  ? never
  : {
      [K in keyof T & string]: T[K] extends string
        ? K
        : keyof T[K] extends PluralCategory
          ? K
          : `${K}.${Leaves<T[K]>}`;
    }[keyof T & string];

export type TxKey = Leaves<typeof tr>;

/**
 * Çeviri. React DIŞINDAKİ kod için: aktif dili `i18n` tekilinden okuyor. Tek
 * çağıranı `lib/spotify.ts` (iki hata metni bir `Error`ın içinde yaşıyor).
 *
 * Bileşenler bunu DEĞİL `useT()`yi kullanır — aksi halde dil değiştiğinde
 * yeniden render edilmezler. Sağlayıcının verdiği `t` dili seçenek olarak
 * geçirdiği için tekilin gecikmesinden de etkilenmiyor.
 */
export function t(key: TxKey, options?: TranslateOptions): string {
  return i18n.t(key, options);
}

/** `t`nin tipi; çeviriyi parametre olarak alan yardımcılar için. */
export type TFunction = typeof t;

/** Cihazın dili; Türkçe değilse İngilizce (uygulamanın konuştuğu iki dil). */
function deviceLocale(): AppLocale {
  // `getLocales()` boş dizi dönebilir (bazı web bağlamları); o zaman Türkçe.
  const code = getLocales()[0]?.languageCode;
  return code === 'tr' ? 'tr' : 'en';
}

function isLocaleMode(value: string | null): value is LocaleMode {
  return value === 'system' || value === 'tr' || value === 'en';
}

export interface LocaleContextValue {
  /** Çözümlenmiş dil. Biçimlendirme yardımcıları bunu parametre olarak alır. */
  locale: AppLocale;
  /** Kullanıcının seçimi; `system` cihazı izler. */
  mode: LocaleMode;
  setMode: (mode: LocaleMode) => void;
  t: typeof t;
}

const LocaleContext = createContext<LocaleContextValue | null>(null);

export function LocaleProvider({ children }: { children: React.ReactNode }) {
  const [mode, setModeState] = useState<LocaleMode>('system');
  // Cihaz dili bir kez okunuyor: uygulama açıkken sistem dilinin değişmesi
  // React'e bildirilmiyor (`ThemeProvider`ın `useColorScheme`i gibi bir kancası
  // yok) ve o an uygulama zaten yeniden başlatılıyor.
  const device = useMemo(() => deviceLocale(), []);

  useEffect(() => {
    let cancelled = false;
    void chunkedSecureStorage.getItem(STORAGE_KEY).then((stored) => {
      // Kullanıcı bu arada seçim yaptıysa `cancelled` onu ezmeyi engeller.
      if (!cancelled && isLocaleMode(stored)) setModeState(stored);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const setMode = useCallback((next: LocaleMode) => {
    setModeState(next);
    // Yazma beklenmiyor: dil anında değişmeli, kalıcılık en iyi çaba.
    void chunkedSecureStorage.setItem(STORAGE_KEY, next);
  }, []);

  const locale: AppLocale = mode === 'system' ? device : mode;

  /**
   * Tekilin `locale`ı render sırasında YAZILMIYOR (React Compiler haklı olarak
   * yasaklıyor: modül düzeyi bir değeri render'da değiştirmek eşzamanlı render
   * altında kırılır). Bileşenlere verilen `t` dili SEÇENEK olarak geçiriyor,
   * yani ilk kare de doğru dilde çiziliyor.
   */
  const value = useMemo<LocaleContextValue>(
    () => ({
      locale,
      mode,
      setMode,
      t: (key, options) => i18n.t(key, { locale, ...options }),
    }),
    [locale, mode, setMode],
  );

  /**
   * Tekil EFFECT'te güncelleniyor: React dışındaki iki çağıranın bir dil
   * kaynağına ihtiyacı var — `lib/spotify.ts`in hata metinleri ve `lib/api.ts`in
   * `Accept-Language` başlığı. İkisi de kullanıcı eylemiyle, mount'tan çok sonra
   * çalışıyor; açılıştaki bir karelik gecikme onları etkilemiyor ve modül
   * açılışındaki `i18n.locale = DEFAULT_LOCALE` o kareyi de doğru bırakıyor.
   */
  useEffect(() => {
    i18n.locale = locale;
  }, [locale]);

  return <LocaleContext.Provider value={value}>{children}</LocaleContext.Provider>;
}

/**
 * Bileşenlerin çeviri kapısı. Context'e abone olduğu için dil değiştiğinde
 * çağıran bileşen yeniden render ediliyor.
 */
export function useT(): LocaleContextValue {
  const value = useContext(LocaleContext);
  // Sessiz varsayılan yerine hata: çevirisiz render edilen bir ekran ancak gözle
  // fark edilirdi (`useTheme` ile aynı gerekçe).
  if (value === null) throw new Error('useT, LocaleProvider dışında kullanıldı');
  return value;
}
