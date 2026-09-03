"""Raporun LLM katmanı (spec 2026-08-30 §4).

Test edilen şey ifadelerin GÜZELLİĞİ değil (o hakem göz), dayanağın
doğrulanması: modelin uydurduğu bir etikete yaslanan ifade rapora giremez.
Motorun en pahalı dersi buydu — model doğrulanamayan bir şey söylediğinde kimse
fark etmiyor.
"""

from __future__ import annotations

from app.schemas.report import ReportFacts, ReportTag
from app.services.report.phrases import (
    allowed_basis,
    build_report_messages,
    report_json_schema,
    to_phrases,
)


def _facts() -> ReportFacts:
    return ReportFacts(
        genre_tags=[ReportTag(value="slowcore", artist_count=5, sources=["spotify"])],
        mood_tags=[ReportTag(value="melancholic", artist_count=11, sources=["llm"])],
    )


def test_dayanagi_gecerli_ifade_duruyor() -> None:
    phrases = to_phrases(
        {"phrases": [{"text": "twin peaks", "basis": ["slowcore", "melancholic"]}]},
        allowed=allowed_basis(_facts()),
    )

    assert [p.text for p in phrases] == ["twin peaks"]


def test_UYDURULMUS_dayanak_tasiyan_ifade_ATILIYOR() -> None:
    """Tur düşmüyor, o ifade düşüyor: sayılmış kısım tek başına ayakta."""
    phrases = to_phrases(
        {
            "phrases": [
                {"text": "alone walk", "basis": ["slowcore"]},
                {"text": "stadium rock", "basis": ["arena anthems"]},
            ]
        },
        allowed=allowed_basis(_facts()),
    )

    assert [p.text for p in phrases] == ["alone walk"]


def test_dayanaklardan_BIRI_uydurulmussa_bile_atiliyor() -> None:
    """ "Çoğu doğruysa geçer" kuralı, uydurmayı doğruların arasına saklamayı
    ödüllendirirdi."""
    phrases = to_phrases(
        {"phrases": [{"text": "x", "basis": ["slowcore", "arena anthems"]}]},
        allowed=allowed_basis(_facts()),
    )

    assert phrases == []


def test_dayanagi_bos_ifade_atiliyor() -> None:
    """Dayanaksız ifade tam olarak engellenmek istenen şey: havada iddia."""
    phrases = to_phrases(
        {"phrases": [{"text": "her sey", "basis": []}]}, allowed=allowed_basis(_facts())
    )

    assert phrases == []


def test_bozuk_yanit_tur_dusurmuyor() -> None:
    for raw in ({}, {"phrases": "hayir"}, [], None, {"phrases": [{"text": ""}]}):
        assert to_phrases(raw, allowed=allowed_basis(_facts())) == []


def test_istem_yalnizca_SAYILMIS_olgulari_tasiyor() -> None:
    """Ham dinleme geçmişi, kullanıcı kimliği ve sayılmamış hiçbir alan gitmiyor."""
    messages = build_report_messages(_facts())
    birlesik = "\n".join(m["content"] for m in messages)

    assert "slowcore" in birlesik
    assert "melancholic" in birlesik
    assert "user_id" not in birlesik


def test_sema_basisi_ZORUNLU_kiliyor() -> None:
    """Opsiyonel olsaydı model onu atlayarak doğrulamadan kaçabilirdi ve dayanak
    kuralı yalnızca bir temenni olurdu."""
    schema = report_json_schema()
    item = schema["schema"]["properties"]["phrases"]["items"]

    assert set(item["required"]) == {"text", "basis"}
    assert schema["strict"] is True


def _facts_iki_kelimeli_tur() -> ReportFacts:
    return ReportFacts(
        genre_tags=[ReportTag(value="dream_pop", artist_count=6, sources=["spotify"])],
        mood_tags=[ReportTag(value="melancholic", artist_count=11, sources=["llm"])],
    )


def test_TUR_ADINI_geri_soyleyen_ifade_ATILIYOR() -> None:
    """Ölçülen kusur (2026-08-30): ikinci tur `slowcore nights` yazdı. İstem bunu
    açıkça yasaklıyor ama `basis` doğrulaması göremiyor — dayanak DOĞRU, kusur
    ifadenin kendisinde. Yasak deterministik olarak zorlanıyor."""
    phrases = to_phrases(
        {"phrases": [{"text": "slowcore nights", "basis": ["slowcore"]}]},
        allowed=allowed_basis(_facts()),
    )

    assert phrases == []


def test_iki_kelimeli_tur_adini_geri_soyleyen_ifade_ATILIYOR() -> None:
    """`dream pop drift`: etiket `dream_pop`, ifadede alt çizgi yok."""
    phrases = to_phrases(
        {"phrases": [{"text": "dream pop drift", "basis": ["dream_pop"]}]},
        allowed=allowed_basis(_facts_iki_kelimeli_tur()),
    )

    assert phrases == []


def test_ruh_hali_etiketini_geri_soyleyen_ifade_ATILIYOR() -> None:
    """Aynı kusurun ruh hâli tarafı: etiketi tekrarlamak dönemi ADLANDIRMAK değil."""
    phrases = to_phrases(
        {"phrases": [{"text": "melancholic hours", "basis": ["melancholic"]}]},
        allowed=allowed_basis(_facts()),
    )

    assert phrases == []


def test_etiketle_ORTAK_KELIMESI_olan_ifade_DURUYOR() -> None:
    """Süzgeç etiketin TAMAMINI arıyor, tek kelimesini değil: `dream_pop`
    yüzünden `dream logic` atılırsa istenen ifadelerin yarısı da gider."""
    phrases = to_phrases(
        {"phrases": [{"text": "dream logic", "basis": ["dream_pop"]}]},
        allowed=allowed_basis(_facts_iki_kelimeli_tur()),
    )

    assert [p.text for p in phrases] == ["dream logic"]


def test_etiketi_ICEREN_daha_uzun_kelime_ifadeyi_DUSURMUYOR() -> None:
    """Kelime sınırı: `slowcore` etiketi `slowcorean` gibi bir kelimeyi yakalamamalı."""
    phrases = to_phrases(
        {"phrases": [{"text": "slowcoreans walk", "basis": ["slowcore"]}]},
        allowed=allowed_basis(_facts()),
    )

    assert [p.text for p in phrases] == ["slowcoreans walk"]
