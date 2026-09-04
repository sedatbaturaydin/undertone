/**
 * Bağlantılar ve ayarlar ekranı.
 *
 * YENİDEN TASARLANMIYOR (spec: arayuz-yenileme §4.6), tema token'larına geçiyor.
 * Ek olarak iki şeyi barındırıyor:
 *  - tema seçicisi (sistem / açık / koyu) — tema katmanının tek kullanıcı yüzeyi,
 *  - "Çıkış yap" — prompt ekranı tek eyleme indirildiği için oradan buraya taşındı.
 *
 * Native header kapatıldığı için ekran kendi geri kontrolünü taşıyor (spec §9 riski).
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useRouter } from 'expo-router';
import {
  ActivityIndicator,
  Linking,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';

import { DeleteAccountSection } from '@/components/DeleteAccountSection';
import { useGradientOrigin } from '@/components/Gradient';
import { Button } from '@/components/ui/Button';
import { Icon } from '@/components/ui/Icon';
import { Overline } from '@/components/ui/Overline';
import { api } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { goBackOr } from '@/lib/navigation';
import { userKey } from '@/lib/query';
import { connectSpotify, SpotifyCancelledError } from '@/lib/spotify';
import { useTheme } from '@/theme/ThemeProvider';
import { radius, space, type ThemeMode } from '@/theme/tokens';
import { type } from '@/theme/typography';

// MVP.md §6.3: kullanıcı hangi verilere erişildiğini görmeli. Scope adları teknik,
// bu yüzden her biri Türkçe bir cümleye eşleniyor.
const SCOPE_LABELS: Record<string, string> = {
  'user-read-email': 'Spotify hesabının e-posta adresi',
  'user-top-read': 'En çok dinlediğin şarkı ve sanatçılar',
  'user-read-recently-played': 'Son dinlediklerin',
  'user-library-read': 'Kaydettiğin şarkılar',
  'playlist-modify-public': 'Senin adına herkese açık playlist oluşturma',
  'playlist-modify-private': 'Senin adına gizli playlist oluşturma',
};

const SPOTIFY_APPS_URL = 'https://www.spotify.com/account/apps/';

// Uygulamanın KENDİ sakladıkları. Spotify'ın hangi verilerine eriştiğimiz ayrı bir
// liste (SCOPE_LABELS) ve yukarıda gösteriliyor; ikisi farklı sorular.
const STORED_DATA: readonly string[] = [
  'Spotify dinleme geçmişinden türettiğimiz zevk profilin',
  'Ürettiğin playlist’ler ve hangi istekle üretildikleri',
  'Playlist ve parçalara verdiğin geri bildirimler',
];

/** `2026-08-02T12:33:40Z` -> `2 Ağustos 2026`. */
function formatMemberSince(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return 'bilinmiyor';
  return date.toLocaleDateString('tr-TR', { day: 'numeric', month: 'long', year: 'numeric' });
}

const THEME_OPTIONS: readonly { mode: ThemeMode; label: string }[] = [
  { mode: 'system', label: 'Sistem' },
  { mode: 'light', label: 'Açık' },
  { mode: 'dark', label: 'Koyu' },
];

// Ontology etiketleri (packages/domain-data/music_ontology.v2.json) İngilizce ve
// snake_case; kullanıcıya gösterilen metin Türkçe. Listede olmayan etiket ham haliyle
// gösteriliyor — ontology büyüdüğünde ekran boş kalmasın.
const TAG_LABELS: Record<string, string> = {
  // genre
  indie_folk: 'indie folk',
  folk: 'folk',
  slowcore: 'slowcore',
  shoegaze: 'shoegaze',
  dream_pop: 'dream pop',
  indie_rock: 'indie rock',
  indie_pop: 'indie pop',
  alternative: 'alternatif',
  art_rock: 'art rock',
  psychedelic_rock: 'psychedelic rock',
  progressive_rock: 'progressive rock',
  grunge: 'grunge',
  punk: 'punk',
  metal: 'metal',
  hard_rock: 'hard rock',
  rock: 'rock',
  pop: 'pop',
  synth_pop: 'synth pop',
  electronic: 'elektronik',
  house: 'house',
  ambient: 'ambient',
  lo_fi: 'lo-fi',
  hip_hop: 'hip hop',
  rnb: 'R&B',
  soul: 'soul',
  funk: 'funk',
  jazz: 'jazz',
  blues: 'blues',
  country: 'country',
  classical: 'klasik',
  // mood
  melancholic: 'melankolik',
  hopeful: 'umutlu',
  intimate: 'içten',
  dark: 'karanlık',
  uplifting: 'moral veren',
  aggressive: 'sert',
  dreamy: 'rüyalı',
  nostalgic: 'nostaljik',
  romantic: 'romantik',
  tense: 'gergin',
  // energy
  calm: 'sakin',
  mellow: 'yumuşak',
  driving: 'sürükleyici',
  energetic: 'enerjik',
  intense: 'yoğun',
};

function ThemePicker() {
  const { palette, mode, setMode } = useTheme();

  return (
    <View style={styles.segments}>
      {THEME_OPTIONS.map((option) => {
        const active = mode === option.mode;
        return (
          <Pressable
            key={option.mode}
            accessibilityRole="button"
            accessibilityState={{ selected: active }}
            onPress={() => setMode(option.mode)}
            style={[
              styles.segment,
              {
                // Basılabilir sınır: `borderStrong` zemine karşı 3:1 tutuyor,
                // `border` tonu bir segmenti görünür kılmak için fazla soluk.
                borderColor: active ? palette.borderStrong : palette.border,
                backgroundColor: active ? palette.surfaceElevated : 'transparent',
              },
            ]}
          >
            <Text
              style={[type.small, { color: active ? palette.text : palette.textMuted }]}
            >
              {option.label}
            </Text>
          </Pressable>
        );
      })}
    </View>
  );
}

export default function IntegrationsScreen() {
  useGradientOrigin('top');
  const queryClient = useQueryClient();
  const router = useRouter();
  const { palette } = useTheme();
  const signOut = useAuth((s) => s.signOut);
  const userId = useAuth((s) => s.session?.user?.id ?? null);
  const email = useAuth((s) => s.session?.user?.email ?? null);
  const memberSince = useAuth((s) => s.session?.user?.created_at ?? null);

  const status = useQuery({
    queryKey: userKey(userId, 'spotify-status'),
    queryFn: api.spotifyStatus,
  });

  /**
   * Çıkış YÖNLENDİRME YAPMAK ZORUNDA: `!session` durumunda `/login`'e atan tek
   * ekran `index.tsx` ve kullanıcı çıkışı buradan yapıyor. Yönlendirme olmadan
   * oturum kapanıyor ama ekran yerinde kalıyordu — buton "çalışmıyor" görünüyordu
   * (2026-08-20, "Çıkış yap" prompt ekranından buraya taşındığında doğdu).
   *
   * Cache de burada temizleniyor: `queryClient` kullanıcıdan bağımsız tek bir
   * singleton, temizlenmezse sonraki kullanıcı önceki kullanıcının verisini
   * `staleTime` boyunca görüyor.
   */
  const leave = useMutation({
    mutationFn: signOut,
    onSuccess: () => {
      queryClient.clear();
      router.replace('/login');
    },
  });

  const connect = useMutation({
    mutationFn: connectSpotify,
    onSuccess: (next) => {
      queryClient.setQueryData(userKey(userId, 'spotify-status'), next);
      void queryClient.invalidateQueries({ queryKey: userKey(userId, 'listening-overview') });
    },
  });

  const disconnect = useMutation({
    mutationFn: api.spotifyDisconnect,
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: userKey(userId, 'spotify-status') }),
  });

  const overview = useQuery({
    queryKey: userKey(userId, 'listening-overview'),
    queryFn: api.listeningOverview,
    enabled: status.data?.connected ?? false,
    // Zenginleştirme arka planda ve MusicBrainz 1 istek/sn ile sınırlı, yani sayaç
    // dakikalar içinde ilerliyor. İşi biten kuyruk için poll etmeye devam etmek boşuna;
    // sıradaki iş varsa yenile, yoksa dur.
    refetchInterval: (query) =>
      (query.state.data?.enrichment.pending ?? 0) > 0 ? 5000 : false,
  });

  // force: kullanıcı bilerek bastıysa tazelik korumasına takılmamalı.
  const sync = useMutation({
    mutationFn: () => api.syncSpotify(true),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: userKey(userId, 'listening-overview') }),
  });

  const header = (
    <View style={styles.topRow}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Geri"
        onPress={() => goBackOr(router)}
        style={styles.iconButton}
      >
        <Icon name="back" color={palette.text} />
      </Pressable>
      <Overline>Ayarlar</Overline>
      <View style={styles.iconButton} />
    </View>
  );

  if (status.isLoading) {
    return (
      <View style={styles.root}>
        <View style={styles.container}>
          {header}
          <View style={styles.center}>
            <ActivityIndicator color={palette.textMuted} />
          </View>
        </View>
      </View>
    );
  }

  const configured = status.data?.configured !== false;
  const connected = status.data?.connected ?? false;

  return (
    <View style={styles.root}>
      <ScrollView contentContainerStyle={styles.container}>
        {header}

        <Text style={[type.sectionTitle, { color: palette.text }]}>hesap</Text>
        {/* Kimlik Supabase oturumundan geliyor; bunun için ayrı bir uç açmak
            gereksiz bir ağ turu olurdu. */}
        <Text style={[type.body, { color: palette.text }]}>{email ?? 'e-posta bilinmiyor'}</Text>
        {memberSince !== null && (
          <Text style={[type.small, { color: palette.textMuted }]}>
            {`Üyelik: ${formatMemberSince(memberSince)}`}
          </Text>
        )}

        <View style={[styles.divider, { backgroundColor: palette.border }]} />

        <Text style={[type.sectionTitle, { color: palette.text }]}>Spotify</Text>

        {!configured ? (
          <Text style={[type.body, { color: palette.textMuted }]}>
            Spotify entegrasyonu bu sunucuda yapılandırılmamış.
          </Text>
        ) : connected ? (
          <>
            <Text style={[type.body, { color: palette.success }]}>
              {`Bağlı: ${status.data?.provider_user_id}`}
            </Text>
            <Text style={[type.small, { color: palette.textMuted }]}>
              Uygulamanın Spotify yetkisini tamamen kaldırmak için Spotify hesap ayarlarını da
              kullanabilirsin.
            </Text>
            <Pressable
              accessibilityRole="link"
              onPress={() => void Linking.openURL(SPOTIFY_APPS_URL)}
            >
              <Text style={[type.small, { color: palette.text }]}>
                Spotify hesap ayarlarını aç
              </Text>
            </Pressable>

            <View style={[styles.divider, { backgroundColor: palette.border }]} />

            {/* Bölüm başlığı (serif), alt başlık DEĞİL: `Spotify`/`hesap`/`görünüm`
                ile aynı seviyede ve kendi alt başlıklarını (`en çok dinlediğin…`)
                taşıyor. Önceden alt başlıklarla AYNI stildeydi, yani üç anlam
                katmanı iki stile sıkışıyordu (2026-08-29, cihazda fark edildi). */}
            <Text style={[type.sectionTitle, styles.section, { color: palette.text }]}>
              dinleme verilerin
            </Text>
            <Text style={[type.small, { color: palette.textMuted }]}>
              {overview.data?.last_synced_at
                ? `Son senkron: ${new Date(overview.data.last_synced_at).toLocaleString('tr-TR')}`
                : 'Henüz senkron yapılmadı.'}
            </Text>

            <Button
              variant="outline"
              label="verileri yenile"
              loading={sync.isPending}
              onPress={() => sync.mutate()}
            />

            {sync.isError && (
              <Text style={[type.small, { color: palette.danger }]}>
                {`Yenilenemedi: ${String(sync.error)}`}
              </Text>
            )}

            {overview.data && overview.data.top_artists.length > 0 && (
              <>
                <Text style={[type.bodyL, styles.subheading, { color: palette.text }]}>
                  en çok dinlediğin sanatçılar
                </Text>
                {overview.data.top_artists.slice(0, 5).map((a) => (
                  <Text key={a.provider_artist_id} style={[type.small, { color: palette.text }]}>
                    {`${a.rank}. ${a.name}`}
                  </Text>
                ))}
              </>
            )}

            {overview.data && overview.data.top_tracks.length > 0 && (
              <>
                <Text style={[type.bodyL, styles.subheading, { color: palette.text }]}>
                  en çok dinlediğin şarkılar
                </Text>
                {overview.data.top_tracks.slice(0, 5).map((t) => (
                  <Text key={t.provider_track_id} style={[type.small, { color: palette.text }]}>
                    {`${t.rank}. ${t.name}${t.artist_name ? ` · ${t.artist_name}` : ''}`}
                  </Text>
                ))}
              </>
            )}

            {overview.data && overview.data.recently_played_count > 0 && (
              <Text style={[type.small, { color: palette.textMuted }]}>
                {`Son ${overview.data.recently_played_count} dinleme kaydedildi.`}
              </Text>
            )}

            {overview.data && overview.data.enrichment.total > 0 && (
              <>
                <Text style={[type.bodyL, styles.subheading, { color: palette.text }]}>
                  zevk profilin
                </Text>
                {overview.data.taste_tags.length > 0 ? (
                  <Text style={[type.small, { color: palette.text }]}>
                    {overview.data.taste_tags
                      .map((t) => TAG_LABELS[t.value] ?? t.value)
                      .join(' · ')}
                  </Text>
                ) : (
                  <Text style={[type.small, { color: palette.textMuted }]}>
                    Sanatçıların türleri hazırlanıyor; birkaç dakika sürebilir.
                  </Text>
                )}
                <Text style={[type.small, { color: palette.textMuted }]}>
                  {`${overview.data.enrichment.enriched} / ${overview.data.enrichment.total} sanatçı işlendi` +
                    (overview.data.enrichment.pending > 0
                      ? `, ${overview.data.enrichment.pending} sırada`
                      : '') +
                    (overview.data.enrichment.failed > 0
                      ? `, ${overview.data.enrichment.failed} bulunamadı`
                      : '') +
                    '.'}
                </Text>
              </>
            )}

            <View style={[styles.divider, { backgroundColor: palette.border }]} />

            <Button
              variant="outline"
              label="bağlantıyı kaldır"
              loading={disconnect.isPending}
              onPress={() => disconnect.mutate()}
            />
          </>
        ) : (
          <>
            <Text style={[type.small, { color: palette.textMuted }]}>
              Playlist üretebilmek için Spotify hesabını bağlaman gerekiyor. Uygulama şu izinleri
              isteyecek:
            </Text>
            <View style={styles.scopes}>
              {Object.values(SCOPE_LABELS).map((label) => (
                <Text key={label} style={[type.small, { color: palette.textMuted }]}>
                  {`• ${label}`}
                </Text>
              ))}
            </View>
            <Button
              variant="spotify"
              label="Spotify hesabını bağla"
              loading={connect.isPending}
              onPress={() => connect.mutate()}
            />
          </>
        )}

        {connect.isError && !(connect.error instanceof SpotifyCancelledError) && (
          <Text style={[type.small, { color: palette.danger }]}>
            {`Bağlanamadı: ${String(connect.error)}`}
          </Text>
        )}
        {disconnect.isError && (
          <Text style={[type.small, { color: palette.danger }]}>
            {`Kaldırılamadı: ${String(disconnect.error)}`}
          </Text>
        )}

        <View style={[styles.divider, { backgroundColor: palette.border }]} />

        <Text style={[type.sectionTitle, styles.section, { color: palette.text }]}>görünüm</Text>
        <ThemePicker />

        <View style={[styles.divider, { backgroundColor: palette.border }]} />

        <Text style={[type.sectionTitle, styles.section, { color: palette.text }]}>
          veri ve gizlilik
        </Text>
        {/* Spotify izin listesi yukarıda zaten var; burada UYGULAMANIN kendi
            sakladığı şey anlatılıyor, tekrar değil. */}
        <View style={styles.scopes}>
          {STORED_DATA.map((line) => (
            <Text key={line} style={[type.small, { color: palette.textMuted }]}>
              {`• ${line}`}
            </Text>
          ))}
        </View>
        <DeleteAccountSection />

        <View style={[styles.divider, { backgroundColor: palette.border }]} />

        <Button
          variant="outline"
          label={leave.isPending ? 'çıkılıyor…' : 'çıkış yap'}
          disabled={leave.isPending}
          onPress={() => leave.mutate()}
        />
        {leave.isError && (
          <Text style={[type.small, { color: palette.danger }]}>
            Çıkış yapılamadı, tekrar dene.
          </Text>
        )}
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1 },
  container: {
    paddingHorizontal: space.xl,
    paddingTop: space.sm,
    paddingBottom: space.xxl,
    gap: space.md,
  },
  center: { paddingVertical: space.xxl, alignItems: 'center' },
  topRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  iconButton: { minWidth: 44, minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  subheading: { marginTop: space.sm, fontWeight: '600' },
  // Bölüm başlığı serif ve ağırlıksız; nefes alanı hiyerarşiyi ağırlık yerine
  // boşlukla anlatıyor.
  section: { marginTop: space.sm },
  scopes: { gap: space.xs },
  divider: { height: 1, marginVertical: space.sm },
  segments: { flexDirection: 'row', gap: space.sm },
  segment: {
    flex: 1,
    borderWidth: 1,
    borderRadius: radius.md,
    paddingVertical: space.md,
    alignItems: 'center',
  },
});
