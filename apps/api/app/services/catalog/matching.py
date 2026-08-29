"""Katalog eşleştirmesinin metin ve puanlama mantığı.

Saf: ağ, veritabanı, zaman yok. Eşik kalibrasyonu Faz 4'te veriyle yapılacak ve o iş
bu dosyayla sınırlı kalsın diye ayrı duruyor.

`rapidfuzz` değerlendirildi ve **eklenmedi**: Spotify aramanın kendisi bulanık, buradaki
iş ilk sonuçların yanlış parça olmadığını doğrulamak. 50 parçalık girdide stdlib
`difflib` ölçülemeyecek kadar hızlı.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

from app.services.catalog.models import TrackRef
from app.services.music.models import ProviderTrack

TITLE_WEIGHT = 0.55
ARTIST_WEIGHT = 0.30
DURATION_WEIGHT = 0.15

ACCEPT_THRESHOLD = 0.60
MIN_TITLE_RATIO = 0.60
MIN_ARTIST_RATIO = 0.50

DURATION_EXACT_MS = 3000
DURATION_MAX_MS = 10000

# `ı` NFKD ile ayrışmıyor ve `İ`nin casefold'u iki kod noktası üretiyor; elle
# eşlenmezse "İstanbul" ile "istanbul" eşleşmez. Diğer Türkçe harfler (ş, ğ, ü, ö, ç)
# NFKD + birleşen işaret atma ile kendiliğinden iniyor.
_TURKISH = str.maketrans({"ı": "i", "İ": "i", "I": "i"})

# `session(s)` 2026-08-29'da eklendi: "I Know A Place - Mahogany Session" ve
# "Changes - LA Sessions" listeye sızdı ve yakalanmadı. "Outdoor Acoustic Session"
# yalnızca "acoustic" sayesinde yakalanıyordu, yani oturum kayıtları tesadüfen
# tutulmuş. Bir playlist'te oturum kaydı neredeyse hiç istenen kayıt değil.
_VERSION_WORDS = (
    r"remaster(?:ed)?|live|radio edit|single version|album version|mono|stereo|"
    r"deluxe|bonus track|anniversary|edit|mix|version|feat\.?|featuring|with|"
    r"acoustic|unplugged|instrumental|demo|sessions?"
)
# Karakter sınıfının *içeriği*, sınıfın kendisi değil: `[{_DASHES}]` ve `[^{_DASHES}]`
# olarak iki farklı yerde kullanılıyor, hazır köşeli parantezle gelirse ikincisi bozulur.
_DASHES = r"\-–—"
_PAREN_SUFFIX = re.compile(
    rf"[\(\[][^\)\]]*\b(?:{_VERSION_WORDS})(?!\w)[^\)\]]*[\)\]]", re.IGNORECASE
)
_DASH_SUFFIX = re.compile(
    rf"\s+[{_DASHES}]\s+[^{_DASHES}]*\b(?:{_VERSION_WORDS})(?!\w)[^{_DASHES}]*$", re.IGNORECASE
)
_PUNCTUATION = re.compile(r"[^\w\s]", re.UNICODE)
_WHITESPACE = re.compile(r"\s+")

# --- Sürüm sinyali çıkarma (4B) ---
#
# `strip_version_suffix` sürüm bilgisini eşleştirme için ATIYOR; parça düzeyi semantik
# katman aynı bilgiyi ÇIKARMAK istiyor. İki fonksiyon aynı kavramı iki yönde kullanıyor,
# bu yüzden aynı dosyada duruyorlar; `strip_version_suffix`'in davranışı değişmiyor.

# Parça adında sinyal yalnızca **sürüm eki bölgelerinde** aranır: parantez/köşeli
# parantez içi ve tire sonrası. Serbest arama yanlış pozitif üretirdi — "Live and Let
# Die" canlı kayıt değil.
_VERSION_REGION_PAREN = re.compile(r"[\(\[]([^\)\]]*)[\)\]]")
_VERSION_REGION_DASH = re.compile(rf"\s+[{_DASHES}]\s+(.*)$")

_SIGNAL_PATTERNS: dict[str, re.Pattern[str]] = {
    "acoustic": re.compile(r"\b(?:acoustic|unplugged)\b", re.IGNORECASE),
    "live": re.compile(r"\blive\b", re.IGNORECASE),
    "remix": re.compile(r"\b(?:remix|club mix|extended mix|dub mix)\b", re.IGNORECASE),
    "instrumental": re.compile(r"\binstrumental\b", re.IGNORECASE),
    "demo": re.compile(r"\bdemo\b", re.IGNORECASE),
}

# Albüm adında sürüm bilgisi parantezsiz yazılıyor ("Live at Wembley", "MTV Unplugged"),
# o yüzden bölge kısıtı uygulanamıyor. Karşılığında kalıplar dar tutuldu: `live` yer
# bildiren bir edat istiyor, yoksa "Live and Let Die" albümü canlı kayıt sayılırdı.
#
# `\b` yalnızca sözcük seçeneklerine bağlı: `@` sözcük karakteri olmadığından ardındaki
# sınır boşluk gelince kayboluyordu ve "Live @ Wembley" eşleşmiyordu ("Live @Wembley"
# eşleşiyordu) — ayracın nasıl yazıldığı sinyali değiştirmemeli.
_ALBUM_PATTERNS: dict[str, re.Pattern[str]] = {
    "live": re.compile(r"\blive\s+(?:(?:at|in|from)\b|@)", re.IGNORECASE),
    "acoustic": re.compile(r"\bunplugged\b", re.IGNORECASE),
}


def _version_regions(title: str) -> str:
    """Başlığın yalnızca sürüm eki bölgelerini birleştirip döndürür."""
    regions = _VERSION_REGION_PAREN.findall(title)
    dash = _VERSION_REGION_DASH.search(title)
    if dash:
        regions.append(dash.group(1))
    return " ".join(regions)


def extract_version_signals(track_name: str, album_name: str | None = None) -> frozenset[str]:
    """Parça ve albüm adından semantik sürüm sinyallerini çıkarır.

    Yalnızca **semantik** sürümler döner. Remaster, deluxe, radio edit, mono/stereo ve
    bonus track kasıtlı olarak yok: bunlar kimlik/dedup bilgisi, semantik değil, ve
    onlara intensity deltası vermek kalibre edilmemiş gürültü eklemek olurdu (spec §4.3).
    """
    haystack = _version_regions(track_name)
    if album_name:
        haystack = f"{haystack} {_version_regions(album_name)}"

    signals = {name for name, pattern in _SIGNAL_PATTERNS.items() if pattern.search(haystack)}

    if album_name:
        signals |= {name for name, pattern in _ALBUM_PATTERNS.items() if pattern.search(album_name)}

    return frozenset(signals)


def strip_version_suffix(title: str) -> str:
    """`- Remastered 2011`, `(feat. X)`, `(Live)` gibi sürüm eklerini atar.

    Sonuç boşalırsa özgün başlık döner: adı gerçekten "(Live)" olan parça kaybolmasın.
    """
    stripped = _DASH_SUFFIX.sub("", _PAREN_SUFFIX.sub("", title)).strip()
    return stripped or title.strip()


def normalize(text: str) -> str:
    """Karşılaştırma için sadeleştirir: aksan, büyük/küçük harf ve noktalama atılır."""
    decomposed = unicodedata.normalize("NFKD", text.translate(_TURKISH))
    without_marks = "".join(c for c in decomposed if not unicodedata.combining(c))
    cleaned = _PUNCTUATION.sub(" ", without_marks.casefold())
    return _WHITESPACE.sub(" ", cleaned).strip()


def ratio(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    return SequenceMatcher(None, left, right).ratio()


def duration_score(candidate_ms: int | None, reference_ms: int | None) -> float:
    """Süre uyumu. Eksik süre nötr (0.5): eksik veri ne ödül ne ceza."""
    if candidate_ms is None or reference_ms is None:
        return 0.5
    diff = abs(candidate_ms - reference_ms)
    if diff <= DURATION_EXACT_MS:
        return 1.0
    if diff >= DURATION_MAX_MS:
        return 0.0
    return 1.0 - (diff - DURATION_EXACT_MS) / (DURATION_MAX_MS - DURATION_EXACT_MS)


@dataclass(frozen=True)
class CandidateScore:
    score: float
    title_ratio: float
    artist_ratio: float
    duration_ratio: float
    eliminated: bool


def score_candidate(ref: TrackRef, candidate: ProviderTrack) -> CandidateScore:
    """Adayı puanlar ve sert kuralları uygular.

    İki sert eleme, puandan bağımsız: ağırlıklı toplam bir bileşendeki mükemmel puanın
    diğerindeki felaketi maskelemesine izin veriyor. Yanlış sanatçının aynı adlı parçası
    0.685, doğru sanatçının başka parçası 0.65 alıp 0.60 eşiğini geçiyordu.
    """
    title_ratio = ratio(
        normalize(strip_version_suffix(ref.track_name)),
        normalize(strip_version_suffix(candidate.name)),
    )
    # Adayın tüm sanatçılarının en iyisi: "feat." durumlarında aranan sanatçı listede
    # ikinci sırada olabiliyor.
    artist_ratio = max(
        (ratio(normalize(ref.artist_name), normalize(name)) for name in candidate.artist_names),
        default=0.0,
    )
    duration_ratio = duration_score(candidate.duration_ms, ref.duration_ms)

    eliminated = title_ratio < MIN_TITLE_RATIO or artist_ratio < MIN_ARTIST_RATIO
    score = (
        TITLE_WEIGHT * title_ratio + ARTIST_WEIGHT * artist_ratio + DURATION_WEIGHT * duration_ratio
    )
    return CandidateScore(
        score=0.0 if eliminated else score,
        title_ratio=title_ratio,
        artist_ratio=artist_ratio,
        duration_ratio=duration_ratio,
        eliminated=eliminated,
    )


def id_key(provider_track_id: str) -> str:
    return f"id:{provider_track_id}"


def isrc_key(isrc: str) -> str:
    return f"isrc:{isrc.strip().upper()}"


def name_key(artist_name: str, track_name: str) -> str:
    """Boru işareti ayırıcı olarak güvenli: normalizasyon noktalamayı attı."""
    return f"name:{normalize(artist_name)}|{normalize(strip_version_suffix(track_name))}"
