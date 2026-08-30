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
import { Overline } from '@/components/ui/Overline';
import { api, insufficientCredits } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { nextRefreshLabel } from '@/lib/format';
import { userKey } from '@/lib/query';
import type { Generation, SpotifyStatus } from '@/lib/types';
import { useTheme } from '@/theme/ThemeProvider';
import { space } from '@/theme/tokens';
import { type } from '@/theme/typography';

/**
 * Chip'ler CÜMLE PARÇASI, tam cümle değil: basmak prompt'a EKLER, tamamını ezmez.
 * Eskiden tam cümleler vardı ve chip prompt'u değiştiriyordu; parça semantiği
 * eklemeyi doğru kılıyor (spec §4.1).
 */
const SUGGESTIONS = [
  'gece yürüyüşü',
  'tanımadığım şarkılar',
  'sonlara doğru yoğunlaşan',
  'pazar sabahı',
];

const PLACEHOLDER = 'Bugün nasıl bir şey dinlemek istiyorsun?\nBirkaç kelime yeter.';

function appendSuggestion(current: string, suggestion: string): string {
  const trimmed = current.trim();
  if (trimmed.length === 0) return suggestion;
  // Zaten varsa iki kez eklemek anlamsız; kullanıcı yanlışlıkla iki basmış olabilir.
  if (trimmed.toLocaleLowerCase('tr').includes(suggestion.toLocaleLowerCase('tr'))) return current;
  return `${trimmed}, ${suggestion}`;
}

function statusLabel(status: SpotifyStatus | undefined): string {
  if (!status) return 'kontrol ediliyor';
  if (!status.configured) return 'yapılandırılmamış';
  return status.connected ? 'bağlı' : 'bağlı değil';
}

export default function HomeScreen() {
  useGradientOrigin('top');
  const session = useAuth((s) => s.session);
  const userId = session?.user?.id ?? null;
  const router = useRouter();
  const queryClient = useQueryClient();
  const { palette } = useTheme();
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
  const refreshLabel = credits.data ? nextRefreshLabel(credits.data.next_refresh_at) : null;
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
              accessibilityLabel={`Ayarlar — Spotify ${statusLabel(status)}`}
              onPress={() => router.push('/settings/integrations')}
              hitSlop={8}
              style={styles.iconButton}
            >
              <Text style={[styles.gear, { color: palette.textMuted }]}>⚙</Text>
              <View
                style={[styles.badge, { backgroundColor: dotColor, borderColor: palette.bg }]}
              />
            </Pressable>
            {/* Arşiv de ikon: iki metin bağlantısı yerine iki ikon, başlık satırını
                sakinleştiriyor. Glif emoji DEĞİL (▤, Geometric Shapes) -- renkli bir
                emoji bu tipografik dilin içinde yabancı durur ve tema rengini almaz. */}
            <Pressable
              accessibilityRole="link"
              accessibilityLabel="Arşiv"
              onPress={() => router.push('/archive')}
              hitSlop={8}
              style={styles.iconButton}
            >
              <Text style={[styles.shelf, { color: palette.textMuted }]}>▤</Text>
            </Pressable>
            {/* Rapor: üçüncü ikon, aynı gerekçe. Glif yine emoji DEĞİL (◷,
                Geometric Shapes) -- renkli bir emoji bu tipografik dilde
                yabancı durur ve tema rengini almaz. */}
            <Pressable
              accessibilityRole="link"
              accessibilityLabel="Dinleme raporu"
              onPress={() => router.push('/report')}
              hitSlop={8}
              style={styles.iconButton}
            >
              <Text style={[styles.shelf, { color: palette.textMuted }]}>◷</Text>
            </Pressable>
          </View>
        </View>

        <Text style={[type.display, styles.heading, { color: palette.text }]}>
          ne hissediyorsun?
        </Text>

        {credits.data ? (
          <Overline tone="muted">{`${credits.data.total} kredi`}</Overline>
        ) : null}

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
            placeholder={PLACEHOLDER}
            placeholderTextColor={palette.textFaint}
            multiline
          />
        </Card>

        <View style={styles.chips}>
          {SUGGESTIONS.map((suggestion, index) => (
            <Chip
              key={suggestion}
              label={suggestion}
              index={index}
              onPress={() => setPrompt((current) => appendSuggestion(current, suggestion))}
            />
          ))}
        </View>

        {create.isError && (
          <Text style={[type.small, { color: palette.danger }]}>
            {creditsErrorDetail
              ? `Kredin bitti — ${nextRefreshLabel(creditsErrorDetail.next_refresh_at) ?? 'yenileme tarihinde'} yenilenecek`
              : `Üretim başarısız: ${String(create.error)}`}
          </Text>
        )}

        <View style={styles.cta}>
          <Button
            label="playlist oluştur"
            disabled={!prompt.trim() || outOfCredits || create.isPending}
            onPress={() => {
              const text = prompt.trim();
              setSubmitted(text);
              create.mutate(text);
            }}
          />
          {outOfCredits && refreshLabel ? (
            <Text style={[type.small, { color: palette.textMuted }]}>
              {`Kredin bitti — ${refreshLabel} tarihinde 10 kredi yenilenecek`}
            </Text>
          ) : (
            <Text style={[type.micro, styles.note, { color: palette.textFaint }]}>
              Son 4 haftalık dinleme geçmişiyle harmanlanır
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
  heading: { marginTop: space.xl },
  // `outlineWidth: 0` yalnızca web'de anlamlı (RN Web <textarea> çiziyor ve
  // tarayıcı kendi odak halkasını basıyor); native'de yok sayılıyor, bu yüzden
  // Platform dallanmasına gerek yok. `outlineStyle: 'none'` RN tiplerinde yok.
  input: { minHeight: 96, textAlignVertical: 'top', outlineWidth: 0 },
  brand: { flexDirection: 'row', alignItems: 'center', gap: space.sm },
  iconButton: { minWidth: 32, minHeight: 32, alignItems: 'center', justifyContent: 'center' },
  gear: { fontSize: 19, lineHeight: 23 },
  shelf: { fontSize: 18, lineHeight: 23 },
  // Rozet ikonun sağ üstünde; zemin renginde ince bir halka onu dişli
  // çizgilerinden ayırıyor.
  badge: {
    position: 'absolute',
    top: 3,
    right: 1,
    width: 8,
    height: 8,
    borderRadius: 4,
    borderWidth: 1.5,
  },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: space.sm },
  // marginTop: auto — CTA sayfanın altına yapışsın, kısa içerikte de aşağıda kalsın.
  cta: { marginTop: 'auto', gap: space.md },
  note: { textAlign: 'center' },
});
