"""Aylık raporu gerçek veriyle koşar ve ifadeleri gösterir.

Çalıştırma:
    PYTHONPATH=. .venv/Scripts/python.exe scripts/measure_report.py <user_id>

`--stored` verilirse SAKLANAN rapor okunur (parmak izi yolu, LLM'e çıkılmaz).
Varsayılan davranış tersi: LLM'e çıkılır.

**Neden bir script var.** Bu ölçüm ilk kez 2026-08-30'da elle yazılıp
scratchpad'de bırakıldı ve kayboldu; ifade kalitesi düzeltmesi (2026-09-03)
onu yeniden yazmayı gerektirdi. Rapor cache'lendiği ve kredi harcamadığı için
kusurlu bir istem fark edilmeden aylarca durabiliyor — ölçümün tekrar
koşulabilir olması bu yüzden önemli.

HTTP katmanı atlanıyor: Supabase JWKS ile token üretilemez
(`measure_llm_playlist.py` ile aynı gerekçe). Ölçülen şey servisin kendisi.

**Saklanan rapor KORUNUYOR.** Varsayılan koşu `reports` deposunu okumadan
geçiyor ve sonucu yazmıyor: ölçüm kullanıcının uygulamada gördüğü raporu
değiştirmemeli.
"""

from __future__ import annotations

import asyncio
import logging
import sys

from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.repositories.sql import (
    SqlArtistMetadataRepository,
    SqlListeningReportRepository,
    SqlListeningSnapshotRepository,
)
from app.schemas.report import ListeningReport
from app.services.llm.openai import OpenAIReportWriter
from app.services.report.service import build_report

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

DEFAULT_MODEL = "gpt-4.1-mini"


class _NoCache:
    """`get` her zaman `None`, `save` yok sayılıyor.

    İki işi birlikte yapıyor: parmak izi kapısını atlayıp LLM'e çıkmayı
    ZORLUYOR ve kullanıcının saklanan raporunu ölçüm sonucuyla EZMİYOR.
    """

    async def get(self, user_id: str) -> None:
        return None

    async def save(self, user_id: str, fingerprint: str, report: ListeningReport) -> None:
        return None


async def main() -> None:
    argv = sys.argv[1:]
    args = [a for a in argv if not a.startswith("--")]
    stored_only = "--stored" in argv
    if not args:
        print("kullanim: measure_report.py <user_id> [--stored]")
        raise SystemExit(2)
    user_id = args[0]

    settings = get_settings()
    sessionmaker = get_sessionmaker()
    if sessionmaker is None:
        print("veritabani yapilandirilmamis (DATABASE_URL yok)")
        raise SystemExit(1)
    writer = (
        None
        if stored_only or not settings.openai_api_key
        else OpenAIReportWriter(
            settings.openai_api_key,
            settings.llm_model or DEFAULT_MODEL,
            prefer_ipv4=settings.prefer_ipv4_egress,
        )
    )

    async with sessionmaker() as session:
        reports = SqlListeningReportRepository(session)
        report = await build_report(
            user_id=user_id,
            snapshots=SqlListeningSnapshotRepository(session),
            artists_repo=SqlArtistMetadataRepository(session),
            reports=reports if stored_only else _NoCache(),
            writer=writer,
        )

    if not report.has_data:
        print("veri yok: anlik goruntu bulunamadi")
        return

    facts = report.facts
    print(f"\nsanatci: {len(facts.top_artists)}  kaynak: {report.source_captured_at}")
    print(f"tur etiketi: {[t.value for t in facts.genre_tags]}")
    print(f"ruh hali etiketi: {[t.value for t in facts.mood_tags]}")
    print(f"\nifade ({len(report.phrases)}):")
    for phrase in report.phrases:
        print(f"  {phrase.text!r}  <- {phrase.basis}")
    if not report.phrases:
        print("  (yok -- yazar kapali ya da butun ifadeler suzgecten dustu)")


if __name__ == "__main__":
    asyncio.run(main())
