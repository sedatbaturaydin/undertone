"""Pass 0: isteğin tanıdıklık talebini okuyan katman.

Saf: ağ yok, LLM yok. Burada test edilen şey sınıflandırmanın DOĞRULUĞU değil
(o modelin işi, ölçümle bakılır) — modelin cevabının motor koluna nasıl
çevrildiği. Kusurun kendisi buradaydı: 2026-08-29 ölçümünde "hiç bilmediğim
şeyler keşfetmek istiyorum" isteği varsayılan çapa tavanıyla koştu, çünkü
istek metniyle `Steering` arasında hiçbir yol yoktu.
"""

from __future__ import annotations

import pytest

from app.services.generation.llm_familiarity import (
    FamiliarityRead,
    build_familiarity_messages,
    familiarity_json_schema,
    to_familiarity_read,
)
from app.services.generation.steering import DEFAULT, for_familiarity


def test_model_yanitindaki_okuma_enuma_ceriliyor() -> None:
    assert to_familiarity_read({"familiarity": "discovery"}) is FamiliarityRead.discovery
    assert to_familiarity_read({"familiarity": "familiar"}) is FamiliarityRead.familiar
    assert to_familiarity_read({"familiarity": "default"}) is FamiliarityRead.default


@pytest.mark.parametrize(
    "raw",
    [
        {},
        {"familiarity": ""},
        {"familiarity": "keşif"},
        {"familiarity": None},
        {"baska": "discovery"},
        [],
        "discovery",
    ],
)
def test_okunamayan_yanit_VARSAYILANA_dusuyor(raw: object) -> None:
    """Bozuk cevap motoru oynatmaz.

    Yön belirsizken kol basmak, kullanıcının istemediği bir listeyi ona
    "istediğin buydu" diye vermek olurdu. Bilinmeyen = dokunma.
    """
    assert to_familiarity_read(raw) is FamiliarityRead.default


def test_istem_profili_GORMUYOR() -> None:
    """Sınıflandırma isteği yargılıyor, kullanıcıyı değil.

    Profil bloğu isteme girseydi model "bu kullanıcı zaten çok dinliyor"
    gibi bir muhakemeye kayardı; oysa cevaplanan soru tek: bu CÜMLE keşif mi
    istiyor. Profili dışarıda tutmak istemi de ucuz tutuyor (pass 0'ın maliyet
    gerekçesi).
    """
    messages = build_familiarity_messages("hiç bilmediğim şeyler keşfetmek istiyorum")
    birlesik = "\n".join(m["content"] for m in messages)
    assert "hiç bilmediğim şeyler keşfetmek istiyorum" in birlesik
    assert "PROFILE" not in birlesik.upper()


def test_sema_uc_degeri_kilitliyor() -> None:
    """`strict` şema + enum: model dördüncü bir hâl uyduramıyor."""
    schema = familiarity_json_schema()
    assert schema["strict"] is True
    alan = schema["schema"]["properties"]["familiarity"]
    assert set(alan["enum"]) == {f.value for f in FamiliarityRead}


def test_varsayilan_okuma_motora_DOKUNMUYOR() -> None:
    """İsteğin tanıdıklık talebi yoksa bugünkü davranış birebir korunuyor."""
    assert for_familiarity(FamiliarityRead.default) == DEFAULT


def test_kesif_okumasi_capayi_kapatip_tavani_indiriyor() -> None:
    """Kusurun kapandığı yer: istek keşif diyorsa deterministik kollar basıyor."""
    steering = for_familiarity(FamiliarityRead.discovery)
    assert steering.familiar_artists == 0
    assert steering.max_known_ratio < DEFAULT.max_known_ratio


def test_tanidik_okumasi_tanidik_tavanini_yukseltiyor() -> None:
    steering = for_familiarity(FamiliarityRead.familiar)
    assert steering.max_known_ratio > DEFAULT.max_known_ratio
    assert steering.familiar_artists is None


@pytest.mark.parametrize("read", [FamiliarityRead.familiar, FamiliarityRead.discovery])
def test_ilk_uretim_kollari_YENIDEN_URETME_cumlesi_tasimiyor(
    read: FamiliarityRead,
) -> None:
    """İlk üretimde ortada "az önce aldığın liste" YOK.

    `for_variant`ın yönlendirme cümleleri ("a reinterpretation of the list the
    user just received") ilk üretimde modele yanlış bir bağlam verirdi. Kollar
    aynı, cümle değil.
    """
    steering = for_familiarity(read)
    assert "just received" not in steering.directive
    # Ama cümle BOŞ da değil: sayılar pass 2 ve pass 3'e ulaşmıyor, onların
    # gördüğü tek yönlendirme bu. Yalnızca tavanı oynatmak, kota merdiveni
    # tarafından zaten dolmayan bir alanı genişletmek olurdu.
    assert steering.directive


def test_KARMA_okuma_kismi_capa_birakiyor() -> None:
    """Pass 0'ın canlı ölçümünde bulunan sınır (2026-08-30): eksen üç değerliydi
    ama istekler değil. "Son zamanlarda dinlediklerime yakın ama çoğu yeni olsun"
    `discovery` okunuyordu ve o kol profil sanatçılarını TAMAMEN kapatıyor —
    isteğin "yakın" yarısı düşüyordu. Karma kol iki ucun arasında duruyor."""
    steering = for_familiarity(FamiliarityRead.mixed)

    assert steering.familiar_artists == 2
    kesif = for_familiarity(FamiliarityRead.discovery)
    assert kesif.max_known_ratio < steering.max_known_ratio < DEFAULT.max_known_ratio


def test_karma_kol_capayi_kapatmiyor_ama_sinirsiz_da_birakmiyor() -> None:
    """Kolun tek işi bu: `discovery` 0 çapa veriyor, `default` sınırsız."""
    steering = for_familiarity(FamiliarityRead.mixed)

    assert for_familiarity(FamiliarityRead.discovery).familiar_artists == 0
    assert DEFAULT.familiar_artists is None
    assert steering.familiar_artists not in (0, None)


def test_karma_okuma_ayristiriliyor() -> None:
    assert to_familiarity_read({"familiarity": "mixed"}) is FamiliarityRead.mixed


def test_HER_okumanin_bir_motor_kolu_var() -> None:
    """Enum'a değer eklenip kol eklenmemesi `KeyError` ile üretimi düşürürdü."""
    for read in FamiliarityRead:
        assert for_familiarity(read) is not None
