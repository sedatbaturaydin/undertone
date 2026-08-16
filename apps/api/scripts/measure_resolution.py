"""Cache çözünürlüğünü ölçer: kaç farklı sanatçı vektörü var.

Doldurma öncesi ve sonrası koşulur; spec §10'un başarı ölçütü budur.
Çalıştırma: PYTHONPATH=. .venv/Scripts/python.exe scripts/measure_resolution.py
"""

from __future__ import annotations

import asyncio
import json
from collections import Counter

from sqlalchemy import text

from app.db.session import session_scope


async def main() -> None:
    async with session_scope() as session:
        rows = (await session.execute(text(
            "SELECT tags_json FROM artist_metadata"
        ))).scalars().all()

    signatures = Counter(
        json.dumps(sorted(t["value"] for t in (tags or []))) for tags in rows
    )
    total = sum(signatures.values())
    empty = signatures.get("[]", 0)
    # "En az bir LLM etiketi taşıyan" — sanatçının TAMAMEN LLM ile betimlendiği
    # anlamına gelmez; merge_tags Wikidata gözlenmiş etiketleri koruyabilir, LLM
    # yalnızca mood/energy ekler (spec: llm-sanatci-betimlemesi §5).
    llm_rows = sum(
        1 for tags in rows if any(t.get("source") == "llm" for t in (tags or []))
    )

    print(f"sanatçı                       : {total}")
    print(f"farklı vektör                 : {len(signatures)}")
    print(f"vektör başına                 : {total / max(len(signatures), 1):.1f}")
    print(f"etiketsiz                     : {empty} (%{100 * empty / max(total, 1):.1f})")
    print(
        f"en az 1 LLM etiketi taşıyan   : {llm_rows} "
        f"(%{100 * llm_rows / max(total, 1):.1f})"
    )
    print("\nen kalabalık 5 vektör:")
    for sig, count in signatures.most_common(5):
        print(f"  {count:>5}  {json.loads(sig)}")


asyncio.run(main())
