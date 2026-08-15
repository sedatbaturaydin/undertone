"""Canlı Wikidata kapsam probu. Yalnızca TEST_WIKIDATA_LIVE=1 ile koşar (CI'da koşmaz).

2026-08-15 ölçümü: 100 gerçek sanatçıda P1902 %73, MBID+genre %66. Bu test dış
sözleşmenin (P1902/P434/P136 şekli) yaşadığını doğrular, oranı değil.
"""

from __future__ import annotations

import os

import pytest

from app.services.metadata.wikidata import WikidataSpotifyProvider

pytestmark = pytest.mark.skipif(
    os.environ.get("TEST_WIKIDATA_LIVE") != "1",
    reason="canlı Wikidata testi: TEST_WIKIDATA_LIVE=1 ile açılır",
)

# Radiohead — Wikidata'da P1902/P434/P136 üçü de dolu, kalıcı bir örnek.
RADIOHEAD_SPOTIFY_ID = "4Z8W4fKeB5YxbusRsdQVPb"


async def test_lookup_contract_alive() -> None:
    result = await WikidataSpotifyProvider().lookup([RADIOHEAD_SPOTIFY_ID])

    hit = result.get(RADIOHEAD_SPOTIFY_ID)
    assert hit is not None, "P1902 eşleşmesi gelmedi: sözleşme değişmiş olabilir"
    assert hit.mbid, "P434 gelmedi"
    assert hit.genres, "P136 gelmedi"
