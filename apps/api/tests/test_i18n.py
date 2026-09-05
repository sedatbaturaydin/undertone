"""Çeviri katmanının koruması (spec: 2026-09-05-yerellestirme §7).

Bu dosyanın işi mobil taraftaki `en: typeof tr` güvencesinin Python karşılığını
kurmak: sözlükler eksik ya da tutarsız olamaz. Python'da bunu tip sistemi
vermiyor (bir `dict[Msg, str]` eksik anahtarla da geçerli), o yüzden test veriyor.
"""

from __future__ import annotations

import string

import pytest
from fastapi.testclient import TestClient

from app.core.i18n import CATALOG, DEFAULT_LOCALE, SUPPORTED, Msg, parse_accept_language, translate


def _fields(template: str) -> set[str]:
    """Şablondaki `{alan}` adları."""
    return {name for _, name, _, _ in string.Formatter().parse(template) if name}


@pytest.mark.parametrize("locale", SUPPORTED)
def test_her_dil_butun_anahtarlari_tasiyor(locale: str) -> None:
    missing = [msg.name for msg in Msg if msg not in CATALOG[locale]]  # type: ignore[index]
    assert not missing, f"{locale} sözlüğünde eksik: {missing}"


def test_hicbir_dilde_fazla_anahtar_yok() -> None:
    """Silinen bir `Msg` üyesinin sözlükte kalması ölü çeviri demek."""
    known = set(Msg)
    for locale in SUPPORTED:
        extra = [str(key) for key in CATALOG[locale] if key not in known]
        assert not extra, f"{locale} sözlüğünde fazla: {extra}"


def test_biçimlendirme_alanlari_diller_arasinda_ayni() -> None:
    """`{prompt}` bir dilde varsa ötekinde de olmalı.

    Ayrışırsa `translate()` ya `KeyError` fırlatır ya da alanı sessizce yazmaz;
    ikincisi daha kötü çünkü kullanıcı yarım bir cümle görür.
    """
    for msg in Msg:
        fields = {locale: _fields(CATALOG[locale][msg]) for locale in SUPPORTED}  # type: ignore[index]
        assert len(set(map(frozenset, fields.values()))) == 1, f"{msg.name}: {fields}"


def test_ceviri_parametreyi_yerlestiriyor() -> None:
    tr = translate("tr", Msg.SPOTIFY_PLAYLIST_DESCRIPTION, prompt="gece yürüyüşü")
    en = translate("en", Msg.SPOTIFY_PLAYLIST_DESCRIPTION, prompt="a night walk")
    assert "gece yürüyüşü" in tr
    assert "a night walk" in en
    # İki dil GERÇEKTEN farklı: aynı metni iki kez yazmak sessiz bir kopya olurdu.
    assert tr != en


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, DEFAULT_LOCALE),
        ("", DEFAULT_LOCALE),
        ("tr", "tr"),
        ("en", "en"),
        ("EN", "en"),
        # Tarayıcının gönderdiği tam liste; web modunda gerçek girdi.
        ("en-US,en;q=0.9,tr;q=0.8", "en"),
        ("tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7", "tr"),
        # Ağırlık sırayı EZİYOR: başlıktaki ilk etiket değil, en yüksek q kazanır.
        ("de;q=0.9,en;q=0.5,tr;q=1.0", "tr"),
        # Desteklenmeyen diller: varsayılana düşer.
        ("de,fr;q=0.8", DEFAULT_LOCALE),
        # `q=0` açık reddetme; atlanıyor ve sıradaki desteklenen dil seçiliyor.
        ("tr;q=0,en;q=0.5", "en"),
        # Joker: sunucu seçsin demek.
        ("*", DEFAULT_LOCALE),
        # Bozuk q: etiket atılmıyor, ağırlıksız kabul ediliyor.
        ("en;q=abc", "en"),
        # Boşluklar ve boş parçalar.
        (" en-GB , tr ; q=0.3 ", "en"),
    ],
)
def test_accept_language_ayristirma(header: str | None, expected: str) -> None:
    assert parse_accept_language(header) == expected


def test_eksik_ceviri_turkceye_dusuyor(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sözlük boşluğu 500 değil, yanlış dilde bir cümle üretmeli.

    Boşluğun kendisi yukarıdaki testlerle kapalı; bu test o testlerin
    kapatmadığı ANI kontrol ediyor: bir anahtar bir dilden düşerse istek yine
    yanıt dönüyor.
    """
    patched = dict(CATALOG["en"])
    del patched[Msg.PLAYLIST_NOT_FOUND]
    monkeypatch.setitem(CATALOG, "en", patched)

    assert translate("en", Msg.PLAYLIST_NOT_FOUND) == translate("tr", Msg.PLAYLIST_NOT_FOUND)


# --- Uçtan uca: `Accept-Language` gerçekten yanıtı değiştiriyor mu ---------------


def test_hata_detayi_basliga_gore_ceviriliyor(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    """503 gövdesi isteğin dilinde geliyor.

    Bu uç yapılandırma yokken 503 dönüyor ve testlerde Spotify anahtarı yok,
    yani ek bir kurulum gerekmiyor: hata yolunun dili ölçülüyor.
    """
    tr = client.get("/api/v1/integrations/spotify/connect", headers=auth_headers)
    en = client.get(
        "/api/v1/integrations/spotify/connect",
        headers={**auth_headers, "Accept-Language": "en-US,en;q=0.9"},
    )

    assert tr.status_code == en.status_code == 503
    assert "yapılandırılmamış" in tr.json()["detail"]
    assert en.json()["detail"] == "The Spotify integration is not configured"


def test_baslik_yoksa_turkce_donuyor(client: TestClient, auth_headers: dict[str, str]) -> None:
    """Başlıksız istemci (eski mobil sürüm, curl) Türkçe alıyor: kırılma yok."""
    resp = client.get("/api/v1/integrations/spotify/connect", headers=auth_headers)

    assert resp.status_code == 503
    assert resp.json()["detail"] == translate("tr", Msg.SPOTIFY_NOT_CONFIGURED)


def test_desteklenmeyen_dil_turkceye_dusuyor(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    resp = client.get(
        "/api/v1/integrations/spotify/connect",
        headers={**auth_headers, "Accept-Language": "de-DE,de;q=0.9"},
    )

    assert resp.json()["detail"] == translate("tr", Msg.SPOTIFY_NOT_CONFIGURED)
