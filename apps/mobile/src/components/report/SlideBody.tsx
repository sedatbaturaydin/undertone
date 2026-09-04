/**
 * Bir slaytın içeriği (spec 2026-08-30-rapor-slayt §3).
 *
 * Dört biçim tek dosyada: dördü de aynı kartın içine giriyor, aynı tipografik
 * ölçeği paylaşıyor ve birlikte değişiyorlar. Ayrı dosyalara bölmek, birlikte
 * bakılması gereken dört şeyi dört yere dağıtırdı.
 */

import { Image, StyleSheet, Text, View } from 'react-native';

import { Overline } from '@/components/ui/Overline';
import { swatchIndexFor } from '@/lib/format';
import { useT } from '@/lib/i18n';
import type { Slide } from '@/lib/report-slides';
import { useTheme } from '@/theme/ThemeProvider';
import { SWATCH_COUNT, radius, space } from '@/theme/tokens';
import { type } from '@/theme/typography';

const AVATAR_SIZE = 44;

export function SlideBody({ slide }: { slide: Slide }) {
  const { palette } = useTheme();
  const { t } = useT();

  if (slide.kind === 'phrases') {
    // Türkçe'de cümleyi kapatan ek; İngilizce'de boş (bkz. `report.phrasesSuffix`).
    const suffix = t('report.phrasesSuffix');
    return (
      <View style={styles.phrases}>
        {/* Cümleyi kuran iki parça gövde ölçeğinde: okunması istenen şey
            ifadeler, onları saran Türkçe kabuk değil. */}
        <Text style={[type.body, { color: palette.textMuted }]}>{t('report.phrasesPrefix')}</Text>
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
            tahmin etmek zorunda kalırdık.

            İngilizce'de ek YOK ve satır hiç çizilmiyor: cümle "this stretch
            was ..." ile zaten tamam, boş bir satır orada bir boşluk bırakırdı. */}
        {suffix.length > 0 && (
          <Text style={[type.body, { color: palette.textMuted }]}>{suffix}</Text>
        )}
      </View>
    );
  }

  if (slide.kind === 'tags') {
    return (
      <View style={styles.section}>
        <Overline>{t(`report.tagTitle.${slide.key}`)}</Overline>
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

  if (slide.kind === 'summary') {
    return (
      <View style={styles.summary}>
        {slide.name ? (
          <Text style={[type.display, { color: palette.text }]}>{slide.name}</Text>
        ) : null}

        {/* Kutular DOLU YÜZEY değil ince KENARLIK: kart zaten bir yüzey ve
            içine ikinci bir yüzey koymak koyu temada iç içe katman sorunu
            çıkarıyor (iç içe düğme bulgusu, 2026-08-29). Kenarlık iki temada
            da tek katman bırakıyor. */}
        {slide.genres.length ? (
          <View style={[styles.box, { borderColor: palette.border }]}>
            <Overline>{t('report.sections.genres')}</Overline>
            {slide.genres.map((tag) => (
              <Text key={tag.value} style={[type.body, { color: palette.text }]}>
                {tag.value}
              </Text>
            ))}
          </View>
        ) : null}

        {slide.moods.length ? (
          <View style={[styles.box, { borderColor: palette.border }]}>
            <Overline>{t('report.sections.moods')}</Overline>
            {slide.moods.map((tag) => (
              <Text key={tag.value} style={[type.body, { color: palette.text }]}>
                {tag.value}
              </Text>
            ))}
          </View>
        ) : null}

        <View style={styles.summaryRow}>
          {slide.artist ? (
            <View style={[styles.box, styles.grow, { borderColor: palette.border }]}>
              <Overline>{t('report.sections.artist')}</Overline>
              <View style={styles.artistRow}>
                {slide.artist.image_url ? (
                  <Image source={{ uri: slide.artist.image_url }} style={styles.smallAvatar} />
                ) : (
                  // Kapak yoksa SANATÇI KARESİ: renk bu uygulamada kimlik
                  // anlatıyor, o yüzden yer tutucu da sanatçı adından türüyor ve
                  // uygulamanın her yerinde aynı çıkıyor (`DESIGN.md` §2).
                  <View
                    style={[
                      styles.smallAvatar,
                      {
                        backgroundColor:
                          palette.swatch[swatchIndexFor(slide.artist.name, SWATCH_COUNT)],
                      },
                    ]}
                  />
                )}
                <Text style={[type.body, styles.grow, { color: palette.text }]}>
                  {slide.artist.name}
                </Text>
              </View>
            </View>
          ) : null}

          {slide.track ? (
            <View style={[styles.box, styles.grow, { borderColor: palette.border }]}>
              <Overline>{t('report.sections.track')}</Overline>
              <Text style={[type.body, { color: palette.text }]}>{slide.track.name}</Text>
              {slide.track.artist_name ? (
                <Text style={[type.small, { color: palette.textMuted }]}>
                  {slide.track.artist_name}
                </Text>
              ) : null}
            </View>
          ) : null}
        </View>
      </View>
    );
  }

  if (slide.kind === 'artists') {
    return (
      <View style={styles.section}>
        <Overline>{t('report.sections.topArtists')}</Overline>
        <View style={styles.rows}>
          {slide.artists.map((artist) => (
            <View key={`${artist.rank}-${artist.name}`} style={styles.artistRow}>
              {artist.image_url ? (
                <Image source={{ uri: artist.image_url }} style={styles.avatar} />
              ) : (
                <View
                  style={[
                    styles.avatar,
                    { backgroundColor: palette.swatch[swatchIndexFor(artist.name, SWATCH_COUNT)] },
                  ]}
                />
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
      <Overline>{t('report.sections.topTracks')}</Overline>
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
  summary: { gap: space.md },
  summaryRow: { flexDirection: 'row', gap: space.md },
  box: { borderWidth: 1, borderRadius: radius.md, padding: space.md, gap: space.xs },
  // KARE, daire değil: renkli kare bu uygulamada sanatçı kimliği (`DESIGN.md`
  // §2) ve parça satırı da aynı dili kullanıyor. Daire onu genel bir "profil
  // fotoğrafı" yapıyordu.
  smallAvatar: { width: 28, height: 28, borderRadius: radius.xs },
  section: { gap: space.lg },
  rows: { gap: space.md },
  artistRow: { flexDirection: 'row', alignItems: 'center', gap: space.md },
  trackRow: { flexDirection: 'row', alignItems: 'flex-start', gap: space.md },
  rank: { minWidth: 16 },
  grow: { flex: 1 },
  avatar: { width: AVATAR_SIZE, height: AVATAR_SIZE, borderRadius: radius.xs },
});
