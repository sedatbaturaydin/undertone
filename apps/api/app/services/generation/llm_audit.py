"""Pass 3'ün saf katmanı: küratörün seçimini isteğin duruşuna göre denetler.

Ağ yok, DB yok — `llm_curator.py` ile aynı ilke.

**Neden üçüncü bir geçiş.** Dört farklı istem yaklaşımı denendi (2026-08-29) ve
hepsinde 25 parçanın 5-6'sı isteğin duruşunu kaybediyordu: "güneş gözlüklerimle
yenilmezim" isteğinde `The Governor's Waltz`, `Spring`, `Like I Used To`, `Ribs`
gibi yumuşak parçalar listeye giriyordu. Talimatı sertleştirmek, tutumu ayrı
bölüm yapmak, sanatçı gerekçesi taşımak ve istemi İngilizceye çevirmek —
hiçbiri bu sayıyı düşürmedi. Sorun modelin kuralı anlamaması değil, 136 aday
arasından seçerken kuralı her satır için ayrı ayrı UYGULAMAMASI.

Denetim bunu ayrı bir işe çeviriyor: 25 parça, tek tek, "bu duruşu taşıyor mu"
sorusuyla. Seçmek ve denetlemek farklı işler; aynı çağrıda birleşince denetim
kayboluyor.

**Kürator gibi bu da bir KALİTE KATMANI, bağımlılık değil** (V2 spec §9 ilkesi):
hata fırlatmaz, boş sonuç döner ve hat küratörün özgün seçimiyle devam eder.
Üçüncü bir LLM çağrısı hata yüzeyini büyütüyor; onu üretimi düşürecek bir
bağımlılığa çevirmek kabul edilemez.

**Merdivenden ÖNCE çalışıyor** (`llm_pipeline_v2`): değiştirdiği parçalar sanatçı
ve albüm kotalarından yeniden geçmeli, aksi hâlde denetim kaliteyi bir yerden
düzeltip başka yerden bozardı.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.services.generation.llm_curator import CandidateRow
from app.services.generation.steering import DEFAULT, Steering
from app.services.llm.usage import LlmUsage

_SYSTEM = """You are auditing a playlist that was just assembled for a specific
request. Your only job is to find the tracks that BREAK the request's stance and
replace them.

A request usually describes a STANCE rather than a genre: cool, indifferent,
hard-edged, fragile, uneasy, euphoric. A track that is good on its own but carries
the wrong stance is a mistake — one wrong track spoils the whole list.

How to judge:
- Go through the selected tracks ONE BY ONE. For each, ask: does this specific
  recording carry the stance the request asked for?
- Judge the TRACK, not the artist. The same artist can have a track that fits and
  one that does not.
- Do not soften. If the request asked for "hard" or "indifferent", a sorrowful or
  tender track is wrong even if the user would probably like it.
- Being a good fit for the user's taste is NOT a defence. The stance decides.
- Be conservative in the other direction too: if a track genuinely carries the
  stance, leave it alone. Do not rewrite the playlist.

For every track you reject, pick a replacement from the alternatives list:
- The replacement must carry the stance.
- Do NOT pick a line marked `[alt version]`. Those are live/acoustic/session/
  remaster/featuring recordings and are almost never the intended take. This rule
  applies to your replacements exactly as it applied to the original selection —
  do not reintroduce what the previous step correctly avoided.
- If a selected track is marked `[alt version]`, that alone is reason to reject it
  and swap in the unmarked recording when one exists.
- Do not pick the same replacement twice.
- If no alternative fits, return an empty string as the replacement; the slot will
  be filled by the server.

Be sparing. Replacing a third of the list means you are re-curating, not auditing.
If you find yourself rejecting many tracks, keep only the clearest mistakes.

Return only the requested JSON. If nothing breaks the stance, return an empty
`drops` list — that is a valid and expected answer."""


@dataclass(frozen=True)
class Replacement:
    """Düşürülen aday ve yerine gelen. `replacement` boş olabilir: uygun yedek
    yoksa yuvayı sunucunun dolgusu dolduruyor."""

    drop: str
    replacement: str = ""


@dataclass(frozen=True)
class AuditResult:
    drops: list[Replacement] = field(default_factory=list)
    usage: LlmUsage = LlmUsage()


def audit_json_schema() -> dict:
    return {
        "name": "stance_audit",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["drops"],
            "properties": {
                "drops": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["id", "replacement"],
                        "properties": {
                            "id": {"type": "string"},
                            "replacement": {"type": "string"},
                        },
                    },
                },
            },
        },
    }


def build_audit_messages(
    prompt: str,
    plan: str,
    selected: list[CandidateRow],
    alternatives: list[CandidateRow],
    *,
    steering: Steering = DEFAULT,
) -> list[dict]:
    """Seçilenler ve yedekler AYRI listeler hâlinde gidiyor.

    Tek liste hâlinde göndermek modelden hem "hangisi seçiliydi" hem "hangisi
    yedek" bilgisini çıkarmasını isterdi; ayrı başlıklar bu işi bedavaya yapıyor.
    """
    directive = (
        f"\n\nREGENERATION STEER:\n{steering.directive}" if steering.directive else ""
    )
    plan_line = f"Playlist direction: {plan}\n\n" if plan else ""
    chosen = "\n".join(row.as_line() for row in selected)
    spare = "\n".join(row.as_line() for row in alternatives)
    return [
        {"role": "system", "content": _SYSTEM},
        {
            "role": "user",
            "content": (
                f"{plan_line}Request: {prompt}{directive}\n\n"
                f"Selected tracks (audit these):\n{chosen}\n\n"
                f"Alternatives (replacements must come from here):\n{spare}"
            ),
        },
    ]


def to_audit_result(
    raw: dict, *, selected: set[str], available: set[str]
) -> AuditResult:
    """Yanıtı doğrular.

    Üç kural, üçü de sessizce uygulanıyor (bozuk öğe turu düşürmez):
    - `id` seçili olmalı — model seçilmemiş bir adayı "düşüremez".
    - `replacement` havuzda VE seçili olmamalı — yoksa aynı parça iki kez girerdi.
    - Aynı yedek iki kez kullanılamaz.
    """
    entries = raw.get("drops") if isinstance(raw, dict) else None
    if not isinstance(entries, list):
        return AuditResult()

    drops: list[Replacement] = []
    dropped: set[str] = set()
    used: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        drop = str(entry.get("id") or "").strip()
        if drop not in selected or drop in dropped:
            continue
        replacement = str(entry.get("replacement") or "").strip()
        if replacement and (
            replacement in selected or replacement in used or replacement not in available
        ):
            # Geçersiz yedek turu düşürmüyor: parça yine atılıyor, yuvayı
            # sunucunun deterministik dolgusu dolduruyor.
            replacement = ""
        if replacement:
            used.add(replacement)
        dropped.add(drop)
        drops.append(Replacement(drop=drop, replacement=replacement))
    return AuditResult(drops=drops)
