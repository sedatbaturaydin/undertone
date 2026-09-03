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

from dataclasses import dataclass, field
from enum import StrEnum

from app.services.generation.steering import DEFAULT, Steering
from app.services.generation.taste_profile import TasteProfile
from app.services.llm.usage import LlmUsage

# Sanatçı başına Spotify aramasından 6-10 gerçek parça dönüyor (ölçüm 2026-08-23),
# yani 24 sanatçı ~150-240 parçalık havuz demek. 25 parçalık liste `max 2/sanatçı`
# altında en az 13 tekil sanatçı istiyor; 24 seçim bunun iki katı pay bırakıyor.
TARGET_ARTISTS = 24

# Profilden gelecek çapa sanatçı HEDEFİ (tavan değil hedef, spec 2026-08-29 akşamı).
# Pass 1 artık iki AYRI liste döndürüyor: `anchors` (kullanıcının dinlediklerinden,
# isteğin duruşunu taşıyanlar) ve `discoveries` (dinlemedikleri). Sebep, istemle
# ayar yapmanın yakınsamaması: tek talimatla model ya %100 profile ya %17'ye
# savruluyordu (üç tur ölçüldü). İki alan, iki işi ayrı ayrı yaptırıyor.
ANCHOR_TARGET = 5

# Kullanıcının zaten dinlediği sanatçılardan en fazla kaçı listeye girebilir.
# Faz 0'da "Clairo sis temalı" isteğinde 25 parçanın 10'u Clairo'ydu (spec §13.1
# Bulgu 2); tanıdık sanatçı çapa olarak kalsın ama havuzu domine etmesin.
MAX_FAMILIAR_ARTISTS = 3

# LLM'e giden metinler İNGİLİZCE, kod ve arayüz Türkçe (2026-08-29 akşamı).
#
# Gerekçe ölçüme dayanıyor: denge sorunu şema seviyesinde çözüldükten sonra geriye
# kalan tek hata sınıfı TALİMATA UYUM oldu — "duruşu koru, yumuşatma, uymayan
# sanatçıyı atla" gibi nüanslı kısıtlar dört turda da tam tutulmadı. Modellerin
# talimat eğitimi ağırlıkla İngilizce ve bu tür kısıtlarda uyum ölçülebilir
# biçimde daha iyi.
#
# Kullanıcıya görünen HİÇBİR ŞEY değişmiyor: isteği Türkçe gidiyor (model Türkçe
# girdiyi zaten anlıyor), `reason`/`plan` yalnızca pass 2'ye gidiyor, playlist
# başlığı ve açıklaması LLM'den değil kullanıcının kendi prompt'undan üretiliyor.
_SYSTEM = """You are a music curator. You are given a user's listening profile and a
request, and you choose the ARTISTS a playlist answering that request could be built
from.

You are not asked for track names; the tracks will be read from Spotify's catalog
afterwards. Do not think of a specific song and write its title — decide which
artists answer this request.

YOU WILL RETURN TWO SEPARATE LISTS. These are two DIFFERENT jobs; do not fill one
in place of the other:

{familiar_rule}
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
- `anchors` + `discoveries` together must total {count} artists.
- `name` is a LOOKUP KEY, not a description. Write only the artist's name as it is
  spelled on Spotify — nothing else. No parentheses, no real name next to a stage
  name, no clarifying note, no "and similar", no description of a scene instead of
  a name. `Weyes Blood`, not `Natalie Mering (Weyes Blood)`. `Black Country, New
  Road`, not `Black Country, New Road (side projects)`. If you cannot name a
  specific artist, choose a different one.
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
- Return only the requested JSON."""


class ArtistTier(StrEnum):
    """Sanatçının hangi listeden geldiği.

    Pass 1 iki AYRI liste döndürüyor ama `to_artist_pick` bunları tek sıralı
    listede birleştiriyor (havuz sırası küratör düştüğünde listenin kendisi
    oluyor). Birleşme kademe etiketini siliyordu ve onunla birlikte şu soruyu:
    "katalogda çözülemeyen sanatçılar çapa mıydı keşif mi?"

    İki kayıp farklı işler. Çapa çözülemezse liste kullanıcıya olan bağını
    kaybeder; keşif çözülemezse listenin gövdesi zayıflar. Tek bir
    `sanatci_dondu` sayacı ikisini ayırt etmiyor.

    Kademe modelin BEYANI değil, hangi alana yazdığının kaydı: `anchors`
    listesindeki bir ad tanım gereği çapa. `familiarity.py`'nin ilkesiyle
    çelişmiyor — burada ölçülen bir nitelik değil, girdinin yapısı.
    """

    anchor = "anchor"
    discovery = "discovery"


@dataclass(frozen=True)
class ArtistGuidance:
    """Bir sanatçının isteğe göre ARANAN ve KAÇINILAN tarafı.

    Tek yönlü `reason` alanının yerini aldı (2026-08-29). Gerekçe: `reason`
    küratöre yalnızca "bu sanatçı neden uygun" diyordu, oysa küratörün istemi
    duruşu bir SÜZGEÇ olarak kullanmasını istiyor ("uymayan sanatçıyı tamamen
    atla"). Neyi eleyeceğini söylemeden süzgeç uygulatmak, modelden bilmediği
    bir kararı istemekti — aynı sanatçının hem isteğe uyan hem onu bozan
    parçaları havuzda yan yana duruyor.

    Liste, cümle değil: kısa nitelik ifadeleri modelin şemaya sığdırdığı, küratör
    satırında da ucuz duran biçim. Serbest cümle hem token harcıyor hem de
    "şu parçayı seç" gibi bir talimata dönüşmeye açık — oysa parça seçimi pass
    2'nin işi.
    """

    seek: list[str] = field(default_factory=list)
    avoid: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PickedArtist:
    name: str
    # Bu sanatçının isteğin hangi tarafına cevap verdiği ve hangi tarafından
    # kaçınılması gerektiği (spec 2026-08-29 akşamı). Pass 2'ye taşınıyor:
    # küratör havuzdan şarkı seçerken sanatçının neden orada olduğunu bilmezse,
    # aynı sanatçının isteğe UYMAYAN parçasını seçebiliyor — duruş sanatçıda
    # değil şarkıda yaşıyor.
    guidance: ArtistGuidance = field(default_factory=ArtistGuidance)
    # Hangi listeden geldiği (bkz. `ArtistTier`). Varsayılan keşif: kademe
    # bilgisi olmayan bir sanatçıyı çapa saymak, kullanıcıya olan bağı
    # olduğundan güçlü gösterirdi.
    tier: ArtistTier = ArtistTier.discovery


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


def _artist_array() -> dict:
    return {
        "type": "array",
        "items": {
            "type": "object",
            "additionalProperties": False,
            "required": ["name", "seek", "avoid"],
            "properties": {
                "name": {"type": "string"},
                # İki liste de ZORUNLU. `strict` şemada zaten her alan zorunlu,
                # ama `avoid` boş kalabilsin diye opsiyonel yapmak modelin onu
                # tamamen atlamasına yol açardı: boş DİZİ, alanın yokluğundan
                # farklı bir cevap — "bu sanatçının yanlış tarafı yok" demek.
                "seek": {"type": "array", "items": {"type": "string"}},
                "avoid": {"type": "array", "items": {"type": "string"}},
            },
        },
    }


def artist_json_schema() -> dict:
    return {
        "name": "artist_pick",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["anchors", "discoveries", "plan"],
            "properties": {
                "anchors": _artist_array(),
                "discoveries": _artist_array(),
                "plan": {"type": "string"},
            },
        },
    }


def _familiar_rule(limit: int | None) -> str:
    """`anchors` listesinin kuralı.

    Üç hâl:

    - `None` (varsayılan): hedef `ANCHOR_TARGET`. Sayı bir TAVAN değil hedef —
      duruşu taşıyan ad yoksa liste boş kalabilir.
    - `0` (`discovery` varyantı): çapa yok, liste tamamen keşiften kurulur.
    - `n`: açık hedef.

    **Neden ayrı bir alan:** tek talimatla ayar yapmak yakınsamadı. 2026-08-29
    akşamı üç tur ölçüldü — "profil aday listesi değil" dendiğinde 23 sanatçının
    yalnızca 4'ü profildendi ve kullanıcının isteğe tam uyan favorileri (Geese,
    BCNR) hiç gelmedi; "uyuyorsa seç" dendiğinde 19/19 profile döndü ve duruş
    kayboldu. İki alan modeli iki işi de yapmaya zorluyor.
    """
    if limit == 0:
        return (
            "- `anchors`: LEAVE IT EMPTY. This time the user explicitly asked for\n"
            "  discovery; do not choose any name that appears in their profile."
        )
    target = ANCHOR_TARGET if limit is None else limit
    return (
        "- `anchors`: artists that DO appear in the user's profile and GENUINELY\n"
        f"  carry the request's stance — up to {target} of them. These tie the list\n"
        "  to the user and become its strongest moment for them: a track answering\n"
        "  this request by an artist they listen to a lot is the best match there is.\n"
        "  But THIS IS NOT A QUOTA: do not add a name because it is in the profile,\n"
        "  only because it carries the stance. If none do, leave the list empty."
    )


def build_artist_messages(
    prompt: str, profile: TasteProfile, *, count: int, steering: Steering = DEFAULT
) -> list[dict]:
    # Yönlendirme EN SONA, isteğin ardına: modelin son okuduğu şey olsun.
    # `taste_profile`in "KAÇINILACAK SANATÇILAR"ı aynı gerekçeyle en sonda.
    directive = (
        f"\n\nREGENERATION STEER:\n{steering.directive}"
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
                f"REQUEST: {prompt}\n\n"
                "Below is the user's listening profile. It is neither a list to "
                "copy nor a forbidden zone: PICK the ones that carry the request's "
                "stance, leave the ones that do not.\n\n"
                f"{profile.as_prompt_block()}\n\n"
                "End of profile. Now return to the request. If any of the names "
                "above genuinely carry its stance, include them too — an artist "
                "the user listens to a lot that also fits the request is the BEST "
                "answer you can give.\n"
                f"REQUEST: {prompt}{directive}"
            ),
        },
    ]


def to_artist_pick(raw: dict) -> ArtistPick:
    """Model yanıtını doğrular ve tekilleştirir.

    `anchors` ve `discoveries` tek bir sıralı listede birleşiyor — çapa sanatçılar
    ÖNDE, çünkü havuz sırası küratör düştüğünde listenin kendisi oluyor
    (`llm_pipeline_v2` düşüş yolu) ve o durumda kullanıcının tanıdığı adların
    öne gelmesi doğru.

    Bozuk öğe atılır, tur çökmez: 23 sağlam sanatçı 0 sanatçıdan iyidir.
    Tekilleştirme casefold ve İKİ LİSTE ARASINDA da çalışıyor: model aynı adı hem
    çapa hem keşif olarak yazarsa havuz kurulurken iki kez aranırdı. Çakışmada
    ÇAPA kazanıyor — çapalar önde olduğu için ilk görülen o, ve adın kullanıcının
    profilinde geçmesi keşif beyanından daha güçlü bir olgu.
    """
    anchors = _parse_artists(
        raw.get("anchors") if isinstance(raw, dict) else None, ArtistTier.anchor
    )
    discoveries = _parse_artists(
        raw.get("discoveries") if isinstance(raw, dict) else None,
        ArtistTier.discovery,
    )
    plan = raw.get("plan") if isinstance(raw, dict) else None

    artists: list[PickedArtist] = []
    seen: set[str] = set()
    for artist in [*anchors, *discoveries]:
        key = artist.name.casefold()
        if key in seen:
            continue
        seen.add(key)
        artists.append(artist)

    return ArtistPick(artists=artists, plan=str(plan or "").strip())


def _parse_artists(entries: object, tier: ArtistTier) -> list[PickedArtist]:
    if not isinstance(entries, list):
        return []
    out: list[PickedArtist] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").strip()
        if not name:
            continue
        out.append(
            PickedArtist(
                name=name,
                guidance=ArtistGuidance(
                    seek=_phrases(entry.get("seek")),
                    avoid=_phrases(entry.get("avoid")),
                ),
                tier=tier,
            )
        )
    return out


def _phrases(raw: object) -> list[str]:
    """Nitelik listesi: boşlar atılır, kenar boşlukları kırpılır.

    Boş ifade küratöre giden satırı kirletiyor (`seek: hazy, , `) ve token
    harcıyor; bilgi taşımadığı için düşürmek bedava.
    """
    if not isinstance(raw, list):
        return []
    return [
        text
        for value in raw
        if isinstance(value, str) and (text := value.strip())
    ]
