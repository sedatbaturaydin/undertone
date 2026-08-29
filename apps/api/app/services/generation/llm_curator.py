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

from app.services.generation.llm_artists import ArtistGuidance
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
    # Yayın yılı, dört hane (2026-08-29). Modelin tahmin ettiği değil BİLDİĞİMİZ
    # bir olgu: `ProviderTrack.release_date` Spotify aramasında zaten geliyordu ve
    # hattın hiçbir yerinde tüketicisi yoktu. Era-özgü isteklerde ("90'ların
    # sonunda çıkmış gibi hissettiren ama bugünkü zevkime uyan") küratörün
    # elindeki tek doğrulanabilir bağlam bu — geri kalan her şeyi sanatçı adından
    # ve albüm başlığından tahmin etmek zorunda. Bilinmiyorsa `None`; uydurulmuş
    # bir yıl, olmayan yıldan kötü.
    year: str | None = None

    def as_line(self) -> str:
        marks = ""
        if self.known_track:
            marks = " [known]"
        elif self.known_artist:
            marks = " [known artist]"
        if self.alt_version:
            marks += " [alt version]"
        album = f" · {self.album}" if self.album else ""
        # Yıl albümden SONRA, işaretlerden ÖNCE: işaretler satırın sonunda
        # kalmalı, model onları tarayarak okuyor.
        year = f" · {self.year}" if self.year else ""
        return f"{self.id}: {self.title} — {self.artist}{album}{year}{marks}"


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


def _guidance_lines(guidance: dict[str, ArtistGuidance] | None) -> str:
    """Sanatçı -> aranan/kaçınılan nitelikler.

    Satır başına DEĞİL, havuzdan önce TEK BİR liste olarak veriliyor: yönlendirmeyi
    136 aday satırının her birine yapıştırmak aynı metni onlarca kez tekrarlar ve
    token'ı boşa harcar. 24 satırlık bir sözlük aynı bilgiyi taşıyor.

    `avoid` boşsa etiket hiç basılmıyor: boş bir `avoid:` hem token harcar hem de
    modele doldurulmamış bir alan varmış izlenimi verir. Boş DİZİ zaten "bu
    sanatçının bu istek için yanlış tarafı yok" demek (bkz. `ArtistGuidance`).
    """
    if not guidance:
        return ""
    lines: list[str] = []
    for artist, entry in guidance.items():
        parts: list[str] = []
        if entry.seek:
            parts.append("seek: " + ", ".join(entry.seek))
        if entry.avoid:
            parts.append("avoid: " + ", ".join(entry.avoid))
        if parts:
            lines.append("- " + artist + " \u2014 " + " | ".join(parts))
    if not lines:
        return ""
    body = "\n".join(lines)
    return (
        "Artist guidance (which qualities to seek in each artist, and which to "
        "avoid):\n" + body + "\n\n"
    )


def build_curator_messages(
    prompt: str,
    plan: str,
    rows: list[CandidateRow],
    *,
    count: int,
    steering: Steering = DEFAULT,
    artist_guidance: dict[str, ArtistGuidance] | None = None,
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
                f"{_guidance_lines(artist_guidance)}"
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
