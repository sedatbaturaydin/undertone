# Arayüz Yenileme Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Mobil istemciye kalıcı bir tema katmanı (light + dark) kurmak, dört ana ekranı onaylanan görsel dile taşımak, Arşiv ekranını ayırmak ve bunu mümkün kılan tek backend eklemesini (`duration_ms`) yapmak.

**Architecture:** `src/theme/` yeni bir alt sistem: semantik token haritası + context provider + tipografi ölçeği. Bütün ekranlar `useTheme()` üzerinden renk alır; hiçbir ekran dosyasında hex kalmaz. Paylaşılan bileşenler (`src/components/ui/*`) token'lardan beslenir, saf yardımcılar `src/lib/format.ts`'te toplanır. Backend'de tek nullable kolon (`generated_playlist_items.duration_ms`) + migration 0009; sağlayıcıdan motora kadar zaten taşınan süre artık kalıcı yazılır.

**Tech Stack:** React Native / Expo SDK 57, expo-router, TanStack Query (mevcut). Yeni: `expo-linear-gradient` (~57.0.1), `@expo-google-fonts/instrument-serif` (^0.4.1) — ikisi de `npx expo install` ile. Backend: FastAPI + SQLAlchemy + Alembic (mevcut), yeni bağımlılık yok.

**Spec:** `docs/superpowers/specs/2026-08-20-arayuz-yenileme-design.md`

## Global Constraints

- **Değişmez: ekran dosyalarında hex yok.** Bütün renkler `useTheme()`'den gelir (spec §3.1). Bu, dark mode'un ikinci bir stil sayfası olmadan çalışmasının tek yolu.
- **Mobil test altyapısı kurulmaz** (spec §7). Saf mantık `src/lib/format.ts`'te tutulur ki Faz 6'da test edilebilsin.
- **Paylaşılan dev veritabanına `alembic downgrade` çalıştırılmaz** — 22 bin satırı yok eder. `upgrade head` güvenli (nullable kolon).
- Tip denetimi `uv run --project apps/api pyright` ile; `.venv\Scripts\python.exe -m pyright` hayalet hata üretir (`docs/ONERI_MOTORU_DURUM.md` §6).
- Davranış korunur: silme onay metni, `SKIP_REASONS` metinleri, "herkese açık playlist" uyarısı, 404'te sessiz tazeleme, Spotify bağlı değilken pasif buton + ipucu.
- Kapılar: `pnpm -r typecheck`, `pnpm -r lint`, `uv run --project apps/api pyright`, `uv run --project apps/api pytest` (baseline 733 geçen / 61 atlanan) sıfır hata + dört ekranın light/dark ekran görüntüsü.
- Yorumlar/commit Türkçe, ASCII; commit sonuna: `Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>`

---

### Task 1: Backend — `duration_ms` (spec §6)

**Files:**
- Modify: `apps/api/app/models/generation.py` (`GeneratedPlaylistItem`)
- Create: `apps/api/migrations/versions/0009_playlist_item_duration.py`
- Modify: `apps/api/app/schemas/generation.py` (`PlaylistItem`)
- Modify: `apps/api/app/services/generation/pipeline.py` (item üretimi)
- Modify: `apps/api/app/repositories/sql.py` (`_to_playlist` + `GeneratedPlaylistItem` yazımı)
- Modify: `apps/api/tests/test_generation_pipeline.py`, `apps/api/tests/test_repositories.py`

**Interfaces:**
- Produces: `PlaylistItem.duration_ms: int | None = None` — Task 6 (mobil tip) ve Task 5 (TrackRow) buna bağlanır.

- [ ] **Step 1:** Failing testler — (a) pipeline'ın seçilen parçanın `duration_ms`'ini playlist öğesine yazdığı, (b) SQL deposunun kolonu round-trip taşıdığı (`requires_db` kapılı), (c) eski kayıtlarda `None` kaldığı.
- [ ] **Step 2:** FAIL doğrula — `uv run --project apps/api pytest tests/test_generation_pipeline.py -k duration -v`
- [ ] **Step 3:** Implement — model kolonu (`Integer, nullable=True`), migration 0009 (`add_column` / `drop_column`, veri taşıma yok), şema alanı, `pipeline.run` içindeki `PlaylistItem(...)` çağrısına `duration_ms=scored.track.duration_ms`, `sql.py`'de her iki yönde alan.
- [ ] **Step 4:** PASS doğrula + `uv run --project apps/api pyright` + `alembic upgrade head`.

---

### Task 2: Tema katmanı (spec §3.1, §3.2, §3.4)

**Files:**
- Create: `apps/mobile/src/theme/tokens.ts`
- Create: `apps/mobile/src/theme/ThemeProvider.tsx`
- Create: `apps/mobile/src/theme/typography.ts`

**Interfaces:**
- Produces: `Palette` (semantik token arayüzü), `lightPalette`, `darkPalette`, `ThemeMode = 'system' | 'light' | 'dark'`, `ThemeProvider`, `useTheme(): { palette, name, mode, setMode }`, `type` (tipografi ölçeği), `useAppFonts()`. Task 3–7 bunlara bağlanır.

- [ ] **Step 1:** `tokens.ts` — spec §3.2 tablosunun tamamı, light + dark. `chipBg`/`swatch` altı elemanlı diziler; dark set doygunluğu düşürülmüş. `shadow` token'ı `surfaceElevated`'in light'taki gölgesi için (§3.2 "＋gölge").
- [ ] **Step 2:** `ThemeProvider.tsx` — `useColorScheme()` ile sistem takibi; `chunkedSecureStorage` ile `undertone.themeMode` anahtarında kalıcı manuel geçersiz kılma; ilk okuma bitene kadar sistem teması kullanılır (splash'i uzatmamak için).
- [ ] **Step 3:** `typography.ts` — spec §3.4 ölçeği (`display`, `quote`, `titleBold`, `bodyL`, `body`, `small`, `micro`, `overline`) `TextStyle` olarak; `useAppFonts()` Instrument Serif regular + italic yükler.
- [ ] **Step 4:** `pnpm --filter mobile typecheck` + `lint`.

---

### Task 3: Gradyan zemin + saf yardımcılar (spec §3.3, §5)

**Files:**
- Create: `apps/mobile/src/components/Gradient.tsx`
- Create: `apps/mobile/src/lib/format.ts`

**Interfaces:**
- Produces: `<Gradient origin="top" | "center" | "bottom" />`; `formatDuration(ms) -> string | null`, `totalDuration(items) -> string | null`, `swatchIndexFor(name, paletteSize) -> number`.

- [ ] **Step 1:** `format.ts` — **saf**, React/tema importu yok. `formatDuration(3_824_000/…)` → `"3:44"`; `totalDuration` → `"1 sa 34 dk"` (bir saatin altında `"34 dk"`), hiçbir öğede süre yoksa `null`; `swatchIndexFor` deterministik (FNV benzeri basit hash), boş ad da dahil her girdi için `[0, paletteSize)`.
- [ ] **Step 2:** `Gradient.tsx` — üst üste üç `LinearGradient`, `gradientA/B/C` token'larından, `origin`'e göre farklı açı/konum; `pointerEvents="none"`, `StyleSheet.absoluteFill`.
- [ ] **Step 3:** typecheck + lint.

---

### Task 4: Paylaşılan bileşenler (spec §5)

**Files:**
- Create: `apps/mobile/src/components/ui/Button.tsx`, `Chip.tsx`, `Card.tsx`, `Badge.tsx`, `Overline.tsx`, `ProgressBar.tsx`, `TrackRow.tsx`

**Interfaces:**
- `Button`: `variant: 'ink' | 'spotify' | 'outline'`, `label`, `onPress`, `disabled`, `loading`, `accessibilityLabel`.
- `Chip`: `label`, `index` (chipBg seçimi), `onPress`.
- `Card`: `elevated?: boolean`, `children`.
- `Badge`: `tone: 'warn' | 'quiet'`, `label`.
- `Overline`: `children`.
- `ProgressBar`: belirsiz (indeterminate), `Animated.loop`.
- `TrackRow`: `position`, `trackName`, `artistName`, `durationMs`.

- [ ] **Step 1:** Yedi bileşen, her biri tek işli, hepsi `useTheme()`'den besleniyor; butonlarda `accessibilityRole`.
- [ ] **Step 2:** typecheck + lint.

---

### Task 5: Ekranlar — layout, prompt, üretiliyor (spec §4, §4.1, §4.2)

**Files:**
- Modify: `apps/mobile/src/app/_layout.tsx`
- Rewrite: `apps/mobile/src/app/index.tsx`
- Create: `apps/mobile/src/components/GeneratingScreen.tsx`

- [ ] **Step 1:** `_layout.tsx` — `headerShown: false`, `ThemeProvider` + `SafeAreaProvider` + font yükleme; `StatusBar` stili aktif temadan; `Stack` `contentStyle` zemini token'dan.
- [ ] **Step 2:** `index.tsx` yeniden yazım — overline + bağlantı durum noktası + `Arşiv` bağlantısı; `display` italik "Ne hissediyorsun?"; `surfaceElevated` kart içinde çok satırlı `TextInput`; **prompt'a ekleyen** chip'ler (ezmez); `inkButton` CTA + `micro` not. Geçmiş listesi ve "Çıkış yap" bu ekrandan **kalkar**.
- [ ] **Step 3:** `GeneratingScreen.tsx` — ayrı route değil, `create.isPending` iken `index.tsx`'ten tam ekran. Overline "ÜRETİLİYOR", `quote` italik kullanıcının kendi prompt'u, `ListeningOverview`'dan N şarkı cümlesi, belirsiz ilerleme çubuğu + geçen süreye bağlı aşama etiketi (`0–3 sn` / `3–12 sn` / `12 sn+`). `16 / 25` sayacı **yazılmaz**.
- [ ] **Step 4:** typecheck + lint.

---

### Task 6: Ekranlar — playlist, gönderildi, arşiv (spec §4.3, §4.4, §4.5)

**Files:**
- Modify: `apps/mobile/src/lib/types.ts` (`PlaylistItem.duration_ms`)
- Rewrite: `apps/mobile/src/app/result/[id].tsx`
- Create: `apps/mobile/src/components/ExportSuccess.tsx`
- Create: `apps/mobile/src/app/archive.tsx`

- [ ] **Step 1:** `types.ts` — `duration_ms: number | null`.
- [ ] **Step 2:** `result/[id].tsx` — `←` / `⋯` üst satırı (menüde silme, onay metni aynen); `titleBold` başlık; "25 şarkı · 1 sa 34 dk · isteğinden üretildi" (süre yoksa orta parça düşer); yan yana yeşil "Spotify'a gönder" + outline "Yenile"; `warnBg`/`warn` ya da `textFaint` rozeti; `TrackRow` listesi.
- [ ] **Step 3:** `ExportSuccess.tsx` — `success` ✓ dairesi, `display` italik başlık, hangi listeye yazıldığı + yenileme uyarısı, `inkButton` "Spotify'da aç" + outline "Arşive dön", atlanan parçalar açılır detayı (`SKIP_REASONS` korunur) ve "herkese açık" uyarısı.
- [ ] **Step 4:** `archive.tsx` — `index.tsx`'ten taşınan geçmiş listesi yeni stille (kart + swatch + "25 şarkı · 2 gün önce"), silme akışı aynen.
- [ ] **Step 5:** typecheck + lint.

---

### Task 7: Token geçişi — login, integrations, callback (spec §4.6)

**Files:**
- Modify: `apps/mobile/src/app/login.tsx`
- Modify: `apps/mobile/src/app/settings/integrations.tsx`
- Modify: `apps/mobile/src/app/spotify-callback.tsx`

- [ ] **Step 1:** `login.tsx` — yeniden tasarlanmaz, yalnızca token'lara geçer.
- [ ] **Step 2:** `integrations.tsx` — token'lara geçer + kendi geri kontrolünü alır (native header kapandı) + **tema seçicisi** (sistem / açık / koyu) + **"Çıkış yap"**.
- [ ] **Step 3:** `spotify-callback.tsx` — zemin rengi token'dan.
- [ ] **Step 4:** Bütün ekran dosyalarında hex taraması: `grep -rn "#[0-9a-fA-F]\{3,8\}" src/app src/components` → yalnızca token dosyaları eşleşmeli.

---

### Task 8: Kapılar ve görsel kanıt (spec §7, §9)

- [ ] **Step 1:** `pnpm -r typecheck` → 0 hata
- [ ] **Step 2:** `pnpm -r lint` → 0 hata
- [ ] **Step 3:** `uv run --project apps/api pyright` → 0 hata
- [ ] **Step 4:** `uv run --project apps/api pytest` → baseline korunuyor + yeni `duration_ms` testleri
- [ ] **Step 5:** Expo web'i **8082** portunda (ana ağaç 8081'i kullanıyor), API'yi gerekirse **8010**'da başlat; dört ekranın light + dark ekran görüntüsünü al.
- [ ] **Step 6:** Instrument Serif'in Türkçe diakritiklerini (`ş ğ ı İ â`) ekran görüntüsünde doğrula; eksikse spec §9 gereği Playfair Display'e geç.

---

## Sonuç (uygulama sonrası)

Sekiz görev de tamamlandı. Kapı sonuçları:

| Kapı | Sonuç |
|---|---|
| `pnpm -r typecheck` | 0 hata |
| `pnpm -r lint` | 0 hata |
| `uv run --project apps/api pyright` | `0 errors, 0 warnings, 0 informations` |
| `uv run --project apps/api pytest` | `735 passed, 62 skipped` (baseline 733/61 + 2 yeni koşan + 1 yeni `requires_db`) |
| `alembic upgrade head` + `alembic check` | 0009 uygulandı; "No new upgrade operations detected" |
| Görsel kanıt | Prompt / Üretiliyor / Playlist / Gönderildi + Arşiv + Ayarlar, light ve dark |

### Spec'ten sapmalar

1. **`spotifyText` token'ı eklendi** (§3.2 tablosunda yok). Aksi halde `Button`
   içinde tek bir `#FFFFFF` kalıyordu ve "hiçbir ekran hex görmez" değişmezi
   delik kalıyordu. Koyu temada açılan yeşilin üstünde beyaz kontrastı
   düşürdüğü için orada koyu yazı (`#0B1F12`) kullanılıyor.
2. **`type.overline`'dan `textTransform: 'uppercase'` çıkarıldı.** Ölçek §3.4'te
   uppercase yazıyor ama CSS/JS'in İngilizce casing kuralı Türkçe "i"yi noktasız
   "I" yapıyor: ekranda "ÜRETILIYOR" ve "RUH HÂLI EŞLEŞTIRILIYOR" çiziliyordu.
   Çevirme işi `Overline` bileşenine ve saf `upperTr`'ye taşındı — sonuç spec'in
   istediği metin, yol farklı.
3. **`format.ts`'e `relativeTime` eklendi.** §5 üç fonksiyon sayıyor; Arşiv
   kartının "2 gün önce" etiketi (§4.5) dördüncüsünü gerektiriyordu. Saf tutuldu.

### Doğrulanan riskler (spec §9)

- **Instrument Serif Türkçe diakritikleri TAM**: `Ş ı ğ İ â û ö ü ç Ğ Ö Ü Ç`
  hepsi fontun kendi gliflerinden çiziliyor (canvas genişlik ölçümü sistem
  serif'ten farklı; gözle de doğrulandı). Playfair Display'e geçiş GEREKMEDİ.
- **Koyu temada pastel okunabilirliği**: ayrı doygunluğu düşürülmüş set çalışıyor;
  chip metni ve swatch'lar okunur.
- **Native header'ın kapatılması**: `login` ve `integrations` kendi geri
  kontrollerini aldı, gezinme bozulmadı.
