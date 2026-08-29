"""`POST /generations/{id}/retry` — yeniden üretme seçenekleri (spec 2026-08-29).

Sahteler `test_generations.py`'den geliyor: yeniden üretim düz üretimle AYNI
gövdeyi koşuyor (`_run_generation`), yani ayrı bir sahte takımı kurmak iki ucun
aynı yoldan geçtiği iddiasını test seviyesinde bozardı.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import (
    get_artist_picker,
    get_playlist_curator,
    get_settings,
)
from app.api.v1 import generations as generations_module
from app.main import app
from app.services.generation.steering import DEFAULT, RetryVariant, for_variant
from app.services.music.models import ProviderTrack
from tests.test_generations import (
    _engine_settings,
    _StubCurator,
    _StubPicker,
)


class _RichCatalog:
    """Havuzu birden çok sanatçı ve parçayla dolduruyor.

    `test_generations._SearchingCatalog` tek parça döndürüyor; tekrar süzgeci
    onunla test edilemez — süzgeç havuzu boşaltıp her turda gevşer ve test kolu
    değil gevşemeyi ölçerdi.
    """

    # Altı sanatçı x altı parça = 36'lık havuz. Bilerek bol: 10'luk bir kaynak
    # liste dışlandığında geriye hedefi karşılayacak kadar taze parça KALMALI,
    # yoksa süzgeç (doğru biçimde) gevşer ve test garantiyi değil gevşemeyi ölçer.
    ARTISTS = ("Slow Pulp", "Hovvdy", "Wednesday", "Duster", "Grouper", "Alvvays")

    async def search_tracks(self, query, limit: int, *, offset: int = 0):
        artist = query.artist_name
        if artist not in self.ARTISTS:
            return []
        return [
            ProviderTrack(
                provider_id=f"{artist[:2].lower()}-{i}",
                name=f"{artist} sarki {i}",
                artist_names=[artist],
                artist_provider_ids=[f"a-{artist}"],
                album_name=f"{artist} albüm {i}",
                album_type="album",
                duration_ms=210_000,
            )
            for i in range(6)
        ]

    async def get_tracks(self, provider_ids: list[str]) -> dict[str, ProviderTrack]:
        raise AssertionError("V2 yolunda get_tracks çağrılmamalıydı")


def _v2_ready(monkeypatch: pytest.MonkeyPatch) -> tuple[_StubPicker, _StubCurator]:
    monkeypatch.setitem(
        app.dependency_overrides, get_settings, lambda: _engine_settings("llm_v2")
    )
    picker = _StubPicker(list(_RichCatalog.ARTISTS))
    curator = _StubCurator(["c01", "c02", "c03"])
    monkeypatch.setitem(app.dependency_overrides, get_artist_picker, lambda: picker)
    monkeypatch.setitem(app.dependency_overrides, get_playlist_curator, lambda: curator)
    monkeypatch.setattr(
        generations_module,
        "SpotifyCatalogProvider",
        lambda access_token, **kw: _RichCatalog(),
    )
    return picker, curator


def _create(
    client: TestClient,
    auth_headers: dict[str, str],
    prompt: str = "sisli bir sey",
    **extra: object,
) -> dict:
    response = client.post(
        "/api/v1/generations", headers=auth_headers, json={"prompt": prompt, **extra}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _retry(
    client: TestClient, auth_headers: dict[str, str], generation_id: str, variant: str
):
    return client.post(
        f"/api/v1/generations/{generation_id}/retry",
        headers=auth_headers,
        json={"variant": variant},
    )


def test_yeniden_uretme_kaynagin_promptunu_kullaniyor(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """İstemci prompt GÖNDERMİYOR: kaynaktan okunuyor (spec §4).

    Gönderebilseydi bu "yeniden üretme" değil, kaynağa iliştirilmiş gizli bir yeni
    üretim olurdu ve "yeniden üretme oranı" metriği anlamını yitirirdi.
    """
    _v2_ready(monkeypatch)
    kaynak = _create(client, auth_headers, prompt="gece yururken dinlemelik")

    response = _retry(client, auth_headers, kaynak["id"], "darker")

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["prompt"] == "gece yururken dinlemelik"
    assert body["id"] != kaynak["id"]


def test_yeniden_uretme_kaynagi_degistirmiyor(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Eski liste arşivde kalıyor: yerine yazmak beğenilmiş bir listeyi geri
    alınamaz biçimde yok etme riski olurdu (spec §4)."""
    _v2_ready(monkeypatch)
    kaynak = _create(client, auth_headers)

    _retry(client, auth_headers, kaynak["id"], "familiar")

    hala = client.get(f"/api/v1/generations/{kaynak['id']}", headers=auth_headers)
    assert hala.status_code == 200
    assert hala.json()["playlist"]["items"] == kaynak["playlist"]["items"]
    # İkisi de geçmişte duruyor.
    listeleme = client.get("/api/v1/generations", headers=auth_headers)
    assert len(listeleme.json()) == 2


def test_yeniden_uretme_izi_kayda_yaziliyor(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MVP §11 "yeniden üretme oranı" bu iz olmadan ölçülemez."""
    _v2_ready(monkeypatch)
    kaynak = _create(client, auth_headers)

    body = _retry(client, auth_headers, kaynak["id"], "energetic").json()

    assert body["retry_of"] == kaynak["id"]
    assert body["retry_variant"] == "energetic"
    # Normal üretimde ikisi de yok: eski kayıtlar ve düz üretimler böyle okunuyor.
    assert kaynak["retry_of"] is None
    assert kaynak["retry_variant"] is None


def test_yeniden_uretme_varyanti_iki_llm_passine_de_ulasiyor(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Uç ile motor arasındaki kablo.

    Bu test olmadan uç varyantı sessizce yutabilir ve dört düğme de aynı listeyi
    üretirdi -- kullanıcı krediyi öder, hiçbir şey değişmez.
    """
    picker, curator = _v2_ready(monkeypatch)
    kaynak = _create(client, auth_headers)

    _retry(client, auth_headers, kaynak["id"], "discovery")

    beklenen = for_variant(RetryVariant.discovery)
    assert picker.steering is not None
    assert picker.steering.familiar_artists == beklenen.familiar_artists
    assert picker.steering.max_known_ratio == beklenen.max_known_ratio
    assert picker.steering.directive == beklenen.directive
    assert curator.steering is not None
    assert curator.steering.directive == beklenen.directive


def test_yeniden_uretme_kaynak_sarkilari_havuzdan_dusuruyor(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tek SERT garanti: kaynak listenin şarkıları küratöre aday olarak gitmiyor."""
    _picker, curator = _v2_ready(monkeypatch)
    # Kısa liste: 36'lık havuzdan 10 parça dışlandığında geriye hedefi karşılayacak
    # kadar taze parça kalıyor, yani süzgeç gerçekten UYGULANIYOR. Varsayılan 25'te
    # havuz yetmez, süzgeç gevşer ve test garantiyi hiç sınamamış olurdu.
    kaynak = _create(client, auth_headers, playlist_length=10)
    kaynak_sarkilar = {i["track_name"] for i in kaynak["playlist"]["items"]}
    assert kaynak_sarkilar, "kaynak liste boş, test bir şey kanıtlamaz"

    _retry(client, auth_headers, kaynak["id"], "darker")

    aday_adlari = {row.title for row in curator.rows}
    assert not (aday_adlari & kaynak_sarkilar)


def test_normal_uretim_yolu_yonlendirmesiz_kaliyor(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Varyant kodu eklenmesi düz `POST /generations`'ı DEĞİŞTİRMEMELİ."""
    picker, curator = _v2_ready(monkeypatch)
    _create(client, auth_headers)

    assert picker.steering == DEFAULT
    assert curator.steering == DEFAULT


def test_baskasinin_uretimi_yeniden_uretilemez(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Kayıt yok ile başkasının kaydı AYNI 404: varlık sızdırılmaz."""
    _v2_ready(monkeypatch)

    response = _retry(client, auth_headers, str(uuid.uuid4()), "familiar")

    assert response.status_code == 404


def test_gecersiz_varyant_reddediliyor(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _v2_ready(monkeypatch)
    kaynak = _create(client, auth_headers)

    response = _retry(client, auth_headers, kaynak["id"], "daha_iyi")

    assert response.status_code == 422


def test_yeniden_uretme_kaynagin_liste_uzunlugunu_devraliyor(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """40'lık liste üreten kullanıcıya varyantta 25 vermek sessiz sürpriz olurdu."""
    _v2_ready(monkeypatch)
    kaynak = _create(client, auth_headers, playlist_length=10)
    kaynak_uzunluk = len(kaynak["playlist"]["items"])

    body = _retry(client, auth_headers, kaynak["id"], "familiar").json()

    assert len(body["playlist"]["items"]) == kaynak_uzunluk


def test_playlist_length_canli_motora_ulasiyor(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2026-08-29'da bulunan hata: `llm_v2` `playlist_length`i YOK SAYIYORDU.

    `GenerationCreate` 10-50 arasını kabul ediyor ve MVP §6.4 bunu "kısa/uzun"
    hızlı kontrolü sayıyor, ama uç `target` parametresini hatta hiç geçmiyordu --
    40 isteyen kullanıcı sessizce 25 alıyordu. Bu dosyada, çünkü iddiayı
    sınayabilmek için havuzun hedeften BÜYÜK olması gerekiyor (36 parça);
    `test_generations._SearchingCatalog` tek parça döndürüyor ve onunla her
    uzunluk aynı sonucu verirdi.
    """
    _v2_ready(monkeypatch)

    kisa = _create(client, auth_headers, prompt="kisa", playlist_length=10)
    uzun = _create(client, auth_headers, prompt="uzun", playlist_length=30)

    assert len(kisa["playlist"]["items"]) == 10
    # Havuz 36, kota merdiveni gevşeyerek 30'a çıkabiliyor; iddia "istenen uzunluk
    # motora ulaştı", "her zaman tam sayı döner" değil.
    assert len(uzun["playlist"]["items"]) > len(kisa["playlist"]["items"])


def _retry_body(
    client: TestClient, auth_headers: dict[str, str], generation_id: str, body: dict
):
    return client.post(
        f"/api/v1/generations/{generation_id}/retry", headers=auth_headers, json=body
    )


def test_serbest_not_kabul_ediliyor(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Kullanıcının kendi cümlesi de bir yeniden üretme yönlendirmesi.

    Kaynak PROMPT yine sunucuda okunuyor (`GenerationRetry` notu): not, isteğin
    YERİNE değil ÜSTÜNE geçiyor — bu yüzden §4'ün "gizli yeni üretim" yasağını
    ihlal etmiyor.
    """
    picker, curator = _v2_ready(monkeypatch)
    kaynak = _create(client, auth_headers, prompt="gece yururken dinlemelik")

    response = _retry_body(
        client, auth_headers, kaynak["id"], {"note": "daha az gitar olsun"}
    )

    assert response.status_code == 201, response.text
    assert response.json()["prompt"] == "gece yururken dinlemelik"


def test_serbest_not_iki_llm_passine_de_ulasiyor(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Notun tek işi istem yönlendirmesi olduğu için İKİ pass'e de ulaşmalı:
    yalnızca pass 1'e verilse etki sanatçı seçimiyle sınırlı kalırdı (varyantların
    gerekçesiyle aynı)."""
    picker, curator = _v2_ready(monkeypatch)
    kaynak = _create(client, auth_headers)

    _retry_body(client, auth_headers, kaynak["id"], {"note": "daha az gitar olsun"})

    assert picker.steering is not None
    assert curator.steering is not None
    assert "daha az gitar olsun" in picker.steering.directive
    assert "daha az gitar olsun" in curator.steering.directive


def test_varyant_ve_not_birlikte_reddediliyor(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """İki yönlendirme çelişebilir ("daha karanlık" + "daha neşeli olsun") ve
    hangi kolun işi yaptığı ölçülemezdi."""
    _v2_ready(monkeypatch)
    kaynak = _create(client, auth_headers)

    response = _retry_body(
        client,
        auth_headers,
        kaynak["id"],
        {"variant": "darker", "note": "daha neşeli olsun"},
    )

    assert response.status_code == 422


def test_bos_govde_reddediliyor(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _v2_ready(monkeypatch)
    kaynak = _create(client, auth_headers)

    assert _retry_body(client, auth_headers, kaynak["id"], {}).status_code == 422


def test_bos_not_reddediliyor(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Boşluktan ibaret bir not yönlendirme taşımıyor: kabul etmek kullanıcıya
    1 kredi karşılığında varyantsız bir tur satmak olurdu."""
    _v2_ready(monkeypatch)
    kaynak = _create(client, auth_headers)

    assert (
        _retry_body(client, auth_headers, kaynak["id"], {"note": "   "}).status_code
        == 422
    )
