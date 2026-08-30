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
 * Slaytın kimliği: React anahtarı ve nokta göstergesi bunu kullanıyor.
 *
 * `kind` tek başına yetmiyor — iki `tags` slaytı var (tür ve ruh hâli) ve aynı
 * anahtarı paylaşsalardı React ikisini tek öğe sanardı.
 */
export function slideId(slide: Slide): string {
  return slide.kind === 'tags' ? `tags:${slide.key}` : slide.kind;
}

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
