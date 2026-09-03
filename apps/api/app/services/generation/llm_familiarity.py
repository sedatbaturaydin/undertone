"""Pass 0'ın saf katmanı: isteğin TANIDIKLIK talebini okur.

Ağ yok, DB yok — `llm_artists.py`, `llm_curator.py`, `llm_audit.py` ile aynı ilke.

**Neden sıfırıncı bir geçiş.** Motorun tanıdıklık kolları (`Steering.
familiar_artists`, `Steering.max_known_ratio`) 2026-08-29'da yazıldı ve
deterministik olarak çalışıyor — ama onlara basan tek şey yeniden üretme
sayfasındaki düğmelerdi. Kullanıcının ilk üretimde yazdığı cümlenin kollara
giden hiçbir yolu yoktu: 2026-08-29 canlı ölçümünde "hiç bilmediğim şeyler
keşfetmek istiyorum" isteği varsayılan çapa tavanıyla koştu ve liste
kullanıcının 1 numaralı sanatçısıyla açıldı.

Cümlenin karşılaştığı tek şey pass 1'in istemindeki `_familiar_rule(None)`
metniydi ve o metin TERS yöne itiyor ("an artist the user listens to a lot that
also fits the request is the BEST answer you can give"). Yani istem düzeltilecek
bir cümle değil, eksik olan bir karardı.

**Neden ayrı bir çağrı, pass 1'in içinde bir alan değil.** Kol pass 1'in
istemini KURARKEN bilinmeli: `_familiar_rule(0)` çapa listesini baştan kapatıyor
ve model sanatçıları o kuralla seçiyor. Pass 1'e sonradan sorup çapaları
atmak, modelin profili davet eden bir istemle seçtiği listeyi budamak olurdu —
kalan sanatçı sayısı alt sınıra dayanır ve kısıt gevşerdi.

**Profil BU İSTEME GİRMİYOR.** Cevaplanan soru tek: bu cümle keşif mi istiyor.
Kullanıcının ne dinlediği o sorunun cevabını değiştirmiyor, istemi pahalılaştırır
ve modeli "bu kullanıcı zaten çok dinliyor" muhakemesine kaydırırdı. Ölçüldü
(2026-08-30, 14 istek): çağrı başına **~362 girdi + 7 çıktı token**, yani
üretimin ~8.600 girdi token'ının yanında ~%4, maliyetin ~%3'ü.

**Kalite katmanı, bağımlılık değil** (kürator ve denetimle aynı sözleşme):
hata fırlatmaz, `default` döner ve hat bugünkü davranışıyla koşar.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from app.services.llm.usage import LlmUsage

_SYSTEM = """You read exactly ONE thing from a music request: how much the
listener is asking for music they do NOT already know.

Answer with one of four values:

- `discovery`: the request explicitly asks for unfamiliar music. The listener
  says they want things they have never heard, want to be surprised, want
  nothing they already listen to, or asks to stay away from their usual names.
- `familiar`: the request explicitly asks for the music they already love — the
  usual, their favourites, songs they know by heart, nothing new.
- `mixed`: the request asks for BOTH sides AT ONCE, in the same sentence — close
  to what they already listen to AND mostly new. Both halves must actually be
  there: "near what I have been listening to lately but mostly new to me",
  "some of my usual ones, some I do not know". If only one half is stated, it is
  NOT `mixed` — answer with that half.
- `default`: everything else. This is the answer unless the request SAYS
  otherwise.

`default` is not a fallback for hard cases, it is the correct reading of almost
every request. A request describes a mood, a moment, a genre, a stance — none of
that says anything about familiarity.

Do NOT read familiarity into these:
- Obscure, underground, deep cuts, b-sides, "no hits". That is about how
  well-known the MUSIC is, not about what THIS listener knows. Their favourite
  artist can be obscure.
- New, recent, this year's records. That is about release dates.
- A genre or scene the request names. Naming a genre is not asking for strangers.

The request may be in any language, most often Turkish or English. Read the
intent, not the words.

Return only the requested JSON."""


class FamiliarityRead(StrEnum):
    """İsteğin tanıdıklık talebi.

    `RetryVariant`ten AYRI bir enum, iki değeri aynı yazılsa bile: o kullanıcının
    bastığı düğme, bu modelin bir cümleden okuduğu şey. Aynı tipe bindirmek
    "yeniden üretme varyantı" ile "istek okuması"nı loglarda ve metadata'da
    ayırt edilemez hâle getirirdi.
    """

    familiar = "familiar"
    default = "default"
    discovery = "discovery"
    # Dördüncü değer, pass 0'ın CANLI ÖLÇÜMÜNDE bulundu (2026-08-30): eksen üç
    # değerliydi ama istekler değil. "Son zamanlarda dinlediklerime yakın ama
    # çoğu yeni olsun" `discovery` okunuyor ve o kol profil sanatçılarını
    # tamamen kapatıyordu — isteğin "yakın" yarısı sessizce düşüyordu.
    mixed = "mixed"


@dataclass(frozen=True)
class FamiliarityResult:
    """Okuma + çağrının token'ları.

    `usage` taşınıyor çünkü pass 0 hattın DIŞINDA, uçta koşuyor: sayılar hatta
    verilmezse üretim metadata'sındaki `llm_girdi_token` pass 1-2-3'ü sayar,
    pass 0'ı saymaz. Bu çağrının var oluş kararı maliyet üzerinden verildi
    (ölçülen ~0,54 cent'in ~%1'i); ölçüyü kendi maliyetini gizleyecek şekilde
    kurmak o kararı doğrulanamaz hâle getirirdi.
    """

    read: FamiliarityRead = FamiliarityRead.default
    usage: LlmUsage = LlmUsage()


def familiarity_json_schema() -> dict:
    return {
        "name": "familiarity_read",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["familiarity"],
            "properties": {
                # Enum: model dördüncü bir hâl uyduramıyor. Gerekçe DEĞİL
                # istenmiyor — tek alanlık bir cevap için gerekçe, çağrının
                # ucuz olma gerekçesini yer.
                "familiarity": {
                    "type": "string",
                    "enum": [f.value for f in FamiliarityRead],
                },
            },
        },
    }


def build_familiarity_messages(prompt: str) -> list[dict]:
    """İstek istemin TEK içeriği (modül notu: profil girmiyor)."""
    return [
        {"role": "system", "content": _SYSTEM},
        {"role": "user", "content": f"REQUEST: {prompt}"},
    ]


def to_familiarity_read(raw: object) -> FamiliarityRead:
    """Yanıtı okur; okunamayan her şey `default`.

    Bilinmeyen bir cevapta kol BASILMAZ. Yön belirsizken keşif koluna basmak,
    kullanıcının istemediği bir listeyi ona "istediğin buydu" diye vermek olurdu;
    tersi de aynı derecede yanlış. Sessiz düşüş burada doğru davranış, çünkü
    düşülen yer bugünkü motor davranışının birebir aynısı (`DEFAULT`).
    """
    if not isinstance(raw, dict):
        return FamiliarityRead.default
    try:
        return FamiliarityRead(str(raw.get("familiarity") or "").strip())
    except ValueError:
        return FamiliarityRead.default
