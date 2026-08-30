"""Rapor deposu: kullanıcı başına TEK satır (spec 2026-08-30 §5).

Geçmiş rapor tutulmuyor — kayan pencerenin doğrudan sonucu (§1). İkinci bir
`save` üzerine yazmalı; yeni satır eklemek sessizce bir arşiv kurardı ve o
arşivin okuyucusu olmazdı.
"""

from __future__ import annotations

from app.repositories.memory import InMemoryListeningReportRepository
from app.schemas.report import ListeningReport, ReportFacts, ReportTag


def _report(tag: str) -> ListeningReport:
    return ListeningReport(
        has_data=True,
        facts=ReportFacts(
            genre_tags=[ReportTag(value=tag, artist_count=3, sources=["spotify"])]
        ),
    )


async def test_kayit_yoksa_none() -> None:
    repo = InMemoryListeningReportRepository()

    assert await repo.get("u1") is None


async def test_yazilan_rapor_iziyle_birlikte_okunuyor() -> None:
    repo = InMemoryListeningReportRepository()
    await repo.save("u1", "iz-1", _report("slowcore"))

    stored = await repo.get("u1")

    assert stored is not None
    assert stored.fingerprint == "iz-1"
    assert stored.report.facts.genre_tags[0].value == "slowcore"


async def test_ikinci_kayit_UZERINE_yaziyor() -> None:
    repo = InMemoryListeningReportRepository()
    await repo.save("u1", "iz-1", _report("slowcore"))
    await repo.save("u1", "iz-2", _report("shoegaze"))

    stored = await repo.get("u1")

    assert stored is not None
    assert stored.fingerprint == "iz-2"
    assert stored.report.facts.genre_tags[0].value == "shoegaze"


async def test_kullanicilar_birbirinin_raporunu_gormuyor() -> None:
    repo = InMemoryListeningReportRepository()
    await repo.save("u1", "iz-1", _report("slowcore"))

    assert await repo.get("u2") is None
