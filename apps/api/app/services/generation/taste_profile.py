"""Dinleme snapshot'larından LLM istemine giden bölümlü zevk profili.

Saf: ağ yok, DB yok. `describe.py` ile aynı ilke — pahalı kısım (LLM çağrısı) ile
ucuz kısım (biçimlendirme, kesme) ayrı test edilebilsin.

Neden parça listesi de var (V1 spec §3.1): LLM hangi ŞARKILARI sevdiğini bilmeden
tanıdık çapa seçemez; sanatçı adı tek başına yetmiyor.

Neden bölümlü (V2 spec §4): V1 altı snapshot'ı tek listeye düzleştiriyordu ve zaman
aralığı bilgisi kayboluyordu — modelin elinde "yıllardır dinliyor" ile "bu hafta
keşfetti" arasında ayrım yoktu. Snapshot'lar `generations.py::_PROFILE_SNAPSHOTS`
üzerinden zaten ayrı geliyor, yani bölümleme yeni veri gerektirmiyor.

Amaç daha fazla token değil, daha yüksek sinyal/gürültü oranı. Ölçülen yan ürün:
V1 profili 1.590 girdi token, bölümlü profil ~1.000.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.schemas.listening import Snapshot, SnapshotType
from app.services.catalog.matching import normalize
from app.services.generation.familiarity import KnownSet, build_known_set
from app.services.music.models import TimeRange

# Bölüm limitleri (V2 spec §4). Bağımsız: bir bölümün taşması diğerini kısmıyor.
#
# 2026-08-29'da KÜÇÜLTÜLDÜ (110 satır -> ~40). Ölçülen sebep: "güneş gözlüklerimle
# yenilmezim" isteğinde 25 parçanın 25'i profildeki sanatçılardan geldi
# (`tanidik_sanatci_orani: 1.00`, 19/19 sanatçı profilde). İstem, ~110 satırlık bir
# profil bloğunun ardına eklenmiş TEK satırlık bir istekti; model bloğu bağlam değil
# menü gibi okudu. Amaç profili yok saymak değil, kütle üstünlüğünü kaldırmak —
# zevk sinyali bu boyutta da taşınıyor, sıralama korunduğu için en çok dinlenenler
# zaten başta.
MAX_CORE_ARTISTS = 12
MAX_CURRENT_ARTISTS = 8
MAX_CORE_TRACKS = 10
MAX_RECENT_TRACKS = 10

# `long`/`medium` kalıcı zevk, `short` ve `recently_played` (time_range=None) şu an.
_CORE_RANGES = (TimeRange.long_term, TimeRange.medium_term)

_ARTIST_SECTIONS = (
    ("ÇEKİRDEK SANATÇILAR (yıllardır dinlediği)", "core_artists"),
    ("ŞU ARALIK DİNLEDİKLERİ (son dönemde öne çıkan)", "current_artists"),
)


@dataclass(frozen=True)
class TasteProfile:
    core_artists: list[str]
    current_artists: list[str]
    core_tracks: list[tuple[str, str]]
    recent_tracks: list[tuple[str, str]]
    # Tanıdıklık ölçümü için (V2 spec §5). LLM'e sorulmuyor, sunucuda hesaplanıyor.
    # Bölüm limitlerinden ETKİLENMEZ: kesme yalnızca istem bloğunu küçültür, ölçüm
    # tam kümeye bakar — aksi hâlde keşif oranı olduğundan yüksek görünür.
    known: KnownSet
    # "Bu sanatçıdan daha az öner" denenlerin GÖSTERİM adları (geri bildirim spec §5.1).
    # Profil "kullanıcı hakkında bildiğimiz şey"in taşıyıcısı olduğu için burada:
    # `ArtistPicker` protokolüne dokunmadan hem isteme hem hatta ulaşıyor. Modülün
    # saflığı korunuyor — veriyi ÇAĞIRAN okuyor, burası yalnızca biçimlendiriyor.
    avoided_artists: list[str] = field(default_factory=list)
    # Profildeki BÜTÜN sanatçı adları, `normalize` edilmiş. Çapa sınırının
    # deterministik olarak uygulanabilmesi için (spec 2026-08-29).
    #
    # **Kesme YOK** — `known` ile aynı gerekçe: `core_artists`/`current_artists`
    # istem bloğunu küçültmek için kırpılıyor, o kırpılmış listeye bakan bir süzgeç
    # profilin kuyruğundaki sanatçıları "yeni" sayardı ve tam da ölçmek istediği
    # şeyi kaçırırdı.
    #
    # Ad üzerinden, kimlik üzerinden DEĞİL: pass 1 modelden ad döndürüyor
    # (`llm_artists.py`), elimizde sağlayıcı kimliği yok.
    known_artist_names: frozenset[str] = frozenset()

    def as_prompt_block(self) -> str:
        sections = (
            (_ARTIST_SECTIONS[0][0], _artist_lines(self.core_artists)),
            (_ARTIST_SECTIONS[1][0], _artist_lines(self.current_artists)),
            ("ÇEKİRDEK PARÇALAR (kalıcı favorileri)", _track_lines(self.core_tracks)),
            ("SON DİNLEDİĞİ PARÇALAR", _track_lines(self.recent_tracks)),
            # Kaçınma EN SONDA: modelin son okuduğu kısıt olsun ve zevk
            # bölümlerinin arasını bölmesin.
            (
                "KAÇINILACAK SANATÇILAR (kullanıcı bunlardan daha az istedi)",
                _artist_lines(self.avoided_artists),
            ),
        )
        # Boş bölüm atlanıyor: başlık altında hiçbir şey olmaması modele "bu boyut
        # önemsiz" diye okunuyor, satır da bedava değil.
        return "\n\n".join(f"{title}:\n{body}" for title, body in sections if body)


def _artist_lines(names: list[str]) -> str:
    return "\n".join(f"- {name}" for name in names)


def _track_lines(tracks: list[tuple[str, str]]) -> str:
    return "\n".join(f"- {title} — {artist}" for title, artist in tracks)


def build_taste_profile(snapshots: list[Snapshot]) -> TasteProfile:
    """Snapshot'ları dört bölüme ayırır. Girdi sırası korunur: snapshot'lar rank'e
    göre sıralı geldiği için ilk görülen en çok dinlenendir.

    Bölüm eşlemesi (V2 spec §4): `top_artists` long+medium -> çekirdek sanatçılar,
    short -> şu aralık; `top_tracks` long+medium -> çekirdek parçalar, short +
    `recently_played` -> son dinlenenler.

    Tekilleştirme bölümler arası: bir sanatçı hem çekirdekte hem güncelde varsa
    yalnızca çekirdekte kalır. Aynı adı iki kez listelemek token harcar, yeni bilgi
    vermez — "şu aralık" bölümünün taşıdığı sinyal ŞU ANA ÖZGÜ olandır.
    """
    core_artists: list[str] = []
    current_artists: list[str] = []
    core_tracks: list[tuple[str, str]] = []
    recent_tracks: list[tuple[str, str]] = []
    seen_artists: set[str] = set()
    seen_tracks: set[tuple[str, str]] = set()
    # Kırpılmadan biriken tam küme; bölüm limitlerinden etkilenmiyor.
    all_artist_names: set[str] = set()

    for snapshot in snapshots:
        is_core = snapshot.time_range in _CORE_RANGES

        for item in snapshot.items:
            if snapshot.snapshot_type is SnapshotType.top_artists:
                # `sync.py::_artist_metadata` yalnızca `name`/`genres`/`popularity`/
                # `image_url` yazar — `artist_names` YOK. Bu satırlar parça akışına
                # hiç girmez, yalnızca sanatçı katkısı verir (V1 Bulgu 2).
                name = item.item_metadata.get("name")
                if not name:
                    continue
                all_artist_names.add(name)
                if name in seen_artists:
                    continue
                seen_artists.add(name)
                (core_artists if is_core else current_artists).append(name)
                continue

            title = item.item_metadata.get("name")
            names = item.item_metadata.get("artist_names") or []
            # Parçaların BÜTÜN sanatçıları sayılıyor, yalnızca ilki değil: kullanıcı
            # bir düeti dinlediyse iki sanatçıyı da duymuştur.
            all_artist_names.update(str(n) for n in names if n)
            artist = names[0] if names else None
            if not title or not artist:
                # `recently_played` sadeleştirilmiş nesne döndürebiliyor.
                continue

            key = (title, artist)
            if key in seen_tracks:
                continue
            seen_tracks.add(key)
            (core_tracks if is_core else recent_tracks).append(key)

    if not core_artists and not current_artists:
        # Taze hesapta `top_artists` senkronu eksik olabilir. Sanatçı bölümü boş
        # kalırsa model zevki yalnızca parça listesinden okumak zorunda kalır;
        # parçaların sanatçıları sıra korunarak devreye giriyor. Yedek YALNIZCA
        # bölüm tamamen boşken çalışır: aksi hâlde parça sanatçıları gerçek
        # `top_artists` sıralamasını bozar.
        for _title, artist in core_tracks + recent_tracks:
            if artist not in seen_artists:
                seen_artists.add(artist)
                core_artists.append(artist)

    return TasteProfile(
        core_artists=core_artists[:MAX_CORE_ARTISTS],
        current_artists=current_artists[:MAX_CURRENT_ARTISTS],
        core_tracks=core_tracks[:MAX_CORE_TRACKS],
        recent_tracks=recent_tracks[:MAX_RECENT_TRACKS],
        known=build_known_set(snapshots),
        known_artist_names=frozenset(normalize(name) for name in all_artist_names),
    )
