"""Rapor servisi: parmak izi kararı (spec 2026-08-30 §5).

Buradaki en önemli test `test_iz_ayniysa_llme_HIC_cikilmiyor`. O test olmadan
rapor her açılışta bir LLM çağrısı yapabilir ve kimse fark etmez — sayaç tutmayan
bir maliyet, tam olarak bu projenin reddettiği sessiz gevşemenin para tarafı.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.repositories.memory import (
    InMemoryArtistMetadataRepository,
    InMemoryListeningReportRepository,
    InMemoryListeningSnapshotRepository,
)
from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.schemas.report import ReportFacts, ReportPhrase
from app.services.music.models import TimeRange
from app.services.report.phrases import ReportResult
from app.services.report.service import build_report

PROVIDER = "spotify"


class FakeWriter:
    """Çağrı SAYAN sahte yazar: "LLM'e çıkılmadı" iddiası ancak sayaçla test edilir."""

    def __init__(self, phrases: list[str] | None = None) -> None:
        self._phrases = phrases or ["twin peaks"]
        self.calls = 0

    async def write(self, facts: ReportFacts) -> ReportResult:
        self.calls += 1
        allowed = [t.value for t in facts.genre_tags] or ["slowcore"]
        return ReportResult(
            phrases=[ReportPhrase(text=p, basis=[allowed[0]]) for p in self._phrases]
        )


def _snapshot(*names: str, captured: datetime | None = None) -> Snapshot:
    return Snapshot(
        snapshot_type=SnapshotType.top_artists,
        time_range=TimeRange.short_term,
        captured_at=captured or datetime(2026, 8, 29, 12, 0, tzinfo=UTC),
        items=[
            SnapshotItem(
                rank=index,
                provider_artist_id=f"a-{name}",
                weight=1.0,
                item_metadata={"name": name, "genres": ["slowcore"]},
            )
            for index, name in enumerate(names, start=1)
        ],
    )


async def _setup(
    *names: str,
) -> tuple[
    InMemoryListeningSnapshotRepository,
    InMemoryArtistMetadataRepository,
    InMemoryListeningReportRepository,
]:
    snapshots = InMemoryListeningSnapshotRepository()
    await snapshots.replace("u1", PROVIDER, [_snapshot(*names)])
    return snapshots, InMemoryArtistMetadataRepository(), InMemoryListeningReportRepository()


async def test_ilk_istekte_rapor_uretiliyor_ve_saklaniyor() -> None:
    snapshots, artists, reports = await _setup("Duster", "Bedhead")
    writer = FakeWriter()

    report = await build_report(
        user_id="u1",
        snapshots=snapshots,
        artists_repo=artists,
        reports=reports,
        writer=writer,
    )

    assert report.has_data is True
    assert [p.text for p in report.phrases] == ["twin peaks"]
    assert writer.calls == 1
    assert await reports.get("u1") is not None


async def test_iz_ayniysa_llme_HIC_cikilmiyor() -> None:
    """Saklanan rapor aynen dönüyor: pencere değişmediyse yeni bir rapor yok."""
    snapshots, artists, reports = await _setup("Duster", "Bedhead")
    writer = FakeWriter()

    first = await build_report(
        user_id="u1",
        snapshots=snapshots,
        artists_repo=artists,
        reports=reports,
        writer=writer,
    )
    second = await build_report(
        user_id="u1",
        snapshots=snapshots,
        artists_repo=artists,
        reports=reports,
        writer=writer,
    )

    assert writer.calls == 1
    assert second.phrases == first.phrases


async def test_dinleme_degisince_yeniden_uretiliyor() -> None:
    snapshots, artists, reports = await _setup("Duster", "Bedhead")
    writer = FakeWriter()
    await build_report(
        user_id="u1",
        snapshots=snapshots,
        artists_repo=artists,
        reports=reports,
        writer=writer,
    )

    await snapshots.replace("u1", PROVIDER, [_snapshot("Duster", "Grouper", "Alvvays")])
    await build_report(
        user_id="u1",
        snapshots=snapshots,
        artists_repo=artists,
        reports=reports,
        writer=writer,
    )

    assert writer.calls == 2


async def test_anlik_goruntu_yoksa_veri_yok_bayragi() -> None:
    """Hata DEĞİL: boş rapor "bu ay hiçbir şey dinlemedin" gibi okunurdu."""
    writer = FakeWriter()

    report = await build_report(
        user_id="u1",
        snapshots=InMemoryListeningSnapshotRepository(),
        artists_repo=InMemoryArtistMetadataRepository(),
        reports=InMemoryListeningReportRepository(),
        writer=writer,
    )

    assert report.has_data is False
    assert writer.calls == 0


async def test_yazar_yokken_rapor_IFADESIZ_uretiliyor() -> None:
    """Anahtarsız kurulum: sayılmış kısım tek başına ayakta."""
    snapshots, artists, reports = await _setup("Duster")

    report = await build_report(
        user_id="u1",
        snapshots=snapshots,
        artists_repo=artists,
        reports=reports,
        writer=None,
    )

    assert report.has_data is True
    assert report.phrases == []
    assert report.facts.genre_tags[0].value == "slowcore"


async def test_kaynak_zamani_raporda_duruyor() -> None:
    """Kullanıcı raporun ne zamanki veriye dayandığını görebilmeli."""
    captured = datetime(2026, 8, 25, 9, 30, tzinfo=UTC)
    snapshots = InMemoryListeningSnapshotRepository()
    await snapshots.replace("u1", PROVIDER, [_snapshot("Duster", captured=captured)])

    report = await build_report(
        user_id="u1",
        snapshots=snapshots,
        artists_repo=InMemoryArtistMetadataRepository(),
        reports=InMemoryListeningReportRepository(),
        writer=FakeWriter(),
    )

    assert report.source_captured_at == captured
