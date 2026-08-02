# AI Destekli Kişisel Müzik Öneri Uygulaması — MVP

## 1. Ürün Özeti

Bu proje, kullanıcının streaming servisindeki dinleme aktivitelerini analiz eden ve kullanıcının doğal dilde yazdığı isteği yorumlayarak kişiselleştirilmiş playlistler üreten bir mobil uygulamadır.

Uygulamanın temel farkı, şarkı seçimini doğrudan bir LLM'e yaptırmamasıdır.

- LLM yalnızca kullanıcının promptunu yapılandırılmış tercihlere dönüştürür.
- Asıl öneri motoru matematiksel ve ölçülebilir bir algoritmaya dayanır.
- Kullanıcının dinleme geçmişi, sanatçı tercihleri, yakın dönem davranışları, keşif isteği ve prompttan çıkarılan hedefler birlikte değerlendirilir.

Ana ürün vaadi:

> Kullanıcının ne dinlediğini ve o anda ne hissettiğini birlikte değerlendirerek anlamlı, kişisel ve akışlı playlistler üretmek.

---

## 2. MVP Hedefi

MVP'nin amacı, aşağıdaki temel hipotezi doğrulamaktır:

> Kullanıcılar yalnızca algoritmik öneriler değil, kendi ruh hâllerini ve niyetlerini ifade edebildikleri kişiselleştirilmiş playlist deneyimleri ister.

İlk sürümde odak yalnızca şu akışta olacaktır:

1. Kullanıcı uygulamaya giriş yapar.
2. Spotify hesabını bağlar.
3. Uygulama kullanıcının yakın dönem dinleme verilerini alır.
4. Kullanıcı doğal dilde bir playlist isteği yazar.
5. LLM bu isteği yapılandırılmış bir müzik niyetine dönüştürür.
6. Matematiksel öneri motoru aday şarkıları skorlar.
7. Sistem çeşitlilik ve geçiş kurallarına göre playlisti oluşturur.
8. Kullanıcı sonucu inceler.
9. Playlist Spotify hesabına kaydedilir.

---

## 3. Hedef Kullanıcı

İlk hedef kullanıcı profili:

- Aktif biçimde Spotify kullanan
- Playlist oluşturmayı seven
- Müzik üzerinden ruh hâlini ifade eden
- Yeni müzik keşfetmek isteyen
- Mevcut streaming önerilerini fazla genel veya mekanik bulan
- Indie, alternatif, pop, rock, elektronik ve benzeri türlerde düzenli dinleme yapan kullanıcılar

MVP belirli bir müzik türüyle sınırlandırılmayacaktır ancak ilk test kitlesi kişisel playlist kullanımına yatkın kullanıcılardan oluşmalıdır.

---

## 4. Ana Kullanıcı Hikâyeleri

### 4.1 Hesap oluşturma

Kullanıcı olarak:

- E-posta, Google veya Apple hesabımla giriş yapmak istiyorum.
- Oturumumun güvenli biçimde saklanmasını istiyorum.

### 4.2 Spotify bağlantısı

Kullanıcı olarak:

- Spotify hesabımı uygulamaya bağlamak istiyorum.
- Uygulamanın hangi verilere eriştiğini görmek istiyorum.
- İstediğim zaman Spotify bağlantısını kaldırmak istiyorum.

### 4.3 Prompt ile playlist üretme

Kullanıcı olarak:

- Nasıl hissettiğimi veya nasıl bir playlist istediğimi doğal dilde yazmak istiyorum.
- Örneğin şu tarz istekler verebilmek istiyorum:
  - "Gece yürürken dinlemelik, hüzünlü ama tamamen karanlık olmayan bir şey."
  - "Son zamanlarda dinlediklerime yakın ama çoğunu bilmediğim şarkılardan oluşsun."
  - "Yavaş başlayıp sonlara doğru yoğunlaşan bir playlist hazırla."
  - "Bu ay dinlediklerimden yola çık ama aynı sanatçıları çok tekrar etme."

### 4.4 Playlist sonucu

Kullanıcı olarak:

- Oluşturulan playlistin adını, açıklamasını ve şarkılarını görmek istiyorum.
- Playlistin neden bana uygun bulunduğunu kısa bir özetle görmek istiyorum.
- Sonucu Spotify hesabıma kaydetmek istiyorum.

### 4.5 Geri bildirim

Kullanıcı olarak:

- Playlisti beğenip beğenmediğimi belirtebilmek istiyorum.
- Tek tek şarkılar için beğendim, beğenmedim veya bu sanatçıdan daha az öner seçeneklerini kullanmak istiyorum.
- Aynı promptu daha tanıdık, daha keşif odaklı, daha enerjik veya daha karanlık biçimde yeniden oluşturmak istiyorum.

### 4.6 Geçmiş

Kullanıcı olarak:

- Daha önce oluşturduğum playlistleri görmek istiyorum.
- Hangi promptla oluşturulduğunu görmek istiyorum.
- Daha önceki bir üretimi tekrar açmak istiyorum.

---

## 5. MVP Kapsamı

### 5.1 Dahil olan özellikler

- Mobil uygulama
- iOS ve Android desteği
- Basit web çıktısı için altyapı uyumluluğu
- Supabase Auth ile kullanıcı hesabı
- Spotify OAuth bağlantısı
- Spotify yakın dönem dinleme verilerinin alınması
- Kullanıcının top track ve top artist verilerinin alınması
- Spotify kimliklerinin ISRC ve normalize edilmiş sanatçı/parça bilgileriyle zenginleştirilmesi
- Last.fm etiketleri ve benzer sanatçı verileriyle bağımsız metadata katmanı
- MusicBrainz ile kimlik eşleştirme ve katalog normalizasyonu
- Kullanıcı promptunun LLM ile yapılandırılması
- Matematiksel öneri motoru
- Metadata ve kullanıcı grafiğine dayalı aday şarkı üretimi
- Şarkı skorlaması
- Çeşitlilik filtresi
- Semantik yoğunluk eğrisine dayalı basit playlist sıralama algoritması
- Sonuç ekranı
- Spotify'da playlist oluşturma
- Kullanıcı geri bildirimi
- Üretim geçmişi
- Temel hata yönetimi
- Temel kullanım analitiği

### 5.2 MVP dışında kalan özellikler

Aşağıdaki özellikler ilk sürüme dahil değildir:

- Apple Music entegrasyonu
- YouTube Music entegrasyonu
- Uygulama içi tam şarkı playback
- Sosyal takip sistemi
- Arkadaşlarla ortak playlist
- Mesajlaşma
- Günlük ruh hâli takibi
- Gelişmiş aylık ve yıllık analizler
- Otomatik günlük playlistler
- Collaborative filtering
- Kullanıcılar arası benzerlik modeli
- Makine öğrenmesi model eğitimi
- Premium abonelik sistemi
- Masaüstüne özel web paneli
- Offline kullanım
- Gelişmiş bildirim sistemi

---

## 6. Temel Ekranlar

### 6.1 Splash ve onboarding

- Uygulama logosu
- Ürün değer önerisi
- Giriş veya hesap oluşturma

### 6.2 Ana sayfa

- Prompt giriş alanı
- Örnek promptlar
- Son üretimler
- Spotify bağlantı durumu

### 6.3 Spotify bağlantı ekranı

- Bağlantı başlatma
- İstenen izinlerin açıklaması
- Bağlantı durumu
- Bağlantıyı kaldırma

### 6.4 Playlist oluşturma ekranı

- Serbest metin prompt alanı
- Opsiyonel hızlı kontroller:
  - Tanıdık / keşif odaklı
  - Sakin / enerjik
  - Kısa / uzun
  - Akıcı / sürprizli

### 6.5 Üretim ekranı

- İşlem durumu
- Prompt analizi
- Aday oluşturma
- Skorlama
- Playlist düzenleme

Kullanıcıya teknik ayrıntılar gösterilmek zorunda değildir; yalnızca güven veren kısa durum metinleri gösterilmelidir.

### 6.6 Sonuç ekranı

- Playlist adı
- Playlist açıklaması
- Kapak görseli veya otomatik gradient
- Şarkı listesi
- Sanatçı ve albüm bilgileri
- Tahmini süre
- Spotify'a kaydet butonu
- Yeniden üretme seçenekleri
- Genel beğeni geri bildirimi

### 6.7 Geçmiş ekranı

- Önceki üretimler
- Prompt özeti
- Tarih
- Playlist durumu

### 6.8 Profil ve ayarlar

- Kullanıcı bilgileri
- Spotify bağlantısı
- Veri ve gizlilik seçenekleri
- Hesaptan çıkış
- Hesabı silme

---

## 7. Prompt Analizi

LLM yalnızca kullanıcının doğal dilde yazdığı isteği yapılandırılmış bir formata dönüştürür.

Örnek çıktı:

```json
{
  "moods": {
    "melancholic": 0.8,
    "hopeful": 0.35,
    "intimate": 0.7
  },
  "energy_curve": {
    "start": 0.2,
    "end": 0.55,
    "shape": "gradual_rise"
  },
  "discovery_ratio": 0.45,
  "familiarity_ratio": 0.55,
  "contexts": ["late_night", "walking"],
  "preferred_genres": ["indie_folk", "slowcore"],
  "excluded_genres": [],
  "reference_artists": ["Phoebe Bridgers"],
  "excluded_artists": [],
  "playlist_length": 25,
  "explicit_content_allowed": true
}
```

LLM'nin yapmaması gerekenler:

- Doğrudan şarkı listesi üretmek
- Var olmayan şarkılar önermek
- Kullanıcı zevk skorunu hesaplamak
- Playlist sıralamasına tek başına karar vermek
- Psikolojik teşhis yapmak

---

## 8. Öneri Motoru — MVP Yaklaşımı

İlk sürümde content-based ve kullanıcı geçmişine dayalı bir öneri sistemi kullanılacaktır.

### 8.1 Kullanıcı profili

Kullanıcı profili şu sinyallerden oluşturulur:

- Yakın zamanda dinlenen parçalar
- Top track verileri
- Top artist verileri
- Sanatçı tekrar sıklığı
- Dinleme zamanının güncelliği
- Daha önce üretilen playlistlere verilen geri bildirimler
- Beğenilen ve reddedilen parçalar

### 8.2 Zaman ağırlığı

Yakın zamanda dinlenen içerikler daha yüksek ağırlık almalıdır.

Örnek:

```text
interaction_weight = base_weight * exp(-lambda * days_since_interaction)
```

### 8.3 Spotify API bağımlılık sınırı

Spotify, 27 Kasım 2024 itibarıyla yeni uygulamaların `Audio Features`, `Audio Analysis`, `Recommendations` ve `Related Artists` gibi endpointlere erişimini kısıtlamıştır. Bu nedenle MVP aşağıdaki verilere **bağımlı olmayacaktır**:

- `energy`
- `tempo`
- `valence`
- `danceability`
- Spotify Recommendations
- Spotify Related Artists

Spotify'ın rolü şu alanlarla sınırlandırılır:

- Kullanıcı yetkilendirme
- Recently played ve top items gibi izin verilen kullanıcı sinyalleri
- Katalog araması ve parça doğrulaması
- ISRC, sanatçı, albüm ve süre gibi temel metadata
- Playlist oluşturma ve Spotify'a dışa aktarma

Uygulama başlangıcında bir `SpotifyCapabilityCheck` çalıştırılmalı ve kullanılabilir endpointler kaydedilmelidir. Spotify tarafındaki erişim değişiklikleri recommendation engine'i kırmamalıdır.

### 8.4 Metadata zenginleştirme katmanı

Öneri motoru Spotify'a özgü metadata ile doğrudan çalışmayacaktır. Tüm parça ve sanatçılar sağlayıcıdan bağımsız ortak modellere normalize edilir.

MVP metadata kaynakları:

1. **Spotify:** kullanıcı aktivitesi, katalog kimliği, ISRC ve temel parça bilgileri
2. **MusicBrainz:** canonical recording/artist eşleştirmesi ve kimlik normalizasyonu
3. **Last.fm:** artist/track tags, benzer sanatçılar ve topluluk tabanlı semantik sinyaller
4. **Uygulama içi sinyaller:** dinleme sıklığı, güncellik, kullanıcı feedback'i ve birlikte görülme ilişkileri

Her metadata alanı kaynak ve güven skoru ile tutulmalıdır:

```json
{
  "tags": [
    { "value": "slowcore", "weight": 0.82, "source": "lastfm" },
    { "value": "melancholic", "weight": 0.61, "source": "derived" }
  ],
  "identity_confidence": 0.94,
  "sources": ["spotify", "musicbrainz", "lastfm"]
}
```

Eşleştirme önceliği:

```text
ISRC exact match
→ MusicBrainz recording match
→ normalized artist + track + duration match
→ düşük güven: adaydan çıkar veya manuel inceleme kuyruğu
```

Last.fm veya MusicBrainz geçici olarak erişilemezse sistem cache'teki metadata ile devam eder. Metadata bulunmayan parçalar yalnızca taste ve artist affinity skorlarıyla değerlendirilebilir; `prompt_similarity` hesaplamasında nötr değer alır.

### 8.5 Aday üretimi

Aday parçalar şu kaynaklardan üretilir:

- Kullanıcının sevdiği sanatçıların katalogdaki diğer parçaları
- Last.fm benzer sanatçı grafiği
- Kullanıcının dinleme geçmişinden oluşturulan artist co-occurrence grafiği
- Prompttan çıkarılan genre/mood tag'leriyle Spotify katalog araması
- Referans sanatçıların Last.fm tag ve benzerlik komşuları
- Kullanıcının kayıtlı parçaları ve mevcut playlistlerindeki sanatçı kümeleri
- Daha önce dinlenmemiş veya az dinlenmiş parçalar

Spotify `Related Artists` ve `Recommendations` endpointleri aday üretiminde kullanılmayacaktır.

### 8.6 Prompt ↔ şarkı benzerliği

LLM promptu kontrollü bir ontology'ye dönüştürür. Serbest biçimli mood ve genre değerleri doğrudan skora sokulmaz.

Örnek normalize intent:

```json
{
  "semantic_tags": {
    "melancholic": 0.85,
    "intimate": 0.75,
    "slowcore": 0.65,
    "hopeful": 0.30
  },
  "intensity_curve": {
    "start": 0.20,
    "end": 0.55,
    "shape": "gradual_rise"
  }
}
```

Her şarkı için `track_semantic_vector` şu verilerden üretilir:

- Last.fm track tags
- Last.fm artist tags
- Kullanıcının o sanatçı ve şarkıyla etkileşimleri
- Albüm, sanatçı ve parça adından türetilen düşük ağırlıklı metin sinyalleri
- Uygulama içinde zamanla biriken feedback etiketleri

MVP'de sabit bir etiket sözlüğü ve alias tablosu kullanılacaktır:

```text
sad, melancholic, melancholy → melancholic
calm, mellow, soft → calm
intense, chaotic, explosive → intense
```

Benzerlik:

```text
prompt_similarity = weighted_cosine(
    prompt_semantic_vector,
    track_semantic_vector,
    tag_confidence
)
```

Bir şarkının yeterli semantik metadata'sı yoksa:

```text
prompt_similarity = neutral_score
prompt_confidence  = low
```

Düşük güvenli parçalar, playlistin keşif kotasının küçük bir bölümünde kullanılabilir; ana gövdeyi oluşturamaz.

### 8.7 Temel skor

```text
final_score =
    taste_similarity      * 0.35
  + prompt_similarity     * 0.25
  + artist_affinity       * 0.15
  + recency_relevance     * 0.10
  + discovery_fit         * 0.10
  + popularity_fit        * 0.05
```

Her skorla birlikte `confidence_score` hesaplanmalıdır. Nihai sıralamada düşük metadata güveni ayrıca cezalandırılır:

```text
adjusted_score = final_score * (0.70 + 0.30 * confidence_score)
```

Ağırlıklar sabit kodlanabilir ancak konfigürasyon dosyasından yönetilmelidir.

### 8.8 Çeşitlilik

Aynı sanatçı, albüm veya semantik olarak çok yakın parçaların fazla yer kaplaması engellenmelidir.

```text
MMR(track) =
  lambda * relevance(track)
  - (1 - lambda) * max_semantic_similarity(track, selected_tracks)
```

### 8.9 Playlist sıralama

MVP sıralaması fiziksel audio feature'lara değil, **semantik yoğunluk eğrisine** dayanır.

Her şarkı için yaklaşık `semantic_intensity` değeri şu tag'lerden türetilir:

- calm / ambient / soft → düşük
- driving / energetic / upbeat → orta-yüksek
- intense / chaotic / explosive → yüksek

Sıralama kriterleri:

- Prompttaki intensity curve
- Semantik tag geçişi
- Artist ve albüm tekrar aralığı
- Tanıdık ve keşif parçalarının dağılımı
- Açılış ve kapanış uygunluğu

```text
transition_cost =
    abs(intensity_a - intensity_b) * w1
  + semantic_distance(a, b)        * w2
  + repetition_penalty(a, b)       * w3
```

Gerçek tempo/BPM veya acoustic energy verisi ileride lisanslı ve güvenilir bir sağlayıcı bulunursa `AudioMetadataProvider` arayüzü üzerinden opsiyonel olarak eklenebilir. MVP kabul kriteri bunlara bağlı değildir.

### 8.10 Kritik dış bağımlılık riski ve çıkış planı

| Risk | MVP yaklaşımı | Çıkış planı |
|---|---|---|
| Spotify endpoint kapsamının daralması | Capability check ve adapter katmanı | Kullanıcı veri içe aktarma, farklı streaming provider |
| Last.fm rate limit veya veri kalitesi | Cache, confidence score, fallback adayları | Alternatif tag sağlayıcısı veya iç metadata tabanı |
| MusicBrainz eşleştirme hatası | ISRC önceliği ve güven eşiği | Düşük güvenli kaydı kullanmama |
| Metadata eksikliği | Nötr prompt skoru ve düşük güven cezası | Kullanıcı feedback'iyle zamanla zenginleştirme |
| Spotify extended access alınamaması | MVP'nin 5 kullanıcıyla development testine uygun tutulması | Kamu lansmanı öncesi erişim onayı veya provider stratejisi |

---

## 9. Veri Modeli — MVP

Önerilen temel tablolar:

### users

- id
- email
- display_name
- created_at
- updated_at

### streaming_connections

- id
- user_id
- provider
- provider_user_id
- encrypted_refresh_token
- access_token_expires_at
- scopes
- connected_at
- disconnected_at

### listening_snapshots

- id
- user_id
- provider
- snapshot_type
- captured_at

### listening_snapshot_items

- id
- snapshot_id
- provider_track_id
- provider_artist_id
- rank
- weight
- metadata_json

### generation_requests

- id
- user_id
- raw_prompt
- parsed_intent_json
- status
- created_at
- completed_at
- error_message

### generated_playlists

- id
- generation_request_id
- user_id
- title
- description
- provider_playlist_id
- overall_score
- created_at

### generated_playlist_items

- id
- playlist_id
- provider_track_id
- position
- relevance_score
- diversity_score
- transition_score
- explanation

### user_feedback

- id
- user_id
- playlist_id
- playlist_item_id
- feedback_type
- created_at

---

## 10. Ana API Endpointleri

### Auth ve kullanıcı

```text
GET    /api/v1/me
DELETE /api/v1/me
```

### Spotify

```text
GET    /api/v1/integrations/spotify/connect
GET    /api/v1/integrations/spotify/callback
GET    /api/v1/integrations/spotify/status
DELETE /api/v1/integrations/spotify
POST   /api/v1/integrations/spotify/sync
```

### Playlist üretimi

```text
POST   /api/v1/generations
GET    /api/v1/generations/{generation_id}
GET    /api/v1/generations
POST   /api/v1/generations/{generation_id}/retry
```

### Playlist işlemleri

```text
GET    /api/v1/playlists/{playlist_id}
POST   /api/v1/playlists/{playlist_id}/export/spotify
```

### Geri bildirim

```text
POST   /api/v1/playlists/{playlist_id}/feedback
POST   /api/v1/playlists/{playlist_id}/tracks/{track_id}/feedback
```

---

## 11. Başarı Kriterleri

MVP'nin başarılı kabul edilmesi için takip edilecek temel metrikler:

### Aktivasyon

- Spotify bağlantısını tamamlayan kullanıcı oranı
- İlk promptunu gönderen kullanıcı oranı
- İlk playlistini başarıyla oluşturan kullanıcı oranı

### Ürün kalitesi

- Playlist beğenme oranı
- Spotify'a kaydetme oranı
- Yeniden üretme oranı
- Tek tek şarkı reddetme oranı
- Kullanıcı başına ortalama üretim sayısı

### Retention

- 1 günlük geri dönüş
- 7 günlük geri dönüş
- 30 günlük geri dönüş

### Teknik metrikler

- Playlist üretim başarı oranı
- Ortalama üretim süresi
- Spotify API hata oranı
- LLM parse hata oranı
- Backend hata oranı

---

## 12. MVP Kabul Kriterleri

MVP tamamlanmış sayılacaktır, eğer:

- Kullanıcı iOS veya Android uygulamasına giriş yapabiliyorsa
- Spotify hesabını bağlayabiliyorsa
- Son dinleme verileri başarıyla alınabiliyorsa
- Kullanıcı prompt girebiliyorsa
- Prompt yapılandırılmış JSON'a dönüştürülebiliyorsa
- En az 15 parçalık bir playlist üretilebiliyorsa
- Aynı sanatçı tekrarı sınırlandırılabiliyorsa
- Playlist Spotify hesabına kaydedilebiliyorsa
- Kullanıcı playlist ve parça bazında geri bildirim verebiliyorsa
- Önceki üretimler görüntülenebiliyorsa
- Temel hata durumları kullanıcıya anlaşılır biçimde gösteriliyorsa

---

## 13. Geliştirme Sırası

### Faz 1 — Temel altyapı

- Tek repository içinde kesin monorepo yapısı
- Expo projesi
- FastAPI projesi
- Supabase kurulumu
- Auth akışı
- CI kontrolleri

### Faz 2 — Provider ve metadata entegrasyonu

- Spotify OAuth bağlantısı ve capability check
- Token yönetimi
- Top track, top artist ve recently played alma
- MusicBrainz kimlik eşleştirmesi
- Last.fm tag ve similar artist enrichment
- Metadata cache ve confidence modeli
- Spotify playlist oluşturma

### Faz 3 — Prompt analizi

- Provider-soyut LLM gateway ve varsayılan OpenAI entegrasyonu
- Structured output şeması
- Prompt doğrulama
- Hatalı çıktı fallback mekanizması

### Faz 4 — Recommendation engine

- Kullanıcı profili
- Aday üretimi
- Skorlama
- MMR çeşitlilik filtresi
- Playlist sıralama
- Unit testler

### Faz 5 — Mobil kullanıcı deneyimi

- Prompt ekranı
- Sonuç ekranı
- Geçmiş
- Geri bildirim
- Loading ve hata durumları

### Faz 6 — Stabilizasyon

- Logging
- Sentry
- Rate limiting
- Maliyet takibi
- Güvenlik kontrolleri
- TestFlight ve Android internal testing

---

## 14. AI ile Geliştirme İçin Kurallar

Bu proje AI destekli geliştirileceği için aşağıdaki kurallar korunmalıdır:

1. AI, mevcut mimariyi değiştirmeden önce gerekçe sunmalıdır.
2. Yeni dependency eklenmeden önce mevcut stack ile çözüm değerlendirilmelidir.
3. Recommendation engine kodu API katmanından bağımsız tutulmalıdır.
4. LLM hiçbir zaman doğrudan playlist üretmemelidir.
5. Tüm dış servis çıktıları doğrulanmalıdır.
6. Spotify track ve artist kimlikleri katalog üzerinden doğrulanmalıdır.
7. Tüm önemli algoritmalar unit test ile kapsanmalıdır.
8. API request ve response modelleri açıkça tanımlanmalıdır.
9. Gizli anahtarlar istemci koduna yazılmamalıdır.
10. Büyük dosyalar yerine küçük, tek sorumluluklu modüller tercih edilmelidir.
11. Spotify Audio Features, Audio Analysis, Recommendations veya Related Artists endpointlerine bağımlılık eklenmemelidir.
12. Her metadata alanı kaynak ve confidence bilgisiyle taşınmalıdır.
13. Her geliştirme adımı bu MVP kapsamıyla karşılaştırılmalıdır.
14. MVP dışı özellikler ayrı backlog maddesi olarak tutulmalıdır.

---

## 15. Sonraki Aşamalar İçin Backlog

- Apple Music entegrasyonu
- Günlük müzik günlüğü
- Aylık dinleme hikâyesi
- Playlist eleştirmeni
- Otomatik ruh hâli analizi
- Kullanıcılar arası collaborative filtering
- Dinleme zamanına göre öneri
- Konuma veya aktiviteye göre öneri
- Sosyal playlist paylaşımı
- Ortak playlist oluşturma
- Premium plan
- Gelişmiş web dashboard
- Kişisel müzik hafızası
- Kullanıcı zevkinin zaman içindeki değişimi

