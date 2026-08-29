"""Pass 1'in saf katmanı: zevk profili + istek -> SANATÇI listesi.

Ağ yok, DB yok — `llm_playlist.py` ile aynı ilke.

**Neden parça değil sanatçı (V2 spec §7 düzeltmesi, §13.2 ölçümü).** Faz 1 turunda
istem modeli keşfe ittiğinde çözülmezlik %60'a çıktı. Teşhis: 142 negatif cache
girdisinin 141'i "Spotify'da sıfır sonuç"; çözülemeyen 14 addan **hiçbiri**
gerçekte yoktu, 6'sı aynı sanatçının BAŞKA bir parçasını döndürdü
(`Slow Pulp — Television Song` -> "Falling Apart"). Yani model sanatçıyı biliyor,
parça adını uyduruyor.

Bu katman modelden yalnızca güvenilir olduğu şeyi istiyor: sanatçı adı. Parçalar
sağlayıcının gerçek kataloğundan geliyor (`catalog_pool.py`), dolayısıyla uydurma
inşa gereği imkânsız.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.services.generation.steering import DEFAULT, Steering
from app.services.generation.taste_profile import TasteProfile
from app.services.llm.usage import LlmUsage

# Sanatçı başına Spotify aramasından 6-10 gerçek parça dönüyor (ölçüm 2026-08-23),
# yani 24 sanatçı ~150-240 parçalık havuz demek. 25 parçalık liste `max 2/sanatçı`
# altında en az 13 tekil sanatçı istiyor; 24 seçim bunun iki katı pay bırakıyor.
#
# 2026-08-29: pass 1'den ARTIK FAZLA isteniyor (36), havuza yine en fazla 24
# giriyor. Sebep, çapa sınırının deterministik hâle gelmesi: model profilden bol
# sanatçı döndürürse fazlası düşürülüyor ve süzgece pay bırakılmazsa havuz
# açlığa düşüp kısıt hemen gevşiyordu. Fazla istemek ucuz — dönen şey sanatçı
# adı, havuz maliyetini belirleyen Spotify araması sayısı ise değişmiyor.
TARGET_ARTISTS = 36
POOL_ARTISTS = 24

# Kullanıcının zaten dinlediği sanatçılardan en fazla kaçı listeye girebilir.
# Faz 0'da "Clairo sis temalı" isteğinde 25 parçanın 10'u Clairo'ydu (spec §13.1
# Bulgu 2); tanıdık sanatçı çapa olarak kalsın ama havuzu domine etmesin.
MAX_FAMILIAR_ARTISTS = 3

_SYSTEM = """Sen bir müzik küratörüsün. Kullanıcının dinleme profilini ve bir isteğini
alıp, o isteğe uygun bir playlist'in çıkabileceği SANATÇILARI seçiyorsun.

Senden parça adı istenmiyor; parçalar sonra Spotify kataloğundan okunacak. Bir
sanatçının şu ya da bu şarkısını düşünüp adını yazma — hangi sanatçıların bu isteğe
cevap verdiğine karar ver.

Dinleme profilini nasıl kullanacaksın:
- Profil, kullanıcının zevkini ANLAMAK için bir bağlamdır; kopyalanacak bir sanatçı
  listesi DEĞİLDİR.
{familiar_rule}
- "ÇEKİRDEK" bölümleri kalıcı zevkini, "ŞU ARALIK DİNLEDİKLERİ" ve "SON DİNLEDİĞİ
  PARÇALAR" bölümleri şimdiki ruh hâlini anlatır.
- "KAÇINILACAK SANATÇILAR" bölümü varsa oradaki hiçbir adı SEÇME. Kullanıcı onlardan
  daha az istediğini açıkça söyledi; bir istisna, bir "ama bu isteğe çok uyuyor"
  yoktur.

İstekte bir sanatçı, grup ya da sahne referansı geçiyorsa:
- Onu estetik bir çapa olarak al; listeyi o sanatçıyla doldurma.
- Referansla isteğin birleşiminden en anlamlı ses, doku ve duygu niteliklerini çıkar,
  seçimi o niteliklere göre yap.
- Referans sanatçı listede olmak zorunda değil.

Seçim ölçütleri:
- Tür komşuluğu yeterli değil; isteğin duygusuna, atmosferine ve dokusuna cevap veren
  sanatçıları ara.
- Popülerlik bir ölçüt değil: bir türün en bilinen adlarını saymak keşif değildir.
- Bütün olarak tutarlı bir playlist çıkarabilecek bir sanatçı kümesi kur; tek tek
  makul ama birbiriyle konuşmayan adlar listesi değil.

Biçim:
- Tam {count} sanatçı öner.
- Sanatçı adını Spotify'da yazıldığı haliyle yaz.
- `plan` alanına playlist'in yönünü bir cümleyle yaz (küratör adımı bunu okuyacak).
- Yalnızca istenen JSON'u döndür."""


@dataclass(frozen=True)
class PickedArtist:
    name: str


@dataclass(frozen=True)
class ArtistPick:
    artists: list[PickedArtist]
    # Kürator girdisi (spec §8'in `playlist_plan`'ının sadeleşmiş hâli): bir cümle,
    # ~20 token. Kullanıcıya gösterilmiyor.
    plan: str
    # Token kullanımı (girdi dokümanı §21). Saf katman bunu üretmez — istemci
    # `dataclasses.replace` ile ekler; parser ağı görmediği için burada varsayılan
    # sıfır kalıyor.
    usage: LlmUsage = LlmUsage()


def artist_json_schema() -> dict:
    return {
        "name": "artist_pick",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["artists", "plan"],
            "properties": {
                "artists": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["name"],
                        "properties": {"name": {"type": "string"}},
                    },
                },
                "plan": {"type": "string"},
            },
        },
    }


def _familiar_rule(limit: int) -> str:
    """Çapa sanatçı kuralı. Sıfır AYRI cümle: "en fazla 0 tanesini seçebilirsin"
    hem bozuk Türkçe hem de modele bulanık geliyor — yasak, sayısal bir tavan
    olarak değil yasak olarak yazılmalı (spec 2026-08-29 §6)."""
    if limit <= 0:
        return (
            "- Kullanıcının profilinde geçen sanatçılardan HİÇBİRİNİ seçme. Profil "
            "yalnızca\n  zevkini anlamak için; liste tamamen onun dinlemediği adlardan "
            "kurulmalı."
        )
    # Kaçınma kuralının tonuyla aynı ("bir istisna yoktur"): ölçüm o kuralın
    # tutulduğunu, bunun ise tamamen yok sayıldığını gösterdi (spec 2026-08-29).
    # Fazlası zaten sunucuda düşürülüyor; istemin bunu bilmesi modele "boşa
    # seçme" sinyali veriyor.
    return (
        f"- Kullanıcının profilinde geçen sanatçılardan EN FAZLA {limit} TANESİNİ "
        "seçebilirsin.\n  Bu bir tavsiye değil, sert bir bütçe: fazlası sunucuda "
        "listeden düşürülür.\n  O {limit} ad listeyi kullanıcıya bağlayan çapadır; "
        "GERİ KALAN HER AD onun hiç\n  dinlemediği bir sanatçı olmalı. Keşif "
        "varsayılan — kullanıcı açıkça bildiği\n  şeyleri istemedikçe profildeki "
        "adlara uzanma."
    ).replace("{limit}", str(limit))


def build_artist_messages(
    prompt: str, profile: TasteProfile, *, count: int, steering: Steering = DEFAULT
) -> list[dict]:
    # Yönlendirme EN SONA, isteğin ardına: modelin son okuduğu şey olsun.
    # `taste_profile`in "KAÇINILACAK SANATÇILAR"ı aynı gerekçeyle en sonda.
    directive = (
        f"\n\nYENİDEN ÜRETME YÖNLENDİRMESİ:\n{steering.directive}"
        if steering.directive
        else ""
    )
    return [
        {
            "role": "system",
            "content": _SYSTEM.format(
                count=count, familiar_rule=_familiar_rule(steering.familiar_artists)
            ),
        },
        {
            "role": "user",
            # İSTEK ÖNCE VE SONRA (spec 2026-08-29). Önceden profil bloğu (~110
            # satır) baştaydı ve istek en sonda tek satırdı; model bloğu bağlam
            # değil menü gibi okuyup listeyi profilden dolduruyordu. Profil şimdi
            # hem küçüldü hem de isteğin ARASINA alındı: modelin okuduğu ilk ve
            # son şey istek.
            "content": (
                f"İSTEK: {prompt}\n\n"
                "Aşağısı kullanıcının dinleme profili. BAĞLAM olarak oku — zevkini "
                "anlaman için; seçim yapacağın bir aday listesi DEĞİL.\n\n"
                f"{profile.as_prompt_block()}\n\n"
                f"Profil bitti. Şimdi isteğe dön ve seçimini ona göre yap.\n"
                f"İSTEK: {prompt}{directive}"
            ),
        },
    ]


def to_artist_pick(raw: dict) -> ArtistPick:
    """Model yanıtını doğrular ve tekilleştirir.

    Bozuk öğe atılır, tur çökmez: 23 sağlam sanatçı 0 sanatçıdan iyidir. Tekilleştirme
    casefold: aynı sanatçı iki kez gelirse havuz kurulurken iki kez aranırdı, bu bedava
    bir Spotify çağrısı israfı.
    """
    entries = raw.get("artists") if isinstance(raw, dict) else None
    plan = raw.get("plan") if isinstance(raw, dict) else None

    artists: list[PickedArtist] = []
    seen: set[str] = set()
    if isinstance(entries, list):
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name") or "").strip()
            if not name or name.casefold() in seen:
                continue
            seen.add(name.casefold())
            artists.append(PickedArtist(name=name))

    return ArtistPick(artists=artists, plan=str(plan or "").strip())
