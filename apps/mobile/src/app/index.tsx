/**
 * Prompt ekranı (spec: arayuz-yenileme §4.1).
 *
 * Tek eylemli ve sakin: geçmiş üretim listesi ve "Çıkış yap" bu ekrandan KALKTI
 * (sırasıyla `/archive` ve `settings/integrations`). Mockup'ın sakinliği ana ekranda
 * tek bir eylem bırakmayı gerektiriyor.
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Redirect, useRouter } from 'expo-router';
import { useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';

import { useGradientOrigin } from '@/components/Gradient';
import { Mascot } from '@/components/Mascot';
import { GeneratingScreen } from '@/components/GeneratingScreen';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Chip } from '@/components/ui/Chip';
import { Icon } from '@/components/ui/Icon';
import { Overline } from '@/components/ui/Overline';
import { api, insufficientCredits } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { lowerFor } from '@/lib/format';
import { useT, type AppLocale, type TxKey } from '@/lib/i18n';
import { useLabels } from '@/lib/labels';
import { userKey } from '@/lib/query';
import type { Generation, SpotifyStatus } from '@/lib/types';
import { useTheme } from '@/theme/ThemeProvider';
import { space } from '@/theme/tokens';
import { type } from '@/theme/typography';

/**
 * Chip'ler CÜMLE PARÇASI, tam cümle değil: basmak prompt'a EKLER, tamamını ezmez.
 * Eskiden tam cümleler vardı ve chip prompt'u değiştiriyordu; parça semantiği
 * eklemeyi doğru kılıyor (spec §4.1).
 *
 * Metin değil ANAHTAR tutuluyor: chip'in kendisi de çevriliyor ve prompt'a
 * kullanıcının dilinde ekleniyor.
 */
const SUGGESTION_KEYS = [
  'home.suggestions.nightWalk',
  'home.suggestions.unknownSongs',
  'home.suggestions.buildsUp',
  'home.suggestions.sundayMorning',
] as const satisfies readonly TxKey[];

/** `Icon`in varsayılanıyla aynı; durum rozetinin çapası bu kutu (bkz. `iconBox`). */
const ICON_SIZE = 20;

/** Aylık yenilemede eklenen kredi; metinde yazıyor, o yüzden tek yerden. */
const MONTHLY_CREDITS = 10;

function appendSuggestion(current: string, suggestion: string, locale: AppLocale): string {
  const trimmed = current.trim();
  if (trimmed.length === 0) return suggestion;
  // Zaten varsa iki kez eklemek anlamsız; kullanıcı yanlışlıkla iki basmış olabilir.
  // Karşılaştırma DİLE duyarlı: `lowerFor` Türkçe'de "İ/I"yı doğru indiriyor.
  if (lowerFor(locale, trimmed).includes(lowerFor(locale, suggestion))) return current;
  return `${trimmed}, ${suggestion}`;
}

function statusKey(status: SpotifyStatus | undefined): TxKey {
  if (!status) return 'home.spotifyStatus.checking';
  if (!status.configured) return 'home.spotifyStatus.notConfigured';
  return status.connected ? 'home.spotifyStatus.connected' : 'home.spotifyStatus.disconnected';
}

export default function HomeScreen() {
  useGradientOrigin('top');
  const session = useAuth((s) => s.session);
  const userId = session?.user?.id ?? null;
  const router = useRouter();
  const queryClient = useQueryClient();
  const { palette } = useTheme();
  const { t, locale } = useT();
  const labels = useLabels();
  const [prompt, setPrompt] = useState('');
  const [focused, setFocused] = useState(false);
  // Gönderilen prompt ayrı tutuluyor: `onSuccess` girdiyi temizliyor ve "Üretiliyor"
  // ekranındaki alıntı ondan sonra da doğru metni göstermeli.
  const [submitted, setSubmitted] = useState('');

  const spotify = useQuery({
    queryKey: userKey(userId, 'spotify-status'),
    queryFn: api.spotifyStatus,
    enabled: !!session,
  });

  // "Üretiliyor" ekranındaki N şarkı cümlesi buradan geliyor ve ekran açılmadan
  // ÖNCE cache'te olması gerekiyor; o yüzden prompt ekranıyla birlikte çekiliyor.
  const overview = useQuery({
    queryKey: userKey(userId, 'listening-overview'),
    queryFn: api.listeningOverview,
    enabled: !!session && spotify.data?.connected === true,
  });

  const credits = useQuery({
    queryKey: userKey(userId, 'credits'),
    queryFn: api.getCredits,
    enabled: !!session,
  });

  const create = useMutation({
    mutationFn: (text: string) => api.createGeneration({ prompt: text }),
    onSuccess: (gen: Generation) => {
      void queryClient.invalidateQueries({ queryKey: userKey(userId, 'credits') });
      setPrompt('');
      router.push(`/result/${gen.id}`);
    },
    onError: (error) => {
      // Bakiye önbellekten geliyor: kullanıcı 1 kredi görüp 402 alabilir (başka
      // cihazdan harcamış olabilir). Sessizce yutulmamalı — neden üretemediğini
      // bilmeli — ve bakiye gerçekle eşitlenmeli.
      if (insufficientCredits(error)) {
        void queryClient.invalidateQueries({ queryKey: userKey(userId, 'credits') });
      }
    },
  });

  if (!session) {
    return <Redirect href="/login" />;
  }

  if (create.isPending) {
    const counted = overview.data
      ? overview.data.top_tracks.length + overview.data.recently_played_count
      : null;
    return <GeneratingScreen prompt={submitted} trackCount={counted} />;
  }

  const status = spotify.data;
  const outOfCredits = credits.data !== undefined && credits.data.total < 1;
  const refreshDate = credits.data ? labels.dayMonth(credits.data.next_refresh_at) : null;
  const creditsErrorDetail = create.isError ? insufficientCredits(create.error) : null;
  const dotColor = !status
    ? palette.textFaint
    : !status.configured
      ? palette.textFaint
      : status.connected
        ? palette.success
        : palette.warn;

  return (
    <View style={styles.root}>
      <ScrollView contentContainerStyle={styles.container} keyboardShouldPersistTaps="handled">
        <View style={styles.topRow}>
          <View style={styles.brand}>
            <Mascot size={22} />
            <Overline>Undertone</Overline>
          </View>
          <View style={styles.topRight}>
            {/* Ayarlar ikonu, "bağlı" yazısının yerine. Durum NOKTASI kalıyor ama
                rozet olarak: Spotify bağlı değilse üretim çalışmıyor, yani bu
                bilgiyi ikonla birlikte kaybetmemek gerekiyor. Etiket de durumu
                söylüyor -- ekran okuyucu için tek bilgi kaynağı o. */}
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={t('a11y.settings', { status: t(statusKey(status)) })}
              onPress={() => router.push('/settings/integrations')}
              hitSlop={8}
              style={styles.iconButton}
            >
              {/* Rozet İKONUN kutusuna göre konumlanıyor, 44pt'lik dokunma
                  kutusuna göre değil: dokunma hedefi büyütüldüğünde (2026-09-04)
                  nokta ikondan kopup köşede yüzen bir leke gibi görünmüştü. */}
              <View style={styles.iconBox}>
                <Icon name="settings" color={palette.textMuted} />
                <View
                  style={[styles.badge, { backgroundColor: dotColor, borderColor: palette.bg }]}
                />
              </View>
            </Pressable>
            {/* Arşiv ve rapor da ikon: metin bağlantıları başlık satırını
                kalabalıklaştırıyordu. İkisi de METİN GLİFİ DEĞİL artık, kendi
                çizdiğimiz SVG (`DESIGN.md` §6): arşiv = üst üste kılıflar,
                rapor = bir dilimi dolu disk. */}
            <Pressable
              accessibilityRole="link"
              accessibilityLabel={t('a11y.archive')}
              onPress={() => router.push('/archive')}
              hitSlop={8}
              style={styles.iconButton}
            >
              <Icon name="archive" color={palette.textMuted} />
            </Pressable>
            <Pressable
              accessibilityRole="link"
              accessibilityLabel={t('a11y.report')}
              onPress={() => router.push('/report')}
              hitSlop={8}
              style={styles.iconButton}
            >
              <Icon name="report" color={palette.textMuted} />
            </Pressable>
          </View>
        </View>

        {/* Başlık bloğu: bakiye satırı başlığa AİT, o yüzden aralarındaki boşluk
            bölümler arası boşluktan küçük (`DESIGN.md` §1, RİTİM 2). */}
        <View style={styles.headingBlock}>
          <Text style={[type.display, { color: palette.text }]}>{t('home.heading')}</Text>
          {credits.data ? (
            <Overline tone="muted">{labels.credits(credits.data.total)}</Overline>
          ) : null}
        </View>

        {/* Odak KARTIN kenarında gösteriliyor. Tarayıcı `TextInput`i <textarea>
            olarak çiziyor ve kendi odak halkasını basıyor; o halka temanın
            dışında duruyor. Sadece kaldırmak klavyeyle gezeni kör bırakırdı --
            yerine temaya ait bir gösterge konuyor. */}
        <Card elevated style={focused ? { borderColor: palette.text } : undefined}>
          <TextInput
            style={[type.bodyL, styles.input, { color: palette.text }]}
            value={prompt}
            onChangeText={setPrompt}
            onFocus={() => setFocused(true)}
            onBlur={() => setFocused(false)}
            placeholder={t('home.placeholder')}
            placeholderTextColor={palette.textFaint}
            multiline
          />
        </Card>

        <View style={styles.chips}>
          {SUGGESTION_KEYS.map((key) => {
            const phrase = t(key);
            return (
              <Chip
                key={key}
                label={phrase}
                onPress={() => setPrompt((current) => appendSuggestion(current, phrase, locale))}
              />
            );
          })}
        </View>

        {create.isError && (
          <Text style={[type.small, { color: palette.danger }]}>
            {creditsErrorDetail
              ? labels.outOfCredits(creditsErrorDetail.next_refresh_at)
              : t('home.createFailed')}
          </Text>
        )}

        <View style={styles.cta}>
          <Button
            label={t('home.cta')}
            disabled={!prompt.trim() || outOfCredits || create.isPending}
            onPress={() => {
              const text = prompt.trim();
              setSubmitted(text);
              create.mutate(text);
            }}
          />
          {outOfCredits && refreshDate ? (
            <Text style={[type.small, { color: palette.textMuted }]}>
              {t('home.outOfCredits', { date: refreshDate, amount: MONTHLY_CREDITS })}
            </Text>
          ) : (
            <Text style={[type.micro, styles.note, { color: palette.textFaint }]}>
              {t('home.note')}
            </Text>
          )}
        </View>
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1 },
  container: {
    flexGrow: 1,
    paddingHorizontal: space.xl,
    paddingTop: space.lg,
    paddingBottom: space.xl,
    gap: space.lg,
  },
  topRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  topRight: { flexDirection: 'row', alignItems: 'center', gap: space.lg },
  headingBlock: { marginTop: space.xxl, gap: space.sm },
  // Tarayıcının odak halkası kapatılıyor; yerine KARTIN kenarı koyulaşıyor
  // (yukarıdaki `focused`), yani klavyeyle gezen kör kalmıyor (R-32).
  //
  // `outlineWidth: 0` TEK BAŞINA YETMİYORDU: Chrome'un `outline-style: auto`
  // halkası genişlikten bağımsız çiziliyor ve beyaz kartın içinde keskin köşeli
  // bir dikdörtgen olarak görünüyordu (2026-09-04'te tarayıcıda ölçüldü).
  // `outlineStyle` RN tiplerinde var ama YALNIZCA 'solid' | 'dotted' | 'dashed'
  // kabul ediyor, 'none' yok. Halkayı kapatmanın tipli yolu bu yüzden RENK:
  // saydam bir halka çizilir, yani hiçbir şey görünmez.
  input: {
    minHeight: 96,
    textAlignVertical: 'top',
    outlineWidth: 0,
    outlineColor: 'transparent',
  },
  brand: { flexDirection: 'row', alignItems: 'center', gap: space.sm },
  // 44pt: WCAG/HIG asgari dokunma hedefi. `hitSlop` native'de bunu zaten
  // büyütüyordu ama web'de güvenilir değil ve ikon 20pt olduğu için kutuyu
  // büyütmek görünümü değiştirmiyor (R-03).
  iconButton: { minWidth: 44, minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  // Rozet ikonun sağ üstünde; zemin renginde ince bir halka onu dişli
  // çizgilerinden ayırıyor.
  // İkonun kendi ölçüsü; rozetin çapası bu kutu.
  iconBox: { width: ICON_SIZE, height: ICON_SIZE, alignItems: 'center', justifyContent: 'center' },
  badge: {
    position: 'absolute',
    top: -2,
    right: -3,
    width: 8,
    height: 8,
    borderRadius: 4,
    // Zemin renginde ince bir halka noktayı ikonun çizgilerinden ayırıyor.
    borderWidth: 1.5,
  },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: space.sm },
  // marginTop: auto — CTA sayfanın altına yapışsın, kısa içerikte de aşağıda kalsın.
  cta: { marginTop: 'auto', gap: space.md },
  note: { textAlign: 'center' },
});
