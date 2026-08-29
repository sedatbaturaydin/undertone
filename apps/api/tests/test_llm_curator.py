"""Pass 2'nin saf katmanı: gerçek havuzdan seçim ve sıralama (V2 spec §9).

Bu adım halüsinasyona kapalı: model yalnızca aday kimliği seçebiliyor, havuzda
olmayan kimlik atılıyor.
"""

from __future__ import annotations

from app.services.generation.llm_artists import ArtistGuidance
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

    assert row.as_line() == "c01: Tempest — Ethel Cain · Bir Album [known]"


def test_candidate_line_marks_known_artist_alone() -> None:
    row = _row("c02", "Thoroughfare", "Ethel Cain", known_artist=True)

    assert "[known artist]" in row.as_line()


def test_candidate_line_without_album() -> None:
    row = _row("c03", "Bobby", "Alex G", album=None)

    assert row.as_line() == "c03: Bobby — Alex G"


def test_curator_prompt_forbids_new_tracks() -> None:
    system = str(build_curator_messages("p", "", [_row("c01", "a", "b")], count=25)[0]["content"])

    assert "ONLY from the candidates" in system
    assert "Do not add new tracks" in system


def test_history_is_not_resent() -> None:
    """Dinleme geçmişi ikinci çağrıda tekrar gönderilmiyor (spec §15): zaten pass 1'in
    sanatçı seçimine yansıdı, ~1.000 token bedelinde tekrar olurdu."""
    body = "\n".join(
        str(m["content"])
        for m in build_curator_messages("p", "", [_row("c01", "a", "b")], count=25)
    )

    assert "CORE ARTISTS" not in body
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


def _body(**kw) -> str:
    rows = kw.pop("rows", None) or [_row("c01", "At Home", "Slow Pulp")]
    kw.setdefault("count", 25)
    messages = build_curator_messages("sisli", kw.pop("plan", ""), rows, **kw)
    return " ".join(str(m["content"]) for m in messages)


def test_messages_carry_artist_seek_and_avoid() -> None:
    """Küratörün istemi duruşu bir SÜZGEÇ olarak kullanmasını istiyor ("uymayan
    sanatçıyı tamamen atla"). Neyi eleyeceğini söylemeden süzgeç uygulatmak,
    modelden bilmediği bir kararı istemek olurdu."""
    body = _body(
        artist_guidance={
            "Slow Pulp": ArtistGuidance(
                seek=["hazy", "restrained"], avoid=["anthemic", "bright"]
            )
        }
    )

    assert "Slow Pulp" in body
    assert "seek: hazy, restrained" in body
    assert "avoid: anthemic, bright" in body


def test_guidance_line_omits_empty_avoid() -> None:
    """`avoid` boş kalabilir ("bu sanatçının yanlış tarafı yok"); boş bir
    `avoid:` etiketi basmak token harcar ve modele anlamsız bir alan gösterir."""
    body = _body(
        artist_guidance={"Slow Pulp": ArtistGuidance(seek=["hazy"], avoid=[])}
    )

    assert "seek: hazy" in body
    assert "avoid:" not in body


def test_guidance_block_absent_when_no_guidance() -> None:
    assert "Artist guidance" not in _body()


def test_system_prompt_tells_curator_to_use_avoid() -> None:
    system = str(
        build_curator_messages("p", "", [_row("c01", "t", "a")], count=25)[0]["content"]
    ).casefold()

    assert "seek" in system
    assert "avoid" in system


def test_candidate_line_carries_release_year() -> None:
    """Yıl era-özgü isteklerde ("90'ların sonunda çıkmış gibi") modelin tahmin
    ettiği değil BİLDİĞİMİZ bir olgu. `ProviderTrack.release_date` zaten Spotify
    aramasından geliyordu ve hattın hiçbir yerinde kullanılmıyordu."""
    row = CandidateRow(
        id="c07",
        title="Modern Girl",
        artist="Sleater-Kinney",
        album="The Woods",
        known_track=False,
        known_artist=False,
        year="2005",
    )

    assert row.as_line() == (
        "c07: Modern Girl \u2014 Sleater-Kinney \u00b7 The Woods \u00b7 2005"
    )


def test_candidate_line_without_year_is_unchanged() -> None:
    """Yıl bilinmiyorsa satır eskisi gibi kalır: uydurulmuş bir yıl, olmayan
    yıldan kötü."""
    assert _row("c01", "Pristine", "Snail Mail").as_line().endswith("Bir Album")


def test_candidate_line_carries_year_without_album() -> None:
    row = CandidateRow(
        id="c03",
        title="Bobby",
        artist="Alex G",
        album=None,
        known_track=False,
        known_artist=False,
        year="2014",
    )

    assert row.as_line() == "c03: Bobby \u2014 Alex G \u00b7 2014"


def test_marks_come_after_year() -> None:
    """İşaretler satırın SONUNDA kalmalı: model onları tarayarak okuyor."""
    row = CandidateRow(
        id="c04",
        title="Tempest",
        artist="Ethel Cain",
        album="Preacher's Daughter",
        known_track=True,
        known_artist=False,
        year="2022",
    )

    assert row.as_line().endswith("2022 [known]")
