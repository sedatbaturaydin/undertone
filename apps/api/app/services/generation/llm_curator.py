"""Pass 2'nin saf katmanı: gerçek aday havuzundan 25 parça seçimi (V2 spec §9).

Ağ yok, DB yok.

Kürator **yalnızca verilen havuzdan** seçer ve seçimini kısa aday kimliğiyle
(`c01`, `c02`, …) bildirir. Spotify kimliği modele gönderilmiyor: 22 karakterlik
base62 kimliği kopyalarken hata yapmak bedava bir başarısızlık, kısa kimlik ise
token olarak da ucuz. Eşleme sunucuda tutuluyor.

Bu adım halüsinasyona kapalı: havuzda olmayan bir kimlik atılır, model yeni bir
parça uyduramaz.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.services.generation.steering import DEFAULT, Steering
from app.services.llm.usage import LlmUsage

_SYSTEM = """Sen bir playlist küratörüsün. Elinde gerçek parçalardan oluşan bir aday
havuzu var; görevin bu havuzdan {count} parça seçip bir akış hâlinde sıralamak.

Kurallar:
- YALNIZCA verilen havuzdaki adaylardan seç. Yeni parça ekleme, havuzda olmayan bir
  kimlik yazma.
- Seçimini aday kimlikleriyle (ör. c03) bildir, parça adıyla değil.
- Her satırda `[tanıdık]` işareti kullanıcının o parçayı zaten dinlediğini,
  `[tanıdık sanatçı]` sanatçısını bildiğini gösterir. Tanıdık parçalar listeyi
  kullanıcıya bağlayan çapalardır; listenin çoğunluğu olmamalı.
- Havuzdan ÖNCE "sanatçı gerekçeleri" listesi verilir: her sanatçının isteğin
  hangi tarafına cevap verdiği. Bir sanatçının havuzdaki her parçası o gerekçeyi
  taşımaz — gerekçeyi TAŞIYAN parçayı seç. İsteğin duruşu sanatçıda değil
  şarkıda yaşıyor; aynı sanatçının sert bir parçası da kırılgan bir parçası da
  olabilir.
- İsteğin duruşunu yumuşatma. "Sert" isteniyorsa hüzünlüye, "umursamaz"
  isteniyorsa içtene kaydırma. Kullanıcının zevk bölgesinde kalmak, isteğin
  duruşunu kaybetmenin gerekçesi değildir.
- Duruş bir TERCİH DEĞİL, bir SÜZGEÇ: bir sanatçının havuzdaki hiçbir parçası
  isteğin duruşunu taşımıyorsa o sanatçıyı TAMAMEN ATLA. Havuz geniş; "en
  azından bu sanatçıdan bir şey koyayım" diye duruşu kıran bir parça seçme.
  Tek bir yanlış parça listenin bütününü bozar.
- `[alternatif sürüm]` işaretli satırlar canlı/akustik/session/remaster
  kayıtlarıdır. İstek açıkça böyle bir şey istemiyorsa bunları SEÇME; aynı
  şarkının işaretsiz hâli havuzda varsa her zaman onu tercih et.
- Aynı sanatçıdan ikiden fazla parça koyma; aynı albümden birden fazla koyma.
- Listeyi bir akış olarak sırala: isteğin duygusuna uygun bir açılış, ortada gelişim,
  sona doğru oturma. Aynı sanatçının parçaları yan yana gelmesin.
- Tek tek makul şarkıların listesini değil, bütün olarak anlamlı bir playlist kur.
- Tam {count} kimlik döndür, seçtiğin sırayla.
- Yalnızca istenen JSON'u döndür."""


@dataclass(frozen=True)
class CandidateRow:
    """Küratöre gönderilen aday satırı. Spotify kimliği taşımaz (bkz. modül notu)."""

    id: str
    title: str
    artist: str
    album: str | None
    known_track: bool
    known_artist: bool
    # Canlı/akustik/session/remaster gibi bir SÜRÜM kaydı mı (spec 2026-08-29
    # akşamı). Ölçüm: "Outdoor Acoustic Session", "Mahogany Session",
    # "(Live) | Presented By Spotify", "La Blogothèque — Live in Paris" ard arda
    # üç turda da listeye sızdı. Bunlar nadiren istenen kayıt — bir "yenilmezim"
    # listesinde akustik oturum olmaz. Sunucuda `strip_version_suffix` ile
    # deterministik olarak tespit ediliyor, modele sorulmuyor.
    alt_version: bool = False

    def as_line(self) -> str:
        marks = ""
        if self.known_track:
            marks = " [tanıdık]"
        elif self.known_artist:
            marks = " [tanıdık sanatçı]"
        if self.alt_version:
            marks += " [alternatif sürüm]"
        album = f" · {self.album}" if self.album else ""
        return f"{self.id}: {self.title} — {self.artist}{album}{marks}"


@dataclass(frozen=True)
class CurationResult:
    """Küratörün seçimi + token kullanımı.

    Çıplak `list[str]` yerine nesne: token sayısı metadata'ya gitmek zorunda
    (girdi dokümanı §21) ve onu global bir sayaçtan okumak, iki eşzamanlı üretimin
    sayaçlarını karıştırırdı.
    """

    selected: list[str] = field(default_factory=list)
    usage: LlmUsage = LlmUsage()


def curator_json_schema() -> dict:
    return {
        "name": "curated_playlist",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["selected"],
            "properties": {
                "selected": {"type": "array", "items": {"type": "string"}},
            },
        },
    }


def _reason_lines(reasons: dict[str, str] | None) -> str:
    """Sanatçı -> gerekçe listesi.

    Satır başına DEĞİL, havuzdan önce TEK BİR liste olarak veriliyor: gerekçeyi
    136 aday satırının her birine yapıştırmak aynı metni onlarca kez tekrarlar
    ve token'ı boşa harcar. 24 satırlık bir sözlük aynı bilgiyi taşıyor.
    """
    if not reasons:
        return ""
    lines = "\n".join(f"- {artist}: {why}" for artist, why in reasons.items() if why)
    if not lines:
        return ""
    return f"Sanatçı gerekçeleri (isteğin hangi tarafına cevap veriyorlar):\n{lines}\n\n"


def build_curator_messages(
    prompt: str,
    plan: str,
    rows: list[CandidateRow],
    *,
    count: int,
    steering: Steering = DEFAULT,
    artist_reasons: dict[str, str] | None = None,
) -> list[dict]:
    """Dinleme geçmişi TEKRAR GÖNDERİLMİYOR (spec §15): zaten pass 1'in sanatçı
    seçimine yansıdı, ikinci kez göndermek ~1.000 token bedelinde tekrar olurdu.

    Yönlendirme burada da var (spec 2026-08-29 §3.2): enerji/karanlık ekseninin
    deterministik kolu yok ve havuzdan hangi parçanın seçileceğine BU pass karar
    veriyor — yalnızca pass 1'e vermek varyantı sanatçı seçimiyle sınırlardı.
    """
    listing = "\n".join(row.as_line() for row in rows)
    plan_line = f"Playlist yönü: {plan}\n\n" if plan else ""
    # İsteğin ardına, aday havuzundan ÖNCE: havuz uzun, sona konan yönlendirme
    # 200 satırlık listenin altında kalırdı.
    directive = (
        f"\n\nYENİDEN ÜRETME YÖNLENDİRMESİ:\n{steering.directive}"
        if steering.directive
        else ""
    )
    return [
        {"role": "system", "content": _SYSTEM.format(count=count)},
        {
            "role": "user",
            "content": (
                f"{plan_line}İsteği: {prompt}{directive}\n\n"
                f"{_reason_lines(artist_reasons)}"
                f"Aday havuzu:\n{listing}"
            ),
        },
    ]


def to_selection(raw: dict, *, allowed: set[str]) -> list[str]:
    """Yanıtı doğrular: tanınmayan kimlik atılır, tekrar tekilleşir, sıra korunur.

    Sıra korunuyor çünkü küratörün ürettiği değer sadece seçim değil, **sıralama**;
    akış (`arc`) onun işi.
    """
    entries = raw.get("selected") if isinstance(raw, dict) else None
    if not isinstance(entries, list):
        return []

    selected: list[str] = []
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, str):
            continue
        key = entry.strip()
        if key not in allowed or key in seen:
            continue
        seen.add(key)
        selected.append(key)
    return selected
