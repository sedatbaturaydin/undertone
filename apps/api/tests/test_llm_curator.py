"""Pass 2'nin saf katmanı: gerçek havuzdan seçim ve sıralama (V2 spec §9).

Bu adım halüsinasyona kapalı: model yalnızca aday kimliği seçebiliyor, havuzda
olmayan kimlik atılıyor.
"""

from __future__ import annotations

from app.services.generation.llm_curator import (
    CandidateRow,
    build_curator_messages,
    curator_json_schema,
    to_selection,
)


def _row(cid: str, title: str, artist: str, **kw) -> CandidateRow:
    return CandidateRow(
        id=cid,
        title=title,
        artist=artist,
        album=kw.get("album", "Bir Album"),
        known_track=kw.get("known_track", False),
        known_artist=kw.get("known_artist", False),
    )


def test_messages_carry_prompt_plan_and_candidates() -> None:
    rows = [_row("c01", "Pristine", "Snail Mail"), _row("c02", "At Home", "Slow Pulp")]

    messages = build_curator_messages("sisli", "hazy indie", rows, count=25)
    body = "\n".join(str(m["content"]) for m in messages)

    assert "sisli" in body
    assert "hazy indie" in body
    assert "c01: Pristine — Snail Mail" in body
    assert "c02" in body
    assert "25" in body


def test_candidate_line_marks_known_track_over_known_artist() -> None:
    """İki işaret birlikte anlamsız: tanıdık parça zaten tanıdık sanatçıdan.
    Daha güçlü sinyal gösteriliyor, satır kısa kalıyor."""
    row = _row("c01", "Tempest", "Ethel Cain", known_track=True, known_artist=True)

    assert row.as_line() == "c01: Tempest — Ethel Cain · Bir Album [tanıdık]"


def test_candidate_line_marks_known_artist_alone() -> None:
    row = _row("c02", "Thoroughfare", "Ethel Cain", known_artist=True)

    assert "[tanıdık sanatçı]" in row.as_line()


def test_candidate_line_without_album() -> None:
    row = _row("c03", "Bobby", "Alex G", album=None)

    assert row.as_line() == "c03: Bobby — Alex G"


def test_curator_prompt_forbids_new_tracks() -> None:
    system = str(build_curator_messages("p", "", [_row("c01", "a", "b")], count=25)[0]["content"])

    assert "YALNIZCA" in system
    assert "uyduramaz" in system or "Yeni parça ekleme" in system


def test_history_is_not_resent() -> None:
    """Dinleme geçmişi ikinci çağrıda tekrar gönderilmiyor (spec §15): zaten pass 1'in
    sanatçı seçimine yansıdı, ~1.000 token bedelinde tekrar olurdu."""
    body = "\n".join(
        str(m["content"])
        for m in build_curator_messages("p", "", [_row("c01", "a", "b")], count=25)
    )

    assert "ÇEKİRDEK" not in body
    assert "SON DİNLEDİĞİ" not in body


def test_schema_asks_for_id_list_only() -> None:
    schema = curator_json_schema()

    assert schema["strict"] is True
    assert set(schema["schema"]["properties"]) == {"selected"}
    assert schema["schema"]["properties"]["selected"]["items"]["type"] == "string"


def test_selection_keeps_curator_order() -> None:
    """Küratörün ürettiği değer yalnızca seçim değil, SIRALAMA: akış onun işi."""
    raw = {"selected": ["c03", "c01", "c02"]}

    assert to_selection(raw, allowed={"c01", "c02", "c03"}) == ["c03", "c01", "c02"]


def test_unknown_ids_are_dropped() -> None:
    """Havuzda olmayan kimlik atılır — halüsinasyon buradan giremez."""
    raw = {"selected": ["c01", "c99", "uydurma"]}

    assert to_selection(raw, allowed={"c01"}) == ["c01"]


def test_duplicate_ids_collapse() -> None:
    raw = {"selected": ["c01", "c01", "c02"]}

    assert to_selection(raw, allowed={"c01", "c02"}) == ["c01", "c02"]


def test_whitespace_is_tolerated() -> None:
    raw = {"selected": [" c01 "]}

    assert to_selection(raw, allowed={"c01"}) == ["c01"]


def test_malformed_payload_yields_empty_selection() -> None:
    assert to_selection({}, allowed={"c01"}) == []
    assert to_selection({"selected": "hayir"}, allowed={"c01"}) == []
    assert to_selection({"selected": [1, None, {}]}, allowed={"c01"}) == []
