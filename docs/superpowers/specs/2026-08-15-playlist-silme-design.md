# Playlist Silme — üretim geçmişinden silme

Statü: **TASARIM — onaylandı (2026-08-15; Spotify tarafı kararı kullanıcıya soruldu: dokunulmayacak)**
Tarih: 2026-08-15

## 1. Amaç ve sınır

Kullanıcı, üretim geçmişindeki bir playlist'i silebilmeli. Kapsam: API'de silme ucu +
mobilde silme akışı.

**Kapsam DIŞI:**

| Dışarıda | Gerekçe |
|---|---|
| Spotify'daki export edilmiş playlist'i kaldırmak | Kullanıcı kararı (2026-08-15): uygulama kaydı silinir, Spotify hesabındaki playlist durur. Onay metni bunu açıkça söyler. Kullanıcı Spotify'da düzenleme yaptıysa emeği korunur. |
| Geri alma (undo) / çöp kutusu | MVP'de kalıcı silme yeter; cascade'li kayıt geri getirilemez, onay diyaloğu bu yüzden var. |
| Toplu silme | Tek tek silme MVP ihtiyacını karşılıyor. |

## 2. Tasarım

### 2.1 API

`DELETE /api/v1/generations/{generation_id}` → **204 No Content**.

- Sahiplik `user_id` ile: kayıt yok **veya başkasının** → **404** (mevcut `GET /{id}`
  ile aynı ayrım-yapmama ilkesi: varlık sızdırılmaz).
- Veri katmanı: `GenerationRepository.delete(user_id, generation_id) -> bool`
  (silindi mi). SQL tek `DELETE FROM generation_requests WHERE id=.. AND user_id=..`;
  `generated_playlists` ve `generated_playlist_items` FK `ondelete="CASCADE"` ile
  kendiliğinden gider (migration 0001'de mevcut, şema değişikliği yok).
- Memory implementasyonu aynı sözleşme.

### 2.2 Mobil

- **Geçmiş listesi** (`src/app/index.tsx`): her öğede çöp ikonu → onay diyaloğu
  ("Bu playlist uygulamadan silinecek; Spotify'a aktardıysan oradaki kopyası durur.")
  → `DELETE` → öğe listeden düşer.
- **Sonuç ekranı** (`src/app/result/[id].tsx`): "Sil" eylemi; aynı onay; silince ana
  ekrana dönülür.
- Onay: native'de `Alert.alert`, web'de `window.confirm` (projede hazır bir confirm
  yardımcıysı varsa o kullanılır; yoksa Platform dallanması).
- Hata: 404 (zaten silinmiş) sessizce başarı sayılır ve liste tazelenir; diğer hatalar
  mevcut hata gösterim deseniyle kullanıcıya söylenir.

### 2.3 Test

- Endpoint: sil → 204 → `GET /{id}` 404; listede görünmez; başka kullanıcının kaydına
  DELETE → 404 ve kayıt durur; kimliksiz istek → 401.
- Repo: memory koşulsuz; SQL `TEST_DATABASE_URL` kapılı (cascade'in item'ları da
  sildiği iddiası dahil).
- Mobil testleri Faz 6 politikası gereği yok; `pnpm lint` + `typecheck` temiz olmalı.

## 3. Başarı ölçütü

Geçmişten silinen üretim API'de 404, listede yok; tam suite + ruff + pyright temiz;
mobilde silme akışı Expo web'de elle doğrulanmış.
