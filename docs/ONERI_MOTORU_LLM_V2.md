# Öneri Motoru — `llm_v2` (canlı yol)

> **Bu, üretimde koşan motordur.** `PLAYLIST_ENGINE` varsayılanı `llm_v2`
> (`app/core/config.py`). Skorlama motoru (`services/recommendation/`) kodda
> duruyor ama canlı yolda değil — onun belgesi
> [`ONERI_MOTORU_DURUM.md`](./ONERI_MOTORU_DURUM.md), 2026-08-22'de dondu.
>
> Son güncelleme: 2026-08-29

Bir cümlelik istekten 25 parçalık listeye giden yol: üç LLM geçişi, bir katalog
havuzu ve LLM'in itaatine güvenmeyen bir deterministik katman.

| | |
|---|---|
| Motor | `llm_v2` |
| Model | `gpt-4.1-mini` (pass 1, 2, 3) |
| Üretim süresi | ~25–30 sn |
| Maliyet | ~0,3 cent/üretim |
| Test | 1025 geçiyor, `pyright` temiz |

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
pass 1 (LLM)      İstek + zevk profili  ->  24 sanatçı (anchors + discoveries) + gerekçeler + plan
katalog havuzu    Sanatçı başına 10 gerçek parça  ->  ~136 aday
pass 2 (LLM)      Havuzdan 25 aday kimliği + sıralama
pass 3 (LLM)      Duruş denetimi: kırık parçaları havuzdaki yedekle değiştir
kota merdiveni    Deterministik kalite kontrolü; gevşemeler loglanır
```

Üçü modele soruyor, ikisi sormuyor — ve sormayanlar son sözü söylüyor.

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
| `reason` | Her ad için: isteğin hangi tarafına cevap veriyor | 1 ifade |
| `plan` | Playlist'in yönü | 1 cümle |

`ANCHOR_TARGET = 5` bir **tavan değil hedef**: duruşu taşıyan ad yoksa liste boş
kalabilir.

### 3.2 İstek, profilin hem önünde hem ardında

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

### 3.3 Sistem istemi

```
You are a music curator. You are given a user's listening profile and a
request, and you choose the ARTISTS a playlist answering that request could be
built from.

You are not asked for track names; the tracks will be read from Spotify's
catalog afterwards. Do not think of a specific song and write its title —
decide which artists answer this request.

YOU WILL RETURN TWO SEPARATE LISTS. These are two DIFFERENT jobs; do not fill
one in place of the other:

- `anchors`: artists that DO appear in the user's profile and GENUINELY
  carry the request's stance — up to 5 of them. These tie the list
  to the user and become its strongest moment for them: a track answering
  this request by an artist they listen to a lot is the best match there is.
  But THIS IS NOT A QUOTA: do not add a name because it is in the profile,
  only because it carries the stance. If none do, leave the list empty.
- `discoveries`: artists that do NOT appear in the user's profile and answer
  the request. These are the body of the list. Look for names the user has
  never heard but that land in the middle of what they asked for.

How to read the listening profile:
- The "CORE" sections describe their lasting taste; "CURRENTLY LISTENING TO"
  and "RECENTLY PLAYED TRACKS" describe their present mood.
- If an "ARTISTS TO AVOID" section exists, do NOT choose any name from it. The
  user explicitly said they want less of them; there is no exception, no "but
  this one fits the request so well".

If the request mentions an artist, band or scene as a reference:
- Treat it as an aesthetic anchor; do not fill the list with that artist.
- Derive the most meaningful sonic, textural and emotional qualities from the
  combination of the reference and the request, and choose by those qualities.
- The referenced artist does not have to be in the list.

THE STANCE OF THE REQUEST IS THE MOST IMPORTANT CRITERION:
- A request usually describes a STANCE rather than a genre: cool, indifferent,
  hard-edged, fragile, uneasy, euphoric... Hold that stance.
- The stance lives in an artist's SONGS, not in their general reputation. An
  artist can have both hard and fragile tracks; ask yourself "does this artist
  HAVE songs that answer this request".
- Staying inside the user's taste zone is not an excuse: a name that does not
  carry the stance is the wrong answer no matter how well it "suits them".
- Do not soften the mood. If the request says "hard", do not drift to
  sorrowful; if it says "indifferent", do not turn it tender.

Selection criteria:
- Genre adjacency is not enough; look for artists that answer the request's
  emotion, atmosphere and texture.
- Popularity is not a criterion: listing a genre's best-known names is not
  discovery.
- Build a set of artists that can produce a coherent playlist as a whole, not
  a list of individually reasonable names that do not speak to each other.

Format:
- `anchors` + `discoveries` together must total 24 artists.
- Write the artist name exactly as it is spelled on Spotify.
- For each artist, write in `reason` WHICH side of the request it answers, in
  at most one short phrase (e.g. "hard guitars, indifferent vocal"). The
  curator step reads this and picks the song accordingly — so describe the
  QUALITY BEING SOUGHT, not the artist.
- Write the playlist's direction in `plan` as one sentence.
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
c07: Modern Girl — Sleater-Kinney · The Woods [known artist]
c12: Night Shift — Lucy Dacus · Historian [known]
c19: Night Shift - Live — Lucy Dacus · Live Session [known] [alt version]
```

Dinleme geçmişi bu çağrıda **tekrar gönderilmiyor** (spec §15): zaten pass 1'in
sanatçı seçimine yansıdı, ikinci kez göndermek ~1.000 token bedelinde saf tekrar
olurdu. Onun yerine pass 1'in yazdığı sanatçı gerekçeleri havuzdan **önce tek bir
sözlük** hâlinde geçiyor — 136 satırın her birine yapıştırmak yerine 24 satır.

### Sistem istemi

```
You are a playlist curator. You have a candidate pool of real tracks; your job
is to pick 25 of them and order them into a flow.

Rules:
- Choose ONLY from the candidates given. Do not add new tracks, do not write an
  id that is not in the pool.
- Report your choice with candidate ids (e.g. c03), not with track names.
- On each line, `[known]` means the user has already listened to that track and
  `[known artist]` means they know the artist. Known tracks are anchors that
  tie the list to the user; they must not be the majority.
- Before the pool you are given an "artist reasons" list: which side of the
  request each artist answers. Not every track by an artist carries that
  reason — pick the track that DOES. The request's stance lives in the song,
  not in the artist; the same artist can have a hard track and a fragile one.
- Do not soften the request's stance. If "hard" was asked for, do not drift to
  sorrowful; if "indifferent", do not turn it tender. Staying inside the user's
  taste zone is not a reason to lose the stance.
- The stance is a FILTER, not a preference: if no track by an artist carries
  the request's stance, SKIP that artist entirely. The pool is wide; do not
  pick a track that breaks the stance just to include an artist. One wrong
  track spoils the whole list.
- Lines marked `[alt version]` are live/acoustic/session/remaster recordings.
  Unless the request explicitly asks for such a thing, do NOT pick them; if an
  unmarked version of the same song is in the pool, always prefer that one.
- No more than two tracks per artist; no more than one per album.
- Order the list as a flow: an opening that suits the request's emotion,
  development in the middle, settling towards the end. Tracks by the same
  artist must not sit next to each other.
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

- Seçilmemiş bir aday **düşürülemez**.
- Zaten seçili ya da havuzda olmayan bir yedek **reddedilir**.
- Aynı yedek iki kez **kullanılamaz**.

Geçersiz yedek turu düşürmüyor: parça yine atılıyor, yuvayı deterministik dolgu
dolduruyor.

### Sistem istemi

```
You are auditing a playlist that was just assembled for a specific request.
Your only job is to find the tracks that BREAK the request's stance and replace
them.

A request usually describes a STANCE rather than a genre: cool, indifferent,
hard-edged, fragile, uneasy, euphoric. A track that is good on its own but
carries the wrong stance is a mistake — one wrong track spoils the whole list.

How to judge:
- Go through the selected tracks ONE BY ONE. For each, ask: does this specific
  recording carry the stance the request asked for?
- Judge the TRACK, not the artist. The same artist can have a track that fits
  and one that does not.
- Do not soften. If the request asked for "hard" or "indifferent", a sorrowful
  or tender track is wrong even if the user would probably like it.
- Being a good fit for the user's taste is NOT a defence. The stance decides.
- Be conservative in the other direction too: if a track genuinely carries the
  stance, leave it alone. Do not rewrite the playlist.

For every track you reject, pick a replacement from the alternatives list:
- The replacement must carry the stance.
- Do NOT pick a line marked `[alt version]`. Those are live/acoustic/session/
  remaster/featuring recordings and are almost never the intended take. This
  rule applies to your replacements exactly as it applied to the original
  selection — do not reintroduce what the previous step correctly avoided.
- If a selected track is marked `[alt version]`, that alone is reason to reject
  it and swap in the unmarked recording when one exists.
- Do not pick the same replacement twice.
- If no alternative fits, return an empty string as the replacement; the slot
  will be filled by the server.

Be sparing. Replacing a third of the list means you are re-curating, not
auditing. If you find yourself rejecting many tracks, keep only the clearest
mistakes.

Return only the requested JSON. If nothing breaks the stance, return an empty
`drops` list — that is a valid and expected answer.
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

## 11. Açık işler

- **Denetim ve çapa çatışıyor.** Pass 3'e "duruşu taşıyan çapayı koru" kuralı
  gerekiyor — tek cümlelik değişiklik, ölçülmedi.
- **Hiçbir liste dinlenmedi.** Yedi tur ölçüm yapıldı, hepsi metin üzerinden.
  Asıl hakem kulak.
- **Ruh hâli ekseni ölçüsüz.** Enerjik/karanlık için veri yok. İleride bir yol
  açılırsa `artist_descriptions` tablosu.
- **Maliyet arttı.** Girdi token ~4.900 → 8.585; havuz artık denetime de gidiyor.
- **Gecikme.** ~25–30 sn. `GeneratingScreen`in aşama eşikleri (0-3 / 3-12 / 12+
  sn) bu yeni sürelere göre ayarlanmadı.

---

## 12. Kaynak dosyalar

| Dosya | Ne yapıyor |
|---|---|
| `services/generation/llm_artists.py` | Pass 1: şema, istem, ayrıştırıcı |
| `services/generation/catalog_pool.py` | Katalog havuzu, cache, bütçe |
| `services/generation/llm_curator.py` | Pass 2: aday satırı, istem, seçim |
| `services/generation/llm_audit.py` | Pass 3: denetim şeması, istem, doğrulama |
| `services/generation/llm_pipeline_v2.py` | Hattın kendisi + deterministik katman |
| `services/generation/taste_profile.py` | Zevk profili ve istem bloğu |
| `services/generation/steering.py` | Yeniden üretme varyantları |
| `services/llm/openai.py` | Üç geçişin OpenAI adaptörleri |
| `api/v1/generations.py` | Uç, kredi akışı, metadata logu |

**İstem metinlerinin birebir hâli bu belgede DEĞİL**,
[`ISTEMLER.md`](./ISTEMLER.md)'dedir — o dosya `scripts/dump_prompts.py`
tarafından koddan üretiliyor ve doğrulandı.

Buradaki istem blokları okunabilirlik için yeniden sarmalandı: kelimeler aynı,
satır sonları değil. Satır sonu da modele giden metnin parçası olduğu için
"birebir" demek yanlış olurdu — bu belgenin ilk hâli tam olarak o hatayı
yapıyordu.
