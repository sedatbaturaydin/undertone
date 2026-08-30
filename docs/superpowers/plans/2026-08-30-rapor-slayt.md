# Rapor slayt biçimi ve paylaşılabilir kare — uygulama planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rapor ekranını yatay geçilen beş slayta çevirmek ve her slaytı tek dokunuşla 1080×1920 bir PNG olarak paylaşılabilir kılmak.

**Architecture:** Sabit 9:16 bir kart ekranın ortasında duruyor, kontroller (geri, noktalar, paylaş) kartın DIŞINDA kalan boşlukta. `captureRef` yalnızca kart görünümünü yakalıyor, yani kontroller çıktıya **yapı gereği** giremiyor. Hangi slaytların desteye gireceği saf bir fonksiyonda; ekran onu çiziyor.

**Tech Stack:** React Native 0.86 + Expo SDK 57, expo-router, `react-native-view-shot` (yakalama), `expo-sharing` (işletim sistemi paylaşım sayfası), `expo-linear-gradient` (zaten bağımlılıklarda).

**Spec:** `docs/superpowers/specs/2026-08-30-rapor-slayt-design.md`

## Global Constraints

- **İçerik DEĞİŞMİYOR.** Backend'e, `ReportFacts`'e, LLM istemine, `GET /listening/report`'a, `listening_reports` tablosuna hiç dokunulmuyor. Değişen her dosya `apps/mobile/src` altında.
- **"Gördüğün = paylaştığın".** Ekranda bakılan kart ile dışa aktarılan kare aynı bileşen; ikinci bir "paylaşım tasarımı" yok.
- **Kart 9:16**, çıktı **1080×1920**.
- **Kontroller kartın dışında** (geri, dönem başlığı, noktalar, paylaş düğmesi).
- **Otomatik ilerleme YOK** — geçiş yalnızca yatay kaydırma.
- **Kart kendi OPAK zeminini boyar**: koyu temada `surfaceElevated` yarı saydam, öylece yakalanırsa PNG'nin zemini delik çıkar. `Card`ın `sheet` yolu (`sheetBg`) + düşük opaklıkta `LinearGradient`.
- **Her kartın içinde imza**: `undertone · son dört hafta` (başlık kartın dışında kaldığı için dönem burada tekrarlanır).
- **`'di` asılı durur**, son ifadeye yapışmaz (İngilizce sözcüğe Türkçe ünlü uyumu uygulanamaz).
- **Web'de paylaş düğmesi gizlenir** (`Platform.OS === 'web'`).
- Arayüz sesi **küçük harf**; casing `lowerTr`/`upperTr` üzerinden, `textTransform` ile değil.
- **Ekran ve bileşen dosyalarında hex YOK**; bütün renkler `src/theme/tokens.ts`'ten.
- Mobilde test altyapısı yok (proje kararı): saf mantık `src/lib/` altına çıkar, doğrulama emülatörde elle.
- Paket sürümleri `npx expo install` ile alınır, elle sabitlenmez.

## Dosya yapısı

| Dosya | Sorumluluk |
|---|---|
| `apps/mobile/src/lib/report-slides.ts` | **Yeni.** Saf: `ListeningReport` → gösterilecek slayt listesi. Boş slaytı düşüren kural burada. |
| `apps/mobile/src/components/report/SlideCard.tsx` | **Yeni.** 9:16 kart kabuğu: opak zemin, gradyan, imza. İçeriği `children` olarak alır. |
| `apps/mobile/src/components/report/SlideBody.tsx` | **Yeni.** Bir `Slide`i çizen anahtar: ifadeler / etiket listesi / sanatçılar / şarkılar. |
| `apps/mobile/src/app/report.tsx` | Yeniden yazılıyor: kaydırmalı sayfa yerine deste, noktalar, paylaş. Veri çekme, 409 ve "veri yok" yolları AYNEN korunuyor. |
| `apps/mobile/package.json` | İki yeni bağımlılık. |

---

### Task 1: Bağımlılıklar ve saf deste fonksiyonu

Deste kurma kuralı ekrandan ayrı duruyor: hangi slaytların hayatta kaldığı bir çizim detayı değil, raporun anlamına ait bir karar.

**Files:**
- Modify: `apps/mobile/package.json` (`npx expo install` yazacak)
- Create: `apps/mobile/src/lib/report-slides.ts`

**Interfaces:**
- Consumes: `ListeningReport`, `ReportTag`, `ReportArtist`, `ReportTrack`, `ReportPhrase` (`src/lib/types.ts`)
- Produces:
  - `type Slide = { kind: 'phrases'; phrases: ReportPhrase[] } | { kind: 'tags'; key: 'genre' | 'mood'; title: string; tags: ReportTag[] } | { kind: 'artists'; artists: ReportArtist[] } | { kind: 'tracks'; tracks: ReportTrack[] }`
  - `buildSlides(report: ListeningReport | undefined): Slide[]`

- [ ] **Step 1: Bağımlılıkları kur**

```bash
cd apps/mobile && npx expo install react-native-view-shot expo-sharing
```

Beklenen: `package.json`a iki satır eklenir, sürümleri Expo seçer. **Elle sürüm yazma.**

- [ ] **Step 2: Saf fonksiyonu yaz**

`apps/mobile/src/lib/report-slides.ts`:

```typescript
/**
 * Raporun slayt destesi (spec 2026-08-30-rapor-slayt §4).
 *
 * Saf: React yok, tema yok, çizim yok. Buradaki tek karar HANGİ slaytların
 * desteye gireceği ve o bir çizim detayı değil — verisi olmayan bir slayt
 * "paylaşılabilir bir kare" değil, boş bir kare.
 *
 * Ekran dosyasında değil `src/lib/` altında: mobilde test altyapısı yok ama saf
 * mantık Faz 6'da test edilmeye hazır olmalı (`format.ts` ile aynı karar).
 */

import type {
  ListeningReport,
  ReportArtist,
  ReportPhrase,
  ReportTag,
  ReportTrack,
} from '@/lib/types';

export type Slide =
  | { kind: 'phrases'; phrases: ReportPhrase[] }
  | { kind: 'tags'; key: 'genre' | 'mood'; title: string; tags: ReportTag[] }
  | { kind: 'artists'; artists: ReportArtist[] }
  | { kind: 'tracks'; tracks: ReportTrack[] };

/**
 * Deste sırası spec §3'ün tablosu: ifadeler, türler, ruh hâli, sanatçılar,
 * şarkılar. Boş olan düşer — ifadesiz bir raporda deste dört slayt olur ve
 * noktalar da dörde iner.
 *
 * `has_data === false` ya da rapor henüz gelmemişse deste BOŞ: o durumu ekran
 * kendi cümlesiyle anlatıyor, boş bir slayt göstermiyor.
 */
export function buildSlides(report: ListeningReport | undefined): Slide[] {
  if (!report || !report.has_data) return [];
  const facts = report.facts;
  const slides: Slide[] = [];

  if (report.phrases.length) {
    slides.push({ kind: 'phrases', phrases: report.phrases });
  }
  if (facts.genre_tags.length) {
    slides.push({ kind: 'tags', key: 'genre', title: 'Bu dönemde çok', tags: facts.genre_tags });
  }
  if (facts.mood_tags.length) {
    slides.push({ kind: 'tags', key: 'mood', title: 'Ruh hâli', tags: facts.mood_tags });
  }
  if (facts.top_artists.length) {
    slides.push({ kind: 'artists', artists: facts.top_artists });
  }
  if (facts.top_tracks.length) {
    slides.push({ kind: 'tracks', tracks: facts.top_tracks });
  }
  return slides;
}
```

- [ ] **Step 3: Tip kontrolü**

Run: `cd apps/mobile && npx tsc --noEmit`
Beklenen: temiz çıktı (hata yok)

- [ ] **Step 4: Commit**

```bash
git add apps/mobile/package.json apps/mobile/pnpm-lock.yaml apps/mobile/src/lib/report-slides.ts
git commit -m "feat(rapor): slayt destesi saf fonksiyonu + yakalama/paylasim bagimliliklari"
```

> `pnpm-lock.yaml` deponun kökünde olabilir; `git status` ne değiştiyse onu ekle.

---

### Task 2: Slayt kartı — 9:16 kabuk

Kartın tek işi doğru ölçüde, **opak** ve uygulamanın diline benzeyen bir yüzey olmak. İçeriği bilmiyor.

**Files:**
- Create: `apps/mobile/src/components/report/SlideCard.tsx`

**Interfaces:**
- Consumes: `Card` (`@/components/ui/Card`), `Overline` (`@/components/ui/Overline`), `useTheme`, `space`/`radius` tokenları
- Produces: `<SlideCard width={number} height={number}>{children}</SlideCard>`; `SLIDE_ASPECT = 9 / 16`

- [ ] **Step 1: Kartı yaz**

`apps/mobile/src/components/report/SlideCard.tsx`:

```tsx
/**
 * Bir slaytın 9:16 kabuğu (spec 2026-08-30-rapor-slayt §2, §5).
 *
 * **Kendi OPAK zeminini boyuyor** ve bunun sebebi export: uygulamanın gradyanı
 * `_layout`ta, kartın DIŞINDA duruyor ve koyu temada `surfaceElevated` yarı
 * saydam (`Card`ın kendi belgesi söylüyor). Bu kart öylece yakalansaydı PNG'nin
 * zemini delik çıkardı ve Instagram'da arkasındaki her şey görünürdü. `sheet`
 * yolu (`sheetBg`) tam olarak "yarı saydam kartın düz zemin üstündeki bileşkesi"
 * diye tanımlı; doğru token o.
 *
 * Üstündeki düşük opaklıklı gradyan kozmetik değil: paylaşılan kare bağlamsız
 * gezecek ve düz bir dikdörtgen uygulamanın dilini taşımaz.
 *
 * İmza kartın İÇİNDE: ekranın üstündeki "son dört hafta" başlığı kartın dışında
 * kaldığı için export'a girmiyor, dönem bilgisi burada tekrarlanıyor.
 */

import { LinearGradient } from 'expo-linear-gradient';
import { StyleSheet, View } from 'react-native';

import { Overline } from '@/components/ui/Overline';
import { useTheme } from '@/theme/ThemeProvider';
import { radius, space } from '@/theme/tokens';

/** Story oranı. Ekran oranı DEĞİL — export bu ölçüde olmak zorunda. */
export const SLIDE_ASPECT = 9 / 16;

interface SlideCardProps {
  width: number;
  height: number;
  children: React.ReactNode;
}

export function SlideCard({ width, height, children }: SlideCardProps) {
  const { palette } = useTheme();

  return (
    <View
      style={[
        styles.card,
        { width, height, backgroundColor: palette.sheetBg, borderColor: palette.border },
      ]}
    >
      <LinearGradient
        colors={[palette.gradientA, palette.gradientB]}
        start={{ x: 0, y: 0 }}
        end={{ x: 1, y: 1 }}
        style={[StyleSheet.absoluteFill, styles.wash]}
      />
      <View style={styles.body}>{children}</View>
      <Overline>undertone · son dört hafta</Overline>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    borderWidth: 1,
    borderRadius: radius.lg,
    padding: space.xl,
    justifyContent: 'space-between',
    overflow: 'hidden',
  },
  // Gradyan zeminin ÜSTÜNDE ama içeriğin altında; düşük opaklık, çünkü bu bir
  // doku, bir renk alanı değil.
  wash: { opacity: 0.35, borderRadius: radius.lg },
  body: { flex: 1, justifyContent: 'center', gap: space.md },
});
```

- [ ] **Step 2: Tip kontrolü ve lint**

Run: `cd apps/mobile && npx tsc --noEmit && npx eslint src --max-warnings 0`
Beklenen: ikisi de temiz

- [ ] **Step 3: Commit**

```bash
git add apps/mobile/src/components/report
git commit -m "feat(rapor): 9:16 slayt karti -- opak zemin, gradyan, imza"
```

---

### Task 3: Slayt içerikleri

Dört çizim biçimi tek dosyada: hepsi aynı kartın içine giriyor ve birlikte değişiyorlar.

**Files:**
- Create: `apps/mobile/src/components/report/SlideBody.tsx`

**Interfaces:**
- Consumes: `Slide` (Task 1), `useTheme`, `type` (`@/theme/typography`), `Overline`
- Produces: `<SlideBody slide={Slide} />`

- [ ] **Step 1: İçerik bileşenini yaz**

`apps/mobile/src/components/report/SlideBody.tsx`:

```tsx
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
          {slide.tags.map((tag) => (
            <View key={tag.value} style={styles.row}>
              <Text style={[type.bodyL, styles.grow, { color: palette.text }]}>{tag.value}</Text>
              {/* Türkçede "5 sanatçı" tekil/çoğul eki almıyor. */}
              <Text style={[type.small, { color: palette.textMuted }]}>
                {`${tag.artist_count} sanatçı`}
              </Text>
            </View>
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
  row: { flexDirection: 'row', alignItems: 'baseline', gap: space.md },
  artistRow: { flexDirection: 'row', alignItems: 'center', gap: space.md },
  trackRow: { flexDirection: 'row', alignItems: 'flex-start', gap: space.md },
  rank: { minWidth: 16 },
  grow: { flex: 1 },
  avatar: { width: AVATAR_SIZE, height: AVATAR_SIZE, borderRadius: radius.pill },
});
```

- [ ] **Step 2: Tip kontrolü ve lint**

Run: `cd apps/mobile && npx tsc --noEmit && npx eslint src --max-warnings 0`
Beklenen: ikisi de temiz

- [ ] **Step 3: Commit**

```bash
git add apps/mobile/src/components/report/SlideBody.tsx
git commit -m "feat(rapor): slayt icerikleri -- 'bu donem ... di', etiketler, ilk besler"
```

---

### Task 4: Deste ekranı

`report.tsx` yeniden yazılıyor. Veri çekme, 409 ve "veri yok" yolları **aynen** korunuyor; değişen yalnızca dolu raporun çizimi.

**Files:**
- Modify: `apps/mobile/src/app/report.tsx` (tamamı)

**Interfaces:**
- Consumes: `buildSlides`, `Slide` (Task 1); `SlideCard`, `SLIDE_ASPECT` (Task 2); `SlideBody` (Task 3)
- Produces: `/report` rotası — beş slayt, noktalar, paylaş düğmesi

- [ ] **Step 1: Ekranı yaz**

`apps/mobile/src/app/report.tsx` (tamamını değiştir):

```tsx
/**
 * Aylık dinleme raporu — slayt destesi (spec 2026-08-30-rapor-slayt).
 *
 * **"Gördüğün = paylaştığın".** Kart 9:16, kontroller kartın DIŞINDA: geri ve
 * dönem başlığı üstte, noktalar ve paylaş altta. `captureRef` yalnızca kart
 * görünümünü alıyor, yani paylaş düğmesinin kendi görüntüsüne sızması diye bir
 * hata sınıfı yok -- kırpma ayarıyla değil, bileşen ağacının şekliyle.
 *
 * Otomatik ilerleme YOK: story'lerde var ama bu okunacak bir rapor ve sekiz
 * satırlık bir listeyi sayaçla yarıştırmak kullanıcıyı okumadan koparır.
 */

import { useQuery } from '@tanstack/react-query';
import * as Sharing from 'expo-sharing';
import { Redirect, useRouter } from 'expo-router';
import { useRef, useState } from 'react';
import {
  ActivityIndicator,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from 'react-native';
import type { NativeScrollEvent, NativeSyntheticEvent } from 'react-native';
import { captureRef } from 'react-native-view-shot';

import { useGradientOrigin } from '@/components/Gradient';
import { SLIDE_ASPECT, SlideCard } from '@/components/report/SlideCard';
import { SlideBody } from '@/components/report/SlideBody';
import { Card } from '@/components/ui/Card';
import { Overline } from '@/components/ui/Overline';
import { api, ApiError } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { goBackOr } from '@/lib/navigation';
import { userKey } from '@/lib/query';
import { buildSlides } from '@/lib/report-slides';
import { useTheme } from '@/theme/ThemeProvider';
import { radius, space } from '@/theme/tokens';
import { type } from '@/theme/typography';

/** Story çıktısı; cihaz yoğunluğundan bağımsız sabit ölçü. */
const EXPORT_WIDTH = 1080;
const EXPORT_HEIGHT = 1920;

/** Kontrollerin (üst başlık + noktalar + paylaş) ihtiyaç duyduğu dikey pay. */
const CHROME_HEIGHT = 210;

export default function ReportScreen() {
  useGradientOrigin('top');
  const session = useAuth((s) => s.session);
  const userId = session?.user?.id ?? null;
  const router = useRouter();
  const { palette } = useTheme();
  const { width: screenWidth, height: screenHeight } = useWindowDimensions();
  const [index, setIndex] = useState(0);
  const [shareError, setShareError] = useState<string | null>(null);
  const cardRefs = useRef<Array<View | null>>([]);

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
  const slides = buildSlides(report.data);

  // Kart iki kısıtı birden karşılıyor: 9:16 VE kontrollere yer bırakmak. Sadece
  // ekran genişliğini almak, uzun ekranlarda kontrolleri kartın altında eziyordu
  // (spec §2'nin "gördüğün = paylaştığın" sözü ancak kart tam 9:16 kalırsa
  // tutuyor, yani sığdırma yüksekliği DEĞİL genişliği kısar).
  const cardWidth = Math.min(
    screenWidth - space.lg * 2,
    (screenHeight - CHROME_HEIGHT) * SLIDE_ASPECT,
  );
  const cardHeight = cardWidth / SLIDE_ASPECT;

  const onScrollEnd = (event: NativeSyntheticEvent<NativeScrollEvent>) => {
    setIndex(Math.round(event.nativeEvent.contentOffset.x / screenWidth));
  };

  const share = async () => {
    const target = cardRefs.current[index];
    if (!target) return;
    try {
      const uri = await captureRef(target, {
        format: 'png',
        quality: 1,
        width: EXPORT_WIDTH,
        height: EXPORT_HEIGHT,
        result: 'tmpfile',
      });
      if (!(await Sharing.isAvailableAsync())) {
        setShareError('bu cihazda paylaşım açık değil.');
        return;
      }
      setShareError(null);
      await Sharing.shareAsync(uri, {
        mimeType: 'image/png',
        dialogTitle: 'raporu paylaş',
        UTI: 'public.png',
      });
    } catch {
      // Paylaşım bir kalite katmanı: başarısız olması ekranı bozmamalı.
      setShareError('kare üretilemedi, tekrar dene.');
    }
  };

  return (
    <View style={styles.root}>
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
        <Card style={styles.message}>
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
        <Text style={[type.body, styles.message, { color: palette.danger }]}>
          rapor alınamadı, sonra tekrar dene.
        </Text>
      )}

      {report.data?.has_data === false && (
        <Text style={[type.body, styles.message, { color: palette.textMuted }]}>
          henüz yeterli dinleme verisi yok. birkaç gün dinledikten sonra buraya dön.
        </Text>
      )}

      {slides.length > 0 && (
        <>
          <ScrollView
            horizontal
            pagingEnabled
            showsHorizontalScrollIndicator={false}
            onMomentumScrollEnd={onScrollEnd}
            style={styles.deck}
          >
            {slides.map((slide, i) => (
              <View key={slide.kind + ('key' in slide ? slide.key : '')}
                    style={[styles.page, { width: screenWidth }]}>
                <View
                  ref={(node) => {
                    cardRefs.current[i] = node;
                  }}
                  collapsable={false}
                >
                  <SlideCard width={cardWidth} height={cardHeight}>
                    <SlideBody slide={slide} />
                  </SlideCard>
                </View>
              </View>
            ))}
          </ScrollView>

          <View style={styles.dots}>
            {slides.map((slide, i) => (
              <View
                key={slide.kind + ('key' in slide ? slide.key : '')}
                style={[
                  styles.dot,
                  { backgroundColor: i === index ? palette.text : palette.textFaint },
                ]}
              />
            ))}
          </View>

          {/* Web'de gizli: react-native-view-shot'ın web desteği kısıtlı ve
              çalışmayan bir düğme göstermektense hiç göstermemek doğru. */}
          {Platform.OS !== 'web' && (
            <Pressable accessibilityRole="button" onPress={share} style={styles.shareButton}>
              <Text style={[type.body, { color: palette.text }]}>paylaş</Text>
            </Pressable>
          )}

          {shareError !== null && (
            <Text style={[type.small, { color: palette.danger }]}>{shareError}</Text>
          )}
        </>
      )}
    </View>
  );
}

const DOT_SIZE = 6;

const styles = StyleSheet.create({
  root: { flex: 1, paddingTop: space.sm, gap: space.md },
  topRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: space.xl,
  },
  iconButton: { minWidth: 40, minHeight: 40, justifyContent: 'center' },
  icon: { fontSize: 22, lineHeight: 26 },
  message: { marginHorizontal: space.xl, padding: space.lg, gap: space.md },
  linkButton: { paddingVertical: space.xs },
  deck: { flexGrow: 0 },
  page: { alignItems: 'center', justifyContent: 'center' },
  dots: { flexDirection: 'row', justifyContent: 'center', gap: space.sm },
  dot: { width: DOT_SIZE, height: DOT_SIZE, borderRadius: radius.pill },
  shareButton: { alignSelf: 'center', paddingHorizontal: space.xl, paddingVertical: space.sm },
});
```

- [ ] **Step 2: Tip kontrolü ve lint**

Run: `cd apps/mobile && npx tsc --noEmit && npx eslint src --max-warnings 0`
Beklenen: ikisi de temiz

- [ ] **Step 3: Commit**

```bash
git add apps/mobile/src/app/report.tsx
git commit -m "feat(rapor): ekran slayt destesine cevrildi + paylas"
```

---

### Task 5: Emülatörde doğrulama

Mobilde test yok; bu görev doğrulamanın kendisi ve **atlanamaz**. Spec §7'nin listesi burada koşuluyor.

**Files:** yok (doğrulama turu; bulgu çıkarsa düzeltme ilgili dosyaya)

- [ ] **Step 1: APK'yı YENİDEN DERLE**

`react-native-view-shot` ve `expo-sharing` **native modüller**. Emülatördeki
dev-client APK'sı onlar yokken derlendi; JS'i Metro'dan alıyor ama native tarafı
APK'nın içinde ve orada yoklar. Yeniden derlemeden `captureRef` çalışma anında
patlar — ve hata "paylaş çalışmıyor" diye görünür, sebebi görünmez.

```bash
export JAVA_HOME="/c/Program Files/Microsoft/jdk-17.0.20.101-hotspot"
export ANDROID_HOME="$LOCALAPPDATA/Android/Sdk"
cd apps/mobile/android && ./gradlew --stop && ./gradlew assembleDebug
```

İki derleme aynı anda koşarsa RN codegen `renameSync` ENOENT ile patlıyor;
`--stop` bu yüzden. İlk derleme uzun sürebilir, sonrakiler ~1 dk.

- [ ] **Step 2: Ortamı ayağa kaldır**

```bash
# emülatör
"$LOCALAPPDATA/Android/Sdk/emulator/emulator.exe" -avd undertone &
# API
cd apps/api && .venv/Scripts/python.exe -m uvicorn app.main:app --port 8000 &
# Metro
cd apps/mobile && npx expo start --dev-client --port 8081 &
# yeni APK'yı kur, portları yönlendir, uygulamayı aç
export PATH="$PATH:$LOCALAPPDATA/Android/Sdk/platform-tools"
adb install -r android/app/build/outputs/apk/debug/app-debug.apk
adb reverse tcp:8000 tcp:8000 && adb reverse tcp:8081 tcp:8081
adb shell am start -n com.sedatbaturaydin.undertone/.MainActivity
```

- [ ] **Step 3: Beş slaytı geç ve bak**

Ana ekranda `◷` ikonuna dokun, sonra yatay kaydır. Her slayttan sonra:

```bash
adb exec-out screencap -p > slayt-N.png
```

Kontrol: beş slayt geçiliyor; noktalar doğru slaytı gösteriyor; `bu dönem` /
ifadeler / `'di` üç ayrı satır; sekiz etiket satırı **kartın içine sığıyor**
(taşıyorsa satır sayısını 6'ya düşür — yazıyı KÜÇÜLTME, kare uzaktan okunmalı).

- [ ] **Step 4: Koyu temada bak**

```bash
adb shell cmd uimode night yes
adb exec-out screencap -p > slayt-koyu.png
adb shell cmd uimode night no
```

Kontrol: kart iki temada da **opak**; metin okunuyor.

- [ ] **Step 5: Kareyi üret ve DOSYAYA BAK**

Paylaş düğmesine dokun, paylaşım sayfasından "kaydet"i seç, sonra:

```bash
adb shell ls -t /sdcard/Pictures /sdcard/Download | head
adb pull /sdcard/Download/<dosya>.png kare.png
```

Kontrol — **üretilen dosyaya gerçekten bakılacak**:
- Ölçü 1080×1920 (`file kare.png` ya da görüntüleyiciden).
- **Zemin delik değil** (saydamlık yok; koyu temada özellikle bak).
- Kontroller (geri, noktalar, paylaş) karede YOK.
- Avatarlı slaytta görseller karede görünüyor (boş daire değil).

- [ ] **Step 6: İfadesiz destede dört slayt**

`buildSlides`in kuralını gerçek veriyle denemek için raporun ifadelerini boşalt:

```bash
cd apps/api && PYTHONPATH=. .venv/Scripts/python.exe -c "
import asyncio
from app.db.session import get_sessionmaker
from app.repositories.sql import SqlListeningReportRepository
from dataclasses import replace

async def main():
    maker = get_sessionmaker()
    async with maker() as s:
        repo = SqlListeningReportRepository(s)
        stored = await repo.get('2179e599-4dad-4905-80bf-37012aa161b2')
        bos = stored.report.model_copy(update={'phrases': []})
        await repo.save('2179e599-4dad-4905-80bf-37012aa161b2', stored.fingerprint, bos)
        print('ifadeler bosaltildi')
asyncio.run(main())
"
```

Uygulamayı tazele (Metro'da `r`), deste **dört slayt** ve **dört nokta**
olmalı. Sonra izi bozup raporu yeniden ürettirerek ifadeleri geri getir:

```bash
cd apps/api && PYTHONPATH=. .venv/Scripts/python.exe -c "
import asyncio
from app.db.session import get_sessionmaker
from app.repositories.sql import SqlListeningReportRepository

async def main():
    maker = get_sessionmaker()
    async with maker() as s:
        repo = SqlListeningReportRepository(s)
        stored = await repo.get('2179e599-4dad-4905-80bf-37012aa161b2')
        await repo.save('2179e599-4dad-4905-80bf-37012aa161b2', 'bayat', stored.report)
        print('iz bozuldu; sonraki istek raporu yeniden uretir')
asyncio.run(main())
"
```

- [ ] **Step 7: Bulguları yaz ve commit**

Spec'in sonuna "Uygulama sonrası" bölümü ekle: ne görüldü, ne ölçüldü, ne
düzeltildi, ne `DENENMEDİ:` kaldı.

```bash
git add docs/superpowers/specs/2026-08-30-rapor-slayt-design.md
git commit -m "docs(rapor): slayt turunun emulator dogrulamasi"
```

---

## Kapanış

- [ ] `cd apps/mobile && npx tsc --noEmit && npx eslint src --max-warnings 0` — temiz
- [ ] Backend takımı hâlâ yeşil (bu tur ona dokunmadı ama emin ol): `cd apps/api && .venv/Scripts/python.exe -m pytest -q`
- [ ] `main`'e merge + push (proje tercihi: bitmiş iş sorulmadan entegre edilir)

**Bilerek ölçülmeyen:** paylaşılan karenin gerçek Instagram/X akışında nasıl
göründüğü. Bunu ancak kullanıcı kendi hesabından paylaşarak görebilir; kare
1080×1920 ve opak olduğu doğrulandıktan sonra kalan şey zevk kararı.
