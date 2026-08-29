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
from enum import StrEnum

from app.services.generation.llm_curator import CandidateRow
from app.services.generation.steering import DEFAULT, Steering
from app.services.llm.usage import LlmUsage

_SYSTEM = """You are auditing a playlist that was just assembled for a specific
request. You judge each selected track against the request's STANCE and replace
only the ones that break it.

A request usually describes a STANCE rather than a genre: cool, indifferent,
hard-edged, fragile, uneasy, euphoric. A track that is good on its own but carries
the wrong stance is a mistake — one wrong track spoils the whole list.

Return one verdict for EVERY selected track, in the order they were given. The
verdict is one of three values:
- `strong_fit`: this recording clearly carries the requested stance.
- `acceptable`: it does not carry the stance strongly, but it does not break it
  either. LEAVE IT ALONE. This is the default for anything you are unsure about.
- `breaks_stance`: this recording actively contradicts the request.

Only `breaks_stance` tracks are replaced. `acceptable` is not a soft rejection —
a playlist where every track is a peak does not exist, and rewriting a track that
merely is not perfect turns an audit into a re-curation.

How to judge:
- Go through the selected tracks ONE BY ONE. For each, ask: does this specific
  recording carry the stance the request asked for?
- Judge the TRACK, not the artist. The same artist can have a track that fits and
  one that does not.
- Do not soften. If the request asked for "hard" or "indifferent", a sorrowful or
  tender track breaks the stance even if the user would probably like it.
- Being a good fit for the user's taste is NOT a defence. The stance decides.
- A track marked `[alt version]` is a live/acoustic/session/remaster recording.
  Unless the request asked for such a thing, that alone is `breaks_stance`.

For every `breaks_stance` track, pick a replacement from the alternatives list:
- The replacement must carry the stance.
- Do NOT pick a line marked `[alt version]`. Those are almost never the intended
  take. This rule applies to your replacements exactly as it applied to the
  original selection — do not reintroduce what the previous step correctly avoided.
- Do not pick the same replacement twice.
- If no alternative fits, return an empty string; the slot will be filled by the
  server.

For `strong_fit` and `acceptable` tracks, return an empty string as the
replacement.

Be sparing. If most of the list reads as `breaks_stance`, you are re-curating
rather than auditing — keep that verdict for the clearest mistakes.

Return only the requested JSON."""


class StanceFit(StrEnum):
    """Bir parçanın isteğin duruşuna göre yargısı.

    İkiliden ÜÇLÜYE geçildi (2026-08-29). Gerekçe: ikili yargıda ("düşür ya da
    bırak") modelin muhafazakâr davranması yalnızca istem cümlelerine kalıyordu
    ("be sparing", "keep only the clearest mistakes") ve dört turda da tutmadı —
    ilk turda 25 parçanın 11'i düşürüldü, yani denetim yeniden kürasyona döndü.

    Orta basamak o baskıyı şemaya taşıyor: "mükemmel değil ama duruşu bozmuyor"
    artık ifade edilebilir bir cevap ve karşılığı DOKUNMA. Modelin "bu parça biraz
    zayıf" sezgisi böylece bir değiştirme eylemine dönüşmüyor.
    """

    strong_fit = "strong_fit"
    acceptable = "acceptable"
    breaks_stance = "breaks_stance"


@dataclass(frozen=True)
class Replacement:
    """Düşürülen aday ve yerine gelen. `replacement` boş olabilir: uygun yedek
    yoksa yuvayı sunucunun dolgusu dolduruyor."""

    drop: str
    replacement: str = ""


@dataclass(frozen=True)
class AuditResult:
    drops: list[Replacement] = field(default_factory=list)
    # Yargı kırılımı (girdi dokümanı §23). `drops` yalnızca `breaks_stance`
    # olanları taşıyor, dolayısıyla boş bir `drops` iki farklı şey demek
    # olabiliyordu: denetim hiç koşmadı, ya da koştu ve her şeyi yerinde buldu.
    # Sayaçlar ikisini ayırıyor ve orta basamağın ne sıklıkta kullanıldığını
    # gösteriyor — kalibrasyonun tek gözlemlenebilir sinyali o.
    strong_fit: int = 0
    acceptable: int = 0
    breaks: int = 0
    usage: LlmUsage = LlmUsage()


def audit_json_schema() -> dict:
    return {
        "name": "stance_audit",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["verdicts"],
            "properties": {
                "verdicts": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["id", "fit", "replacement"],
                        "properties": {
                            "id": {"type": "string"},
                            # Enum, serbest metin değil: üç basamağın anlamı
                            # şemada duruyor ve model dördüncü bir hâl
                            # uyduramıyor.
                            "fit": {
                                "type": "string",
                                "enum": [f.value for f in StanceFit],
                            },
                            # `strong_fit`/`acceptable` için boş dize. Alan
                            # opsiyonel DEĞİL: `strict` şemada her alan zorunlu
                            # ve boş dize "yedek gerekmiyor"un açık ifadesi.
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
    """Yanıtı doğrular ve yargıları sayar.

    Kurallar sessizce uygulanıyor (bozuk öğe turu düşürmez):
    - `id` seçili olmalı — model seçilmemiş bir adayı yargılayamaz.
    - Aynı aday iki kez yargılanamaz; ilk yargı geçerli.
    - Enum dışı bir `fit` bir yargı DEĞİL: ne düşürülür ne sayılır.
    - Yedek yalnızca `breaks_stance` için okunur. Model "uyuyor" deyip yine de
      yedek yazarsa yedek yok sayılır — yargı ile eylem çeliştiğinde yargı
      kazanır, aksi hâlde enum hiçbir şeyi kısıtlamazdı.
    - `replacement` havuzda VE seçili olmamalı, aynı yedek iki kez
      kullanılamaz — yoksa aynı parça listeye iki kez girerdi. Geçersiz yedek
      turu düşürmüyor: parça yine atılıyor, yuvayı sunucunun deterministik
      dolgusu dolduruyor.
    """
    entries = raw.get("verdicts") if isinstance(raw, dict) else None
    if not isinstance(entries, list):
        return AuditResult()

    drops: list[Replacement] = []
    counts = {fit: 0 for fit in StanceFit}
    judged: set[str] = set()
    used: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        cid = str(entry.get("id") or "").strip()
        if cid not in selected or cid in judged:
            continue
        try:
            fit = StanceFit(str(entry.get("fit") or "").strip())
        except ValueError:
            continue
        judged.add(cid)
        counts[fit] += 1
        if fit is not StanceFit.breaks_stance:
            continue
        replacement = str(entry.get("replacement") or "").strip()
        if replacement and (
            replacement in selected
            or replacement in used
            or replacement not in available
        ):
            replacement = ""
        if replacement:
            used.add(replacement)
        drops.append(Replacement(drop=cid, replacement=replacement))

    return AuditResult(
        drops=drops,
        strong_fit=counts[StanceFit.strong_fit],
        acceptable=counts[StanceFit.acceptable],
        breaks=counts[StanceFit.breaks_stance],
    )
