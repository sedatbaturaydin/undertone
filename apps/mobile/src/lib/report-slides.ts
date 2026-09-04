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
  | { kind: 'tags'; key: 'genre' | 'mood'; tags: ReportTag[] }
  | { kind: 'artists'; artists: ReportArtist[] }
  | { kind: 'tracks'; tracks: ReportTrack[] }
  | {
      kind: 'summary';
      name: string | null;
      genres: ReportTag[];
      moods: ReportTag[];
      artist: ReportArtist | null;
      track: ReportTrack | null;
    };

/** Özet slaytında her listeden gösterilen öğe sayısı. */
export const SUMMARY_LIMIT = 3;

/**
 * Slaytın kimliği: React anahtarı ve nokta göstergesi bunu kullanıyor.
 *
 * `kind` tek başına yetmiyor — iki `tags` slaytı var (tür ve ruh hâli) ve aynı
 * anahtarı paylaşsalardı React ikisini tek öğe sanardı.
 */
export function slideId(slide: Slide): string {
  return slide.kind === 'tags' ? `tags:${slide.key}` : slide.kind;
}

/**
 * Dönemin adı: dayanaklarının toplam sanatçı sayısı en yüksek olan ifade.
 *
 * "En uygun" bir seçim kuralı istiyor ve elimizde gerçek bir ölçüt var: her
 * ifade `basis` alanında hangi etiketlere dayandığını taşıyor (sunucu bunu
 * doğruluyor), her etiketin de bir sanatçı sayısı var. Yani seçilen ifade
 * "dönemin en baskın tarafına yaslanan" ifade oluyor.
 *
 * Alternatif LLM'in kendi sırasındaki ilki almaktı; o sıra bir SIRALAMA değil,
 * modelin yazma sırası — "en uygun" demek için bir gerekçe taşımıyor.
 *
 * Eşitlikte alfabetik: sıra deterministik olmalı, yoksa aynı rapor iki farklı
 * başlık gösterebilirdi.
 *
 * Bu kural, ekrandan kaldırılan `artist_count`a ikinci bir iş veriyor: sayı
 * görünmüyor ama hem etiket sırasını hem dönemin adını o kuruyor.
 */
export function periodName(report: ListeningReport | undefined): string | null {
  if (!report || !report.phrases.length) return null;
  const weights = new Map<string, number>();
  for (const tag of [...report.facts.genre_tags, ...report.facts.mood_tags]) {
    weights.set(tag.value, (weights.get(tag.value) ?? 0) + tag.artist_count);
  }
  const scored = report.phrases.map((phrase) => ({
    text: phrase.text,
    score: phrase.basis.reduce((total, value) => total + (weights.get(value) ?? 0), 0),
  }));
  scored.sort((a, b) => b.score - a.score || a.text.localeCompare(b.text));
  return scored[0]?.text ?? null;
}

/**
 * Deste sırası spec §3'ün tablosu: ifadeler, türler, ruh hâli, sanatçılar,
 * şarkılar; sonda ÖZET. Boş olan düşer — ifadesiz bir raporda deste dört
 * slayt + özet olur ve noktalar da ona göre iner.
 *
 * Özet SONDA ve kasten tekrar: diğer slaytlar tek bir şey söylüyor, özet hepsini
 * birden söylüyor. Tek kare paylaşacak olan kişinin karesi o.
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
    // Başlık metni BURADA DEĞİL: `key` hangi slayt olduğunu zaten söylüyor ve
    // bu dosya saf veri, dil bilmiyor (çeviriyi `SlideBody` yapıyor).
    slides.push({ kind: 'tags', key: 'genre', tags: facts.genre_tags });
  }
  if (facts.mood_tags.length) {
    slides.push({ kind: 'tags', key: 'mood', tags: facts.mood_tags });
  }
  if (facts.top_artists.length) {
    slides.push({ kind: 'artists', artists: facts.top_artists });
  }
  if (facts.top_tracks.length) {
    slides.push({ kind: 'tracks', tracks: facts.top_tracks });
  }

  // Özet yalnızca ÖNÜNDE bir şey varsa eklenir: tek başına duran bir özet,
  // özetlediği hiçbir şey olmadan gösterilen bir kare olurdu.
  if (slides.length) {
    slides.push({
      kind: 'summary',
      name: periodName(report),
      genres: facts.genre_tags.slice(0, SUMMARY_LIMIT),
      moods: facts.mood_tags.slice(0, SUMMARY_LIMIT),
      artist: facts.top_artists[0] ?? null,
      track: facts.top_tracks[0] ?? null,
    });
  }
  return slides;
}
