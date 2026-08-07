# Faz 2D — Spotify katalog doğrulama ve playlist export (tasarım)

Tarih: 2026-08-04
Durum: onay bekliyor
İlgili: `docs/MVP.md §8.3, §8.4, §10`, `docs/TECH_STACK.md §7.1, §7.4`, `docs/ROADMAP.md`

## 1. Amaç

Faz 2'yi kapatan son alt sistem. Üç işi yapar:

1. **Katalog çözümleme.** Ad/sanatçı ya da ISRC ile tanımlanmış bir parçayı Spotify
   katalog kimliğine (`provider_track_id`) bağlar; bağlayamadığında bunu kayda geçirir.
2. **Playlist export.** Üretilmiş bir playlist'i kullanıcının Spotify hesabına aktarır.
3. **ISRC boşluğunu kapatma.** 2B'nin bulduğu eksiği giderir: `recently_played`
   sadeleştirilmiş track nesnesi döndürüyor, ISRC gelmiyor. Toplu parça okumasıyla
   doldurulur.

Faz 2D'den sonra Spotify tarafında yazma yeteneği ve kimlik çözümleme hazır olur; Faz 4'ün
öneri motoru aday parçalarını katalogda doğrulayabilir, Faz 5 export'u UI'a bağlar.

### Kapsam dışı (bilinçli)

- **Aday üretim okumaları** (sanatçının diğer parçaları, tag ile katalog araması,
  kullanıcının kayıtlı parçaları). Faz 4 motoru hangi aday kaynağını hangi şekilde
  istediğini henüz tanımlamadı; şimdi yazılırsa spekülatif arayüz olur. 2A'da
  `MusicProvider`'ın ertelenmesiyle aynı gerekçe.
- **Playlist görsel yükleme** (`PUT /v1/playlists/{id}/images`). MVP'de yok.
- **İşbirlikçi (collaborative) playlist**, sıralama düzenleme, parça çıkarma UI'ı.
- **`user_feedback`** — Faz 5.

## 2. Yeni sınırlar

Mevcut `MusicProvider` (`app/services/music/protocols.py`) kullanıcı sinyalleri için
kalıyor. Yanına iki Protocol geliyor:

```python
# app/services/catalog/protocols.py

class CatalogProvider(Protocol):
    async def get_tracks(self, provider_ids: list[str]) -> dict[str, ProviderTrack]:
        """Parça okuma. Yalnızca bulunan kimlikler anahtar olur.

        Adı "toplu" ama Şubat 2026'dan sonra sağlayıcı tarafında parça başına bir
        çağrıya dönüşüyor (§2.1); arayüz yine liste alıyor ki maliyet modeli
        değiştiğinde çağıranlar değişmesin.
        """

    async def search_tracks(self, query: CatalogQuery, limit: int) -> list[ProviderTrack]:
        """Katalog araması. Sıralama sağlayıcının verdiği sırayla korunur."""


class PlaylistExporter(Protocol):
    async def create_playlist(self, title: str, description: str, *, public: bool) -> str:
        """Sahip kimliği parametre değil: sağlayıcı bunu access token'dan çıkarıyor."""
        ...

    async def replace_tracks(self, playlist_id: str, provider_track_ids: list[str]) -> None:
        """Playlist içeriğini verilen listeyle değiştirir (idempotent)."""
```

**Neden `TECH_STACK §7.4`'teki tek Protocol'e değil ikiye bölündü.** Doküman
`search_tracks`, `create_playlist`, `add_tracks`'i `MusicProvider`'a koyuyor. Okuma ile
yazmanın üç şeyi farklı: (a) izin profili — katalog okuması kullanıcı yazma scope'u
istemiyor, (b) hata modu — başarısız okuma yeniden denenebilir, yarım kalmış playlist
yazımı denemez, (c) idempotency — `replace_tracks` tasarımı gereği idempotent, arama
değil. Tek arayüzde birleşince export'un kısıtları okumalara bulaşıyor. 2C'de
`IdentityProvider` / `GenreProvider` ayrımı aynı gerekçeyle yapıldı.

`CatalogQuery` nötr bir istek nesnesi (`track_name`, `artist_name`, `isrc`); Spotify'ın
`q=track:"…" artist:"…"` sözdizimi adaptörde kalıyor.

### Spotify implementasyonları

| Dosya | Sorumluluk |
|---|---|
| `app/services/spotify/catalog.py` | `SpotifyCatalogProvider` — `GET /v1/tracks/{id}` (parça başına), `GET /v1/search` |
| `app/services/spotify/export.py` | `SpotifyPlaylistExporter` — `POST /v1/me/playlists`, `PUT\|POST /v1/playlists/{id}/items` |

`app/services/spotify/client.py` bugün yalnızca `get_json` sunuyor. İki metot ekleniyor:
`post_json(path, body, expected)` ve `put_json(path, body, expected)`. `http.py`'nin
`send_with_retry`'si aynen kullanılıyor — 429'da `Retry-After` kadar bekleyip bir kez daha
deniyor, ve 429 "istek işlenmedi" demek olduğu için POST'u yeniden denemek güvenli.

**`market` parametresi geçilmiyor.** Kullanıcı access token'ı varken Spotify bölge
filtresini hesaptan uyguluyor; parametre gereksiz ve `streaming_connections`'a ülke kolonu
eklemekten kurtarıyor.

**Playlist sahibi parametre değil.** `POST /v1/me/playlists` sahibi access token'dan
çıkarıyor, yani `provider_user_id`'ye ihtiyaç yok. (İlk tasarım `/v1/users/{id}/playlists`
kullanıyordu — o uç kaldırıldı, aşağıya bakın.)

### 2.1 Şubat 2026 migrasyonu — ilk tasarımın dört ucundan üçü yanlıştı

Spec ilk yazıldığında bayat API bilgisiyle yazıldı. Canlı denemede üç uç `403 Forbidden`
verdi ve Spotify'ın
[Şubat 2026 migrasyon rehberi](https://developer.spotify.com/documentation/web-api/tutorials/february-2026-migration-guide)
sebebi doğruladı:

| İlk tasarım | Durum | Doğrusu |
|---|---|---|
| `POST /v1/users/{id}/playlists` | kaldırıldı → 403 | `POST /v1/me/playlists` |
| `PUT /v1/playlists/{id}/tracks` | yeniden adlandırıldı | `PUT /v1/playlists/{id}/items` |
| `POST /v1/playlists/{id}/tracks` | yeniden adlandırıldı | `POST /v1/playlists/{id}/items` |
| `GET /v1/tracks?ids=` (toplu) | kaldırıldı → 403 | parça başına `GET /v1/tracks/{id}` |

**Bunu neden testler yakalamadı:** hepsi `httpx.MockTransport` kullanıyor ve sahte
sunucu benim yazdığım yolları doğruluyordu. Yani testler Spotify'ın sözleşmesini değil
**kendi varsayımımı** doğruladı. Ders: dış sağlayıcı sözleşmesi yalnızca canlı çağrıyla
doğrulanır. Bu yüzden capability probe 2D uçlarını da kapsayacak şekilde genişletildi:
`track_read` ve `playlist_write` (kasıtlı geçersiz gövdeyle, yan etkisiz — 400 "yetki
geçildi" kanıtı, 403 red). Canlıda doğrulandı, 2026-08-07.

## 3. Çözümleme (`app/services/catalog/resolver.py`)

Sağlayıcıdan bağımsız. Yalnızca `CatalogProvider`, `CatalogMatchRepository` ve nötr
modelleri görüyor.

### 3.1 Merdiven

`MVP.md §8.4`'ün eşleştirme önceliğini uygular:

| Sıra | Koşul | Yöntem | Confidence |
|---|---|---|---|
| 1 | Öğede `provider_track_id` var | `get_tracks` ile doğrula | 1.0 |
| 2 | Öğede ISRC var | `search_tracks(isrc=…)` | 1.0 |
| 3 | Ad + sanatçı | `search_tracks`, ilk 5 aday, puanla | hesaplanan |
| 4 | — | çözülemedi | — |

Çözülemeyen parça dört sebepten biriyle işaretlenir: `no_match` (aday dönmedi),
`low_confidence` (aday çıktı, eşiği/sert kuralları geçemedi), `deadline` (süre doldu,
hiç denenmedi), `provider_error` (o parçanın çağrısı hata verdi). Son ikisi
**cache'lenmez** — bir sonraki denemede yeniden denenmeleri gerekiyor. İlk ikisi
negatif cache'e yazılır.

1. adımda kimlik katalogda yoksa (parça kaldırılmış) 2. adıma düşülür.
3. adım eşiğin altında kalırsa 4. adım: **uydurma eşleşme yapılmaz.**

### 3.2 Aday puanlama

Yeni kütüphane yok. `rapidfuzz` değerlendirildi ve gerekmedi: Spotify aramanın kendisi
bulanık, buradaki iş ilk sonuçların yanlış parça olmadığını *doğrulamak*. 25-50 parçalık
girdide `difflib.SequenceMatcher` hem yeterli hem ölçülemeyecek kadar hızlı.

Normalizasyon (`app/services/catalog/matching.py`):

- `unicodedata.normalize("NFKD", …)` + casefold; Türkçe için `İ/ı` özel ele alınıyor
  (`"İ".lower()` iki kod noktası üretiyor, saf casefold yanlış eşleştiriyor)
- Parantezli/kısa çizgili son ekler atılıyor: `- Remastered 2011`, `(feat. X)`,
  `- Radio Edit`, `(Live)`
- Noktalama ve fazla boşluk atılıyor

Puan:

```
score = 0.55 × title_ratio + 0.30 × artist_ratio + 0.15 × duration_score
```

- `title_ratio`, `artist_ratio`: normalize edilmiş dizeler üzerinde `SequenceMatcher`
  oranı. `artist_ratio` adayın **tüm** sanatçılarının en iyisi (feat. durumları).
- `duration_score`: referans süre yoksa **0.5** (nötr — eksik veri ne ödül ne ceza).
  Varsa `±3000 ms` içinde 1.0, sonra 10 sn'ye kadar doğrusal düşüş, ötesi 0.0.
- Kabul eşiği **0.60**. Eşiğin altındaki en iyi adayın puanı da kayda geçiyor: ayrı bir
  kolon açılmıyor, `confidence` her durumda "ulaşılan en iyi puan" anlamına geliyor —
  `match_method='none'` satırlarında bu **reddedilen** puandır (hiç aday çıkmadıysa
  `NULL`). Eşik ileride bu değerlerle kalibre edilebilir.

**İki sert eleme kuralı, puandan bağımsız.** Ağırlıklı toplam tek başına yetmiyor, çünkü
bir bileşendeki mükemmel puan diğerindeki felaketi maskeliyor:

- Yanlış sanatçının aynı adlı parçası: `title_ratio≈1.0`, `artist_ratio≈0.2` →
  `0.55 + 0.06 + 0.075 = 0.685`. Eşiği geçerdi. → **`artist_ratio < 0.50` elenir.**
- Doğru sanatçının başka parçası: `title_ratio≈0.5`, `artist_ratio≈1.0` →
  `0.275 + 0.30 + 0.075 = 0.65`. Bu da geçerdi. → **`title_ratio < 0.60` elenir.**

İki kural konduktan sonra eşik hâlâ bağlayıcı: sınırdaki aday
`0.55×0.60 + 0.30×0.50 + 0.075 = 0.555 < 0.60`. Doğru eşleşmede remaster son eki
temizlendikten sonra iki oran da ≈1.0 çıkıyor, yani kurallar gerçek eşleşmeyi kesmiyor.

### 3.3 Cache — `catalog_track_matches`

```text
catalog_track_matches
- id                  UUID PK
- provider            TEXT NOT NULL      CHECK (provider IN ('spotify'))
- lookup_key          TEXT NOT NULL      bkz. aşağıdaki üç biçim
- provider_track_id   TEXT NULL          NULL = negatif cache
- isrc                TEXT NULL
- match_method        TEXT NOT NULL      CHECK ('provider_id','isrc','search','none')
- confidence          DOUBLE PRECISION NULL   ulaşılan en iyi puan; 'none'da reddedilen puan
- duration_ms         INTEGER NULL
- track_name          TEXT NULL          Spotify'ın döndürdüğü ad (teşhis/gösterim)
- artist_name         TEXT NULL
- resolved_at         TIMESTAMPTZ NOT NULL DEFAULT now()
- UNIQUE (provider, lookup_key)
```

`lookup_key`'in tam biçimi merdivenin hangi adımını cache'lediğine göre değişiyor; üç
biçim ve ayrıştırılabilir olsun diye önekli:

| Adım | `lookup_key` | Örnek |
|---|---|---|
| 1 — kimlik doğrulama | `id:<provider_track_id>` | `id:3n3Ppam7vgaVa1iaRUc9Lp` |
| 2 — ISRC | `isrc:<ISRC>` | `isrc:USUM71703861` |
| 3 — ad araması | `name:<norm_artist>\|<norm_title>` | `name:phoebe bridgers\|motion sickness` |

`norm_*`, §3.2'deki normalizasyonun çıktısı. Boru işareti (`\|`) ayırıcı olarak güvenli:
normalizasyon noktalama işaretlerini attığı için normalize edilmiş dizede kalamıyor.

Sınır tipi `CatalogMatch`, `app/services/catalog/models.py` içinde frozen dataclass
olarak duruyor — repository sınırında domain dataclass'ı kullanma deseni 2C'nin
`app/services/metadata/models.py`'sinden geliyor.

**Kullanıcıya bağlı değil.** Kişisel veri içermiyor ve kullanıcılar arasında amortize
ediyor; kullanıcı silinince silinmiyor. 2C'deki `artist_identities` / `artist_metadata`
kararının aynısı, aynı gerekçeyle, ve gerçek PostgreSQL'e karşı test edilecek.

**Negatif cache zorunlu.** Bulunamayan parça `provider_track_id IS NULL` +
`match_method='none'` ile saklanıyor; yoksa her export aynı çözümsüz parçalar için
yeniden arama yapardı.

**TTL yok.** Katalog kimliği neredeyse kalıcı (`DESIGN_NOTES §2.2` ilke 4). Negatif
kayıtlar için de TTL konmuyor — Faz 4'te kalibrasyon verisi biriktikçe elle
temizlenebilir; şimdi TTL koymak ölçmediğimiz bir sayıyı şemaya çakmak olurdu.

Migration: `0005_faz2d_catalog_matches.py`.

## 4. Export (`app/services/playlists/export.py`)

Adımlar:

1. Playlist'i sahiplik kontrolüyle oku. Yoksa `404`.
2. `provider_track_id`'si olmayan öğeleri çözümle. Cache önce; miss'lerde
   `Semaphore(5)` ile eşzamanlı ağ çağrısı.
3. Çözülen kimlikleri `generated_playlist_items.provider_track_id`'ye **yaz**. İkinci
   export anında olur ve UI hangi parçanın eşleştiğini gösterebilir.
4. `provider_playlist_id` yoksa Spotify'da playlist aç; varsa onu kullan.
5. `replace_tracks` ile içeriği yaz. Partileme **adaptörün içinde**: Spotify'ın tavanı
   çağrı başına 100 URI, o yüzden `SpotifyPlaylistExporter` ilk 100'ü `PUT .../tracks`
   ile yazıp kalanları `POST .../tracks` ile ekliyor. Orkestrasyon bunu bilmiyor —
   `PlaylistExporter` arayüzü tek çağrıda tüm listeyi alıyor.
6. `provider_playlist_id`'yi kaydet.
7. Rapor döndür.

### 4.1 Verilen kararlar

**Senkron, kuyruk yok.** Kullanıcı ekranda bekliyor ve iş sınırlı: ≤50 parça → en kötü
durumda 50 arama (eşzamanlılık 5 ile ~10 tur) + 1 create + 1 write. `DESIGN_NOTES §2.1`
bütçesi *üretim* yolu için; export ayrı bir kullanıcı aksiyonu. Kuyruk polling UI'ı
gerektirir ve karşılığında bir şey vermez.

**15 saniye deadline.** Sayaç 2. adımın (çözümleme) başında başlıyor, yani Spotify'a
yazma adımları deadline'a dahil değil — yarıda kesilen bir yazma playlist'i tutarsız
bırakırdı. Süre aşılırsa kalan çözümlemeler iptal edilir, o ana kadar çözülenler
aktarılır, kalanı `reason="deadline"` ile raporlanır. Asla süresiz bloklamaz.

**~~Playlist private.~~ — BU KARAR UYGULANAMADI (2026-08-07 canlı denemede çürüdü).**

Niyet `public=false` ile playlist'i gizli açmaktı. Gerçekte:

- create isteğinde `public: false` gönderiliyor, **create yanıtı da `false` diyor**,
- ama playlist geri okunduğunda `public: true` çıkıyor ve Spotify arayüzünde
  "Public Playlist" görünüyor,
- sonradan `PUT /v1/playlists/{id}` ile `public: false` yollamak `200` dönüyor ama
  **hiçbir şeyi değiştirmiyor**.

Sebep: Spotify Web API'sinde `public` alanı **erişim denetimi değil**, yalnızca
"kullanıcının profilinde yayınlansın mı" tercihi. Gerçekten gizli playlist oluşturmanın
ya da erişimi kısıtlamanın API yolu yok; bağlantıyı bilen herkes açabiliyor. Kullanıcı
ancak Spotify uygulamasından "Gizli yap" diyebiliyor.

**Yerine konan karar:** alan gönderilmeye devam ediyor (belgelenmiş niyet bu ve Spotify
davranışı düzelirse doğru tarafta kalıyoruz), ama **mobil export sonrası kullanıcıyı
açıkça uyarıyor**. Sessiz kalmak, veremediğimiz bir gizlilik sözü vermek olurdu.

**Ad ve açıklama.** Playlist adı `generated_playlists.title` — son ek yok. Açıklama
`generated_playlists.description`'ın önüne `Undertone · ` eklenip 300 karaktere
kırpılarak kuruluyor (Spotify'ın açıklama tavanı); açıklama boşsa
`Undertone tarafından üretildi.` yazılıyor. Prompt metni ayrıca taşınmıyor — stub
üretici zaten prompt'u açıklamaya koyuyor ve iki kaynak ayrışırdı.

**Çözülemeyen parçalar atlanır ve raporlanır.** Tek eşleşmeyen parça yüzünden export'u
düşürmek "bozuk" hissi verir. Ama **hiçbiri** çözülmezse `422` döner ve Spotify'da boş
playlist **bırakılmaz** — bu yüzden create adımı çözümlemeden *sonra* geliyor.

**Yeniden export mevcut playlist'i değiştirir.** `provider_playlist_id` doluysa
`replace_tracks`. Butona ikinci basış hesabı kopyalarla dolduramaz. Bedeli: kullanıcı
Spotify'da elle düzenlediyse düzenlemesi kaybolur — kabul ediliyor, çünkü alternatifi
(her basışta yeni playlist) daha kötü. Kullanıcı playlist'i silmişse Spotify `404`
veriyor; o durumda yenisi açılır ve saklanan kimlik güncellenir.

**Eşzamanlılık `Semaphore(5)`, token bucket yok.** Spotify'ın limiti kayan 30 saniyelik
pencere; MusicBrainz'in sert 1 istek/sn'si gibi değil, o yüzden 2C'nin
`ratelimit.py`'sine ihtiyaç yok. 429 zaten `http.py`'de `Retry-After` ile bir kez
yeniden deneniyor.

## 5. ISRC backfill (2B boşluğu)

`ListeningSync.__init__` opsiyonel bir `catalog: CatalogProvider | None` alıyor.
`run()`'da snapshot'lar kurulduktan sonra, `metadata_json["isrc"]` boş olan
`provider_track_id`'ler toplanıp `get_tracks` ile 50'lik partilerde çekiliyor; dönen
`isrc`, `duration_ms`, `popularity` öğe metadata'sına yazılıyor.

- **Opsiyonel olması bilinçli:** enjekte edilmezse 2B davranışı bit bit aynı kalıyor,
  mevcut testler değişmiyor.
- **Hata yutulur:** başarısızlıkta `logger.warning` ve null ISRC'lerle devam. Senkronun
  mevcut `return_exceptions=True` duruşuyla tutarlı; ISRC eksikliği 2C'yi zaten
  düşürmüyor (MusicBrainz'e ad ile gidiyor).
- **Maliyet — ilk tahminden çok daha yüksek.** Tasarımda "50 parça = 1 çağrı" yazıyordu;
  toplu uç kaldırıldığı için (§2.1) gerçekte **parça başına bir çağrı**. Tipik senkronda
  ~50 ek istek, `Semaphore(5)` ile ~10 tur. Yine de tutuldu: ISRC 2C'nin kimlik
  stratejisinin ve Faz 4 skorlamasının girdisi, ve senkron saatte bir çalışıyor
  (`FRESHNESS_WINDOW`). Maliyet sorun olursa backfill'i arka plan işine taşımak doğru
  adım — istek yolundan çıkarmak.

## 6. API

Yeni router `app/api/v1/playlists.py` (`MVP.md §10`):

```text
GET  /api/v1/playlists/{playlist_id}
POST /api/v1/playlists/{playlist_id}/export/spotify
```

`GET`, `Playlist` şemasını döndürüyor; şemaya iki alan ekleniyor:

- `provider_playlist_url: str | None` — **türetilmiş, kolon değil**:
  `https://open.spotify.com/playlist/{provider_playlist_id}`. Saklamak ikinci bir
  senkronize tutulacak alan olurdu.
- `resolved_count: int` — `provider_track_id`'si dolu öğe sayısı.

`POST` gövdesi `PlaylistExportRequest { public: bool = False }`, yanıtı:

```python
class ExportedTrack(BaseModel):
    position: int
    track_name: str
    artist_name: str
    provider_track_id: str

class SkippedTrack(BaseModel):
    position: int
    track_name: str
    artist_name: str
    reason: str          # "no_match" | "low_confidence" | "deadline" | "provider_error"
    best_score: float | None = None

class PlaylistExportResult(BaseModel):
    provider_playlist_id: str
    provider_playlist_url: str
    created: bool          # yeni mi açıldı, mevcut mu değiştirildi
    exported: list[ExportedTrack]
    skipped: list[SkippedTrack]
```

### Hata durumları

| Durum | Kod | Gerekçe |
|---|---|---|
| Playlist yok / başkasının | `404` | Varlığı sızdırmamak için 403 değil |
| Spotify bağlı değil | `409` | Kullanıcı önce bağlanmalı; mobil ayarlar ekranına yönlendiriyor |
| Token yenilenemedi | `409` | Yeniden bağlanma gerekiyor (mevcut `tokens.get_access_token` hataları) |
| Gerekli scope yok | `409` | 2A'da `SCOPE_VERSION=1` hepsini aldı; savunma amaçlı |
| Hiçbir parça çözülemedi | `422` | Spotify'da boş playlist bırakmamak için |
| Spotify erişilemez / 429 tükendi | `502` | Mevcut `SpotifyUnavailable` eşlemesiyle tutarlı |

## 7. Repository katmanı

İki yeni Protocol (`app/repositories/protocols.py`), ikisi de `sql.py` ve `memory.py`'de
implement ediliyor:

```python
class PlaylistRepository(Protocol):
    async def get(self, user_id: str, playlist_id: str) -> Playlist | None: ...
    async def save_resolutions(
        self, playlist_id: str, resolutions: dict[int, str]   # position → provider_track_id
    ) -> None: ...
    async def set_provider_playlist_id(self, playlist_id: str, provider_playlist_id: str) -> None: ...


class CatalogMatchRepository(Protocol):
    async def get_many(self, provider: str, lookup_keys: list[str]) -> dict[str, CatalogMatch]: ...
    async def save(self, provider: str, matches: list[CatalogMatch]) -> None: ...
```

`GenerationRepository`'ye eklenmedi: o arayüz üretim yaşam döngüsüyle ilgili, playlist
kimliğiyle erişim ve export durumu ayrı bir sorumluluk. `GenerationRepository` şu an
sınır tipi olarak API şeması `Generation`'ı kullanıyor (`ROADMAP` Faz 4 notu);
`PlaylistRepository` aynı geçici uzlaşmayı sürdürüyor, Faz 4'te ikisi birlikte domain
modeline geçecek.

## 8. Mobil

`apps/mobile/src/app/result/[id].tsx`:

- **"Spotify'a aktar" düğmesi.** Spotify bağlı değilse pasif + ayarlar ekranına link.
- **Aktarma sırasında** durum göstergesi (senkron çağrı, ~2-10 sn).
- **Sonuç:** `N/M parça aktarıldı`, "Spotify'da aç" bağlantısı (`provider_playlist_url`,
  `Linking.openURL`), atlanan parçalar sebebiyle listelenir.
- **Zaten aktarılmışsa** düğme "Spotify'da güncelle" oluyor ve içeriğin değiştirileceği
  yazıyor — sessiz üzerine yazma olmasın.

Tipler `apps/mobile/src/lib/types.ts`'e elle ekleniyor (`packages/api-client` Faz 5).

## 9. Test stratejisi

| Katman | Kapsam |
|---|---|
| Unit — `matching.py` | Tablo bazlı: remaster/feat./live son ekleri, Türkçe `İ/ı`, aksan, noktalama, süre toleransı sınırları, iki sert eleme kuralı (yanlış sanatçı / aynı sanatçının başka parçası) |
| Unit — `resolver.py` | Sahte `CatalogProvider` ile merdivenin dört adımı; cache hit; negatif cache hit; 1. adım katalogda yok → 2. adıma düşüş |
| Unit — `export.py` | Yeni playlist yolu; mevcut playlist değiştirme yolu; Spotify 404 → yeniden oluşturma; hiçbiri çözülmedi → `422` ve **create çağrısı yapılmadı**; 100'den fazla parçada partileme; deadline aşımında kısmi sonuç |
| Unit — `sync.py` | `catalog=None` ile 2B davranışı değişmiyor; backfill ISRC dolduruyor; backfill hatası senkronu düşürmüyor |
| Integration (gerçek PostgreSQL) | `catalog_track_matches` upsert + negatif cache + `UNIQUE` ihlali yok; kullanıcı silinince **silinmiyor**; `save_resolutions` ve `set_provider_playlist_id` |
| API | `httpx.MockTransport` ile Spotify sahtesi (mevcut desen); yedi hata durumunun her biri |
| Canlı | Gerçek hesapla: stub playlist → export → Spotify'da doğrula → tekrar export → kopya oluşmadığını doğrula |

## 10. Riskler ve açık noktalar

- **Stub playlist katalogda ne kadar bulunur? — HENÜZ ÖLÇÜLMEDİ.** `stub_generator`'ın 20
  parçası gerçek ve yaygın (Phoebe Bridgers, Mitski, Beach House); yüksek eşleşme
  beklenir ama bu bir tahmin. Ölçüm gerçek Spotify hesabıyla export denemesi gerektiriyor
  ve o deneme henüz yapılmadı (uygulama tamamlandığında dev veritabanında aktif Spotify
  bağlantısı ve üretilmiş playlist yoktu). `catalog_track_matches` 0 satırla başlıyor,
  yani ilk export'un sayıları doğrudan bu ölçüm olacak. Eşleşme oranı %60'ın altına
  düşerse `ACCEPT_THRESHOLD`'u indirmeden önce `match_method='none'` satırlarının
  `lookup_key`'lerine bakın: sorun eşikte mi, normalizasyonda mı?
- **`stub_generator` ISRC vermiyor**, yani merdivenin 3. adımı (ad araması) canlıda asıl
  yol olacak — 1. ve 2. adım ancak Faz 4'ün gerçek adaylarıyla gerçek trafiği görecek.
  Ad araması yolunun test kapsamı bu yüzden en geniş tutuluyor.
- **`PUT .../tracks` 100 parça sınırı.** MVP playlist tavanı 50, yani partileme bugün
  hiç tetiklenmiyor; yine de yazılıyor ve test ediliyor çünkü sessizce kesilen bir
  playlist'in teşhisi zor.
- **Spotify Developer ToS.** `catalog_track_matches` Spotify içeriğini (parça kimliği, ad,
  süre) saklıyor. §IV.3.1 "SDA'yı çalıştırmak için kesinlikle gerekli" olanı istisna
  tutuyor; export ve aday doğrulama bu kimlikleri gerektirdiği için bu sınırın içinde
  duruyor — `listening_snapshots` ile aynı gerekçe. §IV.2.1.a gereği bu adlar LLM'e
  verilmeyecek (Faz 3 notu).
- **Yeni bağımlılık yok.** Ne Python ne TypeScript tarafında paket eklenmiyor.
