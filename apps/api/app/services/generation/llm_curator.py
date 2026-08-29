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

# LLM'e giden metinler İngilizce (gerekçe: `llm_artists.py` notu).
_SYSTEM = """You are a playlist curator. You have a candidate pool of real tracks;
your job is to pick {count} of them and order them into a flow.

Rules:
- Choose ONLY from the candidates given. Do not add new tracks, do not write an id
  that is not in the pool.
- Report your choice with candidate ids (e.g. c03), not with track names.
- On each line, `[known]` means the user has already listened to that track and
  `[known artist]` means they know the artist. Known tracks are anchors that tie the
  list to the user; they must not be the majority.
- Before the pool you are given an "artist reasons" list: which side of the request
  each artist answers. Not every track by an artist carries that reason — pick the
  track that DOES. The request's stance lives in the song, not in the artist; the
  same artist can have a hard track and a fragile one.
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
- Return exactly {count} ids, in the order you chose.
- Return only the requested JSON."""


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
            marks = " [known]"
        elif self.known_artist:
            marks = " [known artist]"
        if self.alt_version:
            marks += " [alt version]"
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
    return f"Artist reasons (which side of the request they answer):\n{lines}\n\n"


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
    plan_line = f"Playlist direction: {plan}\n\n" if plan else ""
    # İsteğin ardına, aday havuzundan ÖNCE: havuz uzun, sona konan yönlendirme
    # 200 satırlık listenin altında kalırdı.
    directive = (
        f"\n\nREGENERATION STEER:\n{steering.directive}"
        if steering.directive
        else ""
    )
    return [
        {"role": "system", "content": _SYSTEM.format(count=count)},
        {
            "role": "user",
            "content": (
                f"{plan_line}Request: {prompt}{directive}\n\n"
                f"{_reason_lines(artist_reasons)}"
                f"Candidate pool:\n{listing}"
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
