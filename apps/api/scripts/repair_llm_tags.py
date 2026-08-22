"""Süpürmenin ezdiği LLM etiketlerini satırda duran betimlemelerden geri yazar.

Neden gerekiyor: `save_metadata_bulk` 2026-08-22'ye kadar `tags_json`'ı koşulsuz
eziyordu. Wikidata süpürmesinin haftalık turu (08-22 19:05) 12 günlük doldurmanın
sonucunu sildi — farklı vektör 3.890 → 1.249, LLM etiketi taşıyan sanatçı
10.653 → 114. `llm_descriptors_json` ezilmediği için onarım yerelde yapılabiliyor;
modele yeniden çıkmak gerekmiyor.

Yazma yolu düzeltildi (aynı tarih), bu betik yalnızca geçmiş hasarı kapatır.

Kuru koşum:  PYTHONPATH=. uv run python scripts/repair_llm_tags.py
Uygula:      PYTHONPATH=. uv run python scripts/repair_llm_tags.py --apply
"""

from __future__ import annotations

import asyncio
import json
import sys
from collections import Counter

from sqlalchemy import text

from app.db.session import session_scope
from app.services.metadata.describe import merge_stored_llm_tags
from app.services.metadata.models import Tag, TagSource

CHUNK = 500


def _signature(values: list[str]) -> str:
    return json.dumps(sorted(values))


async def main() -> None:
    apply = "--apply" in sys.argv

    async with session_scope() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT mbid::text, name, tags_json, llm_descriptors_json "
                    "FROM artist_metadata"
                )
            )
        ).all()

        before: Counter[str] = Counter()
        after: Counter[str] = Counter()
        updates: list[dict] = []

        for mbid, name, tags_json, descriptors in rows:
            existing = [
                Tag(value=t["value"], weight=t["weight"], source=TagSource(t["source"]))
                for t in (tags_json or [])
            ]
            before[_signature([t.value for t in existing])] += 1

            merged = merge_stored_llm_tags(
                existing, mbid=mbid, name=name, descriptors=descriptors
            )
            after[_signature([t.value for t in merged])] += 1

            changed = {(t.value, round(t.weight, 6), t.source) for t in merged} != {
                (t.value, round(t.weight, 6), t.source) for t in existing
            }
            if changed:
                updates.append(
                    {
                        "mbid": mbid,
                        "tags": json.dumps(
                            [
                                {"value": t.value, "weight": t.weight, "source": t.source.value}
                                for t in merged
                            ]
                        ),
                    }
                )

        total = len(rows)
        print(f"sanatçı                  : {total}")
        print(f"farklı vektör (önce)     : {len(before)}")
        print(f"farklı vektör (sonra)    : {len(after)}")
        print(f"etiketsiz (önce/sonra)   : {before.get('[]', 0)} / {after.get('[]', 0)}")
        print(f"güncellenecek satır      : {len(updates)}")

        if not apply:
            print("\nKURU KOŞUM — hiçbir şey yazılmadı. Uygulamak için --apply.")
            return

        written = 0
        for start in range(0, len(updates), CHUNK):
            chunk = updates[start : start + CHUNK]
            await session.execute(
                text(
                    "UPDATE artist_metadata SET tags_json = CAST(:tags AS jsonb) "
                    "WHERE mbid = CAST(:mbid AS uuid)"
                ),
                chunk,
            )
            written += len(chunk)
            print(f"  yazıldı: {written}/{len(updates)}", flush=True)
        await session.commit()
        print(f"\nTAMAM — {written} satır güncellendi.")


asyncio.run(main())
