"""Yeniden üretme varyantlarının kolları (spec 2026-08-29 §3, §6).

Saf katman: LLM yok, ağ yok. Buradaki testlerin amacı varyantların GERÇEKTEN
farklı kollara bastığını göstermek — istem metnindeki bir cümle farkı değil.
"""

from __future__ import annotations

import pytest

from app.schemas.generation import PlaylistItem
from app.services.generation.llm_artists import MAX_FAMILIAR_ARTISTS
from app.services.generation.llm_pipeline_v2 import MAX_KNOWN_RATIO
from app.services.generation.steering import (
    DEFAULT,
    RetryVariant,
    excluded_song_keys,
    for_note,
    for_variant,
)


def test_varsayilanda_capa_siniri_YOK() -> None:
    """Normal üretimde profil sanatçısı sayısı sınırlanmıyor (2026-08-29 akşamı).

    Sayısal tavan yanlış bir teşhise dayanıyordu: şikâyet "hep bildiğim isimler
    çıkıyor" değil "liste prompta uymuyor"du. Kullanıcının dinlediği sanatçılar
    bazı istekler için tam doğru cevap; onları eleyen bir varsayılan isteğe
    uymayı zorlaştırıyor.
    """
    assert DEFAULT.familiar_artists is None
    assert DEFAULT.max_known_ratio == MAX_KNOWN_RATIO
    assert DEFAULT.directive == ""
    assert DEFAULT.excluded_songs == frozenset()


def test_motorun_capa_sabiti_hala_duruyor() -> None:
    """`MAX_FAMILIAR_ARTISTS` istem metninde artık kullanılmıyor ama kaldırılmadı;
    sayısal bir bütçe gerekirse başvurulacak referans o. Sıfıra düşerse burada
    görünsün."""
    assert MAX_FAMILIAR_ARTISTS > 0


def test_tanidik_varyanti_sinir_DEGIL_yonelim() -> None:
    """"Daha tanıdık" bir kısıtlama değil: işi yönlendirme cümlesi ve yükseltilmiş
    tanıdık parça tavanı yapıyor."""
    steering = for_variant(RetryVariant.familiar)
    assert steering.familiar_artists is None
    assert steering.max_known_ratio > DEFAULT.max_known_ratio


def test_kesif_varyanti_tek_deterministik_capa_kisiti() -> None:
    """Çapa sınırı yalnızca kullanıcı AÇIKÇA keşif istediğinde devreye giriyor."""
    steering = for_variant(RetryVariant.discovery)
    assert steering.familiar_artists == 0
    assert steering.max_known_ratio < DEFAULT.max_known_ratio


def test_kesif_varyanti_tanidik_sanatciyi_tamamen_kapatiyor() -> None:
    """"Hiç duymadıkların" iddiası, çapa sanatçı sayısı sıfır demek."""
    assert for_variant(RetryVariant.discovery).familiar_artists == 0


@pytest.mark.parametrize("variant", [RetryVariant.energetic, RetryVariant.darker])
def test_ruh_hali_varyantlari_tanidiklik_kollarina_DOKUNMUYOR(variant: RetryVariant) -> None:
    """Spec §3.2: bu eksenin deterministik kolu YOK, olduğu iddia edilmiyor.

    Enerji/karanlık için ölçüm verisi yok (Spotify audio features kapalı), yani
    tanıdıklık kollarını oynatmak varyantı "çalışıyor" göstermenin sahte yolu
    olurdu — kullanıcı daha enerjik değil, sadece daha tanıdık bir liste alırdı.
    """
    steering = for_variant(variant)
    assert steering.familiar_artists is DEFAULT.familiar_artists
    assert steering.max_known_ratio == DEFAULT.max_known_ratio


@pytest.mark.parametrize("variant", list(RetryVariant))
def test_her_varyant_bir_yonlendirme_cumlesi_tasiyor(variant: RetryVariant) -> None:
    assert for_variant(variant).directive.strip()


@pytest.mark.parametrize("variant", list(RetryVariant))
def test_yonlendirmeler_birbirinden_farkli(variant: RetryVariant) -> None:
    directives = {v: for_variant(v).directive for v in RetryVariant}
    assert len(set(directives.values())) == len(RetryVariant)


def test_dislanan_sarki_anahtarlari_surum_ekini_yok_sayiyor() -> None:
    """"Night Shift" düşürüldüyse "Night Shift - Live" geri gelmemeli (spec §3.3)."""
    items = [
        PlaylistItem(position=1, track_name="Night Shift", artist_name="Lucy Dacus"),
    ]
    keys = excluded_song_keys(items)
    from app.services.catalog.matching import name_key

    assert name_key("Lucy Dacus", "Night Shift - Live") in keys
    assert name_key("Lucy Dacus", "Night Shift (Acoustic)") in keys
    assert name_key("Lucy Dacus", "Baska Sarki") not in keys


def test_dislanan_anahtarlar_bos_listede_bos_kume() -> None:
    assert excluded_song_keys([]) == frozenset()


def test_with_excluded_yeni_nesne_donduruyor() -> None:
    """`Steering` donuk: yönlendirme paylaşılan bir nesne, mutasyon sızmamalı."""
    base = for_variant(RetryVariant.darker)
    with_songs = base.with_excluded(frozenset({"name:a|b"}))
    assert base.excluded_songs == frozenset()
    assert with_songs.excluded_songs == frozenset({"name:a|b"})
    assert with_songs.directive == base.directive


def test_serbest_not_yonlendirmeye_giriyor() -> None:
    """Kullanıcının cümlesi modele AYNEN gidiyor: yeniden yazmak ("daha az
    gitar" -> "less guitar-driven") anlamı kaydırma riski taşır ve model Türkçe
    girdiyi zaten anlıyor (pass 1 isteminin gerekçesiyle aynı)."""
    steering = for_note("daha az gitar olsun")

    assert "daha az gitar olsun" in steering.directive


def test_serbest_not_tanidiklik_kollarina_dokunmuyor() -> None:
    """Ruh hâli ekseniyle aynı ilke (`steering.py` modül notu): serbest notun
    ölçülebilir bir karşılığı yok, yalnızca istem yönlendirmesi. Tanıdıklık
    kollarını oynatmak, kullanıcıya "daha az gitar" deyip aslında "daha tanıdık"
    bir liste vermek olurdu."""
    steering = for_note("daha az gitar olsun")

    assert steering.familiar_artists == DEFAULT.familiar_artists
    assert steering.max_known_ratio == DEFAULT.max_known_ratio


def test_serbest_not_kirpiliyor() -> None:
    assert "  boşluklu  " not in for_note("  boşluklu  ").directive
    assert "boşluklu" in for_note("  boşluklu  ").directive
