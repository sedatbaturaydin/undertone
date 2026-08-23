"""LLM playlist üretiminin saf katmanı: istem kurulumu ve yanıt doğrulama.

Ağ yok. Uydurmaya karşı koruma burada değil (LLM'in verdiği her parça Spotify'da
aranacak, bulunamayan düşecek) ama BİÇİM koruması burada.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.generation.llm_playlist import (
    OVER_REQUEST,
    build_messages,
    to_suggested_tracks,
)
from app.services.generation.taste_profile import build_taste_profile


def _profile():
    item = SnapshotItem(
        rank=1,
        provider_track_id="t1",
        weight=1.0,
        item_metadata={"name": "Tempest", "artist_names": ["Ethel Cain"]},
    )
    return build_taste_profile(
        [
            Snapshot(
                snapshot_type=SnapshotType.top_tracks,
                captured_at=datetime.now(UTC),
                items=[item],
            )
        ]
    )


def test_messages_carry_prompt_and_profile() -> None:
    messages = build_messages("umutlu sarkilar", _profile(), count=OVER_REQUEST)

    body = "\n".join(m["content"] for m in messages)
    assert "umutlu sarkilar" in body
    assert "Ethel Cain" in body
    assert str(OVER_REQUEST) in body


def test_parses_well_formed_response() -> None:
    raw = {"tracks": [{"title": "Tempest", "artist": "Ethel Cain"}]}

    tracks = to_suggested_tracks(raw)

    assert [(t.title, t.artist) for t in tracks] == [("Tempest", "Ethel Cain")]


def test_drops_entries_missing_a_field() -> None:
    """Eksik alanlı öğe atılır, tur çökmez: 29 sağlam parça 0 parçadan iyidir."""
    raw = {
        "tracks": [
            {"title": "Tempest"},
            {"artist": "Alex G"},
            {"title": "Bobby", "artist": "Alex G"},
        ]
    }

    assert [t.title for t in to_suggested_tracks(raw)] == ["Bobby"]


def test_deduplicates_case_insensitively() -> None:
    """LLM aynı parçayı iki kez verebiliyor; tekilleştirme 25'e saymadan ÖNCE."""
    raw = {
        "tracks": [
            {"title": "Tempest", "artist": "Ethel Cain"},
            {"title": "tempest", "artist": "ethel cain"},
        ]
    }

    assert len(to_suggested_tracks(raw)) == 1


def test_keeps_titles_containing_a_dash() -> None:
    """Kullanıcının kendi verisinde 'Brazil - Acoustic' gibi başlıklar var; bu yüzden
    çıktı yapılandırılmış JSON, ' - ' ile ayrılan string değil (spec §3.2)."""
    raw = {"tracks": [{"title": "Brazil - Acoustic", "artist": "Declan McKenna"}]}

    assert to_suggested_tracks(raw)[0].title == "Brazil - Acoustic"


def test_ignores_extra_fields() -> None:
    """Model şemada olmayan alan eklerse yok sayılır."""
    raw = {"tracks": [{"title": "Bobby", "artist": "Alex G", "reason": "uydurma"}]}

    assert to_suggested_tracks(raw)[0].artist == "Alex G"


def test_malformed_payload_yields_empty_list() -> None:
    assert to_suggested_tracks({}) == []
    assert to_suggested_tracks({"tracks": "hayir"}) == []


def _system() -> str:
    """Sistem istemi, küçük harfe indirilmiş: iddialar cümle başı büyük harfine
    takılmasın."""
    return str(build_messages("p", _profile(), count=OVER_REQUEST)[0]["content"]).casefold()


def test_system_prompt_states_history_is_context_not_a_repeat_list() -> None:
    """V2 spec §6 kural 1. Faz 0 turunda yedi promptun BEŞİ %100 tanıdık parça
    döndürdü: model profili kopyalanacak liste gibi okuyor."""
    system = _system()

    assert "bağlam" in system
    assert "kopyalanacak" in system


def test_system_prompt_prefers_discovery_by_default() -> None:
    """Faz 0 #3: kullanıcı 'çoğu yeni olsun' dediği hâlde %100 tanıdık geldi.
    Keşif varsayılan olmalı, kullanıcının istemesine bağlı değil."""
    system = _system()

    assert "keşif" in system
    assert "çapa" in system


def test_system_prompt_defines_reference_artist_as_anchor() -> None:
    """Faz 0 #1: 'Clairo sis temalı' isteğinde 25 parçanın 10'u Clairo'nun kendi
    şarkısıydı (V2 spec §13.1 Bulgu 2)."""
    system = _system()

    assert "estetik" in system
    assert "zorunda değil" in system


def test_system_prompt_warns_against_canonical_picks() -> None:
    """Faz 0 #6: keşif istendiğinde gelen liste tür kanonundan çıktı — popüler
    indie, crate digging değil (Bulgu 3)."""
    system = _system()

    assert "popülerlik" in system


def test_system_prompt_keeps_format_rules() -> None:
    """Yeni kurallar biçim kurallarını ezmemeli: parça sayısı, uydurma yasağı ve
    akış talebi istemde kalmalı."""
    system = _system()

    assert str(OVER_REQUEST) in system
    assert "uydurma" in system
    assert "json" in system
