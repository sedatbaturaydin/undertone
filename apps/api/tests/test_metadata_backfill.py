"""Doldurma turu: hedef seç, betimlet, birleştir, damgala.

Sahte betimleyici ve bellek deposu; ağ yok.
"""

from __future__ import annotations

import asyncio

from app.repositories.memory import InMemoryArtistMetadataRepository
from app.services.metadata.backfill import DescribeCircuitBreaker, run_describe_round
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

    async def scenario() -> tuple[int, bool, list[str]]:
        await repo.save_metadata(seed("m-1", "Snail Mail"))
        result = await run_describe_round(
            FakeDescriber({"m-1": described}),
            repo,
            batch_size=20,
            min_distinct=3,
            daily_limit=1000,
        )
        stored = await repo.get_metadata("m-1")
        assert stored is not None
        return result.written, result.unproductive, [
            f"{t.value}:{t.source.value}" for t in stored.tags
        ]

    written, unproductive, tags = asyncio.run(scenario())

    assert written == 1
    assert unproductive is False, "en az bir hedef damgalandı, verimsiz sayılmaz"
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

    async def scenario() -> tuple[int, bool, int, bool, list[str]]:
        await repo.save_metadata(seed("m-1", "Kimse"))
        first = await run_describe_round(
            describer, repo, batch_size=20, min_distinct=3, daily_limit=1000
        )
        second = await run_describe_round(
            describer, repo, batch_size=20, min_distinct=3, daily_limit=1000
        )
        stored = await repo.get_metadata("m-1")
        assert stored is not None
        return (
            first.written,
            first.unproductive,
            second.written,
            second.unproductive,
            [t.value for t in stored.tags],
        )

    first_written, first_unproductive, second_written, second_unproductive, tags = asyncio.run(
        scenario()
    )

    assert first_written == 0, "etiket yazılmadı"
    assert first_unproductive is False, (
        "'unknown' de olsa hedef damgalandı — negatif önbellek ilerlemedir, verimsizlik değil"
    )
    assert second_written == 0, "ikinci turda hedef kalmamalı"
    assert second_unproductive is False, "hedef yoktu, verimsiz sayılmaz"
    assert len(describer.calls) == 1, "denenen sanatçı tekrar sorulmamalı"
    assert "driving" in tags, "elde daha iyisi yokken türetilmiş etiket korunur"


def test_daily_limit_stops_the_round() -> None:
    repo = InMemoryArtistMetadataRepository()
    describer = FakeDescriber({})

    async def scenario():
        await repo.save_metadata(seed("m-1", "Snail Mail"))
        await repo.save_llm_description(
            "m-0", tags=[], descriptors={}, familiarity="high"
        )
        return await run_describe_round(
            describer, repo, batch_size=20, min_distinct=3, daily_limit=1
        )

    result = asyncio.run(scenario())
    assert result.written == 0
    assert result.unproductive is False, "tavan dolmak verimsizlik değil — yapacak iş yoktu"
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

    async def scenario():
        await repo.save_metadata(seed("m-1", "Snail Mail"))
        await repo.save_metadata(seed("m-2", "Sessiz Kalan"))
        first = await run_describe_round(
            describer, repo, batch_size=20, min_distinct=3, daily_limit=1000
        )
        second = await run_describe_round(
            describer, repo, batch_size=20, min_distinct=3, daily_limit=1000
        )
        return first, second, describer.calls

    first, second, calls = asyncio.run(scenario())

    assert first.written == 1, "yalnızca yanıt verilen sanatçı yazılır"
    assert first.unproductive is False, "m-1 damgalandı, ilk tur verimsiz değil"
    assert calls[0] == ["m-1", "m-2"], "ilk turda ikisi de soruldu"
    assert calls[1] == ["m-2"], "yanıtsız kalan ikinci turda yeniden soruldu, yanıtlanan düştü"
    assert second.written == 0
    assert second.unproductive is True, (
        "m-2 yine hiç damgalanmadı — describer çağrıldı ama kimse damgalanmadı, verimsiz"
    )


def test_no_targets_returns_zero_without_calling() -> None:
    repo = InMemoryArtistMetadataRepository()
    describer = FakeDescriber({})

    result = asyncio.run(
        run_describe_round(describer, repo, batch_size=20, min_distinct=3, daily_limit=100)
    )
    assert result.written == 0
    assert result.unproductive is False, "hedef yoktu, describer hiç çağrılmadı — verimsizlik değil"
    assert describer.calls == []


# --- Devre kesici: ardışık verimsiz turlar --------------------------------------
#
# Günlük tavan STAMPLANAN hedefi sayar, ÇAĞRILANI değil (bkz. yukarıdaki
# "unproductive" testleri). Model sistematik olarak kimseyi damgalamazsa
# (kuyruğun kuyruğu, bozuk anahtar, tükenmiş kota) tavan hiç dolmaz ve 5 sn'lik
# boşta-kalma döngüsü OpenAI'yi sonsuza dek çağırır. `DescribeCircuitBreaker` bunu
# ardışık N verimsiz turdan sonra bir süreliğine durdurarak keser.


class ManualClock:
    """Enjekte edilebilir saat: testte gerçek zaman geçmesini beklemeyiz."""

    def __init__(self, start: float = 0.0) -> None:
        self._t = start

    def __call__(self) -> float:
        return self._t

    def advance(self, seconds: float) -> None:
        self._t += seconds


def test_circuit_breaker_stops_after_max_idle_rounds() -> None:
    repo = InMemoryArtistMetadataRepository()
    describer = FakeDescriber({})  # hiçbir zaman kullanılabilir açıklama yok

    async def scenario() -> int:
        await repo.save_metadata(seed("m-1", "Sessiz"))
        clock = ManualClock()
        circuit = DescribeCircuitBreaker(max_idle_rounds=3, cooldown_seconds=900.0, clock=clock)
        for _ in range(3):
            await circuit.run(
                describer, repo, batch_size=20, min_distinct=3, daily_limit=1000
            )
        # 3 ardışık verimsiz turdan sonra devre açık: 4. deneme describer'a hiç gitmemeli.
        await circuit.run(describer, repo, batch_size=20, min_distinct=3, daily_limit=1000)
        return len(describer.calls)

    assert asyncio.run(scenario()) == 3, "devre açıldıktan sonra describer çağrılmamalı"


def test_circuit_breaker_retries_after_cooldown() -> None:
    repo = InMemoryArtistMetadataRepository()
    describer = FakeDescriber({})

    async def scenario() -> int:
        await repo.save_metadata(seed("m-1", "Sessiz"))
        clock = ManualClock()
        circuit = DescribeCircuitBreaker(max_idle_rounds=3, cooldown_seconds=900.0, clock=clock)
        for _ in range(3):
            await circuit.run(
                describer, repo, batch_size=20, min_distinct=3, daily_limit=1000
            )
        clock.advance(900.0)
        await circuit.run(describer, repo, batch_size=20, min_distinct=3, daily_limit=1000)
        return len(describer.calls)

    assert asyncio.run(scenario()) == 4, "soğuma dolunca bir deneme daha yapılmalı"


def test_circuit_breaker_productive_round_resets_counter() -> None:
    """Verimsiz, verimsiz, verimli, sonra tekrar verimsiz — devre açılmamalı."""
    repo = InMemoryArtistMetadataRepository()
    await_answered = ArtistDescription(
        mbid="m-1",
        familiarity="high",
        rationale="",
        tags=[Tag(value="calm", weight=0.5, source=TagSource.llm)],
        raw={},
    )
    describer = FakeDescriber({})

    async def scenario() -> int:
        await repo.save_metadata(seed("m-1", "Bir"))
        await repo.save_metadata(seed("m-2", "İki"))
        clock = ManualClock()
        circuit = DescribeCircuitBreaker(max_idle_rounds=3, cooldown_seconds=900.0, clock=clock)

        describer.replies = {}
        await circuit.run(describer, repo, batch_size=20, min_distinct=3, daily_limit=1000)
        await circuit.run(describer, repo, batch_size=20, min_distinct=3, daily_limit=1000)

        describer.replies = {"m-1": await_answered}
        await circuit.run(describer, repo, batch_size=20, min_distinct=3, daily_limit=1000)

        describer.replies = {}
        await circuit.run(describer, repo, batch_size=20, min_distinct=3, daily_limit=1000)
        return len(describer.calls)

    assert asyncio.run(scenario()) == 4, "verimli tur sayacı sıfırladı, devre açılmamalı"


def test_circuit_breaker_no_targets_is_not_unproductive() -> None:
    repo = InMemoryArtistMetadataRepository()
    describer = FakeDescriber({})

    async def scenario() -> tuple[int, int]:
        clock = ManualClock()
        circuit = DescribeCircuitBreaker(max_idle_rounds=3, cooldown_seconds=900.0, clock=clock)
        # Depo boş: hiçbir turun describer'ı çağırmasına gerek yok, sayaç artmamalı.
        for _ in range(5):
            await circuit.run(
                describer, repo, batch_size=20, min_distinct=3, daily_limit=1000
            )
        calls_before = len(describer.calls)

        await repo.save_metadata(seed("m-1", "Sonunda"))
        described = ArtistDescription(
            mbid="m-1",
            familiarity="high",
            rationale="",
            tags=[Tag(value="calm", weight=0.5, source=TagSource.llm)],
            raw={},
        )
        describer.replies = {"m-1": described}
        await circuit.run(describer, repo, batch_size=20, min_distinct=3, daily_limit=1000)
        return calls_before, len(describer.calls)

    calls_before, calls_after = asyncio.run(scenario())
    assert calls_before == 0, "hedef yokken describer hiç çağrılmamalı"
    assert calls_after == 1, "hedef eklenince devre açık kalmalı, betimleme çalışmalı"
