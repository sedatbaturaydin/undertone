# Faz 4B — Aday Üretimi, Parça Düzeyi Semantik ve Bağlama

Statü: **TASARIM — onay bekliyor**
Tarih: 2026-08-08
Öncül: `2026-08-08-faz4a-oneri-motoru-cekirdegi-design.md` (motor çekirdeği bitti)

---

## 1. Amaç ve sınır

Faz 4A motoru bitirdi ama motor **boşa çalışıyor**: puanlayacak gerçek adayı yok,
`POST /generations` hâlâ `stub_generator`'ın ürettiği sahte playlist'i döndürüyor.

Bu fazın işi üç şey:

1. Kullanıcının Spotify kataloğundan **gerçek aday parçalar** üretmek.
2. Adayları **parça düzeyinde** ayrıştırmak — 4A'nın bilinen zaafı: etiketler sanatçı
   düzeyinde, aynı sanatçının akustik ve canlı kaydı aynı vektörü taşıyor
   (`recommendation/models.py` docstring'inde yazılı).
3. Motoru gerçek üretim akışına bağlamak ve `stub_generator`'ı silmek.

Faz sonunda `POST /generations` uçtan uca gerçek bir playlist üretiyor olacak.

### 1.1 Bu fazın kapsamı DIŞINDA kalanlar (gerekçeleriyle)

Aşağıdakiler `C:\Users\sedat\Downloads\RECOMMENDATION_ENGINE.md` dokümanında öneriliyor
ve bilinçli olarak bu fazın dışında bırakıldı. Hiçbiri "unutuldu" değil.

| Dışarıda | Gerekçe |
|---|---|
| **MusicBrainz parça/albüm düzeyi zenginleştirme** | Ana aday kaynağımız `albums/{id}/tracks` ve bu uç **sadeleştirilmiş** track nesnesi döndürüyor: `external_ids` yok, yani **ISRC yok**. ISRC'siz MusicBrainz eşleşmesi ad+süre bulanık eşleştirmesine düşer ve "kanonik veri" avantajı tam orada kaybolur. Yeni tablo + yeni iş tipi + worker değişikliği maliyetine karşılık marjinal düzeltme kalıyor. Sürüm bilgisinin çoğunu Spotify bedavaya veriyor (§4). |
| **MusicBrainz artist relationship'lerinden aday üretimi** | Gerçekten yeni sanatçıya açılan kapı olarak değerli, ama sanatçı başına 1 istek/sn ve yeni kuyruk makinesi gerektiriyor. `search` + `genre:` filtresi aynı boşluğu (kaldırılan `related-artists`) ağ bütçesi içinde dolduruyor. Önce hattın uçtan uca çalıştığını kanıtlayalım. → Faz 4C |
| **Era / yayın yılı sinyali** | `PromptIntent`'te yıl veya era alanı **yok** (`app/schemas/intent.py`). Tüketicisi olmayan sinyal üretmek ölü kod olurdu — 2C/3'te aynı hataya karşı açıkça uyarılmıştı. Era isteniyorsa önce Faz 3'ün intent şeması genişlemeli. |
| **Taste cluster (k-means)** | `UserProfile`'a dokunuyor ve profil onay ekranıyla aynı işin parçası. → Faz 4C |
| **Profil onay ekranı, correction sinyalleri, feedback şeması** | Mobil UI işi; ayrı spec hak ediyor. → Faz 4C |
| **MusicBrainz dump / mirror** | Kullanıcı kararı (2026-08-08): MVP'de Web Service + sıkı cache; dump veya mirror kurulmayacak. |
| **MusicBrainz tag / genre / rating verisi** | CC-BY-NC-SA 3.0. Ürün ticari kabul ediliyor (kullanıcı kararı: "şimdilik değil, ileride olabilir" → pratikte ticari gibi davranılıyor). 2C'nin Wikidata `P136` (CC0) kararı geçerli. |

---

## 2. Lisans ve kaynak kararı (2026-08-08'de teyit edildi)

Ürünün ticarileşme ihtimali var, dolayısıyla **NC lisanslı hiçbir veri ingest
edilmiyor**. MusicBrainz dump'ları lisans olarak ikiye ayrılıyor:

| Dump | Lisans | Bizde |
|---|---|---|
| `mbdump.tar.bz2` (artist, release, recording, ISRC, ilişkiler) | **CC0** | Kullanılabilir |
| `mbdump-derived.tar.bz2` (tag, genre, rating, annotation) | **CC-BY-NC-SA 3.0** | ❌ |
| Diğer tüm dump'lar | CC-BY-NC-SA 3.0 | ❌ |

Bu, 2C'de verilen kararı doğruluyor ve değiştirmiyor: kimlik MusicBrainz **core**'dan
(CC0), semantik etiket Wikidata `P136`'dan (CC0), mood/energy `genre_priors.v1.json`
ile genre'dan türetiliyor.

Erişim biçimi: **Web Service + PostgreSQL cache** (mevcut 2C mimarisi). Dump veya
mirror kurulmuyor — ihtiyacımız tüm MusicBrainz kataloğu değil, kullanıcının hesabından
gelen sınırlı kayıt kümesi. `metadata/musicbrainz.py` zaten `inc=tags` / `inc=genres`
istemiyor; bu faz o dosyaya dokunmuyor.

---

## 3. Mimari

### 3.1 Korunacak değişmez

`app/services/recommendation/` **saf** kalır: ağ yok, veritabanı yok, deterministik.
4A'nın bilinçli kararı (`engine.py`, `profile.py` docstring'leri) ve test
edilebilirliğin tamamı buna dayanıyor. Aday üretimi ağ işi olduğu için oraya girmez.

### 3.2 Yeni ve değişen modüller

```
app/services/recommendation/            [SAF]
  track_semantics.py         YENİ   sanatçı vektörü + sürüm sinyalleri → parça vektörü
  (diğerleri değişmiyor)

app/services/generation/                [YENİ paket — I/O ve orkestrasyon]
  candidates.py              YENİ   aday kaynaklarının fan-out'u, ağ bütçesi
  pipeline.py                YENİ   uçtan uca akış; stub_generator'ın yerini alır
  errors.py                  YENİ

app/repositories/{protocols,memory,sql}.py  confidence_by_provider_id()  YENİ metot
app/services/catalog/matching.py        extract_version_signals()  YENİ fonksiyon
app/services/music/models.py            ProviderTrack + album_type/release_date/explicit
app/services/spotify/normalize.py       yeni alanları okuma
app/services/spotify/catalog.py         get_artist_albums(), get_album_tracks()
app/api/v1/generations.py               pipeline'a bağlanma
app/services/playlists/stub_generator.py   SİLİNİYOR

packages/domain-data/track_modifiers.v1.json   YENİ
```

### 3.3 Veri akışı

```
POST /generations
  ├─ rate limit (mevcut)
  ├─ PromptInterpreter (Faz 3)                     → PromptIntent
  └─ generation.pipeline.run()
       1. streaming_connections (DB)               → Spotify access token
          └─ bağlantı yoksa → 409, akış burada biter (§7.1)
       2. listening_snapshots (DB)                 → Snapshot[]
       3. artist_identities ⋈ artist_metadata (DB) → tags_by_artist, confidence_by_artist
          İki tablo gerekli: adaylar Spotify artist id taşıyor, metadata MBID
          anahtarlı. artist_identities aradaki köprü; mbid'i NULL olan satır
          (negatif cache) etiketsiz sanatçı demek, hata değil.

          PLAN YAZARKEN BULUNAN EKSİK: depoda `tags_by_provider_id` var ama
          confidence'ın karşılığı yok. Confidence'sız `build_profile` her sanatçıya
          0.0 verir ve `taste` toplamı `weight × tag_weight × confidence` olduğu için
          zevk vektörü tamamen boşalır — motor sessizce çalışır ama zevki hiç
          dikkate almaz. `confidence_by_provider_id` eklenmesi zorunlu.
       4. profile.build_profile()                  → UserProfile              [SAF]
       5. candidates.collect(token, profile, intent, budget)
                                                   → RawCandidate[]           [Spotify I/O]
       6. track_semantics.build(raw, tags_by_artist, confidence_by_artist)
                                                   → CandidateTrack[]         [SAF]
       7. engine.generate_playlist(request)        → RecommendationResult     [SAF]
       8. generated_playlists + items'a yazım      → Generation
```

Adım 4, 6 ve 7 saf; ağ yalnızca 5'te, veritabanı yalnızca 1–3 ve 8'de. Bu ayrım
kasıtlı: hattın kalite mantığının tamamı ağsız test edilebilir.

---

## 4. Parça düzeyi semantik katman

### 4.1 Sorun

4A'da `CandidateTrack.tags` sanatçı düzeyinde. Bir sanatçının akustik kaydıyla canlı
kaydı aynı vektörü taşıyor, dolayısıyla `sequencing`'in intensity eğrisi ikisini
ayıramıyor ve `prompt_similarity` "sakin bir şey" isteğine canlı kaydı da aynı puanla
veriyor. Gerçek bir hassasiyet kaybı.

### 4.2 Kaynak: Spotify, ek ağ maliyeti sıfır

| Sinyal | Nereden | Kapsam |
|---|---|---|
| Parça adı sürüm ekleri (`- Acoustic`, `(Live)`, `- Remix`) | mevcut yanıt | %100 |
| Albüm adı (`... (Unplugged)`, `Live at ...`) | mevcut yanıt | %100 |
| `album_type` (`album` / `single` / `compilation`) | mevcut yanıt, okunmuyordu | %100 |
| Süre | mevcut yanıt | %100 |
| `explicit` | mevcut yanıt, okunmuyordu | %100 |

`catalog/matching.py` bu bilgiyi zaten tanıyor ama **atmak** için: `strip_version_suffix`
eşleştirme öncesi sadeleştirme yapıyor ve `_VERSION_WORDS` regex'i orada duruyor.
İhtiyacımız olan aynı regex ailesinin *çıkaran* kardeşi:

```python
def extract_version_signals(track_name: str, album_name: str | None) -> frozenset[str]
```

`_VERSION_WORDS` genişleyecek: `acoustic`, `unplugged`, `instrumental`, `remix`,
`demo`, `session` şu an listede yok.

**`strip_version_suffix` davranışı değişmiyor.** 2D'nin katalog eşleştirmesi ona
dayanıyor ve o testler yeşil kalmalı; yeni fonksiyon aynı regex'leri okur, paylaşmaz.

### 4.3 Düzelticiler

Parça vektörü = sanatçı vektörünün kopyası + sürüm düzelticileri + yeniden
normalizasyon. **Yeni ontoloji boyutu icat edilmiyor**; düzelticiler yalnızca
`music_ontology.v2.json`'daki mevcut 53 etikete dokunuyor.

| Sinyal | Etki |
|---|---|
| `acoustic`, `unplugged` | `calm`↑ `mellow`↑ `intimate`↑ · `intense`↓ `energetic`↓ |
| `live` | `energetic`↑ `uplifting`↑ · `focus`↓ `study`↓ `sleep`↓ |
| `remix`, `club mix`, `extended mix` | `electronic`↑ `driving`↑ `party`↑ |
| `instrumental` | `focus`↑ `study`↑ |
| `demo` | `lo_fi`↑ `intimate`↑ |
| `remaster`, `deluxe`, `radio edit`, `mono`, `stereo`, `bonus track`, `anniversary`, `single/album version` | **semantik olarak nötr** — yalnızca kimlik ve dedup için |

Son satır önemli: bunlar sürüm eki ama *semantik* sürüm eki değil. Remaster'a intensity
deltası vermek kalibre edilmemiş gürültü eklemek olurdu.

Delta değerleri **kodda değil** `packages/domain-data/track_modifiers.v1.json`'da —
4A'nın `scoring_config.v1.json` ilkesinin aynısı, Faz 6 kalibrasyonu bunlara da dokunacak.

### 4.4 Confidence

```
tag_confidence = artist_metadata.confidence × version_penalty

version_penalty = 0.85   düzeltici uygulandıysa (yalnız ad sezgisi, gürültülü)
                = 1.00   sinyal yoksa veya sinyal semantik olarak nötrse
```

Vektörü gürültülü bir sezgiyle değiştirdiysek ona daha az güveniyoruz. Ceza değeri de
`track_modifiers.v1.json`'da.

`0.85` kalibre edilmemiş bir başlangıç değeri; Faz 6'da golden dataset ile ayarlanacak
listeye giriyor.

---

## 5. Aday üretimi

### 5.1 Ölçülmüş uç durumu (2026-08-08)

| Uç | Durum |
|---|---|
| `artists/{id}/albums` | 200 |
| `albums/{id}/tracks` | 200 (sadeleştirilmiş track: ISRC yok) |
| `me/tracks` | 200 |
| `search` (`genre:`, `year:` filtreleriyle) | 200 |
| `artists/{id}/top-tracks` | **403 — kaldırıldı** |
| `related-artists` | **403 — kaldırıldı** |
| `GET /v1/tracks?ids=` (toplu) | **403 — Şubat 2026 migrasyonunda kaldırıldı** |

Toplu uçun kaldırılması aday üretiminin şeklini belirliyor: parça başına çağrı
yapılamaz. Bu yüzden adaylar **albüm listelerinden** toplanıyor — `albums/{id}/tracks`
tek çağrıda albümün tüm parçalarını veriyor.

**Uygulamada ölçülecek:** `GET /v1/albums?ids=` (20 albüm/çağrı, yanıtta parçaların ilk
sayfası da geliyor) Şubat 2026 migrasyonundan sağ çıktı mı. Çıktıysa albüm başına çağrı
20'ye bölünür ve bütçe belirgin şekilde rahatlar. Çıkmadıysa §5.3'teki plan aynen geçerli.

### 5.2 Kaynaklar (öncelik sırasıyla)

1. **Kullanıcının sanatçı kataloğu.** Top artist'ler → `artists/{id}/albums` →
   `albums/{id}/tracks`. Deep cut'ların geldiği yer; `artists/{id}/top-tracks`
   kaldırıldığı için zaten tek yol bu.
2. **Kayıtlı şarkılar** (`me/tracks`). Tanıdık taraf: `discovery_ratio` düşük olduğunda
   listeyi taşıyan adaylar. Ayrıca `known_track_ids`'i besliyor.
3. **Tag komşuluğu araması.** `search` + `genre:` filtresi; genre'lar kullanıcının taste
   vektörünün ve `intent.preferred_genres`'ın en güçlü etiketlerinden türetiliyor.
   **Kritik kaynak:** `related-artists` 403 olduğundan gerçekten yeni sanatçıya açılan
   tek kapı bu.

Kaynaklar bu sırayla çalışıyor ve her biri kendi payını ağ bütçesinden alıyor.

### 5.3 Ağ bütçesi

Üretim başına sabit bir çağrı üst sınırı var. Kaynaklar sırayla denenir; bütçe bitince
durulur ve `RecommendationResult.metadata`'ya kaynak kırılımıyla birlikte
`budget_exhausted` yazılır.

Gerekçe: bütçesiz bir fan-out `POST /generations`'ı dakikalara çıkarır. Sessizce az aday
üretip "havuz küçüktü" demek ise teşhis edilemez — 4A'nın `short_by` ve `filtered`
raporlama ilkesinin aynısı.

Somut değerler **ayrı bir dosyada**: `packages/domain-data/candidate_config.v1.json`.
`scoring_config.v1.json`'a konmuyor — onu `recommendation/config.py` okuyor ve o paket
saf; ağ bütçesini oraya koymak saf katmanı I/O yapılandırmasına bağlardı.

```
max_spotify_calls        60      # eşzamanlılık 5 ile ~12 sn
albums_per_artist        3       # album_type='album' önceliği, single/compilation sonra
max_artists              20      # affinity'ye göre en güçlüler
target_candidate_pool    400
```

Hepsi kalibre edilmemiş başlangıç değerleri; uygulama sırasında gerçek kullanıcı
verisiyle ölçülüp düzeltilecek ve Faz 6 kalibrasyon listesine giriyor.

### 5.4 Dedup

Aynı parça birden çok kaynaktan gelebilir (albümde ve kayıtlılarda). Tekilleştirme
`provider_track_id` ile, ardından `catalog/matching.py`'nin `name_key`'i ile: aynı
şarkının remaster'ı ve orijinali iki ayrı aday olmamalı. Çakışmada `album_type='album'`
olan sürüm kazanır — compilation ve single sürümleri genelde aynı kaydın tekrarı.

---

## 6. Motorla sözleşme

`RecommendationRequest` 4A'da tanımlandı ve **değişmiyor**. `pipeline` onu kuruyor:

- `user_profile` ← `profile.build_profile(snapshots, tags_by_artist, confidence_by_artist)`
- `prompt_intent` ← Faz 3
- `candidates` ← `track_semantics.build(...)`
- `playlist_length` ← `intent.playlist_length` (4A notu: ikisi eşitlenmeli)

4A'nın hiçbir dosyası bu fazda değişmiyor. Değişirse 4A'nın 85 testi bunu yakalar.

---

## 7. Hata yönetimi

### 7.1 Sınır durumları

| Durum | Davranış |
|---|---|
| Spotify bağlantısı yok | **409**, Türkçe mesaj: Spotify hesabını bağla |
| Access token geçersiz / yenilenemiyor | 409, yeniden bağlanma mesajı |
| Snapshot yok (hiç senkron yapılmamış) | 409, önce dinleme verisi senkronu |
| Zenginleştirilmiş sanatçı yok | Akış devam eder; tüm adaylar `tag_confidence=0`, `metadata.reason='no_artist_metadata'` |
| Spotify bir kaynakta hata verdi | O kaynak atlanır, diğerleri devam eder; `metadata`'ya yazılır |
| Ağ bütçesi bitti | Durulur, `metadata.budget_exhausted=true` |
| Aday üretilemedi | Motor zaten `reason='no_candidates'` döndürüyor (4A) |

**Motorun istisna fırlatmama garantisi korunuyor.** `pipeline` de üretim akışını
düşürmüyor: yalnızca §7.1'in ilk üç satırı (kullanıcının düzeltebileceği durumlar)
hata üretiyor, geri kalan her şey sonuç + sebep kodu.

**HTTP katmanı ayrımı.** `pipeline` `HTTPException` fırlatmıyor — `fastapi` bağımlılığı
servis katmanına girmemeli. İlk üç satır için `generation/errors.py`'den alan hatası
(`StreamingConnectionMissing`, `ProviderAuthExpired`, `NoListeningData`) fırlatılıyor;
409'a çeviren yer `api/v1/generations.py`. Diğer servislerdeki `errors.py` deseninin
aynısı.

### 7.2 `stub_generator` siliniyor

`app/services/playlists/stub_generator.py` ve `generations.py`'deki çağrısı kaldırılıyor.
Spotify bağlantısı olmayan kullanıcı artık 409 alıyor.

Bu, "anahtarsız kurulum çalışmaya devam eder" ilkesinden **bilinçli bir sapma**:
üretim akışının tamamı katalog okumasına dayanıyor ve katalogsuz sahte playlist
döndürmek, çalışıyor görünen bir yalan üretmek olurdu. LLM tarafındaki `fallback_intent`
korunuyor — o gerçekten anahtarsız çalışabilen bir yol.

---

## 8. Test

### 8.1 Saf katman (ağsız, deterministik)

- `test_track_semantics.py` — düzelticilerin her biri, nötr sürüm eklerinin vektörü
  değiştirmediği, yeniden normalizasyon, confidence cezası, sinyalsiz parçanın sanatçı
  vektörünü aynen aldığı.
- `test_catalog_matching.py` (mevcut) — `extract_version_signals` eklenir;
  `strip_version_suffix` testleri **değişmeden geçmeli**.

### 8.2 Aday üretimi (sahte transport ile)

- `test_generation_candidates.py` — kaynak öncelik sırası, ağ bütçesinin aşılmadığı,
  bir kaynağın hata vermesinin diğerlerini düşürmediği, dedup, `album_type` önceliği.

### 8.3 Hat (uçtan uca, sahte Spotify)

- `test_generation_pipeline.py` — §7.1'in her satırı, 409 durumları, `metadata`
  kırılımının doldurulduğu.

### 8.4 Golden dataset genişletmesi

`test_recommendation_golden.py`'ye parça düzeyi **davranış iddiaları** ekleniyor
(4A'nın ilkesi: sabit parça listesi değil, iddia):

- Aynı sanatçının akustik ve canlı kaydı **farklı** intensity alıyor.
- "Sakin bir şeyler" promptunda aynı sanatçının akustik kaydı canlı kaydının önüne
  geçiyor.
- Remaster eki vektörü **değiştirmiyor** (nötr sınıf gerçekten nötr).
- `focus` bağlamlı promptta canlı kayıt ilk üçe girmiyor.

**4A'nın mevcut dokuz iddiası değişmeden geçmeli.** Davranış iddiası olarak
yazıldıkları için parça düzeyi katman eklendiğinde kırılmamaları gerekiyor; kırılırlarsa
düzelticiler fazla agresif demektir ve bu bir bulgu olur.

---

## 9. Migration

**Yeni tablo yok.** Bu faz şemaya dokunmuyor: parça düzeyi katman türetilmiş ve
istek anında hesaplanıyor, cache'lenmiyor. `enrichment_jobs.entity_type` CHECK'i de
olduğu gibi kalıyor (`IN ('artist')`).

Cache'leme ihtiyacı ölçümle ortaya çıkarsa ayrı bir iş olarak ele alınır — şu an
gerekçesi yok, saf hesap ucuz.

---

## 10. Uygulama sırası

1. `ProviderTrack` genişletmesi + `normalize.py` (`album_type`, `release_date`, `explicit`)
2. `extract_version_signals` + `_VERSION_WORDS` genişletmesi + testleri
3. `track_modifiers.v1.json` + `track_semantics.py` + testleri
4. `spotify/catalog.py`: `get_artist_albums`, `get_album_tracks` (+ `GET /v1/albums?ids=` ölçümü)
5. `generation/candidates.py` + ağ bütçesi + testleri
6. `generation/pipeline.py` + testleri
7. `generations.py` bağlama, `stub_generator` silme
8. Golden dataset genişletmesi
9. Gerçek Spotify hesabıyla uçtan uca doğrulama; bütçe sabitlerinin ölçülmesi

---

## 11. Başarı ölçütü

- `POST /generations` gerçek bir kullanıcı için gerçek bir playlist döndürüyor.
- `stub_generator` depoda yok.
- 4A'nın 85 testi ve dokuz golden iddiası değişmeden geçiyor.
- `ruff` ve `pyright` sıfır hata.
- Bir üretim ölçülmüş bir ağ bütçesi içinde tamamlanıyor ve süresi kaydedilmiş.
