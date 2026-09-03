# Geri bildirim sebep kodları — tasarım

> 2026-09-03 · durum: **uygulandı** (§11 uygulama sonrası)

`down` sinyaline "neden" ekleyen bir alan. Amacı tek: kullanıcı bir parçayı
beğenmediğinde **hattın hangi katmanının bozduğunu** söyleyebilmek.

Çıkış noktası `docs/ONERI_MOTORU_LLM_V2.md` §11'in bir satırı: dinleme testinin
altyapısı hazır (`user_feedback` tablosu `playlist_item_id` taşıyor), eksik olan
sebep kodları — *"onlar olmadan `down` sinyali hangi katmanın bozduğunu
söylemiyor."*

---

## 1. Bu iş bir ÖLÇÜM ALETİ, motor değişikliği değil

En baştaki sınır: **motor sebepleri okumuyor.** Ne pass 1 istemine, ne
`TasteProfile`a, ne kota merdivenine giriyor.

Gerekçe projenin kendi kararı: geri bildirim işi (2026-08-27) parça
beğen/beğenme sinyalini bilerek motora BAĞLAMADI — *"ölçülmemiş kalite iddiası
olurdu; veri birikince ayrı iş"*. Sanatçı düzeyinde kaçınma bağlandı çünkü onun
anlamı tek ve nettir. Sebep kodlarını veri birikmeden hatta bağlamak aynı hatanın
tekrarı olurdu: hangi kodun ne sıklıkta ve ne kadar tutarlı geldiğini bilmeden
motoru ona göre oynatmak, ölçülmemiş bir iddiayı koda yazmaktır.

Bu iş veriyi toplamaya başlıyor. Motora bağlama kararı ölçümden sonra verilecek.

---

## 2. Hattın katmanları ve dinleyicinin görebildiği

| Katman | Ne yapıyor | Bozulunca dinleyici ne duyar |
|---|---|---|
| pass 0 | tanıdıklık kolunu seçer | liste ya hep bildiği ya hiç bilmediği isimler |
| pass 1 | sanatçıları seçer | sanatçılar isteğe uymuyor |
| katalog havuzu | sanatçıdan gerçek parçalar okur | sanatçı doğru, gelen kayıtlar alakasız |
| pass 2 | havuzdan 25 parça seçer | sanatçı doğru, **şarkı** yanlış |
| pass 3 + kota merdiveni | kırık parçaları değiştirir (`dolgu`) | küratörün seçimi değil yedeği çalıyor |

**Kullanıcı bu tabloyu bilemez ve bilmesi de istenmiyor.** Bu yüzden kodlar
katman adı DEĞİL **belirti**: dinleyicinin gerçekten fark edebildiği şey.
Belirtiyi katmana çevirmek bizim işimiz ve §3'te yazılı — bu eşleme kodun içinde
değil belgede duruyor, çünkü bir yorumdur ve ölçümle değişebilir.

---

## 3. Kod seti

| Kod | Arayüz etiketi | İşaret ettiği katman |
|---|---|---|
| `wrong_stance` | isteğime uymadı | pass 1 + pass 2 |
| `wrong_track` | sanatçı doğru, şarkı yanlış | pass 2 / pass 3 / `dolgu` |
| `too_familiar` | bunu zaten dinliyorum | pass 0 kolu, çapa bütçesi |
| `too_random` | alakasız geldi | pass 1 sapması, havuz sapması |
| `not_for_me` | sadece sevmedim | **kusur değil** |

**`wrong_track` setin en değerli kodu.** Sanatçı seçiciyi küratörden ayıran tek
sinyal bu. §10.1'in ölçümünde `dolgu` medyanı 7/25, en kötü turda 16/25 —
yani listenin üçte ikisi küratörün sırasıyla değil yedek sırasıyla kurulabiliyor
ve bunun kullanıcıya ne hissettirdiği hiç ölçülmedi. `wrong_track` oranı o
sorunun cevabı.

**`too_random` yeni bir riski de yakalıyor.** 2026-09-03'te eklenen baskın
kimlik kademesi (§10.2) eşleştirmede **kimliği değiştiriyor**: aranan ad
künyede geçmiyorsa arama sonucunun baskın sanatçısı kabul ediliyor. Sapma
ihtimali taşıyan tek yer orası ve `too_random` onu görecek tek sinyal.

**`not_for_me` şart.** Olmazsa kusur olmayan bir duygu ("bu şarkıyı sevmedim,
motorun suçu değil") teşhis kodlarından birine sızar ve veriyi kirletir. Ayrıca
**atlamaktan farklı**: atlama "söylemedim" demek, `not_for_me` "söylüyorum, bu
sizin hatanız değil" demek. Yüksek atlama oranı belirsiz, yüksek `not_for_me`
oranı bilgi.

**Playlist düzeyi = aynı set eksi `wrong_track`.** Bir liste için "sanatçı
doğru, şarkı yanlış" anlamsız. Kural bu kadar basit tutuldu ki iki yerde iki
farklı liste bakımı gerekmesin.

**Etiketler değişmez sayılmalı.** Kod adları ve Türkçe etiketleri sonradan
değiştirmek toplanmış veriyi böler. Değiştirilecekse ölçüm sıfırlanır.

---

## 4. Veri modeli — migration 0015

`user_feedback` tablosuna tek kolon:

```
reason TEXT NULL
```

İki CHECK, tablonun kendi deyimiyle:

| Kısıt | Ne diyor | Neden bu deyim |
|---|---|---|
| `reason_valid` | `reason IS NULL OR reason IN (...)` | `feedback_type`'ın TEXT + CHECK deseni. Native enum yerine bu — CHECK değiştirmek düz bir işlem (`models/generation.py` `status` kolonuyla aynı gerekçe) |
| `reason_only_for_down` | `reason IS NULL OR feedback_type = 'down'` | `artist_key_only_for_less_artist`'ın aynadaki eşi. `down` → `up` geçişinde bayat sebep kalmasın |

Satır başına TEK `reason`. Tablo zaten "kullanıcı şu an ne düşünüyor" tutuyor,
olay defteri değil (hedef başına tek satır, kısmi tekil indeksler); sebep de o
satırın bir alanı.

**Yeni indeks YOK.** Ölçüm sorgusu kullanıcı başına birkaç yüz satır tarıyor ve
teşhis amaçlı, sıcak yolda değil. Motor sebepleri okumadığı için (§1) üretim
başına koşan bir sorgu da yok.

---

## 5. API

`reason` **opsiyonel**. Zorunlu olsaydı kullanıcı ya vazgeçerdi ya rastgele
seçerdi; `down` tek başına da sinyal taşıyor.

**Yazma:**

```
PUT /playlists/{id}/items/{position}/feedback   { value, reason? }
PUT /playlists/{id}/feedback                    { value, reason? }
```

İki ayrı `Literal`: item ucu beş kodu, playlist ucu dördü kabul ediyor.
`PlaylistVerdict`in `less_artist`i dışlamasıyla aynı desen — sözleşme tipte
duruyor, 422'yi pydantic veriyor.

`value != "down"` iken `reason` gelirse **422**. Sessizce düşürmek bu projenin
reddettiği şey; istemci yanlış gövde gönderiyorsa bunu öğrenmeli.

`value = None` (kaldırma) ile `reason` birlikte gelirse de 422: kaldırılan bir
geri bildirimin sebebi olamaz.

**Okuma:** `PlaylistFeedback` iki alan kazanıyor.

```
playlist: "up" | "down" | null
playlist_reason: <kod> | null
items: { position: value }
item_reasons: { position: <kod> }
```

Sebepler `items`in içine gömülü bir nesneye DEĞİL ayrı bir sözlüğe konuyor:
`items` bugün `dict[int, FeedbackValue]` ve arayüz onu doğrudan okuyor
(`feedback.data?.items[String(position)]`). Değeri nesneye çevirmek üç çağrı
yerini ve mobil tipleri değiştirirdi; ayrı sözlük eklemek hiçbirine dokunmuyor.

---

## 6. Mobil akış

**Aynı `Modal` sebep adımına geçiyor.** İç içe `Modal` YOK: bu projede o desen
bir kez ısırdı — `TrackFeedbackSheet`te karartılmış zeminin `accessibilityRole`
taşıması RN Web'de iç içe `<button>` üretmiş, Android'de kart `clickable` çıkıp
başlıkları yutmuş ve **dokunuşlar ara sıra hiç kaydedilmemişti** (cihazda
ölçüldü). Adım değişimi bileşenin kendi state'i.

Akış:

1. `⋯` → menü (beğendim / beğenmedim / bu sanatçıdan daha az öner)
2. "beğenmedim" → **sebep adımı**: 5 satır + `sebep belirtmeden geç`
3. Seçim ya da atlama → tek PUT, sayfa kapanıyor

**Toggle sözleşmesine DOKUNULMUYOR.** Seçili `down`a tekrar dokunmak hâlâ `null`
gönderiyor (toggle istemcide, PUT saf "bu değere ayarla" — spec §3.2'nin
kararı). Sebep, seçildikten sonra menüde **yalnızca gösteriliyor**:
`beğenmedim · isteğime uymadı`. Değiştirmek için kaldır-yeniden ekle.

Alternatif "seçili `down`a dokunmak sebep adımını açsın" reddedildi: toggle'ı
bozar ve kaldırma için ayrı bir satır gerektirir. Nadir bir eylem için iki
dokunuş, yeni bir etkileşim modelinden iyidir.

Playlist düzeyi geri bildirimi aynı akışı izliyor, dört kodla.

---

## 7. Ölçüm

`apps/api/scripts/measure_feedback.py <user_id>` — bu iş olmadan kodlar
yazılıp okunmaz, yani script kapsamın parçası, sonraki iş değil.

Bastığı şey: sebep dağılımı + sebeplerin üretim metadata'sıyla çapraz tablosu.
Sorulacak sorular:

- `too_familiar` işaretli parçalar hangi `tanidiklik` okumasından geldi?
  (`default` çıkıyorsa pass 0 o isteği yanlış okuyor demektir)
- `wrong_track` oranı yüksek `dolgu`lu üretimlerde daha yüksek mi?
  (öyleyse kota merdiveni kürasyonu gerçekten bozuyor)
- `too_random` işaretli parçalar `sanatci_baskin > 0` olan turlarda toplanıyor
  mu? (öyleyse baskın kimlik kademesi sapıyor)

Script içinde düz `SELECT`: teşhis aracı, sırf onun için repo protokolüne metot
eklemek fazlalık olurdu. `measure_report.py` ve `measure_familiarity.py` ile aynı
kabuk (`PYTHONPATH=.`, HTTP atlanıyor).

---

## 8. Test

Backend TDD, iki repo implementasyonuna karşı (bellek içi + SQL) — geri bildirim
işinin dersi tam buydu: `artist_name`in item'dan JOIN'le okunması SQL testinde
bellek içi repodan **ayrıştığı** için yakalandı.

Kapsanacaklar:

- `reason` yazılıyor ve GET'te geri dönüyor
- `down` → `up` geçişi sebebi **temizliyor** (CHECK'in koruduğu şey)
- `value=None` + `reason` → 422; `value="up"` + `reason` → 422
- playlist ucu `wrong_track` reddediyor (422), item ucu kabul ediyor
- kaldırma sonrası yeniden ekleme sebebi sıfırdan yazıyor

Mobil testsiz (proje kararı: *"test yok, elle doğrula"*). `tsc` + `eslint` +
emülatörde elle akış.

---

## 9. Kapsam dışı — bilinçli

- **Motor tüketimi** (§1). Bu işin tamamı yazma ve ölçme.
- **Serbest metin yorum.** Beş kod kapalı bir küme; serbest metin ölçülemez ve
  moderasyon yükü getirir.
- **`up` için sebep.** "Neden beğendin" teşhis değeri düşük: beğenilen parça
  hattın doğru çalıştığını zaten söylüyor. Kolon `down`a bağlı (CHECK), gerekirse
  sonra gevşer.
- **Çoklu sebep.** Satır başına tek kod. İki sebep seçilebilmesi ölçümü
  ağırlaştırıyor ve bugün cevaplanacak soruların hiçbiri onu gerektirmiyor.
- **Geçmiş `down` satırlarını geriye dönük etiketlemek.** Ölçüm hesabında
  duran işaretler sebepsiz kalıyor; yeni veri baştan toplanacak.

---

## 10. Riskler

| Risk | Neden kabul edilebilir |
|---|---|
| Sebep oranı düşük kalır (herkes atlar) | Atlama oranının kendisi de veri; `down` sinyali zaten korunuyor |
| Kullanıcı `wrong_stance` ile `too_random`u karıştırır | Etiketler ayrı şeyler söylüyor ("uymadı" vs "alakasız"); karışırsa ölçümde iki kodun toplamı yine kullanılabilir |
| Beş seçenek sayfayı uzatır | Sebep adımı AYRI adım, ilk menü üç satır kalıyor |
| Kod seti yanlış çıkar | En gerçek risk. Değiştirmek toplanmış veriyi böler — o yüzden karar burada, uygulamadan önce verildi |

---

## 11. Uygulama sonrası

Uygulandıktan sonra bu bölüme ölçülenler yazılacak: ilk sebep dağılımı, atlama
oranı, ve çapraz tablonun §7'deki üç soruya verdiği cevap.

---

*Uygulandı 2026-09-03. §11'in içeriği aşağıda.*

### 11.1 Planın kaçırdığı bağımlılık: metadata kalıcı değildi

§7'nin üç çapraz sorusu üretim metadata'sına dayanıyor (`tanidiklik`, `dolgu`,
`sanatci_baskin`). Uygulama sırasında görüldü ki **o sözlük hiçbir yere
yazılmıyordu**, yalnızca `logger.info` ile loglanıyordu — yani "wrong_track oranı
yüksek `dolgu`lu üretimlerde mi yükseliyor" sorusu grep'le cevaplanabilir bir şey
değil ve script olduğu gibi koşamazdı.

Kapsam buna göre genişletildi (migration **0016**): `generation_requests.
metadata_json`, nullable JSONB. Üç karar:

- **`Generation` şemasına alan EKLENMEDİ.** Repo'ya ayrı parametre veriliyor
  (`create(..., metadata=None)`), çünkü o şema API yanıtı ve motorun iç
  sayaçları istemcinin sözleşmesi değil. Bir SQL testi bunu koruyor
  (`test_metadata_API_YANITINA_girmiyor`).
- **Yazılan şey loglananın AYNISI** (`_loggable_metadata` beyaz listesi), ham
  sözlük değil. O beyaz listenin gizlilik gerekçesi ("hat ileride bir alan
  eklerse sessizce kişisel veri loglanmasın") satıra yazmak için de aynen
  geçerli.
- **`none_as_null=True` şart.** Varsayılan davranışta SQLAlchemy Python `None`'ı
  SQL NULL değil **JSON `null`** olarak yazıyor ve `metadata_json IS NULL`
  metadata'sız satırları bulmuyor. Gerçek Postgres'te ölçüldü; test yazıldı.
  `parsed_intent_json` aynı desende ve aynı tuzağa açık — bugün onu `IS NULL`
  ile sorgulayan kimse yok, o yüzden dokunulmadı (ayrı iş).

Geriye dönük doldurma YOK: 0016 öncesi üretimlerin koşulları kaydedilmedi ve
ölçüm scripti onları `?` altında, paydaya katmadan gösteriyor.

### 11.2 Emülatörde doğrulanan akış

Android emülatöründe (AVD `undertone`, gerçek oturum) uçtan uca koşuldu:

| Kontrol | Sonuç |
|---|---|
| `⋯` → "beğenmedim" → sebep adımı | 5 kod + "sebep belirtmeden geç", aynı `Modal` |
| Sebep seçimi → satırda `✕` | ✓ |
| Menüyü yeniden aç | `beğenmedim · sanatçı doğru, şarkı yanlış` + ✓ |
| Seçiliye tekrar dokunmak | işaret kalktı — **toggle sözleşmesi korundu** |
| "sebep belirtmeden geç" | `✕` var, menüde sebep eki yok |
| Koyu tema | okunuyor, kart opak |

**İlk turda yanlış bir sonuç alındı ve sebebi kod değildi:** uygulama zaten
çalışıyordu ve ESKİ JS bundle'ını tutuyordu, yani sebep adımı hiç görünmedi.
`am force-stop` + yeniden başlatma taze bundle çektirdi. Metro'yu yeniden
başlatmak tek başına yetmiyor — bir sonraki cihaz doğrulamasında ilk adım bu
olmalı.

### 11.3 Ölçüm: henüz veri yok, bilinçli

Script akışı doğrulandı (emülatörde girilen 3 işaretle: 3 down, 1'i sebepli,
atlama %67) ve ardından **o satırlar SİLİNDİ**. Gerekçe: onlar gerçek dinleme
kararı değil, benim arayüz testimdi; sebep kodlarının ölçüleceği veri seti
sahte satırla başlamamalı.

Yani §7'nin üç sorusu **henüz cevapsız** ve cevaplanması kullanıcının gerçek
kullanımına bağlı. Bu iş aleti kurdu, ölçümü değil.

### 11.4 Playlist düzeyi akış — aynı gün kapandı

§11.2'nin bıraktığı açık uç aynı gün kapatıldı (`016abde`). `✕`e dokunmak dört
kodla sebep sayfasını açıyor (`wrong_track` YOK — bir liste için anlamsız),
seçilen sebep satırda `bu liste nasıldı? ♥ ✕ isteğime uymadı` biçiminde
gösteriliyor.

**Neden ayrı bir bileşen (`ReasonSheet`) oldu:** parça menüsünde sebep, açık
olan sayfanın İKİNCİ ADIMI — orada ortada zaten bir `Modal` var ve iç içe
`Modal` bu bileşen ailesinde bir kez ısırdı. Playlist satırı ise satır içi iki
ikon; ortada açık sayfa olmadığı için sebep kendi `Modal`ıyla geliyor. Ortak
olan kabuk değil, **liste ve etiketler**: `lib/feedback.ts` tek kaynak ve
`PLAYLIST_REASONS`, `ITEM_REASONS`ten türetiliyor.

**Vazgeçme (zemine dokunma) hiçbir şey YAZMIYOR.** "beğenmedim yaz, sebebi boş
bırak" yolunun adı `sebep belirtmeden geç`; ikisini aynı şeye bağlamak o satırı
anlamsız kılardı. Emülatörde doğrulandı: vazgeçince tabloda 0 satır.

Sebep etiketi `textMuted`, `textFaint` değil — bilgi taşıyan metin
([[koyu-tema-bulgulari]]'nın kararı).

**Emülatörde doğrulanan dört yol** (gerçek oturum + her adımda DB kontrolü):
sayfa dört kodla açılıyor · seçim satırda görünüyor · seçili `✕`e dokunmak
kaldırıyor · atlama sebepsiz `down` yazıyor · vazgeçme hiçbir şey yazmıyor.
Koyu temada okunuyor, kart opak.

`DENENMEDİ:` iOS.
