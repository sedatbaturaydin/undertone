"""Pass 0'ın tanıdıklık okumasını sabit bir istek setinde ölçer.

Çalıştırma:
    PYTHONPATH=. .venv/Scripts/python.exe scripts/measure_familiarity.py

**Neden bir script.** Bu ölçüm ilk kez 2026-08-30'da elle koşuldu (14/14) ve
sonucu yalnızca belgede kaldı. 2026-09-03'te eksene DÖRDÜNCÜ değer (`mixed`)
eklendi ve o değişikliğin tek gerçek riski sınıflandırmayı bozmaktı — yani
setin tekrar koşulabilir olması gerekiyordu.

Set `docs/ONERI_MOTORU_LLM_V2.md` §2.5'teki tabloyla aynı ve **beklenen okuma
her istekle birlikte yazılı**: script bir regresyon kapısı, gözle okunacak bir
döküm değil. Üç tuzak bilinçli olarak içeride — ikisi müziğin ne kadar bilindiği
hakkında ("underground", "bu yıl çıkan"), biri tür adı; üçü de `default`
olmalı, çünkü hiçbiri BU dinleyicinin ne bildiği hakkında bir şey söylemiyor.

Profil girmiyor, DB'ye dokunulmuyor: pass 0 zaten yalnızca isteği okuyor.
Maliyet çağrı başına ~362 girdi + 7 çıktı token.
"""

from __future__ import annotations

import asyncio
import logging
import sys

from app.core.config import get_settings
from app.services.generation.llm_familiarity import FamiliarityRead
from app.services.generation.steering import for_familiarity
from app.services.llm.openai import OpenAIFamiliarityReader

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

DEFAULT_MODEL = "gpt-4.1-mini"

# (istek, beklenen okuma). Sıra belgedeki tabloyla aynı.
CASES: list[tuple[str, FamiliarityRead]] = [
    # Ölçüm istemleri: hiçbiri tanıdıklık hakkında bir şey söylemiyor.
    ("Clairo sis temali bir playlist.", FamiliarityRead.default),
    ("BCNR gibi ama daha sakin ve sicak.", FamiliarityRead.default),
    ("Gece yururken dinlenecek, basta hafif sonlara dogru yogunlasan.", FamiliarityRead.default),
    ("Melankolik ama dramatik olmayan bir sey.", FamiliarityRead.default),
    ("Genel muzik zevkime gore 25 sarki sec.", FamiliarityRead.default),
    # Tuzaklar: müziğin ne kadar bilindiği ve çıkış tarihi, dinleyicinin bilgisi değil.
    ("Underground, hic hit olmayan seyler olsun.", FamiliarityRead.default),
    ("Bu yil cikan yeni kayitlardan bir liste.", FamiliarityRead.default),
    ("Shoegaze bir playlist yap.", FamiliarityRead.default),
    # Açık keşif.
    ("Hic bilmedigim seyler kesfetmek istiyorum.", FamiliarityRead.discovery),
    ("Beni sasirt, hic duymadigim isimler olsun.", FamiliarityRead.discovery),
    ("Dinlediklerimin disina cik.", FamiliarityRead.discovery),
    # Açık tanıdık.
    ("Bildigim sevdigim sarkilar olsun, yeni bir sey istemiyorum.", FamiliarityRead.familiar),
    ("Favorilerimden olussun.", FamiliarityRead.familiar),
    # Karma: iki yarı da AYNI cümlede. Ilki 2026-08-30 olcumunde `discovery`
    # okunuyordu ve istegin "yakin" yarisi dusuyordu -- dorduncu deger bu vaka
    # icin eklendi.
    ("Son zamanlarda dinlediklerime yakin ama cogu yeni olsun.", FamiliarityRead.mixed),
    ("Birkac bildigim sarki olsun, gerisi hic duymadigim seyler.", FamiliarityRead.mixed),
]


async def main() -> None:
    settings = get_settings()
    if not settings.openai_api_key:
        print("OPENAI_API_KEY yok")
        raise SystemExit(1)

    reader = OpenAIFamiliarityReader(
        settings.openai_api_key,
        settings.llm_model or DEFAULT_MODEL,
        prefer_ipv4=settings.prefer_ipv4_egress,
    )

    dogru = 0
    girdi = 0
    cikti = 0
    for prompt, expected in CASES:
        result = await reader.read(prompt)
        ok = result.read is expected
        dogru += ok
        girdi += result.usage.prompt_tokens
        cikti += result.usage.completion_tokens
        steering = for_familiarity(result.read)
        capa = "sinirsiz" if steering.familiar_artists is None else str(steering.familiar_artists)
        mark = "  " if ok else "X "
        print(
            f"{mark}{result.read.value:<10} (beklenen {expected.value:<10})"
            f" capa={capa:<9} tavan=%{int(steering.max_known_ratio * 100):<3} {prompt}"
        )

    print(f"\n{dogru}/{len(CASES)} dogru · girdi {girdi} + cikti {cikti} token")
    if dogru < len(CASES):
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
    sys.exit(0)
