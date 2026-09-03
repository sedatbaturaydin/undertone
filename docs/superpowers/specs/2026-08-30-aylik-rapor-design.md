# Aylık dinleme raporu — tasarım

> 2026-08-30 · durum: **uygulandı** (§11 uygulama sonrası ölçüm, §12 ifade
> süzgeci 2026-09-03)

Kullanıcının dinleme penceresini tek sayfalık bir rapora çeviren ekran: o
dönemin ilk beş sanatçısı ve şarkısı, sayılmış etiket dökümü, ve o dökümün
üstüne LLM'in yazdığı birkaç serbest ifade.

Çıkış noktası kullanıcının cümlesiydi: *"bu ay çok: bedroom pop — twin peaks —
pesimist — alone walk"*. Bu satırda iki ayrı tür şey var: `bedroom pop` gerçek
bir tür etiketi ve veritabanında yazılı; `twin peaks` ile `alone walk` hiçbir
yerde yazmıyor, uydurulacak. Tasarımın tamamı bu ikisini **ayrı tutmak**
üzerine kurulu.

---

## 1. Verilen kararlar

Dördü de kullanıcının, tasarım tartışması sırasında.

| Karar | Seçim | Ne düştü |
|---|---|---|
| "O ay" ne demek | Spotify'ın `short_term`'ü — kayan ~4 haftalık pencere | Takvim ayları, arşiv, aylar arası karşılaştırma |
| Etiketler nereden | Karışık: sayım omurga, LLM ses | Saf sayım (sıkıcı) ve saf LLM (doğrulanamaz) |
| Nerede yaşıyor | Uygulamada ekran | Paylaşılabilir kare, yeni kütüphane |
| Maliyet | Kredisiz, saklanır, dinleme değişince tazelenir | Kredi harcaması, her açılışta üretim |

**Kayan pencere seçiminin sonucu:** geçmişe dönük rapor üretilemez ve
üretilmeyecek. Bugün elde tek bir anlık görüntü var (`listening_snapshots`
`(user_id, provider, snapshot_type, time_range)` üzerinde tekil, yani her
senkron bir öncekinin üzerine yazıyor). Arşiv tutulmadığı sürece "Temmuz
raporu" diye bir şey olamaz; bu bilinçli.

---

## 2. Veri kaynakları — ölçüldü

Ölçüm 2026-08-29'da gerçek hesapta yapıldı (`short_term`, 40 sanatçı).

| Kaynak | Nerede | Kapsama | Örnek çıktı |
|---|---|---|---|
| Spotify tür etiketleri | Anlık görüntünün içinde (`metadata_json.genres`) | **24/40** | `slowcore ×5`, `shoegaze ×3`, `dream pop ×3`, `bedroom pop ×1` |
| Wikidata türleri | `artist_metadata.raw_genres_json` | **40/40** | `indie rock ×15`, `indie pop ×6`, `post-punk revival`, `lo-fi music` |
| LLM ruh hâli | `artist_metadata.tags_json`, `source='llm'` | 37 etiket | `melancholic ×11`, `intimate ×10`, `dreamy ×9` |

Üç kaynağın karakteri farklı ve **üçü de gerekli**: Spotify moda-duyarlı ve
spesifik ama üçte birinde boş; Wikidata tam kapsıyor ama künt (`pop music`);
LLM tek duygusal eksen. Kullanıcının örneğindeki `bedroom pop` birinciden,
`pesimist`in karşılığı üçüncüden geliyor.

**Kimlik köprüsü:** `listening_snapshot_items.provider_artist_id` →
`artist_identities` → `artist_metadata.mbid`. Ölçümde 40/40 çözüldü.

**Tazelik:** `POST /integrations/sync` anlık görüntüleri Spotify'dan yeniden
çekiyor, 1 saatlik tazelik penceresi var ve mobil taraf zaten çağırıyor. Rapor
ekranı ayrı bir tazeleme mekanizması kurmuyor.

**Şarkı kapağı YOK.** `top_tracks` öğelerinin `metadata_json`'ı `isrc`, `name`,
`album_name`, `duration_ms`, `artist_names`, `artist_provider_ids` taşıyor —
albüm görseli taşımıyor (sanatçı öğelerinde `image_url` var, şarkılarda yok).
Kapak koymak üretim başına ek Spotify çağrısı demek; rapor bunu hak etmiyor.
Şarkı satırları metin olarak çiziliyor.

---

## 3. Toplama katmanı (deterministik)

Saf fonksiyon: anlık görüntüler + etiket sözlükleri → `ReportFacts`. Ağ yok,
LLM yok, veritabanı yok — böylece tamamı birim testiyle sabitleniyor.

**Sayım birimi sanatçı.** Bir sanatçı bir etiketi bir kez sayar; sıraya göre
ağırlık yok. Sebebi ekranda: "slowcore — 5 sanatçı" yazılabilir, ağırlıklı bir
skor yazılamaz. Kullanıcının okuyamadığı bir sayı raporda işe yaramaz.

**Normalizasyon:**

- Sonda `" music"` eki atılır (`pop music` → `pop`, `rock music` → `rock`);
  Wikidata'nın taksonomi gürültüsü, kullanıcı diline ait değil.
- Küçük harfe indirilir, kenar boşlukları kırpılır.
- Kaynaklar arası tekilleştirme etiketin normalize hâli üzerinden: `shoegaze`
  hem Spotify'da hem Wikidata'da varsa bir kez sayılır.
- Etiketin hangi kaynaklardan geldiği `ReportFacts` içinde tutulur (ekranda
  gösterilmiyor, ama LLM istemine ve teşhise giriyor).

**Ayrılan iki liste:** tür etiketleri (Spotify + Wikidata) ve ruh hâli
etiketleri (LLM) ayrı sayılıyor ve ayrı taşınıyor. Karıştırmak `indie rock`
ile `melancholic`'i aynı ölçekte yarıştırırdı; bunlar farklı sorular.

**Kesme:** her listeden en çok geçen 8 etiket. Eşitlikte alfabetik — sıralama
deterministik olmalı, yoksa aynı veriden iki farklı parmak izi çıkar.

---

## 4. LLM katmanı

**Modele giden tek şey `ReportFacts`**: ilk beş sanatçı adı, ilk beş şarkı adı,
ve sayılmış iki etiket listesi. Ham dinleme geçmişi, kullanıcı kimliği ve
sayılmamış hiçbir alan gitmiyor.

**İstenen çıktı:** 3-5 kısa serbest ifade (`twin peaks`, `alone walk`
kaydında). Zorunlu şema:

```json
{ "phrases": [ { "text": "...", "dayanak": ["melancholic", "slowcore"] } ] }
```

**`dayanak` zorunlu ve doğrulanıyor:** listedeki her öğe `ReportFacts`'teki
etiketlerden biri olmak zorunda. Olmayan bir dayanak yazan ifade **atılıyor**
(tur düşmüyor, o ifade düşüyor). Havada iddia riskini kapatan tek mekanizma bu;
motorun en pahalı dersi tam olarak buydu — model doğrulanamayan bir şey
söylediğinde kimse fark etmiyor.

Üç ifadenin altına düşerse rapor yine de çiziliyor: sayılmış kısım tek başına
ayakta duruyor, LLM süs değil ama zorunlu da değil. LLM çağrısı tamamen
başarısız olursa rapor ifadesiz kaydediliyor — `ReportFacts` yine yazılır.

**Dil:** etiketler kaynaktaki hâlinde (İngilizce) kalıyor — `shoegaze`'in
Türkçesi yok. LLM ifadeleri de serbest/İngilizce; kullanıcının örneği zaten
öyleydi. Arayüzün Türkçe kabuğu ("bu ay çok") etiketleri sarmalıyor.

**Model:** `gpt-4.1-mini`, `app/services/llm/openai.py`'deki mevcut adaptör
deseni. Tahmini maliyet üretim başına ~0,03 cent — playlist üretiminin yirmide
biri.

---

## 5. Saklama ve parmak izi

Yeni tablo `listening_reports`, **kullanıcı başına tek satır** (migration 0014):

| Kolon | Not |
|---|---|
| `user_id` | PK, `users.id`'ye FK, `ON DELETE CASCADE` |
| `period_fingerprint` | Aşağıdaki iz |
| `payload_json` | `ReportFacts` + LLM ifadeleri, çizime hazır |
| `source_captured_at` | Raporun dayandığı anlık görüntünün zamanı |
| `generated_at` | |

**Parmak izi:** `top_artists`/`short_term` anlık görüntüsünün ilk 20 satırındaki
`provider_artist_id` **kümesi**, sıralanıp birleştirilip hash'lenir. Küme, sıra
değil: `short_term` sıralaması her gün oynuyor ve sıraya bakan bir iz her gün
yeniden üretim tetiklerdi. 20, listenin kuyruk gürültüsünü dışarıda bırakıyor;
anlık görüntüde 20'den az satır varsa hepsi kullanılır.

İstek geldiğinde: mevcut satırın izi hesaplanan izle aynıysa saklanan rapor
döndürülür ve **LLM'e hiç çıkılmaz**. Farklıysa yeniden üretilip üzerine
yazılır. Geçmiş rapor tutulmuyor (§1).

---

## 6. API

`GET /api/v1/listening/report` — mevcut `listening` router'ına eklenir
(`GET /listening` zaten dinleme özetini döndürüyor; rapor onun komşusu).

- `200` → rapor gövdesi.
- `409` → Spotify bağlı değil (mevcut uçların sözleşmesiyle aynı).
- Anlık görüntü hiç yoksa hata değil: **"henüz veri yok" bayrağı taşıyan** bir
  gövde döner ve ekran o durumu kendi anlatır. Boş rapor döndürmek "bu ay hiç
  bir şey dinlemedin" gibi okunurdu.

Kredi akışına dokunmuyor ve `Idempotency-Key` kabul etmiyor. **Yeni bir rate
limit kovası da yok:** LLM'e çıkmanın tek yolu parmak izinin değişmesi, o da
anlık görüntünün değişmesine bağlı ve `sync` zaten saatte bir tazeleniyor. Sayaç
eklemek var olan bir kapıya ikinci kilit takmak olurdu.

**Yeni depo metodu gerekiyor:** `raw_genres_by_provider_id(provider, ids)`.
Mevcut `tags_by_provider_id` yalnızca **eşlenmiş** ontoloji etiketlerini
döndürüyor (`grindcore` → `metal`), yani spesifik tür adları o yoldan gelmiyor.
Ruh hâli etiketleri için mevcut metot yeterli.

---

## 7. Mobil ekran

Yeni rota `app/report.tsx`. Giriş: ana ekranın ikon başlık satırına üçüncü
düğme (`/archive` ve `/settings/integrations` yanına) — mevcut desen.

Tek sayfa, yukarıdan aşağı:

1. **İfadeler** — LLM'in yazdıkları, en büyük tipografiyle. Rapor buradan
   tanınıyor.
2. **Bu ay çok** — sayılmış tür etiketleri, her birinin yanında sanatçı sayısı.
3. **Ruh hâli** — sayılmış LLM etiketleri, aynı biçim.
4. **İlk beş sanatçı** — görselli (`image_url` veride var).
5. **İlk beş şarkı** — kapaksız metin satırları (§2).

Kurallar: yeni bağımlılık yok, mevcut `Card`/`tokens` ile kuruluyor, **ekran ve
bileşen dosyalarında hex yok**, casing `upperTr` üzerinden (CSS `uppercase`
Türkçe "i"yi bozuyor). Bu ekran `Modal` kullanmıyor, yani koyu temadaki
`sheetBg` sorunu buraya değmiyor.

---

## 8. Test

**Backend** — toplama saf fonksiyon olduğu için ana yük burada:

- Etiket sayımı: aynı sanatçı aynı etiketi iki kaynaktan taşıyorsa bir kez sayılır.
- Normalizasyon: `pop music` → `pop`; `Shoegaze` → `shoegaze`.
- Kesme ve eşitlik: 8'den fazla etikette alfabetik sıra deterministik.
- **Parmak izi kararlılığı**: aynı sanatçı kümesi farklı sırada → aynı iz; bir
  sanatçı değişince → farklı iz. (Bu testin yokluğu, raporu her gün yeniden
  üretme hatasını sessizce geçirir.)
- LLM dayanak doğrulaması: uydurulmuş dayanak taşıyan ifade atılıyor, kalanlar
  duruyor; hepsi atılırsa rapor ifadesiz üretiliyor.
- Uç: iz aynıysa LLM adaptörü **hiç çağrılmıyor** (sahte adaptör, çağrı sayacı).
- Spotify bağlı değil / anlık görüntü yok yolları.

**Mobil** — test yok, elle doğrulama (proje kararı). Saf mantık çıkarsa
`src/lib/format.ts`'e.

---

## 9. Kapsam dışı — bilinçli

- Aylar arası karşılaştırma ve arşiv (§1'in doğrudan sonucu).
- Paylaşılabilir görsel / Instagram karesi.
- "Bu aydan playlist üret" düğmesi — ayrı iş, raporu beklemiyor.
- Dinleme süresi, toplam dakika, "en çok dinlediğin gün" gibi istatistikler:
  Spotify bu veriyi vermiyor (`recently_played` 50 kayıtla sınırlı, ölçümde
  22 saati kapsıyordu). Uydurmak gerekirdi.
- Şarkı kapakları (§2).

---

## 10. Riskler

- **Kayan pencere kullanıcıya "ay" gibi anlatılamaz.** Ekranda "bu ay" değil
  "son dört hafta" demek zorundayız, yoksa yanlış bir söz vermiş oluruz.
  Arayüz metni bu ayrımı taşımalı.
- **Spotify tür etiketlerinin 16/40'ı boş.** Wikidata onu kapatıyor ama künt
  kalabilir; ilk gerçek raporlarda tür listesinin okunabilir çıkıp çıkmadığına
  bakılmalı. Ölçüm bunun sayısını veriyor, kalitesini vermiyor.
- **LLM ifadeleri tek ölçülemeyen parça.** `dayanak` doğrulaması yanlış
  bağlantıyı engelliyor, kötü yazıyı engellemiyor. Hakem göz; ilk raporlar
  okunmadan bu katman "çalışıyor" sayılmamalı.

---

## 11. Uygulama sonrası — 2026-08-30

Plan: `docs/superpowers/plans/2026-08-30-aylik-rapor.md`. Yedi görevin hepsi
uygulandı; 33 yeni test (toplam 1115 geçiyor).

**Canlı ölçüldü** (gerçek DB, gerçek etiketler, gerçek LLM; HTTP katmanı
atlanarak, `measure_llm_playlist` ile aynı gerekçe). Ölçüm hesabının
`short_term` penceresi:

| | |
|---|---|
| Tür etiketleri | `indie rock` (16 sanatçı), `alternative rock` (6), `indie pop` (6), `slowcore` (5), `pop` (4), `shoegaze` (4), `art rock` (3), `dream pop` (3) |
| Ruh hâli | `melancholic` (21), `dreamy` (20), `intimate` (16), `driving` (14), `mellow` (12), `nostalgic` (10), `energetic` (9), `uplifting` (7) |
| İfadeler (1. tur) | `quiet afternoons`, `early twilight`, `long drives`, `wistful echoes` |
| Parmak izi | İkinci çağrıda **0 LLM çağrısı**, ifadeler birebir aynı |

**Ölçümün bulduğu kusur — DÜZELTİLDİ.** `indie_rock` "ruh hâli" başlığı altında
15 sanatçıyla üçüncü sıradaydı: `artist_metadata.tags_json` yalnızca ruh hâli
taşımıyor, Wikidata türlerinden eşlenmiş ontoloji etiketleri de orada. Ruh hâli
listesi artık ontolojinin mood+energy boyutlarıyla sınırlı (`describable_tags`,
15 değer). Tür tarafında böyle bir süzgeç yok ve olmamalı — oranın istediği şey
spesifik ad, ontolojinin künt karşılığı değil.

**Açık kalanlar:**

- `DENENMEDİ:` **Mobil ekran veriyle görülmedi.** Rota çalışıyor (oturumsuz
  `/login`'e düşüyor), `tsc` ve `eslint` temiz, ama rapor ekranı gerçek bir
  raporla çizilirken görülmedi. Uygulamayı açıp bakmak gerekiyor.
- ~~**İfade kalitesi hakem göz istiyor.**~~ **KAPANDI 2026-09-03**, bkz. §12.
- **Tür listesinin künt ucu ölçüldü.** `indie rock` 16 sanatçıyla birinci; §10'un
  "Wikidata künt kalabilir" riski gerçek. Kullanıcının örneğindeki `bedroom pop`
  bu turda listeye girmedi.
- Anlık görüntü 15 gün eskiydi (`source_captured_at` 2026-08-15). Rapor bunu
  taşıyor ama ekran henüz göstermiyor.

---

## 12. Etiket tekrarı süzgeci — 2026-09-03

§11'in "ifade kalitesi" açık işi kapandı. Teşhis §11'de olduğu gibi duruyor:
ikinci tur `slowcore nights` ve `dream pop drift` yazmıştı ve `basis`
doğrulaması bunu göremiyordu, çünkü **dayanak doğruydu** — kusur ifadenin
kendisindeydi.

**Çözüm iki katman, motorun kuralıyla aynı.** İstemde yasak örneklerle
yazıldı ("`slowcore nights` yanlış cevap, `quiet afternoons` doğru") ve
denetlendiği söylendi; `to_phrases`e ise `echoes_a_tag` süzgeci eklendi:
ifade metni sayılmış etiketlerden birini kelime sınırıyla içeriyorsa ifade
düşüyor. `basis` süzgeciyle birebir aynı sözleşme — sessiz, tur düşmüyor.

**Etiketin TAMAMI aranıyor, tek kelimesi değil.** `dream_pop`un "dream"i
yüzünden `dream logic` de atılırdı; ölçülen kusur zaten tam etiketin geri
söylenmesi. Alt çizgi boşluğa çevriliyor (`dream_pop` → `dream pop`) ve kelime
sınırı şart (`slowcore` etiketi `slowcoreans`ı yakalamamalı). İkisi de teste
bağlı.

**Yeniden çağrı YOK.** Süzgeç 3-5 ifadeden birkaçını düşürebilir ve rapor daha
az ifadeyle çıkar; ölçülen kötü turda bile 4 ifadenin 2'si sağlamdı. İfadeler
2'nin altına düşerse ayrı iş.

**Düşen ifade LOGLANIYOR** (`dayanak=` / `etiket_tekrari=` / `kalan=`): iki
süzgeç de sessiz ve rapor cache'lendiği için kusurlu bir istem fark edilmeden
aylarca durabilir.

**Canlı ölçüm (3 tur, ölçüm hesabı):** 5 / 4 / 5 ifade, **düşen 0**, tür adı
tekrarı **0**.

| Tur | İfadeler |
|---|---|
| 1 | (5 ifade, hepsi temiz) |
| 2 | `rainy afternoons`, `faded photographs`, `gentle hum`, `late night drives` |
| 3 | `twilight stroll`, `subtle warmth`, `sunset drive`, `quiet reflections`, `golden hour` |

Yani istem düzeltmesi tek başına yeterli oldu ve süzgeç bu üç turda hiç
devreye girmedi — süzgeç yalnızca testte doğrulanmış durumda, ağ olarak duruyor.

**Ölçüm aracı artık kalıcı:** `apps/api/scripts/measure_report.py <user_id>`.
İlk ölçüm (2026-08-30) elle yazılıp scratchpad'de bırakılmış ve kaybolmuştu.
Script parmak izi kapısını atlayarak LLM'e çıkmayı zorluyor ve **saklanan
raporu ezmiyor** (`_NoCache`); `--stored` ile tersi, saklanan rapor okunuyor.
