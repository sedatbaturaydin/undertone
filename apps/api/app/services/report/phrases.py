"""Raporun LLM katmanı (spec 2026-08-30 §4).

Saf: ağ yok. Adaptör `services/llm/openai.py`de, hattın geri kalanıyla aynı
ayrım.

**Modele giden tek şey `ReportFacts`**: ilk beş sanatçı, ilk beş şarkı ve
sayılmış iki etiket listesi. Ham dinleme geçmişi ve kullanıcı kimliği gitmiyor.

**`basis` doğrulaması bu dosyanın var oluş sebebi.** Kullanıcının örneğindeki
`twin peaks` ve `alone walk` hiçbir yerde yazmıyor — uydurulacak. Uydurmanın
serbest olduğu yerde tek koruma, ifadenin sayılmış bir olguya BAĞLI olmasını
şart koşmak. Dayanağı doğrulanamayan ifade atılıyor; tur düşmüyor, çünkü
sayılmış kısım tek başına ayakta duruyor.

İstem İngilizce, hattın geri kalanıyla aynı karar (commit `eb0d091`). Spec §4'ün
JSON örneği alanı `dayanak` diye yazıyordu; burada `basis` — istem İngilizceyse
şema alanının Türkçe olması modele iki dil birden konuşturmak olurdu.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.schemas.report import ReportFacts, ReportPhrase, ReportTag
from app.services.llm.usage import LlmUsage

_SYSTEM = """You write a few short free-form phrases that name what someone's
listening looked like over the last four weeks.

You are given counted facts: their top artists, top tracks, and two counted tag
lists (genres and moods). Everything you write must rest on those facts.

Write 3-5 phrases. A phrase is short — two or three words, lowercase, the way
someone would describe a mood to a friend: `twin peaks`, `alone walk`,
`late shift`. Not a sentence, not a genre name repeated back, not a compliment.

For every phrase, return `basis`: the tags it rests on. Each entry MUST be one
of the tags you were given, copied exactly. A phrase whose basis is not in that
list is discarded, so do not invent a tag to justify a phrase you like.

Do not describe the person. Do not guess where they live, what they do, or how
they feel about anything outside the music. You are naming the shape of a
listening period, not diagnosing a listener.

Return only the requested JSON."""


@dataclass(frozen=True)
class ReportResult:
    """İfadeler + çağrının token'ları.

    `usage` taşınıyor: rapor kredi harcamıyor ama bedava da değil. Sayılmayan
    bir maliyet, bu projenin reddettiği sessiz gevşemenin para tarafı.
    """

    phrases: list[ReportPhrase] = field(default_factory=list)
    usage: LlmUsage = LlmUsage()


def allowed_basis(facts: ReportFacts) -> set[str]:
    """`basis`te kabul edilen değerler: sayılmış etiketlerin hepsi."""
    return {tag.value for tag in facts.genre_tags} | {tag.value for tag in facts.mood_tags}


def report_json_schema() -> dict:
    return {
        "name": "listening_report_phrases",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["phrases"],
            "properties": {
                "phrases": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        # `basis` ZORUNLU: opsiyonel olsaydı model onu atlayarak
                        # doğrulamadan kaçabilirdi ve dayanak kuralı yalnızca bir
                        # temenni olurdu.
                        "required": ["text", "basis"],
                        "properties": {
                            "text": {"type": "string"},
                            "basis": {"type": "array", "items": {"type": "string"}},
                        },
                    },
                },
            },
        },
    }


def _tag_lines(tags: list[ReportTag]) -> str:
    return "\n".join(f"- {t.value} ({t.artist_count} artists)" for t in tags) or "- (none)"


def build_report_messages(facts: ReportFacts) -> list[dict]:
    """İstemin tamamı sayılmış olgulardan kuruluyor (modül notu).

    Etiketin YANINDA sayısı gidiyor: "5 sanatçı slowcore" ile "1 sanatçı
    slowcore" aynı ağırlıkta bir ifadeyi hak etmiyor ve model bunu ancak sayıyı
    görürse ayırt edebilir.
    """
    artists = ", ".join(a.name for a in facts.top_artists) or "(none)"
    tracks = "\n".join(f"- {t.name} — {t.artist_name or '?'}" for t in facts.top_tracks)
    return [
        {"role": "system", "content": _SYSTEM},
        {
            "role": "user",
            "content": (
                f"Top artists: {artists}\n\n"
                f"Top tracks:\n{tracks or '- (none)'}\n\n"
                f"Genre tags (counted by artist):\n{_tag_lines(facts.genre_tags)}\n\n"
                f"Mood tags (counted by artist):\n{_tag_lines(facts.mood_tags)}"
            ),
        },
    ]


def to_phrases(raw: object, *, allowed: set[str]) -> list[ReportPhrase]:
    """Yanıtı doğrular. Kurallar sessizce uygulanıyor, tur düşmüyor.

    - `text` boşsa ifade yok sayılır.
    - `basis` boş olamaz: dayanaksız ifade tam olarak engellenmek istenen şey.
    - `basis`in HER öğesi verilen etiketlerden biri olmalı. Bir tanesi bile
      uydurulmuşsa ifade atılır — "çoğu doğruysa geçer" kuralı, uydurmayı
      doğruların arasına saklamayı ödüllendirirdi.
    """
    entries = raw.get("phrases") if isinstance(raw, dict) else None
    if not isinstance(entries, list):
        return []

    phrases: list[ReportPhrase] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        text = str(entry.get("text") or "").strip()
        basis_raw = entry.get("basis")
        if not text or not isinstance(basis_raw, list) or not basis_raw:
            continue
        basis = [str(b).strip() for b in basis_raw]
        if not all(b in allowed for b in basis):
            continue
        phrases.append(ReportPhrase(text=text, basis=basis))
    return phrases
