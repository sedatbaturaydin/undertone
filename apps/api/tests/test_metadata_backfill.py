"""Doldurma turu: hedef seç, betimlet, birleştir, damgala.

Sahte betimleyici ve bellek deposu; ağ yok.
"""

from __future__ import annotations

import asyncio

from app.repositories.memory import InMemoryArtistMetadataRepository
from app.services.metadata.backfill import run_describe_round
from app.services.metadata.describe import ArtistDescription
from app.services.metadata.models import ArtistMetadata, Tag, TagSource


class FakeDescriber:
    def __init__(self, replies: dict[str, ArtistDescription]) -> None:
        self.replies = replies
        self.calls: list[list[str]] = []

    async def describe(self, targets):
        self.calls.append([t.mbid for t in targets])
        return [self.replies[t.mbid] for t in targets if t.mbid in self.replies]


def seed(mbid: str, name: str) -> ArtistMetadata:
    """Snail Mail şekli: 1 gözlenmiş + 1 türetilmiş → hedef."""
    return ArtistMetadata(
        mbid=mbid,
        name=name,
        tags=[
            Tag(value="indie_rock", weight=1.0, source=TagSource.wikidata),
            Tag(value="driving", weight=0.3, source=TagSource.derived),
        ],
        raw_genres=["indie rock"],
        confidence=0.9,
        sources=["wikidata"],
        mapping_version=1,
    )


def test_round_writes_tags_and_drops_derived() -> None:
    repo = InMemoryArtistMetadataRepository()
    described = ArtistDescription(
        mbid="m-1",
        familiarity="high",
        rationale="Fısıltılı.",
        tags=[Tag(value="intimate", weight=0.9, source=TagSource.llm)],
        raw={"rationale": "Fısıltılı."},
    )

    async def scenario() -> tuple[int, list[str]]:
        await repo.save_metadata(seed("m-1", "Snail Mail"))
        written = await run_describe_round(
            FakeDescriber({"m-1": described}),
            repo,
            batch_size=20,
            min_distinct=3,
            daily_limit=1000,
        )
        stored = await repo.get_metadata("m-1")
        assert stored is not None
        return written, [f"{t.value}:{t.source.value}" for t in stored.tags]

    written, tags = asyncio.run(scenario())

    assert written == 1
    assert "driving:derived" not in tags
    assert "indie_rock:wikidata" in tags
    assert "intimate:llm" in tags


def test_unknown_marks_attempted_without_touching_tags() -> None:
    """Negatif cache: aynı sanatçı ikinci turda hedef olmamalı."""
    repo = InMemoryArtistMetadataRepository()
    unknown = ArtistDescription(
        mbid="m-1", familiarity="unknown", rationale="Bilmiyorum.", tags=[], raw={}
    )
    describer = FakeDescriber({"m-1": unknown})

    async def scenario() -> tuple[int, int, list[str]]:
        await repo.save_metadata(seed("m-1", "Kimse"))
        first = await run_describe_round(
            describer, repo, batch_size=20, min_distinct=3, daily_limit=1000
        )
        second = await run_describe_round(
            describer, repo, batch_size=20, min_distinct=3, daily_limit=1000
        )
        stored = await repo.get_metadata("m-1")
        assert stored is not None
        return first, second, [t.value for t in stored.tags]

    first, second, tags = asyncio.run(scenario())

    assert first == 0, "etiket yazılmadı"
    assert second == 0, "ikinci turda hedef kalmamalı"
    assert len(describer.calls) == 1, "denenen sanatçı tekrar sorulmamalı"
    assert "driving" in tags, "elde daha iyisi yokken türetilmiş etiket korunur"


def test_daily_limit_stops_the_round() -> None:
    repo = InMemoryArtistMetadataRepository()
    describer = FakeDescriber({})

    async def scenario() -> int:
        await repo.save_metadata(seed("m-1", "Snail Mail"))
        await repo.save_llm_description(
            "m-0", tags=[], descriptors={}, familiarity="high"
        )
        return await run_describe_round(
            describer, repo, batch_size=20, min_distinct=3, daily_limit=1
        )

    assert asyncio.run(scenario()) == 0
    assert describer.calls == [], "tavan dolduysa LLM'e hiç çıkılmamalı"


def test_omitted_target_is_not_stamped_and_returns_next_round() -> None:
    """Spec: model bir hedefi hiç döndürmediyse damgalanmaz — bir sonraki turda
    yeniden sorulur. Yanıt verilen kardeşi ise damgalanır ve havuzdan düşer."""
    repo = InMemoryArtistMetadataRepository()
    answered = ArtistDescription(
        mbid="m-1",
        familiarity="high",
        rationale="Fısıltılı.",
        tags=[Tag(value="intimate", weight=0.9, source=TagSource.llm)],
        raw={"rationale": "Fısıltılı."},
    )
    describer = FakeDescriber({"m-1": answered})  # m-2 kasten yok

    async def scenario() -> tuple[int, list[list[str]]]:
        await repo.save_metadata(seed("m-1", "Snail Mail"))
        await repo.save_metadata(seed("m-2", "Sessiz Kalan"))
        first = await run_describe_round(
            describer, repo, batch_size=20, min_distinct=3, daily_limit=1000
        )
        await run_describe_round(
            describer, repo, batch_size=20, min_distinct=3, daily_limit=1000
        )
        return first, describer.calls

    written, calls = asyncio.run(scenario())

    assert written == 1, "yalnızca yanıt verilen sanatçı yazılır"
    assert calls[0] == ["m-1", "m-2"], "ilk turda ikisi de soruldu"
    assert calls[1] == ["m-2"], "yanıtsız kalan ikinci turda yeniden soruldu, yanıtlanan düştü"


def test_no_targets_returns_zero_without_calling() -> None:
    repo = InMemoryArtistMetadataRepository()
    describer = FakeDescriber({})

    assert asyncio.run(
        run_describe_round(describer, repo, batch_size=20, min_distinct=3, daily_limit=100)
    ) == 0
    assert describer.calls == []
