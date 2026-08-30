"""Raporun deterministik omurgası (spec 2026-08-30 §3).

Saf katman: anlık görüntü + etiket sözlükleri girer, `ReportFacts` çıkar.
Buradaki testler raporun DOĞRULUK iddiasının tamamı — LLM katmanı süs, sayım
omurga.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.metadata.models import Tag, TagSource
from app.services.music.models import TimeRange
from app.services.report.facts import (
    FINGERPRINT_DEPTH,
    TAG_LIMIT,
    build_report_facts,
    normalize_tag,
    period_fingerprint,
)


def _artists(*names: str, genres: dict[str, list[str]] | None = None) -> Snapshot:
    """`top_artists/short_term` anlık görüntüsü; sanatçı adı ve türler metadata'da."""
    return Snapshot(
        snapshot_type=SnapshotType.top_artists,
        time_range=TimeRange.short_term,
        captured_at=datetime(2026, 8, 29, 12, 0, tzinfo=UTC),
        items=[
            SnapshotItem(
                rank=index,
                provider_artist_id=f"a-{name}",
                weight=1.0,
                item_metadata={
                    "name": name,
                    "image_url": f"https://i/{name}",
                    "genres": (genres or {}).get(name, []),
                },
            )
            for index, name in enumerate(names, start=1)
        ],
    )


def _tracks(*pairs: tuple[str, str]) -> Snapshot:
    return Snapshot(
        snapshot_type=SnapshotType.top_tracks,
        time_range=TimeRange.short_term,
        captured_at=datetime(2026, 8, 29, 12, 0, tzinfo=UTC),
        items=[
            SnapshotItem(
                rank=index,
                provider_track_id=f"t{index}",
                weight=1.0,
                item_metadata={"name": name, "artist_names": [artist]},
            )
            for index, (name, artist) in enumerate(pairs, start=1)
        ],
    )


def _tag(value: str) -> Tag:
    return Tag(value=value, weight=1.0, source=TagSource.llm)


def test_ayni_etiket_iki_kaynaktan_gelse_BIR_kez_sayiliyor() -> None:
    """Sanatçı birimi: Spotify da Wikidata da `shoegaze` diyorsa sanatçı 1 sayılır.

    Bu test olmadan iki kaynaklı sanatçılar sayımı şişirir ve tablodaki sayı
    "kaç sanatçı" değil "kaç kayıt" olurdu."""
    artists = _artists("Duster", genres={"Duster": ["shoegaze"]})
    facts = build_report_facts(
        artists,
        None,
        genres_by_id={"a-Duster": ["Shoegaze"]},
        tags_by_id={},
    )

    assert [(t.value, t.artist_count) for t in facts.genre_tags] == [("shoegaze", 1)]
    assert set(facts.genre_tags[0].sources) == {"spotify", "wikidata"}


def test_iki_sanatci_ayni_etiketi_tasiyorsa_iki_sayiliyor() -> None:
    artists = _artists(
        "Duster", "Bedhead", genres={"Duster": ["slowcore"], "Bedhead": ["slowcore"]}
    )
    facts = build_report_facts(artists, None, genres_by_id={}, tags_by_id={})

    assert facts.genre_tags[0].value == "slowcore"
    assert facts.genre_tags[0].artist_count == 2


def test_music_eki_atiliyor() -> None:
    """Wikidata'nın taksonomi gürültüsü kullanıcı diline ait değil."""
    assert normalize_tag("pop music") == "pop"
    assert normalize_tag("rock music") == "rock"
    assert normalize_tag("  Shoegaze ") == "shoegaze"
    # "music" TEK BAŞINA eki değil kendisidir; boş dizeye indirgenmemeli.
    assert normalize_tag("music") == "music"


def test_tur_ve_ruh_hali_AYRI_listeler() -> None:
    """`indie rock` ile `melancholic` aynı ölçekte yarışmamalı: farklı sorular."""
    artists = _artists("Duster", genres={"Duster": ["slowcore"]})
    facts = build_report_facts(
        artists, None, genres_by_id={}, tags_by_id={"a-Duster": [_tag("melancholic")]}
    )

    assert [t.value for t in facts.genre_tags] == ["slowcore"]
    assert [t.value for t in facts.mood_tags] == ["melancholic"]


def test_etiketler_sayiya_gore_sonra_alfabetik_siralaniyor() -> None:
    """Eşitlikte alfabetik: deterministik olmayan sıra aynı veriden iki farklı
    parmak izi çıkarırdı."""
    artists = _artists(
        "A",
        "B",
        "C",
        genres={"A": ["zeta", "alpha"], "B": ["zeta", "alpha"], "C": ["zeta"]},
    )
    facts = build_report_facts(artists, None, genres_by_id={}, tags_by_id={})

    assert [(t.value, t.artist_count) for t in facts.genre_tags] == [
        ("zeta", 3),
        ("alpha", 2),
    ]


def test_etiket_listesi_sekizde_kesiliyor() -> None:
    genres = {f"S{i}": [f"tur{i}"] for i in range(12)}
    artists = _artists(*genres.keys(), genres=genres)
    facts = build_report_facts(artists, None, genres_by_id={}, tags_by_id={})

    assert len(facts.genre_tags) == TAG_LIMIT


def test_ilk_bes_sanatci_ve_sarki() -> None:
    artists = _artists("A", "B", "C", "D", "E", "F")
    tracks = _tracks(
        ("s1", "A"), ("s2", "B"), ("s3", "C"), ("s4", "D"), ("s5", "E"), ("s6", "F")
    )
    facts = build_report_facts(artists, tracks, genres_by_id={}, tags_by_id={})

    assert [a.name for a in facts.top_artists] == ["A", "B", "C", "D", "E"]
    assert facts.top_artists[0].image_url == "https://i/A"
    assert [t.name for t in facts.top_tracks] == ["s1", "s2", "s3", "s4", "s5"]
    assert facts.top_tracks[0].artist_name == "A"


def test_anlik_goruntu_yoksa_bos_facts() -> None:
    """Çökmüyor: veri yokluğu ayrı bir bayrakla anlatılıyor (`ListeningReport`)."""
    facts = build_report_facts(None, None, genres_by_id={}, tags_by_id={})

    assert facts.top_artists == []
    assert facts.genre_tags == []


def test_parmak_izi_SIRAYA_degil_kumeye_bakiyor() -> None:
    """`short_term` sıralaması her gün oynuyor; sıraya bakan iz her gün yeniden
    üretim tetiklerdi — yani her gün bir LLM çağrısı."""
    once = _artists("A", "B", "C")
    sonra = _artists("C", "A", "B")

    assert period_fingerprint(once) == period_fingerprint(sonra)


def test_sanatci_degisince_iz_degisiyor() -> None:
    assert period_fingerprint(_artists("A", "B")) != period_fingerprint(_artists("A", "C"))


def test_iz_ilk_yirmiye_bakiyor() -> None:
    """Kuyruk gürültüsü izin dışında: 21. sıradaki değişim yeniden üretim
    tetiklememeli."""
    ilk = _artists(*[f"S{i}" for i in range(FINGERPRINT_DEPTH + 5)])
    kuyrugu_degisik = _artists(
        *[f"S{i}" for i in range(FINGERPRINT_DEPTH)],
        *[f"X{i}" for i in range(5)],
    )

    assert period_fingerprint(ilk) == period_fingerprint(kuyrugu_degisik)


def test_veri_yokken_iz_bos_dize() -> None:
    """Boş iz saklanan izle asla eşleşmemeli; `""` bunu açıkça söylüyor."""
    assert period_fingerprint(None) == ""


def test_ruh_hali_listesi_TUR_etiketlerini_almiyor() -> None:
    """`tags_json` yalnızca ruh hâli taşımıyor: Wikidata türlerinden eşlenmiş
    ontoloji etiketleri de orada (`indie_rock`, `art_rock`).

    Canlı ölçümde (2026-08-30) `indie_rock` "ruh hâli" başlığı altında 15 sanatçıyla
    üçüncü sırada çıktı — tür, ruh hâli olarak sunuluyordu. Ruh hâli listesi
    ontolojinin mood+energy boyutlarıyla sınırlı (`describable_tags`); o küme
    zaten "LLM'in betimleyebileceği şey" olarak tanımlı.
    """
    artists = _artists("Duster")
    facts = build_report_facts(
        artists,
        None,
        genres_by_id={},
        tags_by_id={"a-Duster": [_tag("melancholic"), _tag("indie_rock"), _tag("mellow")]},
    )

    assert [t.value for t in facts.mood_tags] == ["melancholic", "mellow"]


def test_tur_listesi_ontolojiyle_sinirli_DEGIL() -> None:
    """Tür tarafında süzgeç YOK: Spotify ve Wikidata'nın spesifik adları raporun
    istediği şey (`bedroom pop`), ontolojinin künt karşılığı değil."""
    artists = _artists("Duster", genres={"Duster": ["bedroom pop"]})
    facts = build_report_facts(artists, None, genres_by_id={}, tags_by_id={})

    assert [t.value for t in facts.genre_tags] == ["bedroom pop"]
