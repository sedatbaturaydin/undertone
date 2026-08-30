/**
 * Bir slaytın içeriği (spec 2026-08-30-rapor-slayt §3).
 *
 * Dört biçim tek dosyada: dördü de aynı kartın içine giriyor, aynı tipografik
 * ölçeği paylaşıyor ve birlikte değişiyorlar. Ayrı dosyalara bölmek, birlikte
 * bakılması gereken dört şeyi dört yere dağıtırdı.
 */

import { Image, StyleSheet, Text, View } from 'react-native';

import { Overline } from '@/components/ui/Overline';
import type { Slide } from '@/lib/report-slides';
import { useTheme } from '@/theme/ThemeProvider';
import { radius, space } from '@/theme/tokens';
import { type } from '@/theme/typography';

const AVATAR_SIZE = 44;

export function SlideBody({ slide }: { slide: Slide }) {
  const { palette } = useTheme();

  if (slide.kind === 'phrases') {
    return (
      <View style={styles.phrases}>
        {/* Cümleyi kuran iki parça gövde ölçeğinde: okunması istenen şey
            ifadeler, onları saran Türkçe kabuk değil. */}
        <Text style={[type.body, { color: palette.textMuted }]}>bu dönem</Text>
        <View style={styles.phraseList}>
          {slide.phrases.map((phrase) => (
            <Text key={phrase.text} style={[type.display, { color: palette.text }]}>
              {phrase.text}
            </Text>
          ))}
        </View>
        {/* Ek ASILI duruyor, son ifadeye yapışmıyor: yapıştırmak İngilizce
            sözcüğe Türkçe ünlü uyumu uygulamak olurdu (haze'ydi / nights'tı) ve
            kural son SESE bakıyor -- her turda yeni bir sözcüğün telaffuzunu
            tahmin etmek zorunda kalırdık. */}
        <Text style={[type.body, { color: palette.textMuted }]}>&apos;di</Text>
      </View>
    );
  }

  if (slide.kind === 'tags') {
    return (
      <View style={styles.section}>
        <Overline>{slide.title}</Overline>
        <View style={styles.rows}>
          {/* Sayı YOK (2026-08-30 kullanıcı kararı). Sıra zaten çoktan aza ve
              "bu dönemde çok" başlığı onun ne demek olduğunu söylüyor; çıplak
              bir "5 sanatçı" ise neyin içinde 5 olduğunu söylemiyordu.

              Sorulan şey "kaç saat geçirdiği"ydi ve o YAZILAMAZ: `top_artists`
              yalnızca SIRA taşıyor (çalma sayısı yok, `played_at` yok) ve
              `recently_played` 50 kayıtla sınırlı -- ölçümde 22 saati
              kapsıyordu, raporun penceresi ise dört hafta. Süre yazmak, o
              dilimi 28 güne çarpmak yani uydurmak olurdu.

              `artist_count` veride DURUYOR: sıralamayı o kuruyor ve LLM
              istemine giriyor. Ekran onu göstermiyor, o kadar. */}
          {slide.tags.map((tag) => (
            <Text key={tag.value} style={[type.bodyL, { color: palette.text }]}>
              {tag.value}
            </Text>
          ))}
        </View>
      </View>
    );
  }

  if (slide.kind === 'artists') {
    return (
      <View style={styles.section}>
        <Overline>İlk beş sanatçı</Overline>
        <View style={styles.rows}>
          {slide.artists.map((artist) => (
            <View key={`${artist.rank}-${artist.name}`} style={styles.artistRow}>
              {artist.image_url ? (
                <Image source={{ uri: artist.image_url }} style={styles.avatar} />
              ) : (
                <View style={[styles.avatar, { backgroundColor: palette.chipBg[0] }]} />
              )}
              <Text style={[type.bodyL, styles.grow, { color: palette.text }]}>{artist.name}</Text>
              <Text style={[type.small, { color: palette.textFaint }]}>{artist.rank}</Text>
            </View>
          ))}
        </View>
      </View>
    );
  }

  return (
    <View style={styles.section}>
      <Overline>İlk beş şarkı</Overline>
      <View style={styles.rows}>
        {slide.tracks.map((track) => (
          <View key={`${track.rank}-${track.name}`} style={styles.trackRow}>
            <Text style={[type.small, styles.rank, { color: palette.textFaint }]}>
              {track.rank}
            </Text>
            <View style={styles.grow}>
              <Text style={[type.bodyL, { color: palette.text }]}>{track.name}</Text>
              {track.artist_name ? (
                <Text style={[type.small, { color: palette.textMuted }]}>{track.artist_name}</Text>
              ) : null}
            </View>
          </View>
        ))}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  phrases: { gap: space.md },
  phraseList: { gap: space.xs },
  section: { gap: space.lg },
  rows: { gap: space.md },
  artistRow: { flexDirection: 'row', alignItems: 'center', gap: space.md },
  trackRow: { flexDirection: 'row', alignItems: 'flex-start', gap: space.md },
  rank: { minWidth: 16 },
  grow: { flex: 1 },
  avatar: { width: AVATAR_SIZE, height: AVATAR_SIZE, borderRadius: radius.pill },
});
