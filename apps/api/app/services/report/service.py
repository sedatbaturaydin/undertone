"""Raporu kuran birleştirici (spec 2026-08-30 §5).

Tek karar veriyor: **yeniden üretilecek mi.** Saklanan raporun izi hesaplanan
izle aynıysa saklanan rapor aynen dönüyor ve LLM'e HİÇ çıkılmıyor. Bu, raporun
maliyet modelinin tamamı — ekran her açıldığında üretmek, hiçbir şey değişmemiş
olsa bile kullanıcı başına günde birkaç çağrı demekti.

Depolar enjekte ediliyor: servis ağ ve DB bilmiyor, sahte depolarla test ediliyor.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.repositories.protocols import (
    ArtistMetadataRepository,
    ListeningReportRepository,
    ListeningSnapshotRepository,
)
from app.schemas.listening import SnapshotType
from app.schemas.report import ListeningReport, ReportPhrase
from app.services.llm.protocols import ReportWriter
from app.services.music.models import TimeRange
from app.services.report.facts import build_report_facts, period_fingerprint

PROVIDER = "spotify"

# Raporun penceresi: Spotify'ın kayan ~4 haftası (spec §1). Arşiv tutulmadığı
# sürece "Temmuz raporu" diye bir şey olamaz; bu bilinçli. Arayüz de bu yüzden
# "bu ay" değil "son dört hafta" diyor.
REPORT_RANGE = TimeRange.short_term


async def build_report(
    *,
    user_id: str,
    snapshots: ListeningSnapshotRepository,
    artists_repo: ArtistMetadataRepository,
    reports: ListeningReportRepository,
    writer: ReportWriter | None,
) -> ListeningReport:
    artists = await snapshots.get(user_id, PROVIDER, SnapshotType.top_artists, REPORT_RANGE)
    tracks = await snapshots.get(user_id, PROVIDER, SnapshotType.top_tracks, REPORT_RANGE)

    fingerprint = period_fingerprint(artists)
    if not fingerprint or artists is None:
        # Anlık görüntü yok: hata değil, "henüz veri yok". Saklanmıyor da — boş
        # bir satır, veri geldiğinde eskimiş bir iz olarak kalırdı.
        return ListeningReport(has_data=False)

    stored = await reports.get(user_id)
    if stored is not None and stored.fingerprint == fingerprint:
        return stored.report

    ids = [item.provider_artist_id for item in artists.items if item.provider_artist_id]
    facts = build_report_facts(
        artists,
        tracks,
        genres_by_id=await artists_repo.raw_genres_by_provider_id(PROVIDER, ids),
        tags_by_id=await artists_repo.tags_by_provider_id(PROVIDER, ids),
    )

    # Yazar yoksa (anahtarsız kurulum) ya da çağrı düşerse rapor İFADESİZ
    # üretiliyor: sayılmış kısım tek başına ayakta duruyor.
    phrases: list[ReportPhrase] = []
    if writer is not None:
        result = await writer.write(facts)
        phrases = result.phrases

    report = ListeningReport(
        has_data=True,
        facts=facts,
        phrases=phrases,
        source_captured_at=artists.captured_at,
        generated_at=datetime.now(UTC),
    )
    await reports.save(user_id, fingerprint, report)
    return report
