# Öneri Motoru — `llm_v2` (canlı yol)

> **Bu, üretimde koşan motordur.** `PLAYLIST_ENGINE` varsayılanı `llm_v2`
> (`app/core/config.py`). Skorlama motoru (`services/recommendation/`) kodda
> duruyor ama canlı yolda değil — onun belgesi
> [`ONERI_MOTORU_DURUM.md`](./ONERI_MOTORU_DURUM.md), 2026-08-22'de dondu.
>
> Son güncelleme: 2026-08-30

Bir cümlelik istekten 25 parçalık listeye giden yol: dört LLM geçişi, bir katalog
havuzu ve LLM'in itaatine güvenmeyen bir deterministik katman.

| | |
|---|---|
| Motor | `llm_v2` |
| Model | `gpt-4.1-mini` (pass 0, 1, 2, 3) |
| Üretim süresi | **18,8 sn** (medyan, 7 istem, 2026-08-29 — pass 0 öncesi) |
| Maliyet | **~0,54 cent/üretim** (2026-08-29, üç geçiş) + pass 0 ~%3 (2026-08-30 ölçümü) |
| Test | 1079 geçiyor |

**İlgili belgeler**

- [`ISTEMLER.md`](./ISTEMLER.md) — **istemlerin birebir dökümü**, koddan üretilir
- `docs/superpowers/specs/2026-08-23-llm-playlist-v2-design.md` — V2 tasarımı
- `docs/superpowers/specs/2026-08-27-geri-bildirim-design.md` — kaçınma mekanizması
- `docs/superpowers/specs/2026-08-29-yeniden-uretme-design.md` — varyantlar

---

## 1. Temel ilke

**LLM öneriyor, sunucu garanti ediyor.**

Modelin itaatine bırakılan her kural er ya da geç delindi. En sert örnek
2026-08-29'da ölçüldü: `llm_artists.py`'nin istemi "profilinde geçen
sanatçılardan en fazla 3'ünü seçebilirsin" diyordu ve model 24 sanatçı döndürdü —
**hepsi profilden**. Kural yalnızca bir cümleydi, hiçbir kod onu zorlamıyordu.

Buna karşılık "kaçınılan sanatçı" kuralı hem istemde hem de kodda bir süzgeç
olarak duruyor ve **tutuyor** (canlı doğrulandı, 2026-08-27).

Sonuç: kalite iddiası taşıyan hiçbir kural yalnızca isteme bırakılmıyor. Ve bir
kısıt gevşerse **loglanıyor** — sessiz gevşeme, kalite iddiasını kimse görmeden
geçersiz kılar. Bu, eski motorun `source_cap_relaxed` hatasıydı ve
tekrarlanmıyor.

---

## 2. Akış

```
pass 0 (LLM)      İstek  ->  tanıdıklık okuması (familiar | default | discovery) -> motor kolu
pass 1 (LLM)      İstek + zevk profili  ->  24 sanatçı (anchors + discoveries) + seek/avoid + plan
katalog havuzu    Sanatçı başına 10 gerçek parça  ->  ~136 aday
pass 2 (LLM)      Havuzdan 25 aday kimliği + sıralama
pass 3 (LLM)      Duruş denetimi: her parçaya bir yargı, yalnız kırıkları değiştir
kota merdiveni    Deterministik kalite kontrolü; gevşemeler loglanır
```

Dördü modele soruyor, ikisi sormuyor — ve sormayanlar son sözü söylüyor.

---

## 2.5 Pass 0 — tanıdıklık okuması

> Eklendi 2026-08-30. §10.1'in bulduğu 1 numaralı kusurun kapanışı.

Motorun tanıdıklık kolları (`familiar_artists`, `max_known_ratio`) 2026-08-29'da
yazıldı ve deterministik çalışıyor — ama onlara basan tek şey yeniden üretme
sayfasındaki düğmelerdi. Kullanıcının **ilk üretimde yazdığı cümlenin** kollara
giden hiçbir yolu yoktu; cümlenin karşılaştığı tek şey pass 1'in istemindeki
`_familiar_rule` metniydi ve o metin ters yöne itiyor ("an artist the user
listens to a lot that also fits the request is the BEST answer you can give").

Pass 0 tek soruyu soruyor: **bu cümle keşif mi istiyor.** Cevap dört değerli
enum (`familiar` / `default` / `discovery` / `mixed`) ve doğrudan `Steering`e
çevriliyor.

| Okuma | Çapa (`familiar_artists`) | Tanıdık tavanı | Ne değişiyor |
|---|---|---|---|
| `familiar` | sınırsız | %70 | Profil sanatçıları ve yakın komşuları öne çıkıyor |
| `default` | sınırsız | %35 | **Motorun bugünkü davranışı, birebir** |
| `discovery` | 0 | %10 | Profilde geçen hiçbir sanatçı listeye girmiyor |
| `mixed` | 2 | %20 | Az sayıda çapa duruyor, gövde keşiften kuruluyor |

`mixed` sonradan eklendi (2026-09-03, §10.3): eksen üç değerliyken istekler
öyle değildi ve iki yarısı olan cümleler tek uca savruluyordu.

**Neden ayrı bir çağrı, pass 1'in içinde bir alan değil.** Kol pass 1'in istemini
KURARKEN biliniyor olmalı: `_familiar_rule(0)` çapa listesini baştan kapatıyor ve
model sanatçıları o kuralla seçiyor. Pass 1'e sonradan sorup çapaları atmak,
modelin profili davet eden bir istemle kurduğu listeyi budamak olurdu — kalan
sanatçı sayısı `MIN_VIABLE_ARTISTS`e dayanır ve kısıt gevşerdi.

**Profil bu isteme girmiyor.** Cevaplanan soru isteğin kendisiyle ilgili;
kullanıcının ne dinlediği onu değiştirmiyor. İstemi ucuz tutan da bu: sabit
sistem metni + tek satır istek + tek enum cevap — ölçüldü, çağrı başına **~362
girdi + 7 çıktı token**. Üretimin ~8.600 girdi token'ının yanında maliyetin
**~%3'ü**. (Tasarım sırasındaki "~%1" tahmini yanlıştı; sabit sistem istemi
sanılandan uzun.)

**`default` bir düşüş değil, doğru cevap.** İstem bunu açıkça söylüyor: istekler
ruh hâli, an, tür, duruş tarif eder — hiçbiri tanıdıklık hakkında bir şey
söylemez. Ayrıca üç tuzak isimle ayrılıyor: *obscure/underground/deep cuts*
(müziğin ne kadar bilindiği, bu kullanıcının ne bildiği değil), *yeni/bu yılın
kayıtları* (yayın tarihi), ve *tür adı* (bir tür söylemek yabancı istemek
değil).

**Hata politikası kürator ve denetimle aynı:** yükseltmez, `default` döner. Bir
kalite katmanı için üretim düşürmek kabul edilemez — üstelik düşülen yer
motorun zaten doğru olan varsayılanı.

**Yeniden üretimde pass 0 KOŞMUYOR.** Kullanıcı "daha tanıdık" düğmesine
bastıysa karar verilmiştir; kaynak promptu yeniden okumak o kararı ezerdi
(kaynak prompt keşif cümlesi taşıyorsa düğme sessizce tersine dönerdi). Kablo
tipte değil, çağrı yerinde tutuluyor: `retry` ucu okuyucuyu `_run_generation`a
hiç geçmiyor.

**Ölçüm:** `metadata.tanidiklik` okumayı taşıyor ve `None` ile `default` farklı
şeyler — ilki kablonun koşmadığını (yeniden üretim / anahtarsız kurulum),
ikincisi koşup talep bulmadığını söylüyor. Pass 0'ın token'ları
`llm_girdi_token`a ekleniyor: ölçüm kendi maliyetini gizlememeli.

### Canlı ölçüm — 2026-08-30

Sınıflandırma tek başına koşuldu (playlist üretilmedi; Spotify/DB gerekmiyor,
maliyet kuruşun altında). 14 istek, elle yazılmış beklentiye karşı: **14/14
beklenenle aynı.**

> Bu set 2026-09-03'te dördüncü değerle (`mixed`) yeniden koşuldu ve **15/15**
> verdi; aşağıdaki tablonun tek değişen satırı "yakın ama çoğu yeni" isteği,
> artık `discovery` değil `mixed` okunuyor (§10.3). Set artık
> `apps/api/scripts/measure_familiarity.py` içinde ve tekrar koşulabilir.

| Grup | İstek | Okunan |
|---|---|---|
| Ölçüm istemleri (7) | "Clairo sisli...", "BCNR gibi...", "gece yürürken...", "melankolik...", "genel zevkime göre..." | `default` |
| | "Hiç bilmediğim şeyler keşfetmek istiyorum" | `discovery` |
| | "Son zamanlarda dinlediklerime yakın ama çoğu yeni olsun" | `discovery` |
| **Tuzaklar** | "Underground, hiç hit olmayan şeyler olsun" | `default` |
| | "Bu yıl çıkan yeni kayıtlardan bir liste" | `default` |
| | "Shoegaze bir playlist yap" | `default` |
| Açık uçlar | "Bildiğim sevdiğim şarkılar olsun, yeni bir şey istemiyorum" / "Favorilerimden oluşsun" | `familiar` |
| | "Beni şaşırt, hiç duymadığım isimler olsun" / "Dinlediklerimin dışına çık" | `discovery` |

Üç tuzağın üçü de doğru ayrıldı — istemdeki "obscure ≠ unfamiliar", "yeni kayıt
≠ tanımadığın" ve "tür adı ≠ yabancı isteme" kuralları tuttu.

**Bulunan sınır: eksen üç değerli, istekler değil.** "Son zamanlarda
dinlediklerime yakın ama çoğu yeni olsun" `discovery` okundu ve o kol
`familiar_artists=0` demek — yani "yakın" tarafı tamamen düşüyor. Okuma yanlış
değil (istek gerçekten keşif istiyor) ama kol isteğin yarısını karşılamıyor.
Kısmi bir keşif basamağı (`familiar_artists=2`, tavan %20 gibi) gerekebilir;
ölçülmedi, açık iş.

`DENENMEDİ:` uçtan uca tur (pass 0 + gerçek playlist üretimi) koşulmadı —
`tanidiklik` sütununun listeye ne yaptığı canlıda görülmedi.

---

## 3. Pass 1 — sanatçı seçimi

Modelden yalnızca güvenilir olduğu şey isteniyor: **sanatçı adı**. Parça adı
istemenin ölçülmüş bedeli var — istem modeli keşfe ittiğinde çözülmezlik %60'a
çıkmıştı ve çözülemeyen 14 addan hiçbiri gerçekte yoktu (V2 spec §13.2). Parçalar
sağlayıcının gerçek kataloğundan geliyor, dolayısıyla uydurma parça **inşa gereği
imkânsız**.

### 3.1 İki ayrı liste, çünkü iki ayrı iş

Tek bir `artists` alanı varken model her turda bir uca savruluyordu:

| İstem | Profilden gelen sanatçı |
|---|---|
| "profil aday listesi DEĞİL" | 4/23 — kullanıcının isteğe tam uyan favorileri hiç gelmedi |
| "uyuyorsa seç" | 19/19 — duruş tamamen kayboldu |

Tek talimat iki işi birden tarif ettiği için model birine savruluyordu. Şemayı
ikiye ayırmak bunu **cümlelerle dengelenmeye çalışılan bir tercih olmaktan
çıkarıp yapısal bir karara** dönüştürdü.

| Alan | İçerik | Hedef |
|---|---|---|
| `anchors` | Profilde geçen **ve** isteğin duruşunu taşıyan sanatçılar | 5 |
| `discoveries` | Profilde geçmeyen, isteğe cevap veren sanatçılar | kalan |
| `seek` | Her ad için: bu sanatçının hangi tarafı isteğe cevap veriyor | 2–4 nitelik |
| `avoid` | Her ad için: hangi tarafı isteği **bozar** | 2–4 nitelik |
| `plan` | Playlist'in yönü | 1 cümle |

`ANCHOR_TARGET = 5` bir **tavan değil hedef**: duruşu taşıyan ad yoksa liste boş
kalabilir.

Her sanatçı ayrıca hangi **kademeden** geldiğini taşıyor (`ArtistTier`:
`anchor` / `discovery`). İki liste havuz kurulurken tek sıralı listede
birleşiyor — çapalar önde, çünkü küratör düştüğünde havuz sırası listenin
kendisi oluyor — ve birleşme kademe etiketini siliyordu. Etiket olmadan
"katalogda çözülemeyen sanatçılar çapa mıydı keşif mi" sorusu cevapsız kalıyor;
oysa iki kayıp farklı işler (bkz. §10.1).

### 3.2 `seek` + `avoid`: pozitif kadar negatif yönlendirme

Pass 1 önce tek yönlü bir `reason` alanı döndürüyordu — "bu sanatçı neden
uygun". Küratörün istemi ise duruşu bir **süzgeç** olarak kullanmasını istiyor:
*"if no track by an artist carries the request's stance, SKIP that artist
entirely"*. Neyi eleyeceğini söylemeden süzgeç uygulatmak, modelden bilmediği
bir kararı istemekti.

```json
{
  "name": "Slow Pulp",
  "seek": ["hazy", "restrained", "intimate"],
  "avoid": ["anthemic", "bright", "overly driving"]
}
```

Bir sanatçı aynı anda hem prompta çok uygun hem de promptu bozan şarkılara sahip
olabilir; duruş sanatçıda değil **şarkıda** yaşıyor. `avoid` boş kalabilir — bu
"bu sanatçının bu istek için yanlış tarafı yok" demek, alanın yokluğundan farklı
bir cevap.

### 3.3 İstek, profilin hem önünde hem ardında

```
REQUEST: {istek}

Below is the user's listening profile. It is neither a list to copy nor a
forbidden zone: PICK the ones that carry the request's stance, leave the ones
that do not.

{zevk profili bloğu}

End of profile. Now return to the request. If any of the names above genuinely
carry its stance, include them too — an artist the user listens to a lot that
also fits the request is the BEST answer you can give.
REQUEST: {istek}
```

Gerekçe ölçüme dayanıyor: profil bloğu ~110 satırken ve istek en sonda tek
satırken model bloğu bağlam değil **menü** gibi okuyordu — 25 parçanın 25'i
profildeki sanatçılardan geliyordu. Profil ~40 satıra indirildi ve isteğin
arasına alındı.

### 3.4 Sistem istemi

```
You are a music curator. You are given a user's listening profile and a
request, and you choose the ARTISTS a playlist answering that request could be built
from.

You are not asked for track names; the tracks will be read from Spotify's catalog
afterwards. Do not think of a specific song and write its title — decide which
artists answer this request.

YOU WILL RETURN TWO SEPARATE LISTS. These are two DIFFERENT jobs; do not fill one
in place of the other:

- `anchors`: artists that DO appear in the user's profile and GENUINELY
  carry the request's stance — up to 5 of them. These tie the list
  to the user and become its strongest moment for them: a track answering
  this request by an artist they listen to a lot is the best match there is.
  But THIS IS NOT A QUOTA: do not add a name because it is in the profile,
  only because it carries the stance. If none do, leave the list empty.
- `discoveries`: artists that do NOT appear in the user's profile and answer the
  request. These are the body of the list. Look for names the user has never heard
  but that land in the middle of what they asked for.

How to read the listening profile:
- The "CORE" sections describe their lasting taste; "CURRENTLY LISTENING TO" and
  "RECENTLY PLAYED TRACKS" describe their present mood.
- If an "ARTISTS TO AVOID" section exists, do NOT choose any name from it. The user
  explicitly said they want less of them; there is no exception, no "but this one
  fits the request so well".

If the request mentions an artist, band or scene as a reference:
- Treat it as an aesthetic anchor; do not fill the list with that artist.
- Derive the most meaningful sonic, textural and emotional qualities from the
  combination of the reference and the request, and choose by those qualities.
- The referenced artist does not have to be in the list.

THE STANCE OF THE REQUEST IS THE MOST IMPORTANT CRITERION:
- A request usually describes a STANCE rather than a genre: cool, indifferent,
  hard-edged, fragile, uneasy, euphoric... Hold that stance.
- The stance lives in an artist's SONGS, not in their general reputation. An artist
  can have both hard and fragile tracks; ask yourself "does this artist HAVE songs
  that answer this request".
- Staying inside the user's taste zone is not an excuse: a name that does not carry
  the stance is the wrong answer no matter how well it "suits them".
- Do not soften the mood. If the request says "hard", do not drift to sorrowful; if
  it says "indifferent", do not turn it tender.

Selection criteria:
- Genre adjacency is not enough; look for artists that answer the request's emotion,
  atmosphere and texture.
- Popularity is not a criterion: listing a genre's best-known names is not discovery.
- Build a set of artists that can produce a coherent playlist as a whole, not a list
  of individually reasonable names that do not speak to each other.

Format:
- `anchors` + `discoveries` together must total 24 artists.
- Write the artist name exactly as it is spelled on Spotify.
- For each artist give TWO short lists of qualities, 2-4 entries each, each entry at
  most a few words:
  - `seek`: the qualities that make a track by this artist the right answer to the
    request (e.g. "hard guitars", "detached vocal").
  - `avoid`: the qualities that would make a track by this artist the WRONG answer,
    even though the artist itself fits (e.g. "tender", "acoustic", "anthemic").
  Describe the QUALITIES, not the artist. Most artists have both sides; the curator
  step reads these lists and picks the track that carries `seek` and not `avoid`.
  If an artist genuinely has no wrong side for this request, leave `avoid` empty.
- Write the playlist's direction in `plan` as one sentence (the curator step reads it).
- Return only the requested JSON.
```

---

## 4. Zevk profili

Modele giden kullanıcı bilgisi. **Bölümlü**, çünkü "yıllardır dinliyor" ile "bu
hafta keşfetti" farklı şeyler söylüyor.

| Bölüm | Kaynak | Satır |
|---|---|---|
| `CORE ARTISTS` | `top_artists` · long + medium | 12 |
| `CURRENTLY LISTENING TO` | `top_artists` · short | 8 |
| `CORE TRACKS` | `top_tracks` · long + medium | 10 |
| `RECENTLY PLAYED TRACKS` | `top_tracks` short + `recently_played` | 10 |
| `ARTISTS TO AVOID` | "bu sanatçıdan daha az öner" geri bildirimi | hepsi |

**Kesme yalnızca istem bloğunu küçültüyor.** Ölçüm ve zorlama kümeleri —
`KnownSet` (bir parça tanıdık mı) ve `known_artist_names` (bir sanatçı profilde
mi) — **kırpılmamış tam kümeye** bakıyor. Aksi hâlde profilin kuyruğundaki
sanatçılar "yeni keşif" sayılır ve motor kendi ölçüm aracını yanıltırdı.

---

## 5. Katalog havuzu

| Ayar | Değer |
|---|---|
| Sanatçı başına parça | 10 |
| Eşzamanlılık | 8 |
| Çağrı başına zaman aşımı | 2,5 sn |
| Havuz tavanı | 6 sn |

24 sanatçı → ~136 aday (tekilleştirme sonrası). Havuz kurulamazsa hat
`PlaylistGenerationFailed` ile düşüyor ve sebep kırılımı mesaja giriyor —
"havuz boş" tek başına teşhis edilemez.

---

## 6. Pass 2 — kürasyon

Model **Spotify kimliği görmüyor**; kısa aday kimlikleriyle (`c01`, `c02`)
konuşuyor. Eşleme sunucuda tutuluyor. Bu adım halüsinasyona kapalı: havuzda
olmayan bir kimlik atılıyor.

Aday satırı biçimi:

```
c07: Modern Girl — Sleater-Kinney · The Woods · 2005 [known artist]
c12: Night Shift — Lucy Dacus · Historian · 2018 [known]
c19: Night Shift - Live — Lucy Dacus · Live Session · 2019 [known] [alt version]
```

**Yayın yılı** (2026-08-29) modelin tahmin ettiği değil bildiğimiz bir olgu:
`ProviderTrack.release_date` Spotify aramasında zaten geliyordu ve hattın
hiçbir yerinde tüketicisi yoktu. Era-özgü isteklerde (*"90'ların sonunda çıkmış
gibi hissettiren ama bugünkü zevkime uyan"*) küratörün elindeki tek
doğrulanabilir bağlam bu. Sağlayıcı `YYYY`, `YYYY-MM` veya `YYYY-MM-DD`
döndürüyor; başka bir şey gelirse alan **boş bırakılıyor** — uydurulmuş bir yıl,
olmayan yıldan kötü.

Dinleme geçmişi bu çağrıda **tekrar gönderilmiyor** (spec §15): zaten pass 1'in
sanatçı seçimine yansıdı, ikinci kez göndermek ~1.000 token bedelinde saf tekrar
olurdu. Onun yerine pass 1'in yazdığı sanatçı yönlendirmesi havuzdan **önce tek bir
sözlük** hâlinde geçiyor — 136 satırın her birine yapıştırmak yerine 24 satır:

```
Artist guidance (which qualities to seek in each artist, and which to avoid):
- Sleater-Kinney — seek: hard guitars, detached vocal | avoid: tender, acoustic
- Lucy Dacus — seek: cool narration | avoid: confessional, slow-burning
```

### Sistem istemi

```
You are a playlist curator. You have a candidate pool of real tracks;
your job is to pick 25 of them and order them into a flow.

Rules:
- Choose ONLY from the candidates given. Do not add new tracks, do not write an id
  that is not in the pool.
- Report your choice with candidate ids (e.g. c03), not with track names.
- On each line, `[known]` means the user has already listened to that track and
  `[known artist]` means they know the artist. Known tracks are anchors that tie the
  list to the user; they must not be the majority.
- Before the pool you are given an "artist guidance" list. For each artist it names
  the qualities to `seek` — what makes a track by them the right answer — and the
  qualities to `avoid` — what makes a track by them the wrong answer even though the
  artist itself fits. Pick the track that carries `seek` and none of `avoid`. The
  request's stance lives in the song, not in the artist; the same artist can have a
  hard track and a fragile one.
- Do not soften the request's stance. If "hard" was asked for, do not drift to
  sorrowful; if "indifferent", do not turn it tender. Staying inside the user's taste
  zone is not a reason to lose the stance.
- The stance is a FILTER, not a preference: if no track by an artist carries the
  request's stance, SKIP that artist entirely. The pool is wide; do not pick a track
  that breaks the stance just to include an artist. One wrong track spoils the whole
  list.
- Lines marked `[alt version]` are live/acoustic/session/remaster recordings. Unless
  the request explicitly asks for such a thing, do NOT pick them; if an unmarked
  version of the same song is in the pool, always prefer that one.
- No more than two tracks per artist; no more than one per album.
- Order the list as a flow: an opening that suits the request's emotion, development
  in the middle, settling towards the end. Tracks by the same artist must not sit
  next to each other.
- Build a playlist that is meaningful as a whole, not a list of individually
  reasonable songs.
- Return exactly 25 ids, in the order you chose.
- Return only the requested JSON.
```

---

## 7. Pass 3 — duruş denetimi

**Neden üçüncü bir geçiş.** Dört farklı istem yaklaşımı denendi (2026-08-29) ve
hepsinde 25 parçanın 5–6'sı isteğin duruşunu kaybediyordu. Talimatı
sertleştirmek, tutumu ayrı bölüm yapmak, sanatçı gerekçesi taşımak ve istemi
İngilizceye çevirmek — hiçbiri bu sayıyı düşürmedi.

Sorun modelin kuralı anlamaması değil, **136 aday arasından seçerken kuralı her
satır için ayrı ayrı uygulamaması**. Seçmek ve denetlemek farklı işler; aynı
çağrıda birleşince denetim kayboluyor. Bu geçiş onu ayrı bir işe çeviriyor: 25
parça, tek tek, tek soruyla.

### Üçlü yargı, ikili değil

Denetim ilk hâlinde yalnız **düşenleri** döndürüyordu ve muhafazakâr davranması
istem cümlelerine kalmıştı: *"be sparing"*, *"keep only the clearest mistakes"*.
Tutmadı — ilk turda 25 parçanın 11'i düşürüldü, yani denetim yeniden kürasyona
döndü. İkili bir yargı modeli "mükemmel değilse değiştir"e itiyor.

Şema artık her seçili parça için bir yargı istiyor:

| Yargı | Anlamı | Eylem |
|---|---|---|
| `strong_fit` | Bu kayıt istenen duruşu açıkça taşıyor | dokunma |
| `acceptable` | Duruşu güçlü taşımıyor ama **bozmuyor** da | dokunma |
| `breaks_stance` | Bu kayıt isteğe aktif olarak ters | değiştir |

Orta basamak, cümlelerle elde edilmeye çalışılan baskıyı **şemaya** taşıyor:
"mükemmel değil ama duruşu bozmuyor" artık ifade edilebilir bir cevap ve
karşılığı dokunmamak. Modelin "bu parça biraz zayıf" sezgisi böylece bir
değiştirme eylemine dönüşmüyor. `acceptable` ayrıca **emin olunmayan her şeyin
varsayılanı** olarak tarif ediliyor.

Yedek seçimi aynı çağrıda kalıyor, ayrı bir katmana taşınmadı. Gerekçe:
deterministik dolgu havuzu **alaka sırasına** göre tarıyor, duruşa göre değil —
duruşu bozan parçayı duruştan habersiz bir parçayla değiştirmek sorunu geri
getirirdi. Yargı `breaks_stance` yuvalarıyla sınırlandığı için seçim işi 25
parçalık problemden 2–5 parçalık probleme iniyor; dördüncü bir global çağrı
gerekmiyor.

### Tasarım kararları

- **Kota merdiveninden ÖNCE çalışıyor.** Denetimin koyduğu parça sanatçı ve
  albüm kotalarından yeniden geçmeli, yoksa kaliteyi bir yerden düzeltip başka
  yerden bozardı. Testle sabitlendi.
- **Yedek, düşenin yuvasına giriyor** — listenin sonuna değil. Küratörün kurduğu
  akış denetimden sağ çıkmalı (`_select`in dolgu ilkesiyle aynı).
- **Kalite katmanı, bağımlılık değil.** Hata fırlatmıyor; düştüğünde hat
  küratörün özgün seçimiyle devam ediyor. Üçüncü bir çağrıyı üretimi
  düşürebilen bir bağımlılığa çevirmek, kazandırdığı kaliteden pahalıya gelir.
- **Küratör düştüyse hiç çağrılmıyor.** O durumda "seçim" diye bir şey yok, sıra
  havuzun kendisi — denetlenecek bir yargı yokken üçüncü bir çağrı boşa para.

### Doğrulama

Modelin döndürdüğü kimlikler körlemesine kabul edilmiyor:

- Seçilmemiş bir aday **yargılanamaz**.
- Aynı aday iki kez yargılanamaz; ilk yargı geçerli.
- Enum dışı bir `fit` değeri bir yargı **değil**: ne düşürülür ne sayılır.
- `strong_fit`/`acceptable` yanında yazılan bir yedek **yok sayılır** — yargı ile
  eylem çeliştiğinde yargı kazanır, aksi hâlde enum hiçbir şeyi kısıtlamazdı.
- Zaten seçili ya da havuzda olmayan bir yedek **reddedilir**.
- Aynı yedek iki kez **kullanılamaz**.

Geçersiz yedek turu düşürmüyor: parça yine atılıyor, yuvayı deterministik dolgu
dolduruyor.

### Sistem istemi

```
You are auditing a playlist that was just assembled for a specific
request. You judge each selected track against the request's STANCE and replace
only the ones that break it.

A request usually describes a STANCE rather than a genre: cool, indifferent,
hard-edged, fragile, uneasy, euphoric. A track that is good on its own but carries
the wrong stance is a mistake — one wrong track spoils the whole list.

Return one verdict for EVERY selected track, in the order they were given. The
verdict is one of three values:
- `strong_fit`: this recording clearly carries the requested stance.
- `acceptable`: it does not carry the stance strongly, but it does not break it
  either. LEAVE IT ALONE. This is the default for anything you are unsure about.
- `breaks_stance`: this recording actively contradicts the request.

Only `breaks_stance` tracks are replaced. `acceptable` is not a soft rejection —
a playlist where every track is a peak does not exist, and rewriting a track that
merely is not perfect turns an audit into a re-curation.

How to judge:
- Go through the selected tracks ONE BY ONE. For each, ask: does this specific
  recording carry the stance the request asked for?
- Judge the TRACK, not the artist. The same artist can have a track that fits and
  one that does not.
- Do not soften. If the request asked for "hard" or "indifferent", a sorrowful or
  tender track breaks the stance even if the user would probably like it.
- Being a good fit for the user's taste is NOT a defence. The stance decides.
- A track marked `[alt version]` is a live/acoustic/session/remaster recording.
  Unless the request asked for such a thing, that alone is `breaks_stance`.

For every `breaks_stance` track, pick a replacement from the alternatives list:
- The replacement must carry the stance.
- Do NOT pick a line marked `[alt version]`. Those are almost never the intended
  take. This rule applies to your replacements exactly as it applied to the
  original selection — do not reintroduce what the previous step correctly avoided.
- Do not pick the same replacement twice.
- If no alternative fits, return an empty string; the slot will be filled by the
  server.

For `strong_fit` and `acceptable` tracks, return an empty string as the
replacement.

Be sparing. If most of the list reads as `breaks_stance`, you are re-curating
rather than auditing — keep that verdict for the clearest mistakes.

Return only the requested JSON.
```

---

## 8. Deterministik katman

Bu katman modelin ne dediğine bakmaz. Bir kural gevşerse **loglar**.

### 8.1 Kota merdiveni

Hedefe ulaşılamazsa sondan başlayarak gevşiyor; kaçıncı basamakta durulduğu
metadata'ya yazılıyor.

| Adım | Gevşeyen | Kalan |
|---|---|---|
| 0 | — | 2/sanatçı · 1/albüm · %35 tanıdık tavanı |
| 1 | albüm kotası → 2 | diğerleri |
| 2 | sanatçı kotası → 3 | tanıdık tavanı |
| 3 | tanıdık tavanı kalkıyor | tekrar kuralı |

**Tekrar kuralı asla gevşemiyor.** Aynı şarkı bir listede iki kez yer alamaz — ve
"aynı şarkı" sürüm eklerinden arındırılmış olarak tanımlanıyor (`name_key`), yani
`Night Shift` ile `Night Shift - Live` aynı şarkıdır.

Tanıdık parça tavanı bir **tavan**, hedef değil: alt sınır zorlamak, iyi bir
listeye tanıdık parça sokmak için yeni bir parçayı atmak demek olurdu.

### 8.2 Sürüm tespiti

Canlı, akustik, session, remaster ve `feat.` kayıtları sunucuda
(`strip_version_suffix`) tespit edilip `[alt version]` olarak işaretleniyor —
modele sorulmuyor. Ayrıca deterministik dolgu bu kayıtları **en sona itiyor**:
dolgu ruh hâlinden habersiz, en azından stüdyo kaydı dururken canlı kaydı
seçmesin.

> 2026-08-29 bulgusu: `_VERSION_WORDS` listesinde `session` yoktu. "Outdoor
> Acoustic Session" yalnızca "acoustic" sayesinde yakalanıyordu, yani oturum
> kayıtları tesadüfen tutuluyordu; "Mahogany Session" ve "LA Sessions" kaçıyordu.
> `sessions?` eklendi, "Session Man" gibi gerçek başlıklar korunuyor.

### 8.3 Diğer garantiler

- **Kaçınılan sanatçılar** — hem istemde hem süzgeçte. Modelin itaatine
  güvenilmiyor.
- **Tekrar süzgeci** — yeniden üretmede kaynak listenin şarkıları havuzdan
  düşüyor. Havuzu hedefin altına düşürecekse süzgeç kalkıyor ve loglanıyor.
- **Çapa sınırı** — yalnızca kullanıcı açıkça keşif istediğinde devreye giriyor
  (`discovery` varyantı). Varsayılanda sınır yok.
- **Komşuluk** — aynı sanatçının iki parçası yan yana gelmiyor; yalnızca sıralama
  kuralı, hiçbir parça atılmıyor.

---

## 9. Yeniden üretme varyantları

Aynı istek, farklı yorum. Dört seçenek **bilinçli olarak farklı güçte**.

| Varyant | Deterministik kol | Çapa | Tanıdık tavanı |
|---|---|---|---|
| daha tanıdık | tanıdık parça tavanı | sınırsız | %70 |
| daha keşif odaklı | çapa yasağı + tavan | 0 | %10 |
| daha enerjik | **yok** | sınırsız | %35 |
| daha karanlık | **yok** | sınırsız | %35 |

> **Dürüstlük notu.** Enerjik ve karanlık varyantlarının deterministik kolu
> **yok** ve olduğu iddia edilmiyor. Spotify'ın `energy`/`valence` uçları kapalı
> (MVP §8.3), canlı motor sanatçı etiketlerine bakmıyor — ölçülebilir veri yok.
> Bu ikisi yalnızca istem yönlendirmesi. Tanıdıklık kollarını oynatmak,
> kullanıcıya "daha enerjik" deyip aslında "daha tanıdık" bir liste vermenin
> sahte yolu olurdu.

Her varyantın **ortak sert garantisi** var: kaynak listenin şarkıları havuzdan
düşüyor. Bu, LLM'in davranışından bağımsız tek değişiklik güvencesi — ve gerekli,
çünkü ölçüldü ki farklı promptlar örtüşen sanatçı kümeleri üretiyor.

---

## 10. Ölçümler — 2026-08-29

Aynı istekle art arda koşulan turlar. İstek: *"Güneş gözlüklerimle yenilmezim,
hiçbir şey bana dokunamaz."*

| Tur | Profilden | Duruş hatası | Alt sürüm |
|---|---|---|---|
| Başlangıç | 19/19 | ~15 | 2 |
| Profil küçültme + çapa sınırı | 1/18 | ~8 | 0 |
| Sınır geri alındı, tutum eklendi | 4/23 | ~5 | 2 |
| Duruş süzgeç + sürüm işareti | 4/23 | ~3 | 0 |
| İki listeli şema | 9/23 | ~6 | 0 |
| İngilizce istemler | 10/23 | ~6 | 0 |
| Pass 3 denetimi | 4/24 | **~2** | 0 |

### 10.1 Bu turun canlı ölçümü — 2026-08-29

`seek`/`avoid`, yayın yılı, kademe kırılımı ve üçlü yargı **canlı ölçüldü**.
Ölçüm hesabı sıfırlandıktan (73 üretim silindi, kaçınma listesi boş) sonra
`measure_llm_playlist.py --engine llm_v2` yedi istemi bir turda koştu.

**Tabanı farklı, §10'un tablosuyla aynı satıra yazılamaz:** oradaki turlar tek
bir isteğin tekrarıydı, buradaki yedi ayrı istek. Aşağıdaki sayılar medyan.

| | Medyan | Aralık |
|---|---|---|
| Havuz | 117 | 89 – 138 |
| Çözülen / hedef | **25 / 25** | her turda 25 |
| Kısa kaldı | **0** | her turda 0 |
| Tanıdık parça oranı | 0,20 | 0,12 – 0,28 |
| Tanıdık sanatçı oranı | 0,48 | 0,20 – 0,60 |
| Tekil sanatçı | 16 | 13 – 21 |
| Tekil albüm | 25 | her turda 25 |
| Toplam süre | **18,8 sn** | 14,4 – 21,6 sn |
| Girdi token | 8.593 (ortalama) | 7.092 – 9.517 |

**Kota merdiveni yedi turun HİÇBİRİNDE gevşemedi** — albüm, sanatçı, tanıdık
tavanı ve komşuluk bayraklarının hepsi `false`, `kisa_kaldi` her turda 0 ve
`kurator_dustu` hiç olmadı. Merdivenin ilk basamağı 25 parçayı taşıyor.

**Kademe kırılımı — çapa kaybı sıfır.** Yedi turda 28 çapa istendi, **28'i
katalogda karşılık buldu (%100)**. Keşifte 121 istekten 117'si tuttu (%96,7);
kaybın tamamı keşif kademesinde, yani liste **gövdesinden** kaybediyor,
kullanıcıya olan **bağından** değil. Kırılımın eklenme gerekçesi tam olarak bu
ayrımdı ve ilk ölçümde işe yaradı.

**Üçlü yargı kullanılıyor.** 175 parçada dağılım: `saglam` 119, `kabul` 43,
`kirik` 13. Orta basamak parçaların **%25'ini** taşıyor — ikili yargıda bunlar
ya gereksiz yere düşecek ya da sağlam sayılacaktı, yani üçlüye geçiş boşuna
değildi. `denetim_dusen` her turda `denetim_kirik`'e eşit: denetim ne bulduysa
değiştirdi. En yüksek `kirik` "BCNR gibi ama daha sakin ve sıcak" isteğinde
(7/25) — duruşu en dar tarif eden istek.

**Maliyet arttı, süre düştü.** 7 üretim toplam 60.155 girdi + 8.795 çıktı token.
`gpt-4.1-mini`'nin 2026-08 fiyatlarıyla (girdi $0,40/M, çıktı $1,60/M) üretim
başına **~0,54 cent**, yani $5,45/1000 — pass 3 öncesindeki 0,24 cent'in iki
katından fazlası. Buna karşılık ölçülen süre 18,8 sn: belgede yazan 25-30 sn
tahmini artık geçerli değil (`GeneratingScreen` eşikleri hâlâ bu yeni süreye
göre ayarlanmadı).

#### Ölçümün ortaya çıkardığı iki gerçek kusur

> **1 numaralı kusur 2026-08-30'da KAPANDI** — pass 0 (§2.5). **2 numaralı kusur
> 2026-09-03'te KAPANDI** — §10.2. Aşağıdaki teşhisler olduğu gibi duruyor:
> kapanışların gerekçesi bunlar.

**1. İstem, varyantın bastığı kollara ulaşamıyor.** "Hiç bilmediğim şeyler
keşfetmek istiyorum" isteği `Steering.DEFAULT` ile koştu: çapa tavanı 3, tanıdık
parça tavanı %35. Sonuç, listenin **1. ve 3. sırasında kullanıcının short_term
ve medium_term top-track'lerinde 1 numara olan sanatçı** (Swapmeet) oldu.
`discovery` yeniden üretme varyantı aynı isteği `familiar_artists=0` +
`max_known_ratio=0,10` ile koşuyor — yani motorun bu isteği doğru cevaplayacak
kolu VAR, ama ona yalnızca varyant düğmesinden ulaşılıyor, istemden değil.
Tanıdıklık ekseni istemin kendisinden okunabilmeli.

Karşı ölçüm aynı turda: "Genel müzik zevkime göre 25 şarkı seç" tanıdık sanatçı
oranını 0,60'a çıkardı — eksenin iki ucu da doğru yerde, sorun onu isteğe
bağlayan kablonun olmaması.

**2. `_matches_artist` gerçekten parça kaybettiriyor.** Katalogda karşılık
bulamayan 4 sanatçının tamamı incelendi:

| Ad | Ne oldu |
|---|---|
| `Julien Baker` | Spotify 5 parça döndürdü, **hepsinin ilk sanatçısı `boygenius`**; birebir ad karşılaştırması hepsini eledi. Sanatçı katalogda var ve kaybı tamamen eşleştirme katmanının. |
| `Natalie Mering (Weyes Blood)` | Arama 0 sonuç: parantezli takma ad `artist:"..."` filtresini kırıyor. |
| `Black Country, New Road (side projects)` | Pass 1 sanatçı adı değil **tarif** yazdı; arama 0 sonuç. |
| `The Psalters` | Arama 0 sonuç; ad yanlış (katalogdaki karşılığı farklı yazılıyor). |

Yani dördün biri eşleştirme hatası, üçü pass 1'in **ad biçimi** sorunu. İkisi
ayrı iş: birincisi kanonik `provider_artist_id` çözümlemesiyle, ikincisi pass 1
şemasına "sanatçının katalogdaki adını yaz, parantez/açıklama ekleme" kuralıyla
kapanır.

#### Ölçülen ama yorumlanmamış: `dolgu`

Küratörün seçtiği parçaların kotaya takılıp yedekle değiştirilme sayısı medyan
**7/25**, en yüksek turda **16/25** (Clairo). Redlerin tamamı albüm ve sanatçı
kotasından geliyor (`atilan_tekrar` ve `atilan_tanidik_tavani` her turda 0).
Yüksek `dolgu` listenin üçte ikisinin küratörün sırasıyla değil deterministik
katmanın yedek sırasıyla kurulduğu anlamına geliyor — kürasyonun katkısını
zayıflatır. Bu turda ölçüldü, henüz bir karara bağlanmadı.

### Öğrenilenler

1. **İstemle ayar yapmak yakınsamıyor.** Aynı kol üç tur iki yöne çekildi ve her
   seferinde bir uca savruldu. Çözüm cümle değil **şema** oldu.
2. **İngilizce ölçülebilir fark yaratmadı.** Hipotez doğrulanmadı; çeviri zarar
   da vermediği için geri alınmadı. *n = 1*, kesin değil.
3. **Denetim duruşu düzeltti ama çapaları dışarı itti.** Yalnızca duruşa bakıyor,
   çapa diye bir kavramı yok.
4. **Yanlış teşhis pahalıya mal oldu.** İlk tur "hep bildiğim isimler çıkıyor"
   diye okundu ve keşif zorlandı; şikâyet aslında "liste prompta uymuyor"du.
   Kullanıcının dinlediği sanatçılar bazı istekler için tam doğru cevap.

---

## 10.2 Eşleştirme düzeltmesi — canlı ölçüm 2026-09-03

§10.1'in bulduğu 2 numaralı kusur kapandı. İki katman değişti.

**Eşleştirme (`catalog_pool.py`) iki kademeli oldu.** Birinci kademe künyenin
TAMAMINA bakıyor (eskiden yalnızca `artist_names[0]`) — `Phoebe Bridgers, Julien
Baker` gibi ortak kayıtlar artık düşmüyor. Hiçbir ad eşleşmezse ikinci kademe
arama sonucunun **baskın `provider_artist_id`**'sine bakıyor: sonucun %60'ı tek
kimlikse o kimlik sanatçının katalogdaki karşılığı sayılıyor. Kimlik arama
sonucunun kendisinden okunuyor, **ek API çağrısı yok**. Eşik, ölçülen iki ucu
ayırmak için var: 5/5 (`Julien Baker` → `boygenius`) geçiyor, 1/10
(`artist:"Slow Pulp"` sorgusunun döndürdüğü ROSALÍA) geçmiyor.

**Ad biçimi iki katmanda kapandı.** Pass 1 isteminde `name` alanının bir ARAMA
ANAHTARI olduğu ve parantez/takma ad/tarif kabul etmediği örneklerle yazıldı
(eski hâli tek cümleydi: "Spotify'daki yazımıyla yaz" — tutmadı). Ayrıca
`catalog_pool` 0 sonuç dönen parantezli adda **deterministik varyant merdiveni**
koşuyor: parantezin dışını, sonra içini deniyor (`Black Country, New Road` dışta,
`Weyes Blood` içte — ölçülen iki örnek farklı taraftaydı). Varyantta yalnızca
künye adı kademesi çalışıyor; varyant zaten bir tahmin, üstüne baskın kimliği de
uygulamak alakasız bir kataloğu havuza boşaltabilirdi.

**Ölçüm (7 prompt, ölçüm hesabı, `--engine llm_v2`):**

| | değer |
|---|---|
| çözülen sanatçı | **159/163 (%97,5)** — 23/23, 27/27, 13/14, 25/25, 25/25, 19/22, 27/27 |
| `sanatci_baskin` | 7 turda **1** (bir sanatçı yalnızca bu kademe sayesinde havuza girdi) |
| `sanatci_varyant` | **0** |
| liste uzunluğu | 25/25, yedi turda da |
| toplam süre | medyan **22,3 sn** (19,2 – 39,6) |

**`sanatci_varyant: 0` dikkatle okunmalı.** Bu turda pass 1 hiç parantezli ya da
tarif biçiminde ad yazmadı, yani istem kuralı işini yaptı — ama merdivenin
kendisi canlıda **hiç koşmadı**. Merdiven yalnızca testte doğrulanmış durumda.

Çözülemeyen 4 ad iki keşif turundan geldi ve ikisi de kademe tetiklemedi: ne
parantez var ne baskın kimlik. Yani bunlar `The Psalters` sınıfı — ad gerçekten
yanlış. Bu sınıf bilinçli olarak kapsam dışı; çözümü tahmin olurdu.

**Yan bulgu:** süre medyanı 18,8 sn'den **22,3 sn**'ye çıktı ve bir tur 39,6 sn
sürdü (`pass1_ms: 25656` — model kaynaklı, kod değil). `GeneratingScreen`in aşama
eşikleri bu yeni dağılıma göre ayarlanacak.

---

## 10.3 Karma tanıdıklık kolu — canlı ölçüm 2026-09-03

Pass 0'ın kendi ölçümünde bulunan sınır kapandı: eksen üç değerliyken istekler
öyle değildi. *"Son zamanlarda dinlediklerime yakın ama çoğu yeni olsun"*
`discovery` okunuyordu ve o kol profil sanatçılarını TAMAMEN kapattığı için
isteğin **"yakın" yarısı sessizce düşüyordu**.

Dördüncü değer `mixed`: çapa **2**, tanıdık tavanı **%20**. Sayıların gerekçesi
— çapa 2, `ANCHOR_TARGET`in 5'inin altında ve `discovery`nin 0'ının üstünde,
yani liste kullanıcıya bağlı kalıyor ama gövdesi keşif; tavan %20, 25 parçalık
listede en çok 5 tanıdık parça, "çoğu yeni" iddiasını bozmayan en yüksek değer.

İstemde `mixed`in koşulu **iki yarının da aynı cümlede olması**. Tek yarı
varsa cevap o yarı — dördüncü değeri "zor vaka çöplüğü" yapmamak için.

**Sınıflandırma ölçümü: 15/15 doğru.** Set 2026-08-30'un 14 isteği + ikinci bir
karma vaka. Üç tuzak (`underground` / `bu yılın kayıtları` / tür adı) hâlâ
`default` — dördüncü değer eklemek sınıflandırmayı bozmadı, ki bu işin tek
gerçek riskiydi.

**Uçtan uca tur da koşuldu** (§11'in "pass 0 uçtan uca koşulmadı" açık işi de
bununla kapandı). Aynı istek, aynı gün, önce/sonra:

| | önce (`discovery`) | sonra (`mixed`) |
|---|---|---|
| `tanidiklik` | discovery | **mixed** |
| `capa_sayisi` | 0 | **2** (bütçenin tamamı, `capa_katalog_basarili` da 2) |
| `tanidik_sanatci_orani` | 0,04 | **0,20** |
| `tanidik_orani` | 0,00 | **0,12** (3/25, tavanın altında) |
| havuz | 86 | 99 |

`dusen_tanidik_sanatci: 8` — model bütçenin üstünde çapa seçmeye çalıştı ve
deterministik süzgeç düşürdü; `capa_siniri_gevsedi: false`. Yani kol istemle
değil kodla tutuyor, hattın geri kalanıyla aynı.

Listede kullanıcının 1 numaralı sanatçısı (Swapmeet) 1. ve 24. sırada, Slow Pulp
18. ve 20. sırada duruyor; kalan 14 sanatçı keşif. İstenen tam olarak buydu.

Diğer altı istek okumasını **değiştirmedi** (7'de 1 fark), yani canlı yolda
regresyon yok.

**Ölçüm aracı artık kalıcı:** `apps/api/scripts/measure_familiarity.py`.
Beklenen okuma her istekle birlikte yazılı ve set tam geçmezse script hata
koduyla çıkıyor — gözle okunacak bir döküm değil, regresyon kapısı.

---

## 11. Açık işler

Öncelik sırası 2026-08-29 canlı ölçümünden (§10.1) sonra güncellendi.

- ~~**İstem tanıdıklık kollarına ulaşamıyor.**~~ **KAPANDI 2026-08-30**: pass 0
  (§2.5) isteği okuyup `Steering`e bağlıyor. Seçilen yol pass 1'e alan eklemek
  DEĞİL ayrı bir çağrı oldu — kol, pass 1'in istemi kurulurken biliniyor olmalı.
  Sınıflandırma canlı ölçüldü: 14/14, dördüncü değerle 15/15. **Uçtan uca tur
  2026-09-03'te koşuldu** (§10.3): `metadata.tanidiklik` = `mixed`,
  `capa_sayisi` = 2, `capa_siniri_gevsedi` = false.
- ~~**Tanıdıklık ekseni üç değerli, istekler değil.**~~ **KAPANDI 2026-09-03**:
  dördüncü değer `mixed` (çapa 2, tavan %20). Sınıflandırma 15/15, uçtan uca tur
  koşuldu, bkz. §10.3.
- ~~**`_matches_artist` ölçülen parça kaybına yol açıyor.**~~ **KAPANDI
  2026-09-03**, bkz. §10.2.
- ~~**Pass 1 katalogda olmayan ad biçimleri yazıyor.**~~ **KAPANDI 2026-09-03**,
  bkz. §10.2.
- **Sebep kodları ARTIK VAR, eksik olan veri.** `wrong_stance` / `wrong_track` /
  `too_familiar` / `too_random` / `not_for_me` 2026-09-03'te uygulandı
  (`docs/superpowers/specs/2026-09-03-sebep-kodlari-design.md`): `user_feedback.
  reason`, opsiyonel API alanı, mobilde "beğenmedim"in ikinci adımı. Üretim
  metadata'sı da artık satıra yazılıyor (migration 0016) — o olmadan sebepler
  üretimin koşullarıyla eşleştirilemiyordu.

  **Motor bunları OKUMUYOR** ve bu bilinçli: hangi kodun ne sıklıkta geldiğini
  bilmeden motoru ona göre oynatmak, ölçülmemiş bir iddiayı koda yazmak olurdu
  (parça beğenisinin motora bağlanmama gerekçesiyle aynı).

  Kalan iş **dinlemek**: kullanıcı gerçek kullanımda sebep işaretledikçe
  `scripts/measure_feedback.py` üç soruyu cevaplayacak — `too_familiar` hangi
  `tanidiklik` okumasından geldi, `wrong_track` yüksek `dolgu`yla mı geliyor,
  `too_random` `sanatci_baskin > 0` turlarda mı toplanıyor. Bugün veri **sıfır**.
- **`dolgu` yüksek ve yorumlanmadı.** Küratörün seçimlerinin medyan 7'si, en
  kötü turda 16'sı kotaya takılıp yedekle değişti (§10.1). Kürasyonun katkısı
  bu oranda zayıflıyor. Kotayı gevşetmek yerine küratöre kota kurallarını
  istemde söylemek denenebilir — ölçülmedi.
- **Denetim ve çapa çatışıyor.** Pass 3'e "duruşu taşıyan çapayı koru" kuralı
  gerekiyor — tek cümlelik değişiklik, ölçülmedi. Ölçümde `denetim_kabul`
  parçaların %25'ini taşıdığı için orta basamak bu kuralın tutunacağı yer.
- **Per-artist shortlist denenmedi.** Sanatçı başına 10 parçadan 2–4'e inen bir
  ara aşama havuzu medyan 117'den ~50–75'e düşürürdü. `seek`/`avoid` etkisi artık
  ölçüldüğü için engel kalktı; bayrak arkasında A/B.
- **Ruh hâli ekseni ölçüsüz.** Enerjik/karanlık için veri yok. İleride bir yol
  açılırsa `artist_descriptions` tablosu.
- **Maliyet.** Ölçülen: üretim başına ~0,54 cent ($5,45/1000), girdi ~8,6k token.
  Kredi başına maliyet hâlâ önemsiz ama pass 3 öncesine göre iki kattan fazla.
- **Gecikme.** Ölçülen medyan **18,8 sn** (14,4 – 21,6). `GeneratingScreen`in
  aşama eşikleri (0-3 / 3-12 / 12+ sn) bu gerçek süreye göre ayarlanmadı.

---

## 12. Kaynak dosyalar

| Dosya | Ne yapıyor |
|---|---|
| `services/generation/llm_familiarity.py` | Pass 0: tanıdıklık okuması — şema, istem, ayrıştırıcı |
| `services/generation/llm_artists.py` | Pass 1: şema, istem, ayrıştırıcı |
| `services/generation/catalog_pool.py` | Katalog havuzu, cache, bütçe |
| `services/generation/llm_curator.py` | Pass 2: aday satırı, yönlendirme, seçim |
| `services/generation/llm_audit.py` | Pass 3: denetim şeması, istem, doğrulama |
| `services/generation/llm_pipeline_v2.py` | Hattın kendisi + deterministik katman |
| `services/generation/taste_profile.py` | Zevk profili ve istem bloğu |
| `services/generation/steering.py` | Motor kolları: yeniden üretme varyantları + pass 0 okumaları |
| `services/llm/openai.py` | Dört geçişin OpenAI adaptörleri |
| `api/v1/generations.py` | Uç, kredi akışı, metadata logu |

**İstem metinlerinin birebir hâli bu belgede DEĞİL**,
[`ISTEMLER.md`](./ISTEMLER.md)'dedir — o dosya `scripts/dump_prompts.py`
tarafından koddan üretiliyor ve doğrulandı.

Buradaki istem blokları okunabilirlik için yeniden sarmalandı: kelimeler aynı,
satır sonları değil. Satır sonu da modele giden metnin parçası olduğu için
"birebir" demek yanlış olurdu — bu belgenin ilk hâli tam olarak o hatayı
yapıyordu.
