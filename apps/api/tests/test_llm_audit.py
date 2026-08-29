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


def test_schema_wants_id_and_replacement() -> None:
    schema = audit_json_schema()

    assert schema["strict"] is True
    item = schema["schema"]["properties"]["drops"]["items"]
    assert set(item["required"]) == {"id", "replacement"}


def test_secilenler_ve_yedekler_ayri_bolumlerde() -> None:
    """Tek liste hâlinde göndermek modelden "hangisi seçiliydi" bilgisini
    çıkarmasını isterdi; ayrı başlıklar bunu bedavaya yapıyor."""
    messages = build_audit_messages(
        "p", "yol", [_row("c01")], [_row("c02"), _row("c03")]
    )
    body = str(messages[1]["content"])

    assert "Selected tracks" in body
    assert "Alternatives" in body
    assert body.index("Selected tracks") < body.index("Alternatives")


def test_istek_denetim_metninde_geciyor() -> None:
    body = str(build_audit_messages("gece yürüyüşü", "", [_row("c01")], [])[1]["content"])

    assert "gece yürüyüşü" in body


def test_gecerli_dusme_ve_yedek_kabul_ediliyor() -> None:
    raw = {"drops": [{"id": "c01", "replacement": "c09"}]}

    result = to_audit_result(raw, selected={"c01", "c02"}, available={"c09"})

    assert [(d.drop, d.replacement) for d in result.drops] == [("c01", "c09")]


def test_secilmemis_aday_dusurulemez() -> None:
    """Model seçimde olmayan bir kimliği "düşüremez": o kimlik listede zaten yok
    ve kabul etmek sessiz bir hata olurdu."""
    raw = {"drops": [{"id": "c77", "replacement": "c09"}]}

    assert to_audit_result(raw, selected={"c01"}, available={"c09"}).drops == []


def test_zaten_secili_olan_yedek_reddediliyor() -> None:
    """Aksi hâlde aynı parça listeye iki kez girerdi. Parça yine düşüyor ama
    yuvayı sunucunun deterministik dolgusu dolduruyor."""
    raw = {"drops": [{"id": "c01", "replacement": "c02"}]}

    result = to_audit_result(raw, selected={"c01", "c02"}, available={"c09"})

    assert [(d.drop, d.replacement) for d in result.drops] == [("c01", "")]


def test_havuzda_olmayan_yedek_reddediliyor() -> None:
    raw = {"drops": [{"id": "c01", "replacement": "uydurma"}]}

    result = to_audit_result(raw, selected={"c01"}, available={"c09"})

    assert [(d.drop, d.replacement) for d in result.drops] == [("c01", "")]


def test_ayni_yedek_iki_kez_kullanilamaz() -> None:
    raw = {"drops": [{"id": "c01", "replacement": "c09"}, {"id": "c02", "replacement": "c09"}]}

    result = to_audit_result(raw, selected={"c01", "c02"}, available={"c09"})

    assert [(d.drop, d.replacement) for d in result.drops] == [("c01", "c09"), ("c02", "")]


def test_ayni_aday_iki_kez_dusurulemez() -> None:
    raw = {"drops": [{"id": "c01", "replacement": "c09"}, {"id": "c01", "replacement": "c10"}]}

    result = to_audit_result(raw, selected={"c01"}, available={"c09", "c10"})

    assert len(result.drops) == 1


def test_bos_yedek_gecerli() -> None:
    """"Uygun yedek yok" meşru bir cevap: parça atılıyor, yuvayı dolgu dolduruyor."""
    raw = {"drops": [{"id": "c01", "replacement": ""}]}

    result = to_audit_result(raw, selected={"c01"}, available={"c09"})

    assert [(d.drop, d.replacement) for d in result.drops] == [("c01", "")]


def test_bos_denetim_gecerli_cevap() -> None:
    """Hiçbir şey duruşu bozmuyorsa boş liste BEKLENEN sonuç, hata değil."""
    assert to_audit_result({"drops": []}, selected={"c01"}, available=set()).drops == []


def test_bozuk_yanit_turu_dusurmuyor() -> None:
    for raw in ({"drops": "hayir"}, {}, {"drops": [None, 5, {"yok": 1}]}):
        assert to_audit_result(raw, selected={"c01"}, available={"c09"}).drops == []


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
