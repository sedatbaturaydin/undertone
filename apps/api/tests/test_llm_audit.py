"""Pass 3: duruş denetimi (spec 2026-08-29 akşamı).

Saf katman — ağ yok. Buradaki testlerin çoğu DOĞRULAMA testi: denetim üçüncü bir
LLM çağrısı ve modelin döndürdüğü kimliklere körlemesine güvenmek, aynı parçanın
listeye iki kez girmesi ya da hiç seçilmemiş bir adayın "düşürülmesi" gibi
sessiz bozulmalar üretirdi.
"""

from __future__ import annotations

from app.services.generation.llm_audit import (
    audit_json_schema,
    build_audit_messages,
    to_audit_result,
)
from app.services.generation.llm_curator import CandidateRow


def _row(cid: str, title: str = "Sarki", artist: str = "A") -> CandidateRow:
    return CandidateRow(
        id=cid, title=title, artist=artist, album="Alb",
        known_track=False, known_artist=False,
    )


def _verdicts(*entries: tuple[str, str, str]) -> dict:
    """(`id`, `fit`, `replacement`) üçlülerinden ham yanıt."""
    return {
        "verdicts": [
            {"id": cid, "fit": fit, "replacement": rep} for cid, fit, rep in entries
        ]
    }


def test_schema_wants_a_verdict_per_track() -> None:
    """Şema artık YALNIZ düşenleri değil, her parça için bir yargı istiyor:
    modelin muhafazakâr davranmasını istemle yalvararak ("be sparing") elde
    etmeye çalışmak dört turda da tutmadı. Üçlü enum aynı işi şemada yapıyor."""
    schema = audit_json_schema()

    assert schema["strict"] is True
    assert set(schema["schema"]["properties"]) == {"verdicts"}
    item = schema["schema"]["properties"]["verdicts"]["items"]
    assert set(item["required"]) == {"id", "fit", "replacement"}
    assert item["properties"]["fit"]["enum"] == [
        "strong_fit",
        "acceptable",
        "breaks_stance",
    ]


def test_only_breaks_stance_is_dropped() -> None:
    """`acceptable` bilinçli olarak DOKUNULMAZ: ikili bir yargı modeli
    "mükemmel değilse değiştir"e itiyordu ve denetim yeniden kürasyona
    dönüşüyordu (ilk turda 25 parçanın 11'i)."""
    raw = _verdicts(
        ("c01", "strong_fit", ""),
        ("c02", "acceptable", ""),
        ("c03", "breaks_stance", "c09"),
    )

    result = to_audit_result(raw, selected={"c01", "c02", "c03"}, available={"c09"})

    assert [(d.drop, d.replacement) for d in result.drops] == [("c03", "c09")]


def test_replacement_on_a_passing_verdict_is_ignored() -> None:
    """Model "uyuyor" deyip yine de yedek yazarsa yedek YOK SAYILIYOR: yargı
    ile eylem çeliştiğinde yargı kazanır, aksi hâlde enum hiçbir şey kısıtlamaz."""
    raw = _verdicts(("c01", "strong_fit", "c09"))

    assert to_audit_result(raw, selected={"c01"}, available={"c09"}).drops == []


def test_verdict_counts_are_reported() -> None:
    """Üç sayaç metadata'ya gidiyor (girdi dokümanı §23): denetimin ne kadar iş
    yaptığı yalnızca `denetim_dusen` ile ölçülemiyordu — sıfır düşme "denetim
    hiç koşmadı" ile "her şey yerindeydi"yi ayırt etmiyor."""
    raw = _verdicts(
        ("c01", "strong_fit", ""),
        ("c02", "acceptable", ""),
        ("c03", "acceptable", ""),
        ("c04", "breaks_stance", ""),
    )

    result = to_audit_result(
        raw, selected={"c01", "c02", "c03", "c04"}, available=set()
    )

    assert (result.strong_fit, result.acceptable, result.breaks) == (1, 2, 1)


def test_unknown_fit_value_is_ignored() -> None:
    """Enum dışı bir değer bir yargı DEĞİL: parçayı düşürmek de saymak da
    yanlış olurdu."""
    raw = _verdicts(("c01", "harika", "c09"))

    result = to_audit_result(raw, selected={"c01"}, available={"c09"})

    assert result.drops == []
    assert (result.strong_fit, result.acceptable, result.breaks) == (0, 0, 0)


def test_secilmemis_aday_yargilanamaz() -> None:
    """Model seçimde olmayan bir kimliği yargılayamaz: o kimlik listede zaten yok
    ve kabul etmek sessiz bir hata olurdu."""
    raw = _verdicts(("c77", "breaks_stance", "c09"))

    assert to_audit_result(raw, selected={"c01"}, available={"c09"}).drops == []


def test_zaten_secili_olan_yedek_reddediliyor() -> None:
    """Aksi hâlde aynı parça listeye iki kez girerdi. Parça yine düşüyor ama
    yuvayı sunucunun deterministik dolgusu dolduruyor."""
    raw = _verdicts(("c01", "breaks_stance", "c02"))

    result = to_audit_result(raw, selected={"c01", "c02"}, available={"c09"})

    assert [(d.drop, d.replacement) for d in result.drops] == [("c01", "")]


def test_havuzda_olmayan_yedek_reddediliyor() -> None:
    raw = _verdicts(("c01", "breaks_stance", "uydurma"))

    result = to_audit_result(raw, selected={"c01"}, available={"c09"})

    assert [(d.drop, d.replacement) for d in result.drops] == [("c01", "")]


def test_ayni_yedek_iki_kez_kullanilamaz() -> None:
    raw = _verdicts(
        ("c01", "breaks_stance", "c09"), ("c02", "breaks_stance", "c09")
    )

    result = to_audit_result(raw, selected={"c01", "c02"}, available={"c09"})

    assert [(d.drop, d.replacement) for d in result.drops] == [("c01", "c09"), ("c02", "")]


def test_ayni_aday_iki_kez_yargilanamaz() -> None:
    raw = _verdicts(
        ("c01", "breaks_stance", "c09"), ("c01", "breaks_stance", "c10")
    )

    result = to_audit_result(raw, selected={"c01"}, available={"c09", "c10"})

    assert len(result.drops) == 1


def test_bos_yedek_gecerli() -> None:
    """"Uygun yedek yok" meşru bir cevap: parça atılıyor, yuvayı dolgu dolduruyor."""
    raw = _verdicts(("c01", "breaks_stance", ""))

    result = to_audit_result(raw, selected={"c01"}, available={"c09"})

    assert [(d.drop, d.replacement) for d in result.drops] == [("c01", "")]


def test_hicbir_sey_kirilmadiysa_dusme_yok() -> None:
    """Hiçbir şey duruşu bozmuyorsa boş `drops` BEKLENEN sonuç, hata değil."""
    raw = _verdicts(("c01", "strong_fit", ""))

    assert to_audit_result(raw, selected={"c01"}, available=set()).drops == []


def test_bozuk_yanit_turu_dusurmuyor() -> None:
    for raw in ({"verdicts": "hayir"}, {}, {"verdicts": [None, 5, {"yok": 1}]}):
        assert to_audit_result(raw, selected={"c01"}, available={"c09"}).drops == []


def test_denetim_istemi_uc_yargiyi_tanitiyor() -> None:
    system = str(build_audit_messages("p", "", [_row("c01")], [])[0]["content"])

    assert "strong_fit" in system
    assert "acceptable" in system
    assert "breaks_stance" in system


def test_denetim_istemi_her_parca_icin_yargi_istiyor() -> None:
    """"Tek tek geç" kuralının şemadaki karşılığı: her seçili parça için bir
    satır. Yalnız hataları listelemek modelin taramayı atlamasına izin veriyordu."""
    system = str(build_audit_messages("p", "", [_row("c01")], [])[0]["content"]).casefold()

    assert "every" in system or "each" in system



def test_denetim_istemi_alternatif_surumu_yasakliyor() -> None:
    """2026-08-29 ölçümü: denetim, küratörün doğru biçimde kaçındığı canlı/feat
    kayıtlarını geri getirdi ("Night Shift - Live", "The Alcott (feat. ...)").
    Kural küratör isteminde vardı, denetçininkinde YOKTU."""
    system = str(build_audit_messages("p", "", [_row("c01")], [_row("c02")])[0]["content"])

    assert "[alt version]" in system
    assert "do not reintroduce" in system.casefold()


def test_denetim_istemi_olculu_olmayi_soyluyor() -> None:
    """İlk turda 25 parçanın 11'i düşürüldü: bu denetim değil yeniden kürasyon."""
    system = str(build_audit_messages("p", "", [_row("c01")], [])[0]["content"])

    assert "sparing" in system.casefold()
