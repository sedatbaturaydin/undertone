"""Yeniden üretme varyantlarının motor kolları (spec 2026-08-29).

Saf: ağ yok, DB yok — `taste_profile.py` ve `llm_artists.py` ile aynı ilke.

**Bu modülün var oluş sebebi bir ölçüm.** Farklı promptların örtüşen sanatçı
kümeleri ürettiği ölçüldü (hafıza: prompt ağırlığı bulgusu). Yani "daha karanlık"
düğmesini yalnızca isteme bir cümle ekleyerek uygulasaydık, kullanıcı 1 kredi
ödeyip neredeyse aynı listeyi geri alırdı. Varyantın bir şey değiştirdiğini
garanti eden şey istem değil, buradaki kollar.

İki eksen bilinçli olarak FARKLI güçte (spec §3):

- **Tanıdıklık** (`familiar`/`discovery`): motorda gerçek kollar var —
  `familiar_artists` pass 1'in çapa tavanı, `max_known_ratio` kota merdiveninin
  `max_known` basamağı. Deterministik; LLM'in itaatine güvenilmiyor.
- **Ruh hâli** (`energetic`/`darker`): ölçülebilir hiçbir veri YOK. Spotify'ın
  `energy`/`tempo`/`valence` uçları kapalı (MVP §8.3) ve canlı `llm_v2` yolu
  sanatçı etiketlerine hiç bakmıyor. Bu iki varyant yalnızca istem
  yönlendirmesidir ve tanıdıklık kollarına DOKUNMAZ — oynatmak, kullanıcıya
  "daha enerjik" deyip aslında "daha tanıdık" bir liste vermek olurdu.

Her iki eksenin ortak sert garantisi `excluded_songs`: kaynak listenin şarkıları
havuzdan düşer, yani liste LLM ne yaparsa yapsın değişmek zorunda.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace

from app.schemas.generation import PlaylistItem, RetryVariant
from app.services.catalog.matching import name_key
from app.services.generation.llm_familiarity import FamiliarityRead

__all__ = [
    "DEFAULT",
    "FamiliarityRead",
    "RetryVariant",
    "Steering",
    "excluded_song_keys",
    "for_familiarity",
    "for_note",
    "for_variant",
]

# Motor sabitleri (`llm_artists.MAX_FAMILIAR_ARTISTS`, `llm_pipeline_v2.
# MAX_KNOWN_RATIO`) buraya IMPORT EDİLMİYOR, değişmez olarak tekrarlanıyor: iki
# modül de bu modülden `Steering` alacak, import etmek döngü kurardı. Kaymayı
# `test_default_bugunku_motor_sabitleriyle_ayni` yakalıyor — sabitlerden biri
# oynarsa test kırmızıya döner ve buradaki değer de güncellenir.
# `None` = çapa sınırı YOK (2026-08-29 akşamı geri alındı).
#
# Kısaca geri alma gerekçesi: sınır yanlış bir teşhise dayanıyordu. Şikâyet
# "hep bildiğim isimler çıkıyor" değil, "liste prompta uymuyor"du. Kullanıcının
# profilindeki sanatçılar (BCNR, Strokes, Geese, Interpol) bazı istekler için
# TAM DOĞRU cevap; onları "tanıdık" diye elemek isteğe uymayı kolaylaştırmıyor,
# zorlaştırıyor. Sınır yalnızca kullanıcı AÇIKÇA keşif istediğinde anlamlı.
_DEFAULT_FAMILIAR_ARTISTS = None
_DEFAULT_KNOWN_RATIO = 0.35


@dataclass(frozen=True)
class Steering:
    """Bir üretim turunun varyant ayarları.

    Donuk: `DEFAULT` modül seviyesinde paylaşılan tek bir nesne, mutasyon bir
    isteğin ayarını diğerine sızdırırdı.
    """

    # Pass 1'in çapa tavanı: profildeki sanatçılardan en fazla kaçı seçilebilir.
    # `None` = sınır yok, profil sanatçıları prompta uyduğu sürece serbest.
    familiar_artists: int | None
    # Kota merdiveninin tanıdık parça tavanı (hedef uzunluğun oranı).
    max_known_ratio: float
    # İki LLM pass'ine de giren yönlendirme. Boş = yönlendirme yok.
    directive: str
    # Havuzdan düşürülecek şarkı anahtarları (`name_key`).
    excluded_songs: frozenset[str]

    def with_excluded(self, songs: frozenset[str]) -> Steering:
        return replace(self, excluded_songs=songs)


# Bugünkü motor davranışının birebir aynısı. Normal üretim yolu bu nesneyle
# çalışıyor, yani varyant kodu eklenmesi o yolu YAPI GEREĞİ değiştirmiyor
# (test: test_default_bugunku_motor_sabitleriyle_ayni).
DEFAULT = Steering(
    familiar_artists=_DEFAULT_FAMILIAR_ARTISTS,
    max_known_ratio=_DEFAULT_KNOWN_RATIO,
    directive="",
    excluded_songs=frozenset(),
)


# Tanıdık: çapa tavanı 3 -> 8 ve tanıdık parça tavanı %35 -> %70. İkisi birlikte
# gerekli — yalnızca çapa sayısını artırmak, kota merdiveni %35'te tuttuğu için
# listeye yansımazdı.
_FAMILIAR = Steering(
    # Sınır DEĞİL: "daha tanıdık" bir kısıtlama değil bir yönelim. İşi yönlendirme
    # cümlesi ve yükseltilmiş tanıdık parça tavanı yapıyor.
    familiar_artists=None,
    max_known_ratio=0.70,
    directive=(
        "This is a MORE FAMILIAR reinterpretation of the list the user just "
        "received. Stay in the territory they already love: lean on the artists in "
        "their profile and close neighbours, leave distant discovery for another turn."
    ),
    excluded_songs=frozenset(),
)

# Keşif: çapa tamamen kapalı (0) ve tanıdık tavanı %10'a iniyor. "Hiç
# duymadıkların" iddiasının karşılığı bu; %35'lik varsayılan tavanla listenin
# üçte biri tanıdık kalabilirdi.
_DISCOVERY = Steering(
    familiar_artists=0,
    max_known_ratio=0.10,
    directive=(
        "This is a MORE DISCOVERY-DRIVEN reinterpretation of the list the user just "
        "received. Do not choose any artist that appears in their profile; use it to "
        "understand their taste but build the list from names they have never heard."
    ),
    excluded_songs=frozenset(),
)

# Ruh hâli ekseni: tanıdıklık kolları DEFAULT'ta bırakılıyor (modül notu).
_ENERGETIC = Steering(
    familiar_artists=_DEFAULT_FAMILIAR_ARTISTS,
    max_known_ratio=_DEFAULT_KNOWN_RATIO,
    directive=(
        "This is a MORE ENERGETIC reinterpretation of the list the user just "
        "received. Pick the livelier, higher-tempo, more driving side of the same "
        "request; stay away from still and heavy tracks."
    ),
    excluded_songs=frozenset(),
)

_DARKER = Steering(
    familiar_artists=_DEFAULT_FAMILIAR_ARTISTS,
    max_known_ratio=_DEFAULT_KNOWN_RATIO,
    directive=(
        "This is a DARKER reinterpretation of the list the user just received. "
        "Pick the dimmer, heavier, more shadowed side of the same request; stay "
        "away from bright and cheerful tones."
    ),
    excluded_songs=frozenset(),
)

# --- İlk üretimin kolları (pass 0, 2026-08-30) --------------------------------
#
# Varyant kollarıyla AYNI sayılar, FARKLI cümle. Sayılar aynı çünkü "keşif"
# kullanıcı düğmeye bastığında da cümlesine yazdığında da aynı şeyi istiyor;
# cümle farklı çünkü ilk üretimde ortada "az önce aldığın liste" YOK — varyant
# metinlerini buraya kopyalamak modele var olmayan bir bağlam anlatırdı.
#
# Yönlendirme BOŞ BIRAKILMADI: `familiar_artists` yalnızca pass 1'in istemine,
# `max_known_ratio` yalnızca deterministik kota merdivenine giriyor. Pass 2
# (kürasyon) ve pass 3 (denetim) kolun sayısal tarafını hiç görmüyor, gördükleri
# tek şey bu cümle. Özellikle `familiar` tarafında cümlesiz bir kol, kota
# tavanını yükseltip onu dolduracak parçayı hiç istememek olurdu.
_READ_FAMILIAR = replace(
    _FAMILIAR,
    directive=(
        "The user explicitly asked for music they ALREADY KNOW. Lean on the "
        "artists in their profile and their close neighbours; a track they "
        "already love that answers the request is exactly what they asked for."
    ),
)

_READ_DISCOVERY = replace(
    _DISCOVERY,
    directive=(
        "The user explicitly asked for music they do NOT know yet. Do not choose "
        "any artist that appears in their profile; use it to understand their "
        "taste and build the list from names they have never heard."
    ),
)

# Karma okuma: kısmi çapa. `discovery` çapayı tamamen kapatıyor (0), `DEFAULT`
# sınırsız bırakıyor; bu kol ikisinin arasında duruyor.
#
# **Neden var (pass 0'ın canlı ölçümü, 2026-08-30).** "Son zamanlarda
# dinlediklerime yakın ama çoğu yeni olsun" isteği `discovery` okunuyordu ve o
# kol profil sanatçılarını TAMAMEN kapattığı için isteğin "yakın" yarısı sessizce
# düşüyordu. Kullanıcı iki şey istemişken motorun elinde tek uç vardı.
#
# **Sayılar neden 2 ve %20.** Çapa 2: liste kullanıcıya bağlı kalsın ama gövdesi
# keşif olsun — `ANCHOR_TARGET` 5'in altında, `discovery`nin 0'ının üstünde.
# Tavan %20: 25 parçalık listede en çok 5 tanıdık parça, yani "çoğu yeni"
# iddiasını bozmayan en yüksek değer (`discovery` %10, varsayılan %35).
_READ_MIXED = Steering(
    familiar_artists=2,
    max_known_ratio=0.20,
    directive=(
        "The request asks for two things at once: it should stay close to what "
        "the listener already listens to, but most of it should be new to them. "
        "Keep a small number of names from their profile as anchors and build "
        "the body of the list from artists they have never heard."
    ),
    excluded_songs=frozenset(),
)

_BY_READ = {
    FamiliarityRead.familiar: _READ_FAMILIAR,
    FamiliarityRead.default: DEFAULT,
    FamiliarityRead.discovery: _READ_DISCOVERY,
    FamiliarityRead.mixed: _READ_MIXED,
}


_BY_VARIANT = {
    RetryVariant.familiar: _FAMILIAR,
    RetryVariant.discovery: _DISCOVERY,
    RetryVariant.energetic: _ENERGETIC,
    RetryVariant.darker: _DARKER,
}


def for_note(note: str) -> Steering:
    """Kullanıcının kendi cümlesinden yönlendirme.

    **Tanıdıklık kolları DEFAULT'ta kalıyor** — ruh hâli ekseniyle aynı ilke
    (modül notu): serbest notun ölçülebilir bir karşılığı yok, dolayısıyla
    yalnızca bir istem yönlendirmesi. Kolları oynatmak, kullanıcıya "daha az
    gitar olsun" deyip aslında "daha tanıdık" bir liste vermek olurdu.

    **Not modele AYNEN gidiyor**, çevrilmiyor ve yeniden yazılmıyor. İki sebep:
    çeviri anlamı kaydırma riski taşıyor ("daha az gitar" -> "acoustic"?) ve
    model Türkçe girdiyi zaten anlıyor — pass 1'in isteği Türkçe gönderme
    gerekçesiyle aynı.

    Kaynak listenin şarkıları yine havuzdan düşüyor (`with_excluded`, çağıran
    tarafta): serbest not da bir YENİDEN üretim ve tekrar garantisi varyantlarla
    aynı şekilde geçerli.
    """
    return replace(
        DEFAULT,
        directive=(
            "This is a reinterpretation of the list the user just received. They "
            "asked for one specific change, in their own words:\n\n"
            f"{note.strip()}\n\n"
            "Apply that change. Everything else about the original request still "
            "holds \u2014 this is an adjustment, not a new request."
        ),
    )


def for_variant(variant: RetryVariant) -> Steering:
    return _BY_VARIANT[variant]


def for_familiarity(read: FamiliarityRead) -> Steering:
    """Pass 0'ın okuduğu talebi motor koluna çevirir.

    `default` -> `DEFAULT`: okuma bir talep bulmadıysa motor bugünkü davranışıyla
    koşar. Bu eşitlik bir testle korunuyor — pass 0'ın eklenmesi, talep taşımayan
    isteklerin listesini YAPI GEREĞİ değiştirmemeli.
    """
    return _BY_READ[read]


def excluded_song_keys(items: Iterable[PlaylistItem]) -> frozenset[str]:
    """Kaynak listenin şarkı anahtarları.

    `provider_track_id` DEĞİL `name_key`: kimlik üzerinden süzmek "Night Shift"i
    düşürüp "Night Shift - Live"ın geri gelmesine izin verirdi — kullanıcı için
    bu aynı şarkıdır (spec §3.3). `name_key` sürüm eklerini atıyor.
    """
    return frozenset(name_key(item.artist_name, item.track_name) for item in items)
