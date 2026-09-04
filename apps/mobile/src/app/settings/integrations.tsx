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
import { useT, type LocaleMode, type TxKey } from '@/lib/i18n';
import { useLabels } from '@/lib/labels';
import { goBackOr } from '@/lib/navigation';
import { userKey } from '@/lib/query';
import { connectSpotify, SpotifyCancelledError } from '@/lib/spotify';
import { useTheme } from '@/theme/ThemeProvider';
import { radius, space, type ThemeMode } from '@/theme/tokens';
import { type } from '@/theme/typography';

// MVP.md §6.3: kullanıcı hangi verilere erişildiğini görmeli. Scope adları teknik,
// bu yüzden her biri bir cümleye eşleniyor; cümleler sözlüklerde.
const SCOPE_KEYS = [
  'settings.scopes.email',
  'settings.scopes.top',
  'settings.scopes.recent',
  'settings.scopes.library',
  'settings.scopes.publicPlaylist',
  'settings.scopes.privatePlaylist',
] as const satisfies readonly TxKey[];

const SPOTIFY_APPS_URL = 'https://www.spotify.com/account/apps/';

// Uygulamanın KENDİ sakladıkları. Spotify'ın hangi verilerine eriştiğimiz ayrı bir
// liste (SCOPE_KEYS) ve yukarıda gösteriliyor; ikisi farklı sorular.
const STORED_DATA_KEYS = [
  'settings.storedData.profile',
  'settings.storedData.playlists',
  'settings.storedData.feedback',
] as const satisfies readonly TxKey[];

// Tarih biçimi `useLabels().dayMonthYear`de: ay adı ve sıra dile bağlı
// ("2 Ağustos 2026" / "August 2, 2026") ve `Intl` Hermes'te güvenilmez.

const THEME_OPTIONS = [
  { mode: 'system', labelKey: 'theme.system' },
  { mode: 'light', labelKey: 'theme.light' },
  { mode: 'dark', labelKey: 'theme.dark' },
] as const satisfies readonly { mode: ThemeMode; labelKey: TxKey }[];

const LOCALE_OPTIONS = [
  { mode: 'system', labelKey: 'locale.system' },
  { mode: 'tr', labelKey: 'locale.tr' },
  { mode: 'en', labelKey: 'locale.en' },
] as const satisfies readonly { mode: LocaleMode; labelKey: TxKey }[];

// Ontology etiketlerinin (`packages/domain-data/music_ontology.v2.json`) görünen
// adları sözlüklerde (`tags.*`); çeviriyi `useLabels().tag()` yapıyor ve listede
// olmayan bir etiket ham hâlinin okunur biçimine düşüyor, yani ontology
// büyüdüğünde ekran boş kalmıyor. Eskiden burada 45 satırlık bir `TAG_LABELS`
// haritası vardı; çeviriler tek yerde toplandı.


/**
 * Segmentli seçici. İki kullanıcısı var (tema ve dil) ve ikisi de aynı görünüp
 * aynı davranmak zorunda; ortak bileşen bunu bir sözleşme yapıyor.
 */
function SegmentPicker<M extends string>({
  options,
  value,
  onChange,
}: {
  options: readonly { mode: M; labelKey: TxKey }[];
  value: M;
  onChange: (mode: M) => void;
}) {
  const { palette } = useTheme();
  const { t } = useT();

  return (
    <View style={styles.segments}>
      {options.map((option) => {
        const active = value === option.mode;
        return (
          <Pressable
            key={option.mode}
            accessibilityRole="button"
            accessibilityState={{ selected: active }}
            onPress={() => onChange(option.mode)}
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
            <Text style={[type.small, { color: active ? palette.text : palette.textMuted }]}>
              {t(option.labelKey)}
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
  const { t, mode: localeMode, setMode: setLocaleMode } = useT();
  const { mode: themeMode, setMode: setThemeMode } = useTheme();
  const labels = useLabels();
  const signOut = useAuth((s) => s.signOut);
  const userId = useAuth((s) => s.session?.user?.id ?? null);
  const email = useAuth((s) => s.session?.user?.email ?? null);
  const memberSince = useAuth((s) => s.session?.user?.created_at ?? null);
  const memberSinceLabel = memberSince === null ? null : labels.dayMonthYear(memberSince);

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

  // Son senkron bir AN, yani cihazın yerel saatiyle okunuyor (kredi yenileme
  // tarihinin tersine, o bir takvim günü); ayrımı `lib/format.ts` taşıyor.
  const lastSync = overview.data?.last_synced_at ?? null;
  const lastSyncLabel = lastSync === null ? null : labels.dateTime(lastSync);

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
        accessibilityLabel={t('a11y.back')}
        onPress={() => goBackOr(router)}
        style={styles.iconButton}
      >
        <Icon name="back" color={palette.text} />
      </Pressable>
      <Overline>{t('settings.title')}</Overline>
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
            {/* Göstergenin yanına NE yüklendiği: tek başına dönen bir daire ekran
                okuyucuya donmuş bir sayfa gibi geliyor. */}
            <Text style={[type.small, { color: palette.textMuted }]}>{t('settings.loading')}</Text>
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

        <Text style={[type.sectionTitle, { color: palette.text }]}>{t('settings.account')}</Text>
        {/* Kimlik Supabase oturumundan geliyor; bunun için ayrı bir uç açmak
            gereksiz bir ağ turu olurdu. */}
        <Text style={[type.body, { color: palette.text }]}>
          {email ?? t('settings.emailUnknown')}
        </Text>
        {memberSinceLabel !== null && (
          <Text style={[type.small, { color: palette.textMuted }]}>
            {t('settings.memberSince', { date: memberSinceLabel })}
          </Text>
        )}

        <View style={[styles.divider, { backgroundColor: palette.border }]} />

        <Text style={[type.sectionTitle, { color: palette.text }]}>{t('settings.spotify')}</Text>

        {!configured ? (
          <Text style={[type.body, { color: palette.textMuted }]}>
            {t('settings.notConfigured')}
          </Text>
        ) : connected ? (
          <>
            <Text style={[type.body, { color: palette.success }]}>
              {t('settings.connectedAs', {
                user: status.data?.provider_user_id ?? t('common.unknown'),
              })}
            </Text>
            <Text style={[type.small, { color: palette.textMuted }]}>
              {t('settings.revokeHint')}
            </Text>
            <Pressable
              accessibilityRole="link"
              onPress={() => void Linking.openURL(SPOTIFY_APPS_URL)}
            >
              <Text style={[type.small, { color: palette.text }]}>
                {t('settings.openSpotifySettings')}
              </Text>
            </Pressable>

            <View style={[styles.divider, { backgroundColor: palette.border }]} />

            {/* Bölüm başlığı (serif), alt başlık DEĞİL: `Spotify`/`hesap`/`görünüm`
                ile aynı seviyede ve kendi alt başlıklarını (`en çok dinlediğin…`)
                taşıyor. Önceden alt başlıklarla AYNI stildeydi, yani üç anlam
                katmanı iki stile sıkışıyordu (2026-08-29, cihazda fark edildi). */}
            <Text style={[type.sectionTitle, styles.section, { color: palette.text }]}>
              {t('settings.listeningData')}
            </Text>
            <Text style={[type.small, { color: palette.textMuted }]}>
              {lastSyncLabel === null
                ? t('settings.neverSynced')
                : t('settings.lastSync', { date: lastSyncLabel })}
            </Text>

            <Button
              variant="outline"
              label={t('settings.refresh')}
              loading={sync.isPending}
              onPress={() => sync.mutate()}
            />

            {sync.isError && (
              <Text style={[type.small, { color: palette.danger }]}>
                {t('settings.refreshFailed')}
              </Text>
            )}

            {overview.data && overview.data.top_artists.length > 0 && (
              <>
                <Text style={[type.bodyL, styles.subheading, { color: palette.text }]}>
                  {t('settings.topArtists')}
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
                  {t('settings.topTracks')}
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
                {t('settings.recentPlays', { count: overview.data.recently_played_count })}
              </Text>
            )}

            {overview.data && overview.data.enrichment.total > 0 && (
              <>
                <Text style={[type.bodyL, styles.subheading, { color: palette.text }]}>
                  {t('settings.tasteProfile')}
                </Text>
                {overview.data.taste_tags.length > 0 ? (
                  <Text style={[type.small, { color: palette.text }]}>
                    {overview.data.taste_tags
                      .map((tag) => labels.tag(tag.value))
                      .join(' · ')}
                  </Text>
                ) : (
                  <Text style={[type.small, { color: palette.textMuted }]}>
                    {t('settings.tasteProfilePending')}
                  </Text>
                )}
                <Text style={[type.small, { color: palette.textMuted }]}>
                  {t('settings.enrichment.base', {
                    enriched: overview.data.enrichment.enriched,
                    total: overview.data.enrichment.total,
                  }) +
                    (overview.data.enrichment.pending > 0
                      ? t('settings.enrichment.pending', {
                          count: overview.data.enrichment.pending,
                        })
                      : '') +
                    (overview.data.enrichment.failed > 0
                      ? t('settings.enrichment.failed', {
                          count: overview.data.enrichment.failed,
                        })
                      : '') +
                    '.'}
                </Text>
              </>
            )}

            <View style={[styles.divider, { backgroundColor: palette.border }]} />

            <Button
              variant="outline"
              label={t('settings.disconnect')}
              loading={disconnect.isPending}
              onPress={() => disconnect.mutate()}
            />
          </>
        ) : (
          <>
            <Text style={[type.small, { color: palette.textMuted }]}>
              {t('settings.connectIntro')}
            </Text>
            <View style={styles.scopes}>
              {SCOPE_KEYS.map((key) => (
                <Text key={key} style={[type.small, { color: palette.textMuted }]}>
                  {`• ${t(key)}`}
                </Text>
              ))}
            </View>
            <Button
              variant="spotify"
              label={t('settings.connect')}
              loading={connect.isPending}
              onPress={() => connect.mutate()}
            />
          </>
        )}

        {connect.isError && !(connect.error instanceof SpotifyCancelledError) && (
          <Text style={[type.small, { color: palette.danger }]}>
            {t('settings.connectFailed')}
          </Text>
        )}
        {disconnect.isError && (
          <Text style={[type.small, { color: palette.danger }]}>
            {t('settings.disconnectFailed')}
          </Text>
        )}

        <View style={[styles.divider, { backgroundColor: palette.border }]} />

        <Text style={[type.sectionTitle, styles.section, { color: palette.text }]}>
          {t('settings.appearance')}
        </Text>
        <SegmentPicker options={THEME_OPTIONS} value={themeMode} onChange={setThemeMode} />

        <View style={[styles.divider, { backgroundColor: palette.border }]} />

        {/* Dil seçicisi temanınkiyle AYNI bileşen ve aynı yerde: ikisi de
            "görünüm/dil" sorusuna cevap veriyor ve kullanıcı ikisini aynı
            refleksle arıyor. */}
        <Text style={[type.sectionTitle, styles.section, { color: palette.text }]}>
          {t('settings.language')}
        </Text>
        <SegmentPicker options={LOCALE_OPTIONS} value={localeMode} onChange={setLocaleMode} />

        <View style={[styles.divider, { backgroundColor: palette.border }]} />

        <Text style={[type.sectionTitle, styles.section, { color: palette.text }]}>
          {t('settings.privacy')}
        </Text>
        {/* Spotify izin listesi yukarıda zaten var; burada UYGULAMANIN kendi
            sakladığı şey anlatılıyor, tekrar değil. */}
        <View style={styles.scopes}>
          {STORED_DATA_KEYS.map((key) => (
            <Text key={key} style={[type.small, { color: palette.textMuted }]}>
              {`• ${t(key)}`}
            </Text>
          ))}
        </View>
        <DeleteAccountSection />

        <View style={[styles.divider, { backgroundColor: palette.border }]} />

        <Button
          variant="outline"
          label={leave.isPending ? t('settings.signingOut') : t('settings.signOut')}
          disabled={leave.isPending}
          onPress={() => leave.mutate()}
        />
        {leave.isError && (
          <Text style={[type.small, { color: palette.danger }]}>
            {t('settings.signOutFailed')}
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
