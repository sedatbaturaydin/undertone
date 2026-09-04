/**
 * Playlist ekranı (spec: arayuz-yenileme §4.3).
 *
 * Export başarılı olduğunda `ExportSuccess` tam ekran render edilir (§4.4) ve
 * "yeniden üret" aynı prompt'la yeni bir üretim başlattığı için `GeneratingScreen`
 * burada da görünür (§4.2). İkisi de ayrı route değil: durum bu ekranın
 * mutation'larında yaşıyor.
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';

import { ExportSuccess } from '@/components/ExportSuccess';
import { ReasonSheet } from '@/components/ReasonSheet';
import { RegenerateSheet } from '@/components/RegenerateSheet';
import { TrackFeedbackSheet } from '@/components/TrackFeedbackSheet';
import { GeneratingScreen } from '@/components/GeneratingScreen';
import { useGradientOrigin } from '@/components/Gradient';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Icon } from '@/components/ui/Icon';
import { TrackRow } from '@/components/ui/TrackRow';
import { api, ApiError, insufficientCredits } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { PLAYLIST_REASONS, REASON_LABEL } from '@/lib/feedback';
import { nextRefreshLabel, totalDuration } from '@/lib/format';
import { goBackOr } from '@/lib/navigation';
import { userKey } from '@/lib/query';
import type {
  FeedbackValue,
  Generation,
  ItemDownReason,
  PlaylistDownReason,
  PlaylistExportResult,
  PlaylistFeedback,
  PlaylistVerdict,
  RegenerateChoice,
  RetryVariant,
} from '@/lib/types';
import { useTheme } from '@/theme/ThemeProvider';
import { radius, space } from '@/theme/tokens';
import { type } from '@/theme/typography';

// archive.tsx'tekiyle aynı metin ve akış; route dosyaları arası import
// expo-router'da kirli bir desen olduğu için kopya bilinçli.
const DELETE_CONFIRM_MESSAGE =
  "Bu playlist uygulamadan silinecek. Spotify'a aktardıysan oradaki kopyası durur.";

function confirmDelete(onConfirm: () => void) {
  if (Platform.OS === 'web') {
    // RN Web'de Alert.alert butonları desteklemiyor; window.confirm tek seçenek.
    if (window.confirm(DELETE_CONFIRM_MESSAGE)) onConfirm();
    return;
  }
  Alert.alert('Playlist silinsin mi?', DELETE_CONFIRM_MESSAGE, [
    { text: 'Vazgeç', style: 'cancel' },
    { text: 'Sil', style: 'destructive', onPress: onConfirm },
  ]);
}

/**
 * Yeniden üretilmiş listenin rozeti. `retry_of`a DEĞİL `retry_variant`a bakıyor:
 * kaynak silinince `retry_of` null'a düşer ama liste hâlâ bir yeniden üretimdir
 * ve rozetin kaybolması kullanıcıya listeyi neden aldığını unutturur.
 */
const RETRY_BADGE: Record<RetryVariant, string> = {
  familiar: 'daha tanıdık olarak yeniden üretildi',
  discovery: 'daha keşif odaklı olarak yeniden üretildi',
  energetic: 'daha enerjik olarak yeniden üretildi',
  darker: 'daha karanlık olarak yeniden üretildi',
};

function exportErrorMessage(error: Error): string {
  if (error instanceof ApiError) {
    // 403 kalıcı bir erişim reddi (Spotify uç kısıtı); "tekrar dene" dememek kasıtlı.
    if (error.status === 403) return 'Spotify bu işleme izin vermiyor. Tekrar denemek işe yaramaz.';
    if (error.status === 409) return 'Spotify hesabını Ayarlar > Entegrasyonlar’dan bağla.';
    if (error.status === 422) return 'Bu playlist’teki hiçbir parça Spotify’da bulunamadı.';
    if (error.status === 502) return 'Spotify şu anda yanıt vermiyor, sonra tekrar dene.';
  }
  return 'Aktarma başarısız oldu.';
}

export default function ResultScreen() {
  useGradientOrigin('top');
  const { id } = useLocalSearchParams<{ id: string }>();
  const router = useRouter();
  const queryClient = useQueryClient();
  const { palette } = useTheme();
  const userId = useAuth((s) => s.session?.user?.id ?? null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [regenerateOpen, setRegenerateOpen] = useState(false);
  // Menüsü açık parçanın sırası; `null` = menü kapalı.
  const [sheetPosition, setSheetPosition] = useState<number | null>(null);
  // Playlist düzeyi sebep sayfası. Parça menüsündeki gibi bir "ikinci adım"
  // olamıyor: orada ortada açık bir sayfa var, burada satır içi iki ikon.
  const [playlistReasonOpen, setPlaylistReasonOpen] = useState(false);

  const { data, isLoading, isError, error } = useQuery({
    queryKey: userKey(userId, 'generation', id),
    queryFn: () => api.getGeneration(id),
    enabled: !!id,
  });

  const spotify = useQuery({
    queryKey: userKey(userId, 'spotify-status'),
    queryFn: api.spotifyStatus,
  });
  const overview = useQuery({
    queryKey: userKey(userId, 'listening-overview'),
    queryFn: api.listeningOverview,
    enabled: spotify.data?.connected === true,
  });

  const removeMutation = useMutation({
    mutationFn: () => api.deleteGeneration(id as string),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: userKey(userId, 'generations') });
      router.replace('/');
    },
  });

  const playlistId = data?.playlist?.id;

  // Ayrı sorgu anahtarı: üretim önbelleğinin içindeki iç içe playlist nesnesini
  // yamalamak yerine küçük ve düz bir nesne. Optimistik güncelleme böylece basit
  // kalıyor ve `Playlist` şeması geri bildirim taşımıyor (backend `position` ile
  // adresliyor).
  const feedbackKey = userKey(userId, 'playlist-feedback', playlistId ?? '');
  const feedback = useQuery({
    queryKey: feedbackKey,
    queryFn: () => api.getPlaylistFeedback(playlistId as string),
    enabled: !!playlistId,
  });

  /** Optimistik yazma: dokunuş anında işaret görünsün, ağ turu beklenmesin. */
  function optimistic(next: (previous: PlaylistFeedback | undefined) => PlaylistFeedback) {
    return async () => {
      await queryClient.cancelQueries({ queryKey: feedbackKey });
      const previous = queryClient.getQueryData<PlaylistFeedback>(feedbackKey);
      queryClient.setQueryData<PlaylistFeedback>(feedbackKey, next(previous));
      return { previous };
    };
  }

  // Hata olursa önceki durum geri konuyor: ekranda duran ama sunucuya ulaşmamış
  // bir işaret sessiz bir yalan olurdu.
  const rollback = (_e: unknown, _v: unknown, context: { previous?: PlaylistFeedback } | undefined) =>
    queryClient.setQueryData(feedbackKey, context?.previous);

  const playlistFeedback = useMutation({
    mutationFn: ({
      value,
      reason,
    }: {
      value: PlaylistVerdict | null;
      reason?: PlaylistDownReason | null;
    }) => api.setPlaylistFeedback(playlistId as string, value, reason),
    onMutate: ({ value, reason }) =>
      optimistic((previous) => ({
        playlist: value,
        // Sebep her yazmada sıfırlanıyor: `down` -> `up` geçişinde bayat sebep
        // kalmasın (sunucuda `reason_only_for_down` CHECK'i aynı şeyi yapıyor).
        playlist_reason: value === 'down' && reason ? reason : null,
        items: previous?.items ?? {},
        item_reasons: previous?.item_reasons ?? {},
      }))(),
    onError: rollback,
    onSuccess: (state) => queryClient.setQueryData(feedbackKey, state),
  });

  const trackFeedback = useMutation({
    mutationFn: ({
      position,
      value,
      reason,
    }: {
      position: number;
      value: FeedbackValue | null;
      reason?: ItemDownReason | null;
    }) => api.setTrackFeedback(playlistId as string, position, value, reason),
    onMutate: ({ position, value, reason }) =>
      optimistic((previous) => {
        const items = { ...(previous?.items ?? {}) };
        const itemReasons = { ...(previous?.item_reasons ?? {}) };
        if (value === null) delete items[String(position)];
        else items[String(position)] = value;
        // Sebep her yazmada sıfırlanıyor: `down` -> `up` geçişinde bayat sebep
        // kalmasın (sunucuda `reason_only_for_down` CHECK'i aynı şeyi yapıyor).
        delete itemReasons[String(position)];
        if (value === 'down' && reason) itemReasons[String(position)] = reason;
        return {
          playlist: previous?.playlist ?? null,
          playlist_reason: previous?.playlist_reason ?? null,
          items,
          item_reasons: itemReasons,
        };
      })(),
    onError: rollback,
    onSuccess: (state) => queryClient.setQueryData(feedbackKey, state),
  });
  const exportMutation = useMutation<PlaylistExportResult, Error>({
    mutationFn: () => api.exportPlaylistToSpotify(playlistId as string),
    onSuccess: () => {
      // Playlist artık provider_playlist_id taşıyor: düğme "güncelle"ye dönsün.
      void queryClient.invalidateQueries({ queryKey: userKey(userId, 'generation', id) });
    },
  });

  // "Yeniden üret" aynı prompt'u bir VARYANTLA yeniden koşar; eski liste arşivde
  // kalır. Bu ÜCRETLİ bir eylem (1 kredi) -- ana ekrandaki üretimle birebir aynı
  // akış, bu yüzden hata ve bakiye yönetimi de aynı olmalı (bkz. src/app/index.tsx).
  const regenerate = useMutation({
    mutationFn: (choice: RegenerateChoice) => api.retryGeneration(id as string, choice),
    onSuccess: (gen: Generation) => {
      void queryClient.invalidateQueries({ queryKey: userKey(userId, 'generations') });
      // Kredi düştü: ana ekranın bakiyesi bayat kalmasın -- kullanıcı geri
      // döndüğünde harcanmış bir krediyi hâlâ elinde sanmamalı.
      void queryClient.invalidateQueries({ queryKey: userKey(userId, 'credits') });
      // replace: geri tuşu az önce bakılan eski listeye dönmesin.
      router.replace(`/result/${gen.id}`);
    },
    onError: (error) => {
      // 402 SESSİZCE yutulursa kullanıcı "Üretiliyor" ekranını görüp hiçbir
      // açıklama olmadan aynı playlist'e geri düşüyordu. Bakiye önbellekten
      // geliyor (başka cihazdan harcanmış olabilir), gerçekle eşitlensin.
      if (insufficientCredits(error)) {
        void queryClient.invalidateQueries({ queryKey: userKey(userId, 'credits') });
      }
    },
  });
  const regenerateCreditsError = regenerate.isError ? insufficientCredits(regenerate.error) : null;

  if (regenerate.isPending) {
    const counted = overview.data
      ? overview.data.top_tracks.length + overview.data.recently_played_count
      : null;
    return <GeneratingScreen prompt={data?.prompt ?? ''} trackCount={counted} />;
  }

  if (isLoading) {
    return (
      <View style={[styles.center, { backgroundColor: palette.bg }]}>
        <ActivityIndicator color={palette.textMuted} />
        {/* Göstergenin yanına NE yüklendiği: tek başına dönen bir daire ekran
            okuyucuya donmuş bir sayfa gibi geliyor. */}
        <Text style={[type.small, styles.centered, { color: palette.textMuted }]}>
          playlist yükleniyor
        </Text>
      </View>
    );
  }

  if (isError || !data?.playlist) {
    return (
      <View style={[styles.center, { backgroundColor: palette.bg }]}>
        <Text style={[type.body, styles.centered, { color: palette.danger }]}>
          Playlist yüklenemedi. Bağlantını kontrol edip tekrar dene.
        </Text>
        {/* Teknik ayrıntı ayrı satırda ve sessiz: kullanıcıya sıradaki eylemi
            söyleyen cümle önce gelmeli, hata metni onu bastırmamalı. */}
        <Text style={[type.micro, styles.centered, { color: palette.textFaint }]}>
          {String(error ?? 'sebep bilinmiyor')}
        </Text>
      </View>
    );
  }

  const { playlist } = data;
  const sheetTrack = playlist.items.find((item) => item.position === sheetPosition) ?? null;
  const verdict = feedback.data?.playlist ?? null;
  const playlistReason = feedback.data?.playlist_reason ?? null;
  const exported = exportMutation.data;

  if (exported) {
    return (
      <ExportSuccess
        result={exported}
        playlistTitle={playlist.title}
        onBackToArchive={() => router.replace('/archive')}
      />
    );
  }

  const connected = spotify.data?.connected === true;
  const busy = exportMutation.isPending;
  const total = totalDuration(playlist.items);
  // Süre bilgisi yoksa (eski playlist'ler, duration_ms = null) ORTA PARÇA DÜŞER;
  // "0 dk" yazmak uydurma bir değer olurdu (spec §4.3).
  const meta = [`${playlist.items.length} şarkı`, total, 'isteğinden üretildi']
    .filter((part): part is string => part !== null)
    .join(' · ');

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
            <Icon name="back" color={palette.text} />
          </Pressable>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Playlist menüsü"
            accessibilityState={{ expanded: menuOpen }}
            onPress={() => setMenuOpen((open) => !open)}
            style={styles.iconButton}
          >
            <Icon name="more" color={palette.text} />
          </Pressable>
        </View>

        {menuOpen && (
          <Card style={styles.menu}>
            <Pressable
              accessibilityRole="button"
              disabled={removeMutation.isPending}
              onPress={() => {
                setMenuOpen(false);
                confirmDelete(() => removeMutation.mutate());
              }}
            >
              <Text style={[type.body, { color: palette.danger }]}>
                {removeMutation.isPending ? 'siliniyor…' : "playlist'i sil"}
              </Text>
            </Pressable>
          </Card>
        )}
        {removeMutation.isError && (
          <Text style={[type.small, { color: palette.danger }]}>Silinemedi, tekrar dene.</Text>
        )}

        {/* Başlık bloğu: başlık, meta ve rozetler BİRLİKTE. Eskiden hepsi
            container'ın tek `gap`iyle ayrılmış kardeşlerdi ve sayfa aynı ağırlıkta
            sekiz satır gibi okunuyordu (`DESIGN.md` §1, RİTİM 2). */}
        <View style={styles.headerBlock}>
          <Text style={[type.titleBold, { color: palette.text }]}>{playlist.title}</Text>
          <Text style={[type.small, { color: palette.textMuted }]}>{meta}</Text>

          {data.is_stub && <Badge label={"Taslak sonuç: gerçek öneri motoru Faz 5'te."} />}

          {data.retry_variant && <Badge tone="quiet" label={RETRY_BADGE[data.retry_variant]} />}
        </View>

        <View style={styles.actions}>
          <Button
            style={styles.action}
            variant="spotify"
            disabled={!connected || !playlistId}
            loading={busy}
            label={playlist.provider_playlist_id ? 'Spotify’da güncelle' : 'Spotify’a gönder'}
            onPress={() => exportMutation.mutate()}
          />
          <Button
            style={styles.action}
            variant="outline"
            label="yeniden üret"
            onPress={() => setRegenerateOpen(true)}
          />
        </View>

        <View style={styles.verdict}>
          <Text style={[type.small, { color: palette.textMuted }]}>bu liste nasıldı?</Text>
          {/* İkinci dokunuş `null` gönderiyor: toggle burada, çünkü seçili değeri
              bilen taraf bu. Sunucuda toggle olsaydı PUT idempotent olmazdı. */}
          {(['up', 'down'] as const).map((value) => (
            <Pressable
              key={value}
              accessibilityRole="button"
              accessibilityState={{ selected: verdict === value }}
              accessibilityLabel={value === 'up' ? 'Beğendim' : 'Beğenmedim'}
              hitSlop={8}
              onPress={() => {
                // Seçiliye dokunmak KALDIRIYOR; parça menüsündeki sözleşmenin
                // aynısı ve sebep sorulmuyor.
                if (verdict === value) {
                  playlistFeedback.mutate({ value: null });
                  return;
                }
                // Yalnızca `down` sebep soruyor (spec 2026-09-03 §6).
                if (value === 'down') {
                  setPlaylistReasonOpen(true);
                  return;
                }
                playlistFeedback.mutate({ value });
              }}
            >
              {/* Seçili hâl RENKLE ANLATILMIYOR: seçili düğmenin zemini doluyor
                  (ve kalp içi doluyor). Yalnızca ton farkı, rengi ayırt
                  edemeyen kullanıcı için sinyal değil; `accessibilityState`
                  ekran okuyucuya zaten söylüyor. */}
              <View
                style={[
                  styles.verdictButton,
                  verdict === value && {
                    backgroundColor: palette.chipBg,
                    borderColor: palette.borderStrong,
                  },
                ]}
              >
                <Icon
                  name={value === 'up' ? 'heart' : 'cross'}
                  size={19}
                  filled={verdict === value}
                  color={verdict === value ? palette.text : palette.textFaint}
                />
              </View>
            </Pressable>
          ))}
          {/* Seçilen sebep yalnızca GÖSTERİLİYOR (parça menüsüyle aynı karar).
              `textMuted`, `textFaint` değil: bilgi taşıyan metin — koyu temada
              `textFaint` AA'nın altında kalıyor. */}
          {verdict === 'down' && playlistReason && (
            <Text style={[type.micro, { color: palette.textMuted }]}>
              {REASON_LABEL[playlistReason]}
            </Text>
          )}
        </View>
        {playlistFeedback.isError && (
          <Text style={[type.micro, { color: palette.danger }]}>
            Geri bildirim kaydedilemedi, tekrar dene.
          </Text>
        )}
        {trackFeedback.isError && (
          <Text style={[type.micro, { color: palette.danger }]}>
            Parça geri bildirimi kaydedilemedi, tekrar dene.
          </Text>
        )}

        {!connected && (
          <Text style={[type.micro, { color: palette.textFaint }]}>
            {'Spotify’a aktarmak için hesabını Ayarlar > Entegrasyonlar’dan bağla.'}
          </Text>
        )}
        {exportMutation.isError && (
          <Text style={[type.small, { color: palette.danger }]}>
            {exportErrorMessage(exportMutation.error)}
          </Text>
        )}
        {regenerate.isError && (
          <Text style={[type.small, { color: palette.danger }]}>
            {regenerateCreditsError
              ? `Kredin bitti. ${nextRefreshLabel(regenerateCreditsError.next_refresh_at) ?? 'Yenileme tarihinde'} yenilenecek.`
              : `Yeniden üretilemedi: ${String(regenerate.error)}`}
          </Text>
        )}

        {playlist.provider_playlist_id === null ? (
          <Badge label={'Bu liste henüz Spotify’da yok'} />
        ) : (
          <Badge tone="quiet" label={'Spotify’da bir kopyası var'} />
        )}

        {/* İnce çizgi: yukarısı ekranın kontrolleri, aşağısı İÇERİK. Bölümler
            arası tek bir `gap` yerine gerçek bir ayırıcı, sayfanın ritmini
            kuran şey (`DESIGN.md` §1). */}
        <View style={[styles.divider, { backgroundColor: palette.border }]} />

        <View style={styles.list}>
          {playlist.items.map((item) => (
            <TrackRow
              key={item.position}
              trackName={item.track_name}
              artistName={item.artist_name}
              durationMs={item.duration_ms}
              albumImageUrl={item.album_image_url}
              feedback={feedback.data?.items[String(item.position)] ?? null}
              onMenu={() => setSheetPosition(item.position)}
            />
          ))}
        </View>
      </ScrollView>

      <RegenerateSheet
        visible={regenerateOpen}
        onClose={() => setRegenerateOpen(false)}
        onSelect={(choice) => {
          // Önce kapat: `regenerate.isPending` "Üretiliyor" ekranını açıyor ve
          // üstünde açık kalmış bir modal onu örterdi.
          setRegenerateOpen(false);
          regenerate.mutate(choice);
        }}
      />

      {playlistReasonOpen && (
        <ReasonSheet
          visible
          subject="bu liste"
          reasons={PLAYLIST_REASONS}
          onSelect={(reason) => {
            setPlaylistReasonOpen(false);
            playlistFeedback.mutate({ value: 'down', reason });
          }}
          // Vazgeçmek İŞARET DE YAZMIYOR: kullanıcı henüz `✕`e dokunmuş ama
          // sebep sayfasından çıkmayı seçti. "beğenmedim"i yazıp sebebi boş
          // bırakmanın yolu "sebep belirtmeden geç" satırı; ikisini aynı şeye
          // bağlamak o satırı anlamsız kılardı.
          onClose={() => setPlaylistReasonOpen(false)}
        />
      )}

      {sheetTrack && (
        <TrackFeedbackSheet
          visible
          trackName={sheetTrack.track_name}
          artistName={sheetTrack.artist_name}
          current={feedback.data?.items[String(sheetTrack.position)] ?? null}
          currentReason={feedback.data?.item_reasons[String(sheetTrack.position)] ?? null}
          onSelect={(value, reason) => {
            trackFeedback.mutate({ position: sheetTrack.position, value, reason });
            setSheetPosition(null);
          }}
          onClose={() => setSheetPosition(null)}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1 },
  center: {
    flex: 1,
    justifyContent: 'center',
    alignItems: 'center',
    padding: space.xl,
    gap: space.md,
  },
  centered: { textAlign: 'center' },
  container: {
    paddingHorizontal: space.xl,
    paddingTop: space.sm,
    paddingBottom: space.xxl,
    gap: space.md,
  },
  topRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  iconButton: { minWidth: 44, minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  menu: { padding: space.md, borderRadius: radius.md, alignSelf: 'flex-end' },
  headerBlock: { gap: space.sm, marginTop: space.sm },
  actions: { flexDirection: 'row', gap: space.md, marginTop: space.lg },
  action: { flex: 1 },
  divider: { height: 1, marginTop: space.xl },
  list: { marginTop: space.sm },
  verdict: { flexDirection: 'row', alignItems: 'center', gap: space.sm, marginTop: space.md },
  // 44pt kare: seçili hâlde zemini dolan bir düğme, satır içi bir glif değil.
  // 44, asgari dokunma hedefi (R-03); `hitSlop` web'de güvenilir değil.
  verdictButton: {
    width: 44,
    height: 44,
    borderRadius: radius.sm,
    borderWidth: 1,
    borderColor: 'transparent',
    alignItems: 'center',
    justifyContent: 'center',
  },
});
