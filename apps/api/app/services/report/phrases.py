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

import logging
import re
from dataclasses import dataclass, field

from app.schemas.report import ReportFacts, ReportPhrase, ReportTag
from app.services.llm.usage import LlmUsage

logger = logging.getLogger(__name__)

_SYSTEM = """You write a few short free-form phrases that name what someone's
listening looked like over the last four weeks.

You are given counted facts: their top artists, top tracks, and two counted tag
lists (genres and moods). Everything you write must rest on those facts.

Write 3-5 phrases. A phrase is short — two or three words, lowercase, the way
someone would describe a mood to a friend: `twin peaks`, `alone walk`,
`late shift`. Not a sentence, not a genre name repeated back, not a compliment.

The phrase itself must NOT contain any of the tag names you were given. Naming
the shape of a period is the whole job; repeating its label back is the one way
to fail it. `slowcore nights` and `dream pop drift` are wrong answers —
`quiet afternoons` and `early twilight` are right ones. This is checked: a
phrase containing a tag name is discarded.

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


def echoes_a_tag(text: str, allowed: set[str]) -> bool:
    """İfade sayılmış etiketlerden birini olduğu gibi geri söylüyor mu.

    **Neden deterministik (ölçüm 2026-08-30).** İstem `not a genre name repeated
    back` diyor ve ikinci tur `slowcore nights` / `dream pop drift` yazdı.
    `basis` doğrulaması bunu göremiyor çünkü dayanak DOĞRU — kusur ifadenin
    kendisinde. Bu projede istem tek başına asla yeterli sayılmıyor.

    **Etiketin TAMAMI aranıyor, tek kelimesi değil.** `dream_pop`un "dream"i
    yüzünden `dream logic` atılırsa istenen ifadelerin yarısı da giderdi; ölçülen
    kusur zaten tam etiketin geri söylenmesi. Alt çizgi boşluğa çevriliyor:
    etiket `dream_pop`, ifade `dream pop`. Kelime sınırı şart, yoksa `slowcore`
    etiketi `slowcoreans`ı da yakalar.

    Ruh hâli etiketleri de kapsam içinde: etiketi tekrarlamak dönemi
    ADLANDIRMAK değil, iki tarafta da aynı kusur.
    """
    lowered = text.casefold()
    for tag in allowed:
        spaced = tag.replace("_", " ").casefold().strip()
        if spaced and re.search(rf"\b{re.escape(spaced)}\b", lowered):
            return True
    return False


def to_phrases(raw: object, *, allowed: set[str]) -> list[ReportPhrase]:
    """Yanıtı doğrular. Kurallar sessizce uygulanıyor, tur düşmüyor.

    - `text` boşsa ifade yok sayılır.
    - `basis` boş olamaz: dayanaksız ifade tam olarak engellenmek istenen şey.
    - `basis`in HER öğesi verilen etiketlerden biri olmalı. Bir tanesi bile
      uydurulmuşsa ifade atılır — "çoğu doğruysa geçer" kuralı, uydurmayı
      doğruların arasına saklamayı ödüllendirirdi.
    - `text` etiketlerden birini geri söylüyorsa ifade atılır (`echoes_a_tag`).

    Kaç ifadenin hangi sebeple düştüğü LOGLANIYOR: iki süzgeç de sessiz çalışıyor
    ve rapor cache'lendiği için kusurlu bir istem fark edilmeden aylarca
    durabilir.
    """
    entries = raw.get("phrases") if isinstance(raw, dict) else None
    if not isinstance(entries, list):
        return []

    phrases: list[ReportPhrase] = []
    dropped_basis = 0
    dropped_echo = 0
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        text = str(entry.get("text") or "").strip()
        basis_raw = entry.get("basis")
        if not text or not isinstance(basis_raw, list) or not basis_raw:
            continue
        basis = [str(b).strip() for b in basis_raw]
        if not all(b in allowed for b in basis):
            dropped_basis += 1
            continue
        if echoes_a_tag(text, allowed):
            dropped_echo += 1
            continue
        phrases.append(ReportPhrase(text=text, basis=basis))
    if dropped_basis or dropped_echo:
        logger.info(
            "Rapor ifadesi düştü: dayanak=%d etiket_tekrari=%d, kalan=%d",
            dropped_basis,
            dropped_echo,
            len(phrases),
        )
    return phrases
