# Kredi Sistemi — Tasarım

Tarih: 2026-08-24
Durum: onaylanmış (Bölüm 1 ve 2 sohbette onaylandı; Bölüm 3 bu belgede sunuluyor)
Kapsam: `docs/ROADMAP.md` Faz 6 — "maliyet takibi" kalemi

---

## 1. Problem

Playlist üretimi şu an tamamen ücretsiz ve tek koruma
`apps/api/app/api/v1/generations.py:203`'teki kullanıcı başına dakikada 5 üretim
limiti. Bu limit Spotify'ın kayan penceresini korumak için konuldu, ekonomik bir
tavan değil: bir kullanıcı günde 7.200 üretim yapabilir.

Ölçülen maliyet üretim başına **0,24 cent** ($2,43/1000; iki `gpt-4.1-mini` pass'inin
toplamı, spec `2026-08-23-llm-playlist-v2-design.md` §13.3). Yani 100 üretim 24 cent.

**Bu sayı tasarımı belirliyor:** kredi sisteminin amacı maliyeti kurtarmak değil.
Amaç üç tane:

1. Para kazanma yolunu açmak (bugün satın alma yok, ama arayüzü hazır olsun)
2. Suistimal tavanı koymak — bedava hesabın aylık maliyeti bilinsin
3. Spotify kota penceresini korumak (üretim başına 24 arama; 28 kez 429 görüldü)

Fiyatlama maliyetten değil algılanan değerden türetilecek; paketlerin kâr marjı
%99'un üstünde olacak. Bu bir kusur değil, ürünün doğası.

## 2. Ekonomi (kullanıcı kararı, 2026-08-24)

| Kalem | Değer |
|---|---|
| 1 üretim | **1 kredi** (sabit; değişken bedel kullanıcıya açıklanamaz) |
| Hoş geldin paketi | **15 kredi**, tek seferlik, bitmez |
| Aylık ücretsiz kota | **10 kredi**, her dönem başında yenilenir, **devretmez** |
| Satın alma paketleri | 50 / 150 / 400 kredi — *bu spec'in kapsamında değil* |

Bedava hesabın aylık maliyet tavanı: 10 üretim ≈ **2,4 cent**.

Hoş geldin 15 seçildi çünkü ölçüm turu 7 promptluk; yeni kullanıcı ilk oturumda
ürünü iki kattan fazla deneyebilmeli — MVP'nin ölçmek istediği şey dinleme
alışkanlığının oturup oturmadığı, ve kotası biten kullanıcı bunu hiç yaşamıyor.

### 2.1 IAP kapsam dışı (kullanıcı kararı, 2026-08-24)

Satın alma yolu bu spec'te **yok**. Gerekçe: Apple Developer Program ($99/yıl) ve
Google Play Console ($25) bugün harcanmayacak, `docs/MVP.md §5.2` premium sistemi
MVP dışında tutuyor, uygulama TestFlight'a çıkmadı ve Spotify hâlâ development
mode'da (5 kullanıcı tavanı). **Bugün satın alacak kullanıcı yok.**

Buna karşılık şema satın almayı sonradan **yeni bir `kind` değeri** olarak kabul
edecek şekilde kuruluyor (§3.2). IAP geldiğinde migration gerekmez.

---

## 3. Çekirdek model

### 3.1 İki kova

"Aylık yenilenir, devretmez" ile "hoş geldin paketi senindir" tek sayıda
anlatılamaz. Hesap iki bakiye taşıyor:

| Kova | Doluş | Bitiş | İçerik |
|---|---|---|---|
| `free` | Her dönem başında **10'a set edilir** | Dönem sonunda sıfırlanır | Aylık ücretsiz kota |
| `paid` | Eklenir | Hiç bitmez | Hoş geldin 15, `grant`, ileride satın almalar |

Harcama **önce `free`'den** gider. Kullanıcı ücretsiz kotasını yakmadan parasını
harcamaz; bu sıra satın alma geldiğinde de doğru kalır.

### 3.2 Şema

`credit_accounts` — kullanıcı başına tek satır. Hem hızlı okuma hem kilit hedefi.

```
user_id       uuid  PK  → users(id) ON DELETE CASCADE
free_balance  int   NOT NULL DEFAULT 0  CHECK (free_balance >= 0)
paid_balance  int   NOT NULL DEFAULT 0  CHECK (paid_balance >= 0)
period_key    text  NOT NULL              -- '2026-08', Europe/Istanbul
created_at    timestamptz NOT NULL DEFAULT now()
updated_at    timestamptz NOT NULL DEFAULT now()
```

`CHECK (>= 0)` bilinçli: uygulama mantığında bir hata olsa bile veritabanı
seviyesinde negatif bakiye oluşamaz. Yarış durumuna karşı ikinci savunma.

`credit_ledger` — append-only, gerçeğin kaynağı. Satır asla güncellenmez veya
silinmez.

```
id              uuid  PK
user_id         uuid  NOT NULL  → users(id) ON DELETE CASCADE
delta           int   NOT NULL           -- +giriş / -çıkış
bucket          text  NOT NULL           -- 'free' | 'paid'
kind            text  NOT NULL           -- welcome|monthly|expire|grant|purchase|spend|settle|refund
generation_id   uuid  NULL              -- FK YOK, bkz. aşağıdaki not
period_key      text  NULL              -- yalnızca monthly/expire
idempotency_key text  NULL
reason          text  NULL              -- grant için serbest metin
created_at      timestamptz NOT NULL DEFAULT now()
```

**`generation_id`'de foreign key YOK — bunu koda bakarken düzelttim.** İlk tasarım
`→ generation_requests(id) ON DELETE SET NULL` diyordu; uygulanamaz.
`generations.py` üretim satırını **yalnızca başarıdan sonra**, akışın en sonunda
yazıyor (`generations.create`, dosyanın son satırı). Kredi ise en başta düşülüyor.
FK olsaydı `spend` satırı var olmayan bir satıra referans verirdi ve insert
patlardı.

FK'siz olmasının iki yan faydası var:

1. Ledger append-only para geçmişi; başka bir tablonun yaşam döngüsüne bağlanmamalı.
   Kullanıcı playlist'ini silince para kaydı silinmemeli, `NULL`'a da düşmemeli.
2. Ledger kendi içinde kapalı kalıyor: bir harcamanın kesinleşip kesinleşmediği
   sorusu yalnızca ledger'a bakarak cevaplanıyor (§4.1'deki `settle` satırı), başka
   bir tablonun satırının hâlâ orada durmasına bakarak değil.

Karşılığında referans bütünlüğü uygulamada kalıyor; bu repoda zaten kabul edilmiş
bir denge (bkz. `app/models/user.py`: `users.id` de Supabase `auth.users`'a FK
tutmuyor, aynı gerekçeyle).

Uygulama notu: `generations.py`'de `generation_id = str(uuid.uuid4())` satırı
şu an akışın ortasında (~271); kredi düşümünden **önceye** taşınmalı ki `spend`
satırı onu taşıyabilsin.

**Invariant:** `free_balance == SUM(delta WHERE bucket='free')` ve aynısı `paid`
için. Bu bir test (§7), yorum değil.

`credit_ledger` her okumada `SUM` çekmemek için var olan hesap satırıyla **aynı
transaction'da** güncellenir; hesap satırı türetilmiş veri, ledger otorite.

### 3.3 Indexler ve tekillik garantileri

| Index | Amaç |
|---|---|
| `UNIQUE (user_id) WHERE kind='welcome'` | Hoş geldin iki kez verilemez |
| `UNIQUE (user_id, kind, period_key) WHERE kind IN ('monthly','expire')` | Dönem yenilemesi iki kez işlenemez (eşzamanlı iki istek aynı anda dönem dönümü görse bile) |
| `UNIQUE (generation_id, kind) WHERE generation_id IS NOT NULL` | Aynı üretim iki kez ne düşülür ne iade edilir |
| `UNIQUE (user_id, idempotency_key) WHERE idempotency_key IS NOT NULL` | İstemci tekrarı çift ödeme yapmaz |
| `(user_id, created_at DESC)` | Geçmiş listesi |

Bu tekillikler **veritabanında**, uygulamada değil. Para sisteminde "iki kez
çalışmaz çünkü kodu öyle yazdım" yeterli bir garanti değil.

---

## 4. Harcama akışı

`POST /generations` senkron (bkz. `2026-08-20-arayuz-yenileme-design.md` — gerçek
ilerleme bilinçli ertelendi). Akış:

1. **Transaction:** hesabı `SELECT ... FOR UPDATE` ile kilitle → dönem kontrolü
   (§5) → toplam bakiye < 1 ise **402** → `spend` satırı yaz (`generation_id` ile,
   `free` doluysa `free`'den yoksa `paid`'den), bakiyeyi düş, commit.
2. Üretim koşar.
3. Başarılıysa `settle` satırı yazılır (`delta=0`, bakiye değişmez) — harcamanın
   kesinleştiğinin denetim kaydı (§4.1).
4. Hata olursa (`502 havuz boş`, Spotify 429, LLM hatası, beklenmeyen istisna)
   `refund` satırı yazılır ve bakiye geri verilir. İade **harcamanın çıktığı
   kovaya** döner.

"Rezerve" ayrı bir durum değil, harcamanın kendisi; iade telafi kaydı. Böylece ara
durum tablosu ve onun temizliği hiç doğmuyor.

**Kilit neden şart:** bakiye kontrolü ile düşüm arasında kilit olmadan 1 kredisi
olan kullanıcı 5 paralel istekle 5 üretim alır. Mevcut dakikada-5 limiti bunu
engellemiyor — tam olarak buna izin veriyor (limit dakika penceresinde 5 isteğe
"evet" der, eşzamanlılığa bakmaz).

### 4.1 Bayat rezervasyon

Adım 2 ile 4 arasında süreç ölürse kredi yanmış kalır. Bu varsayımsal değil: 502
`havuz boş` canlıda görüldü ve internet kesintisiyle ölen bir işçi turu geçmişte
yaşandı (`recengine` doldurması, 2026-08-20).

**Başarı açıkça kaydediliyor: `settle` satırı.** Üretim başarıyla bitince ledger'a
`kind='settle', delta=0` satırı yazılır. Bu satır üretim kaydıyla **aynı
transaction'da değil**: üretim kaydı `generations.create` ile kendi session'ında
commit ediliyor, `settle` ise kredi servisinin ayrı session'ında hemen ardından
yazılıyor. İkisinin arasındaki pencere (üretim commit edildi, `settle` daha
yazılmadı) **kabul edilmiş bir açık uç** — kapatmak iki repository'yi tek
transaction'a bağlamayı gerektirir ve o bağ, kredi yolunu üretim yolunun
yaşam döngüsüne geri sokar (§4.1'in kaçınmak istediği şeyin ta kendisi). Kabul
EDİLMEYEN şey, `settle` hatasının isteği düşürmesiydi: endpoint bu çağrıyı
sarmalıyor, hata GÜRÜLTÜLÜ loglanıyor ve 201 yine dönüyor — aksi hâlde teslim
edilmiş bir playlist için istemci 500 alır, üstelik çıplak kalan `spend` satırı
10 dakika sonra bayat onarımdan geçip üretimi bedavaya çevirirdi. Bayat
rezervasyon tanımı:

> 10 dakikadan eski, karşılığında ne `settle` ne `refund` satırı olan `spend`.

Bunu "üretim satırı `generation_requests`'te var mı" diye çıkarsamak **cazip ama
yanlış**: üretim satırı yalnızca başarıda yazılıyor, ama kullanıcı playlist'ini
silebiliyor (`DELETE /generations/{id}`). O zaman 11 dakika bekleyip silmek kredi
iadesi kazandırırdı — bedava üretim üreten bir istismar. Ledger'ın kendi içinde
kapalı olması bu sınıf hatayı baştan siliyor: **para sorularının cevabı başka
tabloların yaşam döngüsüne bağlı olmamalı.**

`delta=0` bir satır tuhaf görünebilir; değil — ledger bir denetim kaydı ve "bu
harcama kesinleşti" bir denetim olayı. `UNIQUE (generation_id, kind)` indexi
`settle`'ı da kapsadığı için iki kez yazılamıyor.

**Daha iyi ama kapsam dışı olan alternatif:** üretim satırının en başta `pending`
yazılıp sonunda `completed`'a çekilmesi. `GenerationStatus` enum'unda `pending`,
`processing` ve `failed` zaten var ama endpoint **hiçbir zaman `completed` dışında
bir şey yazmıyor** — yani başarısız üretimler bugün hiç iz bırakmıyor ve
`docs/MVP.md §11`'in "playlist üretim başarı oranı" metriği ölçülemiyor. Bu gerçek
bir boşluk, ama üretim yaşam döngüsünü değiştirmek kredi sisteminin işi değil; ayrı
madde olarak §10'da.

**Bu bir arka plan işi değil, tembel bir onarım.** Hesap her kilitlendiğinde (bakiye
okuma da harcama da), dönem kontrolüyle aynı transaction'da o kullanıcının bayat
rezervasyonları iade edilir.

İlk tasarımda bu, metadata işçisinin boşta kalma zincirine bağlanmıştı;
**vazgeçildi.** O işçi `metadata_worker_enabled` ve `musicbrainz_contact_email`
dolu olduğunda başlıyor — yani metadata yapılandırması eksik bir kurulumda
kullanıcının kredisi sessizce yanmış kalırdı. Para onarımı, metadata
yapılandırmasına bağlı olamaz.

Tembel onarımın kaçırdığı tek durum, bir daha hiç dönmeyen kullanıcının iadesini
görmemesi — ama o kullanıcı zaten bakiyesine bakmıyor, ve döndüğü an ana ekranın
`GET /credits` çağrısı bakiyeyi o görmeden düzeltiyor.

---

## 5. Dönem yenilemesi

**Cron değil, tembel.** Zamanlanmış bir iş kurmak, çalışmadığını fark etmenin
haftalar sürdüğü bir yük getirir; kullanıcı "kredim yenilenmemiş" diye yazana kadar
sessizdir.

Hesaba her dokunuşta (okuma da harcama da, hep kilit altında) kontrol: saklanan
`period_key` şimdikinden farklıysa iki satır yazılır.

```
expire   delta = -(kalan free)   bucket=free   period_key=<eski dönem>
monthly  delta = +10             bucket=free   period_key=<yeni dönem>
```

Tek satırla "10'a set et" demek `balance == SUM(delta)` invariantını kırardı. İki
satır hem seti hem denetlenebilirliği koruyor.

**Dönem anahtarı Europe/Istanbul'a göre** hesaplanır (`'2026-08'`). Kullanıcı "ayın
1'i" derken kendi takvimini kastediyor; UTC sınırı Türkiye'de ayın son günü 21:00'de
yenileme yapar ve bu açıklanamaz.

`next_refresh_at` = gelecek ayın 1'i, Europe/Istanbul gece yarısı. 402 gövdesinde ve
bakiye ucunda dönüyor ki arayüz gerçek bir tarih gösterebilsin.

### 5.1 Hoş geldin ve mevcut kullanıcılar

Hoş geldin paketi hesabın **ilk dokunuşunda** yazılır (`welcome +15`, `paid` kovası),
`UNIQUE (user_id) WHERE kind='welcome'` ile tek sefere kilitli.

Bu, mevcut kullanıcıları kendiliğinden çözüyor: **migration'ın veri doldurması
gerekmiyor.** Herkes bir sonraki isteğinde hesabını ve 15 kredisini alır. Boş bir
tabloyla deploy edilebilir olması, geri alınabilir olması demek.

---

## 6. Zorlama, kaçış kapısı ve operasyon

### 6.1 Tek zorlama noktası

`POST /generations`, **LLM'e gitmeden önce**. Mevcut `429` limiti kalıyor: o
Spotify'ın kayan penceresini korur, kredi ekonomiyi korur. İkisi farklı dert ve biri
diğerinin yerine geçmez.

```
402 { "code": "insufficient_credits",
      "free_balance": 0,
      "paid_balance": 0,
      "next_refresh_at": "2026-09-01T00:00:00+03:00" }
```

Yeniden üretme (`docs/MVP.md §6.6`, henüz yapılmadı) tam bir üretim olduğu için
**1 kredi**. Playlist silmek iade etmez — üretim gerçekleşti.

### 6.2 Muafiyet bayrağı YOK

İlk tasarımda `CREDIT_EXEMPT_USER_IDS` gibi bir liste vardı; **vazgeçildi.**
Production'a sızdığında sessizce bedava kredi dağıtan bir kod yolu oluyor.

Yerine `apps/api/scripts/grant_credits.py <user_id> <miktar> --reason "<sebep>"` —
`grant` türünde tek bir ledger satırı yazar, `paid` kovasına. Ölçüm hesabına
(`2179e599-4dad-4905-80bf-37012aa161b2`) bir kerede büyük bakiye verilir; ölçüm
turları tüketimini gerçekten harcar ve **tüketim dürüst ölçülür**. Kod yolu yok,
sadece veri.

### 6.3 Tek kaçış kapısı

`CREDITS_ENFORCED` (varsayılan `true`). `false` iken ledger yine yazılır ama 402
atılmaz. Bu özellik hatalı davranırsa **bütün kullanıcıları üründen kilitler**; para
özelliklerinde geri dönüş anahtarı olmaması iyimserlik değil ihmal. Global,
kullanıcı bazlı değil (kullanıcı bazlı olan §6.2'de reddedildi).

### 6.4 Uçlar

```
GET /api/v1/credits
  → { free_balance, paid_balance, total, next_refresh_at }
```

Satın alma ucu yok (§2.1). `GET /credits` hesabı olmayan kullanıcı için hesabı
oluşturur ve hoş geldin paketini verir — yani ana ekranın ilk açılışı kullanıcıyı
kredili hâle getirir, üretim denemesini beklemez.

---

## 7. Test stratejisi

Backend TDD. Kritik iddialar:

| Test | İddia |
|---|---|
| Invariant | Rastgele bir işlem dizisinden sonra `free_balance == SUM(delta WHERE bucket='free')`, aynısı `paid` |
| Eşzamanlılık | 1 kredili hesaba N paralel harcama → **tam olarak 1** başarılı, N-1 tanesi 402 |
| Idempotency | Aynı `Idempotency-Key` ile iki istek → tek `spend`, tek üretim, ikinci istek orijinali döner |
| Dönem dönümü | Enjekte edilmiş saatle ay değişimi → `expire` + `monthly` yazılır, `free` 10 olur, `paid` dokunulmaz |
| Dönem iki kez | Aynı dönemde iki dokunuş → tek `monthly` satırı |
| Hoş geldin | İki kez çağrılan hesap oluşturma → tek `welcome` satırı, 15 kredi |
| Harcama sırası | `free=1, paid=5` iken harcama → `free=0, paid=5` |
| İade kovası | `paid`'den harcanan iade edilince `paid`'e döner |
| Üretim hatası | 502 havuz boş → `refund` satırı, bakiye eski hâlinde |
| Silme istismarı | Üretim başarılı → `settle` yazılı → 11 dk sonra playlist silinse bile iade YOK |
| Bayat rezervasyon | 10 dk.dan eski, `settle` ve `refund` satırı olmayan `spend` → sonraki hesap dokunuşunda iade |
| Kaçış kapısı | `CREDITS_ENFORCED=false` → bakiye 0'da bile 201, ledger satırı yine yazılır |

Eşzamanlılık testi gerçek `FOR UPDATE` davranışı gerektirdiği için SQL entegrasyon
testi (`TEST_DATABASE_URL` gerekli, mevcut suite'te zaten atlanan sınıf). In-memory
repo aynı iddiayı `asyncio.Lock` ile karşılıyor — ikisi birlikte, çünkü in-memory
tek başına `FOR UPDATE`'in gerçekten yazıldığını kanıtlamaz.

Zaman enjekte edilir (`now: Callable[[], datetime]`), `datetime.now()` servis
içinden çağrılmaz — yoksa dönem dönümü testi ayın son gününü beklemek zorunda kalır.

Mobilde test altyapısı yok (kullanıcı kararı, `arayuz-yenileme` spec'i). Saf mantık
`src/lib/format.ts` içine gider (`nextRefreshLabel`), ekran kodu test edilmez.

---

## 8. Dosya yapısı

Mevcut desene uyuyor (Protocol + memory + sql, bkz. `repositories/protocols.py`).

**Yeni:**
```
apps/api/migrations/versions/0011_credits.py
apps/api/app/models/credits.py                 CreditAccount, CreditLedgerEntry
apps/api/app/schemas/credits.py                CreditBalance, CreditError
apps/api/app/services/credits/__init__.py
apps/api/app/services/credits/service.py       CreditService: ensure_account/spend/refund/balance
apps/api/app/services/credits/period.py        period_key(), next_refresh_at()  (saf, Europe/Istanbul)
apps/api/app/api/v1/credits.py                 GET /credits
apps/api/scripts/grant_credits.py
apps/api/tests/test_credits_service.py
apps/api/tests/test_credits_api.py
apps/api/tests/sql/test_credits_concurrency.py
```

**Dokunulan:**
```
apps/api/app/repositories/protocols.py         + CreditRepository
apps/api/app/repositories/sql.py               + SqlCreditRepository
apps/api/app/repositories/memory.py            + InMemoryCreditRepository
apps/api/app/api/v1/router.py                  + credits router
apps/api/app/api/dependencies.py               + CreditServiceDep
apps/api/app/api/v1/generations.py             402 kontrolü + iade sarmalayıcı
apps/api/app/core/config.py                    + credits_enforced, welcome/monthly miktarları
apps/mobile/src/lib/types.ts                   CreditBalance
apps/mobile/src/lib/api.ts                     fetchCredits
apps/mobile/src/lib/format.ts                  nextRefreshLabel
apps/mobile/src/app/index.tsx                  bakiye göstergesi + "kredin bitti"
```

`period.py` ayrı bir saf modül: dönem mantığı tek başına test edilebilir olmalı,
yoksa her dönem testi bir repo ve bir transaction kurmak zorunda kalır.

`generations.py` şu an 400+ satır ve 15 dependency alıyor. Kredi mantığı **oraya
gömülmüyor**: `CreditService` tek bir dependency olarak giriyor, endpoint iki çağrı
görüyor (`spend`, hata yolunda `refund`). Bu dosyayı büyütmenin sınırına gelindi;
kredi onu taşıran şey olmasın.

---

## 9. Arayüz

`arayuz-yenileme` spec'inin değişmez kuralları geçerli: **ekran dosyalarında hex
yok**, bütün renkler `src/theme/tokens.ts`'ten; büyük harf `upperTr` ile.

**Ana ekran (`index.tsx`).** Prompt alanının üstünde bakiye: `12 kredi`. Overline
tipografisi, mevcut `Badge`/`Overline` bileşenleri yeterli — yeni bileşen
gerekmiyor.

**Kredi bittiğinde.** Üretim butonu devre dışı ve metni değişiyor; altında tek satır:
`Kredin bitti — 1 Eylül'de 10 kredi yenilenecek`. Tarih `next_refresh_at`'ten
`nextRefreshLabel` ile üretiliyor. Arşiv ve ayarlar etkilenmiyor: kredisiz kullanıcı
geçmişini okuyabilmeli.

**402 yarışı.** Bakiye önbellekten geldiği için kullanıcı 1 kredi görüp 402
alabilir (başka bir cihazdan harcamış olabilir). Bu durumda hata metni gösterilir ve
bakiye sorgusu geçersiz kılınır (`invalidateQueries`). Sessizce yutulmuyor — kullanıcı
neden üretemediğini bilmeli.

**Satın alma yok:** "kredi al" butonu **eklenmiyor.** Çalışmayan bir buton
göstermek, olmayan bir özelliği vaat etmektir.

### 9.1 Önce kapatılması gereken hata

`docs/ROADMAP.md` Faz 5'te kayıtlı **kullanıcılar arası React Query cache sızıntısı**
(2026-08-20, düzeltilmedi) bu işten önce kapatılmalı: `queryClient` modül seviyesinde
singleton ve oturum değişiminde temizlenmiyor. Bakiye de bir sorgu anahtarı olacağı
için, kredi sistemi bu hatayı **para gösteren bir hataya** dönüştürür — yeni kullanıcı
bir an başkasının bakiyesini görür.

Bu spec'in kapsamında değil ama **uygulama sırasının ilk adımı**: implementation
plan'ın ilk task'ı `onAuthStateChange`'de `queryClient.clear()`.

---

## 10. Kapsam dışı

- **IAP / satın alma** (§2.1) — ayrı spec, mağaza hesapları alındığında
- Abonelik (`docs/MVP.md §5.2` MVP dışı tutuyor)
- Kredi paketi fiyatları — ürün tanımıyla birlikte, IAP spec'inde
- Kredi transferi, hediye, promosyon kodu
- Değişken kredi bedeli (uzun playlist daha pahalı vb.) — kullanıcıya açıklanamaz
- Kredi geçmişi ekranı — ledger var, arayüzü yok; kullanıcı istemedi
- **Üretim yaşam döngüsü:** `generation_requests` satırının en başta `pending`
  yazılıp sonunda `completed`/`failed`'a çekilmesi (§4.1). Bugün yalnızca
  `completed` yazılıyor, başarısız üretimler iz bırakmıyor ve `docs/MVP.md §11`'in
  "playlist üretim başarı oranı" metriği ölçülemiyor. Gerçek bir boşluk, ama kredi
  sisteminin işi değil — kendi maddesi olmalı
- Skorlama motorunun açık işleri: `PLAYLIST_ENGINE=llm_v2` varsayılan olduğundan
  o yol canlıda koşmuyor (`artist_picker.py` ve `llm_pipeline_v2.py` içinde
  `artists_repo`/`tags` referansı yok). Etiket bolluğu artefaktı, taze hesap A/B ve
  `neutral_prompt_similarity` kalibrasyonu **çalışmayan bir kod yolunun** açık işleri.

---

## 11. Kabul kriterleri

1. Yeni kullanıcı ilk isteğinde 15 kredili hesap alıyor, migration veri doldurmuyor
2. Üretim 1 kredi düşüyor; `free` boşalmadan `paid`'e dokunulmuyor
3. Bakiye 0'ken `POST /generations` **402** dönüyor ve LLM çağrısı **yapılmıyor**
4. Üretim hatası kredi iade ediyor; iade harcamanın kovasına dönüyor
5. Ay dönümünde `free` 10'a yenileniyor, `paid` dokunulmuyor, kalan `free` uçuyor
6. 1 kredili hesapta N paralel istekten tam olarak 1'i başarılı
7. Aynı `Idempotency-Key` iki kez ödeme yapmıyor
8. `free_balance == SUM(delta WHERE bucket='free')` invariantı test ediliyor
9. `CREDITS_ENFORCED=false` bütün zorlamayı kaldırıyor, ledger'ı bırakıyor
10. Ana ekran bakiyeyi gösteriyor; kredi bitince buton kapanıyor ve yenileme
    tarihi yazıyor
11. `grant_credits.py` ile ölçüm hesabına bakiye verilebiliyor
12. `pnpm api:test`, `pnpm api:migrate:check`, `pnpm -r lint`, `pnpm -r typecheck`
    temiz
