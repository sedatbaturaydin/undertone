"""Canlı betimleme probu — bu özelliğin VARLIK SEBEBİNİ ölçer.

`LLM_DESCRIBE_LIVE=1` olmadan atlanır (normal suite ağa çıkmaz).
Çalıştırma: LLM_DESCRIBE_LIVE=1 pytest tests/test_llm_describe_live.py -v
Maliyet: 1 çağrı, ~$0.001.

İddia: Snail Mail ile Greenskeepers bugün BİREBİR aynı vektöre sahip
(['indie_rock','driving','melancholic']). Betimlemeden sonra ayrışmalılar.
Bu ayrışma olmuyorsa özellik işe yaramıyor demektir ve "çalışıyor" denemez.
"""

from __future__ import annotations

import asyncio
import os

import pytest

from app.core.config import get_settings
from app.services.llm.openai import OpenAIArtistDescriber
from app.services.metadata.models import DescribeTarget
from app.services.recommendation.vectors import cosine

pytestmark = pytest.mark.skipif(
    os.environ.get("LLM_DESCRIBE_LIVE") != "1",
    reason="Canlı betimleme testi; LLM_DESCRIBE_LIVE=1 ile açılır",
)

TARGETS = [
    DescribeTarget(mbid="live-1", name="Snail Mail", tags=[]),
    DescribeTarget(mbid="live-2", name="Greenskeepers", tags=[]),
    DescribeTarget(mbid="live-3", name="Clairo", tags=[]),
    DescribeTarget(mbid="live-4", name="Gojira", tags=[]),
]


def test_describer_separates_artists_that_share_a_vector_today() -> None:
    settings = get_settings()
    assert settings.openai_api_key, "OPENAI_API_KEY gerekli"
    describer = OpenAIArtistDescriber(
        settings.openai_api_key,
        settings.llm_model or "gpt-4.1-mini",
        prefer_ipv4=settings.prefer_ipv4_egress,
    )

    results = asyncio.run(describer.describe(TARGETS))
    by_mbid = {d.mbid: d for d in results}

    assert set(by_mbid) == {"live-1", "live-2", "live-3", "live-4"}, (
        "model her sanatçıyı döndürmeli"
    )

    vectors = {
        mbid: {t.value: t.weight for t in d.tags} for mbid, d in by_mbid.items()
    }
    for mbid, description in by_mbid.items():
        print(f"{mbid} {description.familiarity}: {vectors[mbid]} — {description.rationale}")

    # Asıl iddia: bugün kosinüsleri 1.0 olan iki sanatçı artık ayrışıyor.
    snail, green = vectors["live-1"], vectors["live-2"]

    # Koruma YOK (inceleme bulgusu): cosine() boş vektörde zaten 0.0 döner, yani
    # koşul gereksizdi ve iddiayı sessizce atlıyordu. Üstelik ikisi de boş dönerse
    # vektörler AYNI (boş) olur — "ayrıştılar" demek yanlış olurdu.
    assert snail != green, (
        f"iki sanatçı hâlâ aynı vektöre sahip: {snail} vs {green}"
    )
    assert cosine(snail, green) < 0.95, (
        f"Snail Mail ve Greenskeepers ayrışmıyor: {snail} vs {green}"
    )
    # Bu probun hedef vakası Snail Mail: model onu bilmiyorsa özellik kullanıcının
    # asıl şikâyetini (Snail Mail yerine alakasız indie rock geliyor) çözemez.
    assert by_mbid["live-1"].familiarity in {"high", "medium"}, (
        f"Snail Mail bilinmeli, familiarity={by_mbid['live-1'].familiarity}"
    )

    # Bilinen bir sanatçıda model 'unknown' diyorsa prompt ya da model zayıf demektir.
    assert by_mbid["live-3"].familiarity in {"high", "medium"}, "Clairo bilinmeli"

    # Zıt uçlar: metal grubu ile bedroom pop aynı vektöre düşemez. Koşul YOK
    # (aynı bulgu): cosine() boş vektörde 0.0 döner (null-safe), ikisi de tanınmış
    # sanatçı olduğu için bu iddia koşulsuz tutulmalı.
    assert cosine(vectors["live-3"], vectors["live-4"]) < 0.5
