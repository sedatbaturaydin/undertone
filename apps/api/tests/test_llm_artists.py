"""Pass 1'in saf katmanı: sanatçı seçimi istemi ve yanıt doğrulama (V2 spec §7).

Neden parça değil sanatçı: Faz 1 turu (spec §13.2) modelin sanatçıyı bildiğini ama
parça adını uydurduğunu ölçtü — 14 çözülemeyen addan 0'ı gerçekti, 6'sı aynı
sanatçının BAŞKA parçasını döndürdü.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.generation.llm_artists import (
    TARGET_ARTISTS,
    artist_json_schema,
    build_artist_messages,
    to_artist_pick,
)
from app.services.generation.taste_profile import build_taste_profile
from app.services.music.models import TimeRange


def _profile():
    return build_taste_profile(
        [
            Snapshot(
                snapshot_type=SnapshotType.top_tracks,
                time_range=TimeRange.long_term,
                captured_at=datetime.now(UTC),
                items=[
                    SnapshotItem(
                        rank=1,
                        provider_track_id="t1",
                        weight=1.0,
                        item_metadata={"name": "Tempest", "artist_names": ["Ethel Cain"]},
                    )
                ],
            )
        ]
    )


def test_messages_carry_prompt_and_profile() -> None:
    messages = build_artist_messages("sisli bir sey", _profile(), count=TARGET_ARTISTS)

    body = "\n".join(str(m["content"]) for m in messages)
    assert "sisli bir sey" in body
    assert "Ethel Cain" in body
    assert str(TARGET_ARTISTS) in body


def _system() -> str:
    return str(
        build_artist_messages("p", _profile(), count=TARGET_ARTISTS)[0]["content"]
    ).casefold()


def test_system_prompt_asks_for_artists_not_tracks() -> None:
    """Bu istemin var oluş sebebi: parça adı istemiyoruz."""
    system = _system()

    assert "artists" in system
    assert "track names" in system  # "do not suggest track names" kuralı


def test_system_prompt_keeps_the_faz1_rules() -> None:
    """Faz 1'in kazandığı kurallar korunuyor, yalnızca düzey değişti."""
    system = _system()

    # "bağlam" ifadesi iki listeli yapıya geçince kalktı (2026-08-29 akşamı);
    # taşıdığı anlam artık `anchors`/`discoveries` ayrımında.
    assert "anchors" in system
    assert "discoveries" in system
    assert "discovery" in system
    assert "popularity" in system


def test_system_prompt_caps_familiar_artists() -> None:
    """Tanıdık sanatçı çapa olarak kalsın ama listeyi doldurmasın (spec §13.1
    Bulgu 2: Clairo isteğinde 25 parçanın 10'u Clairo'ydu).

    `up to N` ifadesi çapanın bir HEDEF olduğunu söylüyor; "not a quota" cümlesi
    de bunun bir kota olmadığını. İkisi birlikte kuralın anlamını taşıyor.
    """
    system = _system()

    assert "up to" in system
    assert "not a quota" in system


def test_schema_is_strict_and_wants_names_only() -> None:
    schema = artist_json_schema()

    assert schema["strict"] is True
    props = schema["schema"]["properties"]
    # İki AYRI liste: çapa ve keşif ayrı işler, tek alanda birleştirilince model
    # her turda birine savruluyordu (üç tur ölçüldü).
    assert set(props) == {"anchors", "discoveries", "plan"}
    for alan in ("anchors", "discoveries"):
        assert props[alan]["items"]["properties"]["name"]["type"] == "string"
        assert props[alan]["items"]["properties"]["reason"]["type"] == "string"


def test_parses_well_formed_response() -> None:
    raw = {
        "anchors": [{"name": "Slow Pulp", "reason": "sert gitar"}],
        "discoveries": [{"name": "Snail Mail", "reason": "umursamaz vokal"}],
        "plan": "hazy",
    }

    pick = to_artist_pick(raw)

    # Çapalar ÖNDE: havuz sırası küratör düştüğünde listenin kendisi oluyor,
    # o durumda kullanıcının tanıdığı adların öne gelmesi doğru.
    assert [a.name for a in pick.artists] == ["Slow Pulp", "Snail Mail"]
    assert pick.artists[0].reason == "sert gitar"
    assert pick.plan == "hazy"


def test_deduplicates_artists_case_insensitively() -> None:
    """Aynı sanatçı iki kez gelirse havuzda iki kez aranmasın: bedava çağrı israfı."""
    # Tekilleştirme İKİ LİSTE ARASINDA da çalışmalı: aynı ad iki kez gelirse
    # havuz kurulurken iki kez aranırdı.
    raw = {
        "anchors": [{"name": "Slow Pulp", "reason": ""}],
        "discoveries": [{"name": "slow pulp", "reason": ""}],
        "plan": "",
    }

    assert [a.name for a in to_artist_pick(raw).artists] == ["Slow Pulp"]


def test_drops_blank_and_malformed_entries() -> None:
    raw = {
        "anchors": [{"name": ""}, {"name": "  "}, "hayir"],
        "discoveries": [{"yok": 1}, {"name": "Alvvays", "reason": ""}],
        "plan": "x",
    }

    assert [a.name for a in to_artist_pick(raw).artists] == ["Alvvays"]


def test_malformed_payload_yields_empty_pick() -> None:
    assert to_artist_pick({}).artists == []
    assert to_artist_pick({"anchors": "hayir", "discoveries": "hayir"}).artists == []
    assert to_artist_pick({"anchors": [], "discoveries": [], "plan": None}).plan == ""


def test_strips_surrounding_whitespace() -> None:
    raw = {
        "anchors": [],
        "discoveries": [{"name": "  Big Thief ", "reason": "  "}],
        "plan": "  yol  ",
    }

    pick = to_artist_pick(raw)

    assert pick.artists[0].name == "Big Thief"
    assert pick.plan == "yol"
