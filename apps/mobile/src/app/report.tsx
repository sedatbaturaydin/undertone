/**
 * Aylık dinleme raporu (spec 2026-08-30 §7).
 *
 * Yukarıdan aşağı: ifadeler (en büyük tipografi) -> sayılmış tür etiketleri ->
 * ruh hâli -> ilk beş sanatçı -> ilk beş şarkı. Rapor ifadelerden tanınıyor,
 * o yüzden onlar en üstte ve en büyük.
 *
 * **"bu ay" DEĞİL "son dört hafta".** Pencere Spotify'ın `short_term`'ü, yani
 * kayan ~4 hafta (spec §1). Ona "ay" demek kullanıcıya tutulamayacak bir söz
 * vermek olurdu: takvim ayı raporu diye bir şey yok ve olmayacak.
 *
 * Şarkı satırları KAPAKSIZ: `top_tracks` öğelerinin metadata'sı albüm görseli
 * taşımıyor ve kapak koymak üretim başına ek Spotify çağrısı demek (spec §2).
 */

import { useQuery } from '@tanstack/react-query';
import { Redirect, useRouter } from 'expo-router';
import {
  ActivityIndicator,
  Image,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';

import { useGradientOrigin } from '@/components/Gradient';
import { Card } from '@/components/ui/Card';
import { Overline } from '@/components/ui/Overline';
import { api, ApiError } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { goBackOr } from '@/lib/navigation';
import { userKey } from '@/lib/query';
import { useTheme } from '@/theme/ThemeProvider';
import { radius, space } from '@/theme/tokens';
import { type } from '@/theme/typography';
import type { ReportTag } from '@/lib/types';

const AVATAR_SIZE = 40;

export default function ReportScreen() {
  useGradientOrigin('top');
  const session = useAuth((s) => s.session);
  const userId = session?.user?.id ?? null;
  const router = useRouter();
  const { palette } = useTheme();

  const report = useQuery({
    queryKey: userKey(userId, 'listening-report'),
    queryFn: api.listeningReport,
    enabled: !!session,
    // Rapor sunucuda saklanıyor ve dinleme penceresi değişmedikçe aynı gövde
    // dönüyor; ekrana her girişte tazelemek boşuna istek olurdu.
    staleTime: 5 * 60_000,
  });

  if (!session) {
    return <Redirect href="/login" />;
  }

  const notConnected = report.error instanceof ApiError && report.error.status === 409;
  const facts = report.data?.facts;

  return (
    <View style={styles.root}>
      <ScrollView contentContainerStyle={styles.container}>
        <View style={styles.topRow}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Geri"
            onPress={() => goBackOr(router)}
            style={styles.iconButton}
          >
            <Text style={[styles.icon, { color: palette.text }]}>←</Text>
          </Pressable>
          <Overline>Son dört hafta</Overline>
          {/* Sağda boş kutu: overline ortada kalsın. */}
          <View style={styles.iconButton} />
        </View>

        {report.isLoading && <ActivityIndicator color={palette.textMuted} />}

        {notConnected && (
          <Card style={styles.card}>
            <Text style={[type.body, { color: palette.text }]}>
              rapor için spotify bağlantısı gerekiyor.
            </Text>
            <Pressable
              accessibilityRole="button"
              onPress={() => router.push('/settings/integrations')}
              style={styles.linkButton}
            >
              <Text style={[type.body, { color: palette.spotify }]}>spotify&apos;ı bağla</Text>
            </Pressable>
          </Card>
        )}

        {report.isError && !notConnected && (
          <Text style={[type.body, { color: palette.danger }]}>
            rapor alınamadı, sonra tekrar dene.
          </Text>
        )}

        {report.data?.has_data === false && (
          <Text style={[type.body, styles.emptyText, { color: palette.textMuted }]}>
            henüz yeterli dinleme verisi yok. birkaç gün dinledikten sonra buraya dön.
          </Text>
        )}

        {/* İfadeler: rapor buradan tanınıyor. Boşsa BÖLÜM HİÇ ÇİZİLMİYOR --
            başlıklı boş bir alan, eksik bir şey varmış gibi durur. */}
        {report.data?.phrases.length ? (
          <View style={styles.phrases}>
            {report.data.phrases.map((phrase) => (
              <Text key={phrase.text} style={[type.display, { color: palette.text }]}>
                {phrase.text}
              </Text>
            ))}
          </View>
        ) : null}

        <TagSection title="Bu dönemde çok" tags={facts?.genre_tags ?? []} />
        <TagSection title="Ruh hâli" tags={facts?.mood_tags ?? []} />

        {facts?.top_artists.length ? (
          <View style={styles.section}>
            <Overline>İlk beş sanatçı</Overline>
            <Card style={styles.card}>
              {facts.top_artists.map((artist) => (
                <View key={`${artist.rank}-${artist.name}`} style={styles.artistRow}>
                  {artist.image_url ? (
                    <Image source={{ uri: artist.image_url }} style={styles.avatar} />
                  ) : (
                    <View style={[styles.avatar, { backgroundColor: palette.chipBg[0] }]} />
                  )}
                  <Text style={[type.bodyL, styles.grow, { color: palette.text }]}>
                    {artist.name}
                  </Text>
                  <Text style={[type.small, { color: palette.textFaint }]}>{artist.rank}</Text>
                </View>
              ))}
            </Card>
          </View>
        ) : null}

        {facts?.top_tracks.length ? (
          <View style={styles.section}>
            <Overline>İlk beş şarkı</Overline>
            <Card style={styles.card}>
              {facts.top_tracks.map((track) => (
                <View key={`${track.rank}-${track.name}`} style={styles.trackRow}>
                  <Text style={[type.small, styles.rank, { color: palette.textFaint }]}>
                    {track.rank}
                  </Text>
                  <View style={styles.grow}>
                    <Text style={[type.body, { color: palette.text }]}>{track.name}</Text>
                    {track.artist_name ? (
                      <Text style={[type.small, { color: palette.textMuted }]}>
                        {track.artist_name}
                      </Text>
                    ) : null}
                  </View>
                </View>
              ))}
            </Card>
          </View>
        ) : null}
      </ScrollView>
    </View>
  );
}

/**
 * Sayılmış etiket listesi. Boşsa hiç çizilmiyor: künt bir başlık, veri
 * eksikliğini hata gibi gösterirdi.
 *
 * `sources` GÖSTERİLMİYOR (spec §3): kullanıcıya "bu etiket Wikidata'dan geldi"
 * demek bir şey anlatmıyor.
 */
function TagSection({ title, tags }: { title: string; tags: readonly ReportTag[] }) {
  const { palette } = useTheme();
  if (!tags.length) return null;
  return (
    <View style={styles.section}>
      <Overline>{title}</Overline>
      <Card style={styles.card}>
        {tags.map((tag) => (
          <View key={tag.value} style={styles.tagRow}>
            <Text style={[type.bodyL, styles.grow, { color: palette.text }]}>{tag.value}</Text>
            {/* Türkçede "5 sanatçı" tekil/çoğul eki almıyor. */}
            <Text style={[type.small, { color: palette.textMuted }]}>
              {`${tag.artist_count} sanatçı`}
            </Text>
          </View>
        ))}
      </Card>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1 },
  container: {
    paddingHorizontal: space.xl,
    paddingTop: space.sm,
    paddingBottom: space.xxl,
    gap: space.lg,
  },
  topRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  iconButton: { minWidth: 40, minHeight: 40, justifyContent: 'center' },
  icon: { fontSize: 22, lineHeight: 26 },
  emptyText: { paddingVertical: space.lg },
  phrases: { gap: space.xs, paddingVertical: space.md },
  section: { gap: space.sm },
  card: { padding: space.lg, gap: space.md },
  linkButton: { paddingVertical: space.xs },
  tagRow: { flexDirection: 'row', alignItems: 'baseline', gap: space.md },
  artistRow: { flexDirection: 'row', alignItems: 'center', gap: space.md },
  trackRow: { flexDirection: 'row', alignItems: 'flex-start', gap: space.md },
  rank: { minWidth: 16 },
  grow: { flex: 1 },
  avatar: { width: AVATAR_SIZE, height: AVATAR_SIZE, borderRadius: radius.pill },
});
