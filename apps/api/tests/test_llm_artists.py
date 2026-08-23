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

    assert "sanatçı" in system
    assert "parça adı" in system  # "parça adı önerme" kuralı


def test_system_prompt_keeps_the_faz1_rules() -> None:
    """Faz 1'in kazandığı kurallar korunuyor, yalnızca düzey değişti."""
    system = _system()

    assert "bağlam" in system
    assert "keşif" in system
    assert "çapa" in system
    assert "popülerlik" in system


def test_system_prompt_caps_familiar_artists() -> None:
    """Tanıdık sanatçı çapa olarak kalsın ama listeyi doldurmasın (spec §13.1
    Bulgu 2: Clairo isteğinde 25 parçanın 10'u Clairo'ydu)."""
    system = _system()

    assert "en fazla" in system


def test_schema_is_strict_and_wants_names_only() -> None:
    schema = artist_json_schema()

    assert schema["strict"] is True
    props = schema["schema"]["properties"]
    assert set(props) == {"artists", "plan"}
    assert props["artists"]["items"]["properties"]["name"]["type"] == "string"


def test_parses_well_formed_response() -> None:
    raw = {"artists": [{"name": "Snail Mail"}, {"name": "Slow Pulp"}], "plan": "hazy"}

    pick = to_artist_pick(raw)

    assert [a.name for a in pick.artists] == ["Snail Mail", "Slow Pulp"]
    assert pick.plan == "hazy"


def test_deduplicates_artists_case_insensitively() -> None:
    """Aynı sanatçı iki kez gelirse havuzda iki kez aranmasın: bedava çağrı israfı."""
    raw = {"artists": [{"name": "Slow Pulp"}, {"name": "slow pulp"}], "plan": ""}

    assert [a.name for a in to_artist_pick(raw).artists] == ["Slow Pulp"]


def test_drops_blank_and_malformed_entries() -> None:
    raw = {
        "artists": [{"name": ""}, {"name": "  "}, "hayir", {"yok": 1}, {"name": "Alvvays"}],
        "plan": "x",
    }

    assert [a.name for a in to_artist_pick(raw).artists] == ["Alvvays"]


def test_malformed_payload_yields_empty_pick() -> None:
    assert to_artist_pick({}).artists == []
    assert to_artist_pick({"artists": "hayir"}).artists == []
    assert to_artist_pick({"artists": [], "plan": None}).plan == ""


def test_strips_surrounding_whitespace() -> None:
    raw = {"artists": [{"name": "  Big Thief "}], "plan": "  yol  "}

    pick = to_artist_pick(raw)

    assert pick.artists[0].name == "Big Thief"
    assert pick.plan == "yol"
