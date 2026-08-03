# Tasarım Notları — Açık Kalan İki Kritik Nokta (Faz 0)

Bu belge, MVP.md ve TECH_STACK.md incelemesinde açık kalan iki noktaya somut bir
tasarım önerisi getirir. Onaylanınca ilgili bölümler MVP.md §8 ve TECH_STACK §5'e
işlenecektir. Statü: **TASLAK — onay bekliyor.**

> ## ⚠️ Faz 2C metadata kaynaklarını değiştirdi (2026-08-04)
>
> Bu belge yazıldığında semantik veri **Last.fm**'den, kimlik **MusicBrainz**'den
> geliyordu. Faz 2C'de yapılan lisans incelemesi ve kapsam ölçümü bunu geçersiz kıldı:
>
> - **Last.fm** verisi yalnızca ticari olmayan kullanıma açık; ticarileşmede ayrı
>   anlaşma ve revenue-share hakkı saklı. **MusicBrainz tag/genre** verisi de
>   "supplementary data" olarak CC-BY-NC-SA, yani aynı kısıta tabi.
> - **AcousticBrainz** (CC0) mood ölçümü veriyor ama 2022'de veri toplamayı durdurmuş:
>   2022 sonrası çıkışlarda 8/8 boş döndü.
>
> Yeni kaynaklar: **MusicBrainz core (CC0)** kimlik için, **Wikidata `P136` (CC0)**
> genre için, mood/enerji ise `packages/domain-data/genre_priors.v1.json` ile
> genre'dan **türetiliyor**. Etkilenen bölümler:
>
> | Bölüm | Değişiklik |
> |---|---|
> | §1.1 `similar_artist_proximity` | Last.fm grafiği yerine kendi artist co-occurrence grafiğimiz (Faz 4'te hesaplanacak) |
> | §1.1 / §1.2 `tag_cosine` | Tag'ler Last.fm yerine Wikidata genre + türetilmiş mood etiketlerinden |
> | §1.2 `track_semantic_vector` | **Sanatçı düzeyinde**; parça düzeyi ayrım yok |
> | §1.7 kalibrasyon | `genre_priors` ağırlıkları da golden dataset ile kalibre edilecek listeye eklendi |
> | §2.2 ilke 3 (ISRC önceliği) | Uygulanmıyor: sanatçı düzeyine inince parça kimliğine ihtiyaç kalmadı |
> | §2.4 `track_metadata` | Yazılmadı; `artist_identities` + `artist_metadata` + `enrichment_jobs` var |
>
> Gerekçelerin tamamı, lisans tablosu ve ölçüm sonuçları:
> `docs/superpowers/specs/2026-08-03-faz2c-metadata-enrichment-design.md` §3.

---

## 1. Skorlama fonksiyonunun tam tanımı

Sorun: `prompt_similarity` (0.25) ayrıntılı tanımlıydı, ama en yüksek ağırlıklı
sinyal olan `taste_similarity` (0.35) ve diğer dört bileşen soyut kalmıştı. Aşağıda
altı bileşenin hepsi, elimizdeki veriyle (Spotify aktivite + ISRC/temel metadata +
Last.fm tag/graf + MusicBrainz kimlik + uygulama içi feedback) hesaplanabilecek
şekilde tanımlanmıştır. **Hiçbiri Spotify Audio Features'a bağlı değildir.**

Tüm bileşenler `[0, 1]` aralığında üretilir ve ilgili metadata `confidence`
değeriyle zayıflatılır.

### 1.1 taste_similarity (0.35)

"Bu parça, kullanıcının promptан bağımsız genel zevkine ne kadar uyuyor?"

İki bileşenin ağırlıklı toplamı:

```text
taste_similarity =
    0.65 * tag_cosine(user_taste_vector, track_semantic_vector)
  + 0.35 * similar_artist_proximity(candidate_artist, user_top_artists)
```

- **user_taste_vector**: Kullanıcının top track, top artist ve recently played
  öğelerinden üretilen, ontology tag uzayındaki normalize ağırlıklı vektör. Her
  öğe, §8.2'deki `interaction_weight = base * exp(-lambda * days)` ile ağırlıklanır
  ve kimlik `confidence`'ıyla çarpılır. Tag'ler Last.fm artist/track etiketlerinden
  gelir.
- **tag_cosine**: `track_semantic_vector` (aynı uzayda, §8.6) ile confidence-ağırlıklı
  kosinüs. prompt_similarity ile aynı matematiği kullanır; tek fark referans
  vektörün prompt yerine kullanıcı profili olmasıdır.
- **similar_artist_proximity**: Adayın sanatçısının, kullanıcının top sanatçılarına
  Last.fm "similar artists" grafiğindeki yakınlığı. **Tam eşleşme (sanatçı zaten
  kullanıcının top listesindeyse) bu bileşene katkı vermez** — o durum
  `artist_affinity`'nin işidir; çift sayımı önlemek için hariç tutulur. Yakınlık,
  1–2 hop komşulukta Last.fm benzerlik skorlarının azalan ağırlıklı toplamıdır.

### 1.2 prompt_similarity (0.25)

Değişmedi. MVP.md §8.6 / TECH_STACK §5.5'teki confidence-ağırlıklı kosinüs.
Metadata yoksa `neutral_prompt_similarity = 0.50` (bkz. §1.7 kalibrasyon notu).

### 1.3 artist_affinity (0.15)

"Kullanıcı bu sanatçıyı zaten dinliyor mu?" — **doğrudan** üyelik sinyali.

```text
artist_affinity = max(
    top_artist_score(candidate_artist),      # top listesindeki sıraya göre 1..0
    recent_play_score(candidate_artist)      # son N gündeki dinlemeye göre 1..0
)
```

top_artist_score, sanatçının kullanıcının top listesindeki rank'ıyla ters orantılı
(1. sıra → 1.0, kuyruk → ~0). recent_play_score, §8.2 zaman ağırlığını kullanır.
Kullanıcının hiç dinlemediği sanatçı → 0.

### 1.4 recency_relevance (0.10)

"Bu parça kullanıcının **şu anki** dinleme dönemine mi ait, yoksa eski all-time
zevkine mi?" Son dönem snapshot'larındaki sanatçı/tag ağırlığının, all-time
profildeki ağırlığa oranı:

```text
recency_relevance = clamp( recent_weight(artist_or_tags) / (all_time_weight + eps), 0, 1 )
```

Bu, "bu ay dinlediklerime yakın olsun" gibi promptları ödüllendirir ve
taste_similarity'nin all-time düzleştirmesini dengeler.

### 1.5 discovery_fit (0.10)

"Parçanın tanıdıklık/yenilik seviyesi, promptтаki `discovery_ratio` ile ne kadar
uyuşuyor?"

```text
track_novelty   = 1 - familiarity(track)          # bilinmiyorsa ~1, çok dinlendiyse ~0
desired_novelty = prompt_intent.discovery_ratio
discovery_fit   = 1 - abs(desired_novelty - track_novelty)
```

familiarity, kullanıcının o parça/sanatçıyla geçmiş etkileşiminden gelir. Böylece
"çoğunu bilmediğim şarkılar" (yüksek discovery_ratio) bilinmeyen parçaları,
"tanıdık" istekler ise bilinenleri öne çıkarır.

### 1.6 popularity_fit (0.05)

Spotify'ın **izin verilen** temel `popularity` alanını (0–100) kullanır. Hedef
popülerlik, kullanıcının kendi dinlediği parçaların ortalama popülerliğidir; aday
bu hedefe ne kadar yakınsa o kadar yüksek skor. Amaç, listenin ya tamamen
mainstream ya da tamamen obscure olmasını yumuşakça engellemektir.

```text
popularity_fit = 1 - abs(track_popularity - user_avg_popularity) / 100
```

### 1.7 Güven cezası ve kalibrasyon

`adjusted_score = final_score * (0.70 + 0.30 * confidence_score)` korunur. Ancak
**çifte cezaya** dikkat: metadata'sız bir parça hem prompt_similarity'de nötr 0.50
alır hem de confidence çarpanı yer. 0.50 nötr değeri yüksek kalabilir; bu değer
golden dataset üzerinde kalibre edilecek bir **config parametresi** olarak
bırakılır (`metadata.neutral_prompt_similarity`), sabit varsayılmaz.

---

## 2. Latency / throughput bütçesi

Sorun: MusicBrainz sıkı **1 istek/saniye** limitine sahip; Last.fm çağrıları
sanatçı başına. Üretim başına 100–300 aday, soğuk cache'te dakikalarca sürebilir.
Aşağıdaki strateji, **ağ çağrılarını senkron üretim yolundan tamamen çıkarır.**

### 2.1 Hedef bütçe

| Senaryo | p50 | p95 | Sert tavan |
|---|---|---|---|
| Sıcak cache (tipik üretim) | ≤ 5 sn | ≤ 12 sn | 20 sn |
| İlk üretim (cache ısınmadan) | en iyi çaba, kısmi sonuç | — | 20 sn'de kısmi döndür |

Sıcak cache'te süreyi LLM intent çağrısı domine eder; skorlama ve MMR bellek içi
(ms). Sert tavan aşılırsa üretim, eldeki sıcak adaylarla en iyi çabayı döndürür —
asla ağda dakikalarca bloklamaz.

### 2.2 Altı ilke

1. **Bağlantıda ön ısıtma (pre-warm).** Kullanıcı Spotify'ı bağladığı an (Faz 2),
   top/recent sanatçı ve parçaları **arka planda** enrich et (MusicBrainz kimlik +
   Last.fm tag/similar). Kullanıcı ilk promptunu yazmadan kendi zevk grafiği sıcak
   olur.
2. **Sanatçı düzeyinde enrichment.** Tag ve similar-artist verisi ağırlıklı olarak
   sanatçı-kapsamlıdır. Yüzlerce parça yerine onlarca **sanatçı** enrich edilir.
3. **ISRC öncelikli kimlik.** Spotify temel metadata'da ISRC verir (izinli). ISRC →
   çoğu parça için MusicBrainz'i atla; MB'ye yalnızca ISRC eksik/belirsizse düş. MB
   çağrı hacmini ciddi biçimde düşürür.
4. **Kalıcı ve agresif cache.** PostgreSQL cache, canonical id ile anahtarlanır.
   Last.fm TTL 30 gün (`lastfm_cache_ttl_days`), MusicBrainz kimliği neredeyse
   kalıcı (uzun TTL). Üretim cache'ten okur; miss varsa arka plana enrichment
   kuyruğa alınır ama yeterli sıcak aday varsa bloklamaz.
5. **Rate-limit'e saygılı arka plan işçileri.** MusicBrainz için **tek işçi + token
   bucket (1 istek/sn)**; Last.fm için küçük eşzamanlı havuz (~5 istek/sn). Bu
   pipeline istek yolunda değil, arka plandadır.
6. **Zarif bozulma (dokümanla uyumlu).** Üretim, eldeki sıcak veriyle ilerler;
   soğuk adaylar düşük confidence alır ve keşif kotasıyla sınırlandırılır.

### 2.3 Kuyruk altyapısı (Redis olmadan)

TECH_STACK Redis/Celery'yi "gerçek ihtiyaç oluşana kadar" dışlıyor. MVP için:

- **FastAPI BackgroundTasks** (in-process async) ön ısıtma ve cache-miss
  enrichment için yeterli — dev-mode kullanıcı sayısında (≤25).
- Dayanıklılık için DB tabanlı `enrichment_jobs` tablosu (pending/running/done),
  process yeniden başlarsa kaldığı yerden devam eder. Redis gerekmez.
- Ölçek büyürse `Dramatiq/Celery + Redis` geçişi izole; öneri motoru ve istek yolu
  değişmez.

### 2.4 Yeni/etkilenen tablo

```text
enrichment_jobs
- id
- entity_type        # "artist" | "recording"
- canonical_id
- provider           # "musicbrainz" | "lastfm"
- status             # pending | running | done | failed
- attempts
- last_error
- scheduled_at
- completed_at
```

metadata cache için `track_metadata` / `artist_metadata` tabloları (source +
confidence + fetched_at + tags_json) Faz 3'te Alembic migration'ıyla eklenecek.

---

## 3. Onay sonrası aksiyon

Onaylanırsa:
- §1 → MVP.md §8.7 ve TECH_STACK §5.5/5.6 güncellenir; scoring config'e
  `taste_similarity` alt-ağırlıkları ve `popularity` hedefi eklenir.
- §2 → MVP.md §8.10 risk tablosuna latency satırı, TECH_STACK §7.5 metadata
  provider bölümüne pre-warm ve `enrichment_jobs` eklenir.
