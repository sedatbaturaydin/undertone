"""V2 hattı: sanatçı seç -> katalogtan havuz kur -> kürasyon -> kalite kontrolü.

Akış (V2 spec §7 düzeltmesi):

```
pass 1 (LLM)     ->  sanatçı adları + plan
katalog havuzu   ->  o sanatçıların GERÇEK parçaları
known/new        ->  sunucuda ölçülüyor
pass 2 (LLM)     ->  havuzdan 25 aday kimliği + sıra
kota merdiveni   ->  deterministik kalite kontrolü, gevşemeler loglanır
```

**Parça çözümleyicisi bu yolda yok.** V1'de LLM parça adı öneriyordu ve adlar
Spotify'da aranıyordu; Faz 1 turu bu adların uydurma olduğunu ölçtü (spec §13.2).
Burada havuzun tamamı sağlayıcıdan okundu, `provider_id` elde: çözülmezlik diye
bir kategori kalmıyor.

Deterministik kurallar öneri algoritması değil, kalite kontrolü (spec §8): kota
gevşerse **loglanıyor**, çünkü sessiz gevşeme eski motorun `source_cap_relaxed`
hatasıydı — kısıt gevşiyor, kalite iddiası geçersizleşiyor, kimse görmüyor.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, replace

from app.schemas.generation import PlaylistItem
from app.services.catalog.matching import name_key, normalize, strip_version_suffix
from app.services.generation.catalog_pool import (
    ArtistTrackCache,
    PoolTrack,
    TrackSearching,
    build_pool,
)
from app.services.generation.llm_artists import TARGET_ARTISTS, ArtistTier
from app.services.generation.llm_curator import CandidateRow
from app.services.generation.llm_familiarity import FamiliarityResult
from app.services.generation.llm_pipeline import LlmPipelineResult, build_playlist_items
from app.services.generation.llm_playlist import TARGET_LENGTH
from app.services.generation.steering import DEFAULT, Steering
from app.services.generation.taste_profile import TasteProfile
from app.services.llm.errors import PlaylistGenerationFailed
from app.services.llm.protocols import ArtistPicker, PlaylistCurator, SelectionAuditor

logger = logging.getLogger(__name__)

# Kota başlangıç değerleri (spec §8, girdi dokümanı §6).
MAX_PER_ARTIST = 2
MAX_PER_ALBUM = 1

# Tanıdık parça tavanı: hedef %25, sert tavan %35 (girdi dokümanı §18). Hedef değil
# TAVAN uygulanıyor — alt sınır zorlamak, iyi bir listeye tanıdık parça sokmak için
# yeni bir parçayı atmak demek olurdu.
MAX_KNOWN_RATIO = 0.35

# Kaçınma süzgeci sonrası havuzu kurabilecek en az sanatçı sayısı. 25 parçalık
# liste `MAX_PER_ARTIST = 2` altında en az 13 tekil sanatçı istiyor (llm_artists.py'nin
# hesabı); 12'nin altı listeyi kurmayı gerçekten zorlaştırıyor.
MIN_VIABLE_ARTISTS = 12


@dataclass(frozen=True)
class _Limits:
    per_artist: int
    per_album: int
    max_known: int | None
    no_adjacent: bool


def _artist_key(item: PoolTrack) -> str:
    names = item.track.artist_names
    return names[0].casefold() if names else ""


def _album_key(item: PoolTrack) -> str | None:
    album = item.track.album_name
    return album.casefold() if album else None


def _is_alt_version(item: PoolTrack) -> bool:
    """Canlı/akustik/session/remaster kaydı mı (spec 2026-08-29 akşamı).

    `strip_version_suffix` başlıktan sürüm ekini atıyor; bir şey atıldıysa bu bir
    alternatif sürümdür. Adı gerçekten "(Live)" olan parçalar kaybolmuyor — o
    fonksiyon sonuç boşalırsa özgün başlığı döndürüyor.
    """
    return strip_version_suffix(item.track.name) != item.track.name.strip()


def _release_year(item: PoolTrack) -> str | None:
    """`release_date` -> dört haneli yıl.

    Sağlayıcı 'YYYY', 'YYYY-MM' veya 'YYYY-MM-DD' döndürüyor (bkz.
    `ProviderTrack.release_date`); bunun dışında bir şey gelirse modele olgu diye
    GİTMİYOR. Uydurulmuş bir yıl, olmayan yıldan kötü: model onu doğru sanıp era
    kararını ona dayandırır.

    `albums/{id}/tracks` yolundan gelen parçalarda alan boş kalıyor (bilinen
    sınır, V1 spec §6) — o durumda aday satırı yılsız kalır.
    """
    raw = (item.track.release_date or "").strip()
    return raw[:4] if raw[:4].isdigit() else None


def _song_key(item: PoolTrack) -> str:
    """Şarkı kimliği: sürüm ekleri atılmış (ad, sanatçı).

    `name_key` "Night Shift", "Night Shift - Live" ve "Night Shift (Acoustic)"ı aynı
    anahtara indirger — bir playlist içinde bunlar aynı şarkıdır.
    """
    return name_key(_artist_key(item), item.track.name)


class _Accumulator:
    """Kota sayaçlarını tutar. Sınıf, çünkü üç sayaç birlikte değişiyor ve seçim
    döngüsü ile dolgu döngüsü aynı sayaçları paylaşmak zorunda."""

    def __init__(self, limits: _Limits) -> None:
        self._limits = limits
        self._by_artist: dict[str, int] = {}
        self._by_album: dict[str, int] = {}
        self._songs: set[str] = set()
        self._known = 0
        self.chosen: list[PoolTrack] = []

    def reject_reason(self, item: PoolTrack) -> str | None:
        """Adayı hangi kural reddediyor — `None` ise kabul.

        Sebep döndürüyor, boolean değil (girdi dokümanı §22): tek bir "atıldı"
        sayacı "kürasyon mu kota mı bozdu" sorusunu cevaplamıyor ve kalan
        kalibrasyon o veri olmadan yine tahmine dayanır.
        """
        # Aynı ŞARKI iki kez giremez ve bu kural asla gevşemez (spec §8 adım 1).
        # `provider_id` tekilleştirmesi yetmiyor: `catalog/dedup.py` canlı/akustik
        # sürümleri BİLİNÇLİ olarak ayrı aday tutuyor (farklı dinleme deneyimi),
        # ama tek bir 25'likte "Night Shift" ile "Night Shift - Live" yan yana
        # durunca liste kendini tekrar ediyor (Faz 2 turu, prompt 1'de görüldü).
        # `name_key` sürüm eklerini atıyor, yani ikisi aynı anahtara çöküyor.
        if _song_key(item) in self._songs:
            return "tekrar"
        album = _album_key(item)
        if album is not None and self._by_album.get(album, 0) >= self._limits.per_album:
            return "album_kotasi"
        if self._by_artist.get(_artist_key(item), 0) >= self._limits.per_artist:
            return "sanatci_kotasi"
        if (
            self._limits.max_known is not None
            and item.known_track
            and self._known >= self._limits.max_known
        ):
            return "tanidik_tavani"
        return None

    def accepts(self, item: PoolTrack) -> bool:
        return self.reject_reason(item) is None

    def add(self, item: PoolTrack) -> None:
        self._songs.add(_song_key(item))
        self._by_artist[_artist_key(item)] = self._by_artist.get(_artist_key(item), 0) + 1
        album = _album_key(item)
        if album is not None:
            self._by_album[album] = self._by_album.get(album, 0) + 1
        if item.known_track:
            self._known += 1
        self.chosen.append(item)


def _select(
    curated: list[PoolTrack], leftovers: list[PoolTrack], target: int, limits: _Limits
) -> tuple[list[PoolTrack], int, dict[str, int]]:
    """Küratörün sırasını izler, kota ihlalinde yuvayı yedekle doldurur.

    Dolgu **pozisyonlanıyor**: reddedilen adayın yerine gelen yedek aynı yuvaya
    giriyor, listenin sonuna değil (spec §8). Sona eklemek küratörün kurduğu akışı
    bozar ve kürasyonun amacını siler.

    `(seçilenler, dolgu_sayısı, red_kırılımı)` döndürür. Kırılım **yalnızca
    küratörün seçtiklerini** sayıyor: teşhis değeri olan sinyal "kürator bunu
    seçti, kota attı". Yedek taranırken oluşan redler uygulama detayı — aynı yedek
    her yuva denemesinde bir kez daha sayılırdı ve sayaç şişerdi.
    """
    acc = _Accumulator(limits)
    pending = list(leftovers)
    fills = 0
    rejects: dict[str, int] = {}

    def take_replacement() -> PoolTrack | None:
        for index, candidate in enumerate(pending):
            if acc.accepts(candidate):
                return pending.pop(index)
        return None

    for item in curated:
        if len(acc.chosen) >= target:
            break
        reason = acc.reject_reason(item)
        if reason is None:
            acc.add(item)
            continue
        rejects[reason] = rejects.get(reason, 0) + 1
        replacement = take_replacement()
        if replacement is not None:
            acc.add(replacement)
            fills += 1

    # Kürator hedeften az kimlik döndürdüyse kalan yuvalar yedeklerle tamamlanır.
    while len(acc.chosen) < target:
        replacement = take_replacement()
        if replacement is None:
            break
        acc.add(replacement)
        fills += 1

    return acc.chosen, fills, rejects


def _separate_adjacent(items: list[PoolTrack]) -> list[PoolTrack]:
    """Aynı sanatçının yan yana iki parçasını ayırır.

    Yalnızca SIRALAMA kuralı: hiçbir parça atılmıyor. Merdivenin en son gevşeyen
    adımı bu, çünkü listenin içeriğini değil yalnızca akışını etkiliyor (spec §8).

    Açgözlü yeniden dizme, ikili takas DEĞİL: takas yerel bir düzeltme ve iki
    sanatçılı bir listede (A,A,B,B) alternasyonu bulamıyor — hangi çifti değiştirse
    başka bir komşuluk açıyor. Buradaki döngü her adımda "önceki sanatçıdan farklı,
    kürator sırasında en önde olan" parçayı alıyor; A,A,B,B -> A,B,A,B veriyor ve
    kürator sırasını mümkün olduğunca koruyor.
    """
    remaining = list(items)
    ordered: list[PoolTrack] = []
    while remaining:
        index = next(
            (
                i
                for i, item in enumerate(remaining)
                if not ordered or _artist_key(item) != _artist_key(ordered[-1])
            ),
            # Kalanların hepsi aynı sanatçıdan: kural gevşiyor, parça atılmıyor.
            0,
        )
        ordered.append(remaining.pop(index))
    return ordered


def _has_adjacent_repeat(items: list[PoolTrack]) -> bool:
    return any(
        _artist_key(a) == _artist_key(b) for a, b in zip(items, items[1:], strict=False)
    )


async def run_llm_pipeline_v2(
    picker: ArtistPicker,
    catalog: TrackSearching,
    curator: PlaylistCurator,
    *,
    prompt: str,
    profile: TasteProfile,
    target: int = TARGET_LENGTH,
    artist_count: int = TARGET_ARTISTS,
    cache: ArtistTrackCache | None = None,
    steering: Steering = DEFAULT,
    auditor: SelectionAuditor | None = None,
    familiarity: FamiliarityResult | None = None,
) -> LlmPipelineResult:
    """`familiarity`: pass 0'ın sonucu (spec 2026-08-30), yalnızca ÖLÇÜM için.

    Kolu zaten `steering` taşıyor — okuma buraya kararı tekrar etmek için değil,
    iki sayıyı görünür kılmak için geliyor: çağrının token'ları (yoksa üretim
    başına maliyet pass 0'ı saymaz) ve hangi kolun bastığı (yoksa "keşif isteği
    keşif listesi verdi mi" sorusu metadata'dan cevaplanamaz). Yeniden üretimde
    None: orada kolu kullanıcının düğmesi seçiyor ve izi `retry_variant`.
    """
    started = time.monotonic()
    pick = await picker.pick(prompt, profile, count=artist_count, steering=steering)
    pass1_ms = int((time.monotonic() - started) * 1000)

    # Kaçınma süzgeci: kural pass 1'in isteminde de var (`taste_profile`in
    # "KAÇINILACAK SANATÇILAR" bölümü) ama modelin itaatine güvenilmiyor -- bu
    # dosyanın ilkesi gereği kısıt DETERMİNİSTİK olarak da uygulanıyor (spec §5.2).
    if profile.avoided_artists:
        avoided = {normalize(name) for name in profile.avoided_artists}
        kept = [a for a in pick.artists if normalize(a.name) not in avoided]
        dropped = len(pick.artists) - len(kept)
        if dropped:
            # Sessiz süzme, eski motorun `source_cap_relaxed` hatasıydı: kısıt
            # devreye giriyor, kalite iddiası değişiyor, kimse görmüyor.
            logger.info("pass 1: %d kaçınılan sanatçı düşürüldü", dropped)
        pick = replace(pick, artists=kept)
        if dropped and len(kept) < MIN_VIABLE_ARTISTS:
            # Tur DÜŞMÜYOR: kullanıcı krediyi harcadı ve "çok fazla sanatçıyı
            # reddettin" ona anlamlı bir hata değil. Ama kalite iddiası zayıfladı,
            # görünür olsun. Yalnızca SÜZGEÇ inceltmişse: modelin az sanatçı
            # döndürmesi ayrı bir durum ve zaten aşağıdaki kontrolün konusu.
            logger.warning(
                "pass 1: kaçınma sonrası %d sanatçı kaldı, alt sınır %d",
                len(kept),
                MIN_VIABLE_ARTISTS,
            )

    if not pick.artists:
        # Havuz kurulamaz. Boş playlist döndürmek sessiz başarısızlık olurdu.
        # Süzgeçten SONRA: hepsi kaçınılıyorsa da buraya düşüyor.
        raise PlaylistGenerationFailed("pass 1 hiç sanatçı döndürmedi")

    # --- Çapa sınırı: profilden en fazla `familiar_artists` sanatçı ---------------
    #
    # Bu kural istemde ZATEN vardı ("profilinde geçen sanatçılardan en fazla 3"),
    # ama yalnızca bir cümle olarak. 2026-08-29 ölçümü modelin onu tamamen yok
    # saydığını gösterdi: 24 sanatçı döndü ve 19 tekil sanatçının 19'u da profilde
    # çıktı (`tanidik_sanatci_orani: 1.00`). Yani listede SIFIR keşif vardı.
    #
    # Kaçınma süzgeciyle aynı ilke: kısıt deterministik olarak da uygulanmalı,
    # modelin itaatine güvenilmez. Fark, bunun bir yasak değil bir BÜTÇE olması —
    # çapalar listeyi kullanıcıya bağlıyor, sadece havuzu domine etmemeliler.
    #
    # Sıra korunuyor: pass 1'in döndürdüğü sıra alaka sırası, çapalar da o sırada
    # ilk gelenlerden seçiliyor (modelin en güçlü bulduğu bağlantılar).
    # `familiar_artists is None` = sınır yok (varsayılan). Süzgeç yalnızca
    # kullanıcı AÇIKÇA keşif istediğinde (`discovery` varyantı) devreye giriyor;
    # normal üretimde profil sanatçıları prompta uyduğu sürece serbest.
    anchor_budget = steering.familiar_artists
    dropped_familiar = 0
    anchor_relaxed = False
    if anchor_budget is not None and profile.known_artist_names:
        kept: list = []
        spare: list = []
        used = 0
        for artist in pick.artists:
            if normalize(artist.name) not in profile.known_artist_names:
                kept.append(artist)
            elif used < anchor_budget:
                kept.append(artist)
                used += 1
            else:
                spare.append(artist)
        dropped_familiar = len(spare)
        # Gevşeme, kota merdiveniyle aynı sözleşme: liste kurulamayacak hâle
        # gelirse kısıt geri çekilir ve bu LOGLANIR. Kullanıcı krediyi harcadı;
        # "çok fazla tanıdık sanatçı geldi" ona anlamlı bir hata değil.
        if len(kept) < MIN_VIABLE_ARTISTS and spare:
            need = MIN_VIABLE_ARTISTS - len(kept)
            kept.extend(spare[:need])
            dropped_familiar = max(0, len(spare) - need)
            anchor_relaxed = True
            logger.warning(
                "çapa sınırı gevşedi: süzgeçten sonra %d sanatçı kalıyordu, alt sınır %d "
                "(bütçe=%d)",
                len(kept) - need,
                MIN_VIABLE_ARTISTS,
                anchor_budget,
            )
        elif dropped_familiar:
            logger.info(
                "çapa sınırı: %d tanıdık sanatçı düşürüldü, %d çapa tutuldu",
                dropped_familiar,
                used,
            )
        pick = replace(pick, artists=kept)

    pool = await build_pool(
        catalog, [a.name for a in pick.artists], profile.known, cache=cache
    )

    # --- Kademe kırılımı (girdi dokümanı §15) ----------------------------------
    #
    # Katalog kaybı KADEMEYE göre ölçülüyor. Toplam `sanatci_dondu` sayacı
    # "kaçı çözüldü" diyor ama hangisinin çözülemediğini söylemiyor, oysa iki
    # kayıp farklı işler: çapa çözülemezse liste kullanıcıya olan bağını
    # kaybeder, keşif çözülemezse listenin gövdesi zayıflar.
    #
    # Sayaçlar havuza GERÇEKTEN giden listeden alınıyor, pass 1'in ham
    # çıktısından değil: kaçınma süzgeci ve çapa bütçesi araya giriyor ve ham
    # sayıyı loglamak kırılımı yalan yapardı.
    tiers = {tier: 0 for tier in ArtistTier}
    catalog_hits = {tier: 0 for tier in ArtistTier}
    for artist in pick.artists:
        tiers[artist.tier] += 1
        if artist.name.casefold() in pool.resolved:
            catalog_hits[artist.tier] += 1
    if not pool.tracks:
        # Sebep kırılımı mesaja giriyor: "havuz boş" tek başına teşhis edilemez.
        # Canlı vaka (2026-08-23): art arda koşan ölçüm turları Spotify'ın kayan
        # pencere sınırını doldurdu, 24 aramanın hepsi 429 aldı ve hat 502'ye
        # düştü. `hata` yüksekse sorun sağlayıcıda, `dondu=0` ise seçilen
        # sanatçılar katalogda yok.
        raise PlaylistGenerationFailed(
            f"katalog havuzu boş ({len(pick.artists)} sanatçı arandı, "
            f"hata={pool.metadata.get('sanatci_hata')} "
            f"yavaş={pool.metadata.get('sanatci_yavas')} "
            f"atlandı={pool.metadata.get('sanatci_atlandi')} "
            f"cache={pool.metadata.get('sanatci_cache')})"
        )

    # --- Tekrar süzgeci (spec 2026-08-29 §3.3) ---------------------------------
    #
    # Yeniden üretimin TEK sert garantisi: kaynak listenin şarkıları havuzdan
    # düşüyor, yani liste modelin davranışından bağımsız olarak değişmek zorunda.
    # Ölçüm bunu gerektiriyor -- farklı promptlar örtüşen sanatçılar üretiyor,
    # dolayısıyla "daha karanlık" yönlendirmesi tek başına farklı bir liste
    # garanti etmiyor.
    #
    # Gevşeme kota merdiveniyle aynı ilkeye tabi: süzgeç havuzu hedefin altına
    # düşürecekse TAMAMEN kalkıyor ve bu LOGLANIYOR. Kısa liste vermek ya da
    # "hepsini dışladım" diye düşmek, krediyi harcamış kullanıcı için anlamsız.
    pool_tracks = pool.tracks
    dropped_repeats = 0
    exclusion_relaxed = False
    if steering.excluded_songs:
        fresh = [item for item in pool_tracks if _song_key(item) not in steering.excluded_songs]
        would_drop = len(pool_tracks) - len(fresh)
        if would_drop and len(fresh) < target:
            exclusion_relaxed = True
            logger.warning(
                "tekrar süzgeci gevşedi: %d parça dışlanınca havuzda %d kalıyordu, hedef %d",
                would_drop,
                len(fresh),
                target,
            )
        elif would_drop:
            pool_tracks = fresh
            dropped_repeats = would_drop

    # Aday kimlikleri sunucuda üretiliyor; Spotify kimliği modele gitmiyor.
    rows = [
        CandidateRow(
            id=f"c{index:02d}",
            title=item.track.name,
            artist=item.track.artist_names[0] if item.track.artist_names else "",
            album=item.track.album_name,
            known_track=item.known_track,
            known_artist=item.known_artist,
            alt_version=_is_alt_version(item),
            year=_release_year(item),
        )
        for index, item in enumerate(pool_tracks, start=1)
    ]
    by_id = {row.id: item for row, item in zip(rows, pool_tracks, strict=True)}

    started = time.monotonic()
    # Yönlendirme pass 1'den pass 2'ye taşınıyor (spec 2026-08-29 akşamı): küratör
    # bir sanatçının NEDEN havuzda olduğunu bilmezse aynı sanatçının isteğe uymayan
    # parçasını seçebiliyor. Duruş sanatçıda değil şarkıda yaşıyor. `avoid` tarafı
    # küratörün istemindeki SÜZGEÇ kuralını uygulanabilir kılıyor: neyi eleyeceğini
    # söylemeden "uymayan sanatçıyı atla" demek, modelden bilmediği bir kararı
    # istemekti.
    guidance = {
        a.name: a.guidance
        for a in pick.artists
        if a.guidance.seek or a.guidance.avoid
    }
    curation = await curator.curate(
        prompt, pick.plan, rows, count=target, steering=steering, artist_guidance=guidance
    )
    pass2_ms = int((time.monotonic() - started) * 1000)
    usage = pick.usage + curation.usage
    if familiarity is not None:
        usage = usage + familiarity.usage

    selection = curation.selected
    curator_failed = not selection

    # --- Pass 3: duruş denetimi (spec 2026-08-29 akşamı) -------------------------
    #
    # Kota merdiveninden ÖNCE: denetimin koyduğu parçalar sanatçı ve albüm
    # kotalarından yeniden geçmeli, yoksa denetim kaliteyi bir yerden düzeltip
    # başka yerden bozardı.
    #
    # Küratör düştüyse denetim de ATLANIYOR: o durumda "seçim" diye bir şey yok,
    # sıra havuzun kendisi. Denetlenecek bir yargı olmadan üçüncü bir LLM çağrısı
    # yapmak boşa para.
    audit_dropped = 0
    audit_ms = 0
    audit_counts = (0, 0, 0)
    if auditor is not None and not curator_failed:
        selected_ids = set(selection)
        alternatives = [row for row in rows if row.id not in selected_ids]
        started = time.monotonic()
        audit = await auditor.audit(
            prompt,
            pick.plan,
            [row for row in rows if row.id in selected_ids],
            alternatives,
            steering=steering,
        )
        audit_ms = int((time.monotonic() - started) * 1000)
        usage = usage + audit.usage
        audit_counts = (audit.strong_fit, audit.acceptable, audit.breaks)
        if audit.drops:
            # Sıra KORUNUYOR: yedek düşen adayın yuvasına giriyor, listenin sonuna
            # değil — küratörün kurduğu akış denetimden sağ çıkmalı (`_select`in
            # dolgu ilkesiyle aynı gerekçe).
            replacements = {d.drop: d.replacement for d in audit.drops}
            revised: list[str] = []
            for cid in selection:
                if cid not in replacements:
                    revised.append(cid)
                    continue
                swap = replacements[cid]
                if swap:
                    revised.append(swap)
                # Yedek boşsa yuva kapanıyor; merdivenin dolgusu tamamlıyor.
            audit_dropped = len(audit.drops)
            selection = revised
            logger.info(
                "duruş denetimi: %d parça düşürüldü, %d yerine kondu",
                audit_dropped,
                sum(1 for d in audit.drops if d.replacement),
            )

    curated = [by_id[cid] for cid in selection]
    picked_ids = {item.track.provider_id for item in curated}
    # Yedekler havuz sırasında: sağlayıcının alaka sırası ve pass 1'in sanatçı sırası.
    # Kürator düştüğünde bu sıra listenin kendisi oluyor (spec §9 düşüş yolu).
    # Yedekler havuz sırasında ama alternatif sürümler EN SONA itiliyor: dolgu
    # deterministik ve ruh hâlinden habersiz, en azından canlı/akustik bir kaydı
    # stüdyo kaydı varken seçmesin. `sorted` kararlı, yani havuz sırası korunuyor.
    leftovers = sorted(
        (item for item in pool_tracks if item.track.provider_id not in picked_ids),
        key=_is_alt_version,
    )
    if curator_failed:
        curated, leftovers = leftovers, []

    # Kota merdiveni (spec §8): sondan başlayarak gevşiyor. Her adım hedefe ulaşmayı
    # denedikten sonra bir sonrakine geçiyor; hangi adımın gevşediği loglanıyor.
    base = _Limits(
        per_artist=MAX_PER_ARTIST,
        per_album=MAX_PER_ALBUM,
        max_known=int(target * steering.max_known_ratio),
        no_adjacent=True,
    )
    ladder = [
        base,
        replace(base, per_album=MAX_PER_ALBUM + 1),
        replace(base, per_album=MAX_PER_ALBUM + 1, per_artist=MAX_PER_ARTIST + 1),
        replace(
            base, per_album=MAX_PER_ALBUM + 1, per_artist=MAX_PER_ARTIST + 1, max_known=None
        ),
    ]

    chosen: list[PoolTrack] = []
    fills = 0
    rejects: dict[str, int] = {}
    # Kaçıncı basamakta durduğumuz metadata'ya gidiyor: hangi kotanın gevşediği
    # görünmezse kalite iddiası doğrulanamaz.
    step = 0
    for index, limits in enumerate(ladder):
        step = index
        chosen, fills, rejects = _select(curated, leftovers, target, limits)
        if len(chosen) >= target:
            break

    ordered = _separate_adjacent(chosen)
    items: list[PlaylistItem] = build_playlist_items([item.track for item in ordered])

    familiar = sum(1 for item in ordered if item.known_track)
    familiar_artist = sum(1 for item in ordered if item.known_artist)
    metadata: dict[str, object] = {
        **pool.metadata,
        "kurator_secti": len(selection),
        "kurator_dustu": curator_failed,
        "dolgu": fills,
        # Red kırılımı (girdi dokümanı §22): küratörün seçtiklerinden hangi kural
        # kaçını attı. `dolgu` toplamı verir, bu satırlar sebebi verir.
        "atilan_tekrar": rejects.get("tekrar", 0),
        "atilan_album_kotasi": rejects.get("album_kotasi", 0),
        "atilan_sanatci_kotasi": rejects.get("sanatci_kotasi", 0),
        "atilan_tanidik_tavani": rejects.get("tanidik_tavani", 0),
        "cozulen": len(items),
        "kisa_kaldi": max(0, target - len(items)),
        "album_kotasi_gevsedi": step >= 1,
        "sanatci_kotasi_gevsedi": step >= 2,
        "tanidik_tavani_gevsedi": step >= 3,
        "komsuluk_gevsedi": _has_adjacent_repeat(ordered),
        # Yeniden üretme (spec 2026-08-29 §3.3). `dislanan_tekrar` süzgecin havuzdan
        # GERÇEKTEN düşürdüğü parça sayısı: gevşediğinde 0, çünkü o turda hiçbir şey
        # düşmedi. İkisi birlikte "tekrar garantisi bu üretimde tuttu mu" sorusunu
        # cevaplıyor; tek başına sayaç, gevşemeyi başarı gibi gösterirdi.
        "dislanan_tekrar": dropped_repeats,
        "tekrar_suzgeci_gevsedi": exclusion_relaxed,
        # Çapa sınırı (spec 2026-08-29). `dusen_tanidik_sanatci` süzgecin gerçekten
        # ne kadar iş yaptığını, `capa_siniri_gevsedi` de iddianın o turda geçerli
        # olup olmadığını söylüyor — biri olmadan diğeri yanıltıcı.
        "dusen_tanidik_sanatci": dropped_familiar,
        "capa_siniri_gevsedi": anchor_relaxed,
        "tanidik": familiar,
        "tanidik_orani": round(familiar / len(items), 3) if items else 0.0,
        "tanidik_sanatci": familiar_artist,
        "tanidik_sanatci_orani": round(familiar_artist / len(items), 3) if items else 0.0,
        "tekil_sanatci": len({_artist_key(item) for item in ordered}),
        "tekil_album": len({_album_key(item) for item in ordered if _album_key(item)}),
        # Kademe kırılımı (girdi dokümanı §15). `capa_sayisi` + `kesif_sayisi`
        # havuza giden sanatçı sayısını verir; `*_katalog_basarili` onların kaçının
        # Spotify'da karşılığı olduğunu. İkisi birlikte "hangi kademe kayboldu"
        # sorusunu cevaplıyor — tek başına `sanatci_dondu` cevaplamıyordu.
        "capa_sayisi": tiers[ArtistTier.anchor],
        "kesif_sayisi": tiers[ArtistTier.discovery],
        "capa_katalog_basarili": catalog_hits[ArtistTier.anchor],
        "kesif_katalog_basarili": catalog_hits[ArtistTier.discovery],
        "pass1_ms": pass1_ms,
        "pass2_ms": pass2_ms,
        # Duruş denetimi (spec 2026-08-29 akşamı). `denetim_dusen` sıfırsa denetim
        # ya hiç koşmadı ya da hiçbir şey bulmadı; `denetim_ms` ikisini ayırıyor.
        "denetim_dusen": audit_dropped,
        # Yargı kırılımı (girdi dokümanı §23). Üçlü yargıya geçişin ölçülebilir
        # tarafı: `denetim_kabul` orta basamağın ne sıklıkta kullanıldığını
        # gösteriyor. Yüksek `denetim_kirik` denetimin yeniden kürasyona
        # döndüğünün işareti — kalibrasyonun izlediği sinyal o.
        "denetim_saglam": audit_counts[0],
        "denetim_kabul": audit_counts[1],
        "denetim_kirik": audit_counts[2],
        "denetim_ms": audit_ms,
        # Pass 0 (spec 2026-08-30). `None` = okuma yapılmadı (yeniden üretim ya da
        # anahtarsız kurulum); `default` = okundu ve talep bulunmadı. İkisi farklı
        # şeyler: ilki kablonun koşmadığını, ikincisi koşup motoru haklı olarak
        # yerinde bıraktığını söylüyor.
        "tanidiklik": familiarity.read.value if familiarity is not None else None,
        # Üretim başına token (girdi dokümanı §21). Maliyet burada hesaplanmıyor:
        # fiyat tablosu kodda eskir, hesap fiyatın yaşadığı yerde yapılır.
        "llm_girdi_token": usage.prompt_tokens,
        "llm_cikti_token": usage.completion_tokens,
    }
    return LlmPipelineResult(playlist_items=items, metadata=metadata)
