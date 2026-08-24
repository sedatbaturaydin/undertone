"""Kredi uçları (spec §6.4)."""

from __future__ import annotations

import asyncio

from app.schemas.credits import LedgerKind
from tests.conftest import TEST_USER_ID


def _entries_for(credit_repo, user_id: str) -> list:
    """`credit_repo._entries` içinden bir kullanıcının satırları.

    Kontrolör bulgusu: bakiye eşitliği (`before == after`) "hiç dokunulmadı" ile
    "harcanıp iade edildi"yi AYIRT EDEMEZ -- ikisi de net bakiyeyi değiştirmez.
    Protokolde ledger satırlarını tek tek listeleyen bir metot yok (kasıtlı: gerçek
    kullanım hep toplam/bakiye üzerinden), bu yüzden burada somut `InMemoryCreditRepository`
    örneğinin `_entries`'ine (yalnızca bu test dosyasının kendi kurduğu fixture
    örneği) doğrudan bakılıyor -- `test_credits_service.py`'nin `repo`yu ayrı kurup
    servise verme deseniyle aynı ruh, sadece iddia ledger SATIRI üzerinde.
    """
    return [entry for entry, _ in credit_repo._entries if entry.user_id == user_id]


def test_get_credits_opens_account_with_welcome_package(client, auth_headers) -> None:
    res = client.get("/api/v1/credits", headers=auth_headers)

    assert res.status_code == 200
    body = res.json()
    # Ana ekranın ilk açılışı kullanıcıyı kredili hâle getiriyor; üretim denemesini
    # beklemiyor.
    assert body["paid_balance"] == 15
    assert body["free_balance"] == 10
    assert body["total"] == 25
    assert body["next_refresh_at"].endswith("+03:00")


def test_get_credits_requires_auth(client) -> None:
    res = client.get("/api/v1/credits")
    assert res.status_code in (401, 403)


# --- Task 7: `POST /generations` kredi zorlaması -----------------------------------
#
# Brief'in taslak testleri `await client.post(...)` + `@pytest.mark.asyncio`
# kullanıyordu: `client` fixture'ı SENKRON bir starlette `TestClient` ve
# `asyncio_mode = "auto"` (pyproject.toml) sayesinde bu depoda hiçbir test dosyası
# o işareti kullanmıyor. Burada senkron test fonksiyonları + `asyncio.run(...)`
# (bu depodaki mevcut kalıp, bkz. `test_generations.py`de `asyncio.run` kullanımı)
# tercih edildi; `CreditService.spend` gibi async çağrılar gerektiğinde bu yoldan
# çalıştırılıyor.


def test_generation_returns_402_when_out_of_credits(
    client, auth_headers, credit_service, spotify_ready
) -> None:
    # `spotify_ready` gerekli: kontrolör bulgusu 3 kredi bloğunu ucuz korumaların
    # (Spotify yapılandırması, dinleme verisi) ALTINA taşıdı. Spotify hazır
    # olmadan istek zaten 503'e düşer ve kredi bloğuna hiç ulaşılmaz -- bu test
    # 402'nin GERÇEKTEN kredi bloğundan geldiğini kanıtlamalı, konfigürasyon
    # eksikliğinden değil.
    async def _burn_all_credits() -> None:
        # 25 kredinin tamamını yak (hoş geldin paketi 15 + aylık ücretsiz 10).
        for i in range(25):
            await credit_service.spend(
                TEST_USER_ID, generation_id=f"aaaaaaaa-0000-0000-0000-{i:012d}"
            )

    asyncio.run(_burn_all_credits())

    res = client.post(
        "/api/v1/generations", json={"prompt": "gece yürüyüşü"}, headers=auth_headers
    )

    assert res.status_code == 402
    body = res.json()["detail"]
    assert body["code"] == "insufficient_credits"
    assert body["free_balance"] == 0
    assert body["paid_balance"] == 0
    assert "next_refresh_at" in body


def test_generation_does_not_call_llm_when_out_of_credits(
    client, auth_headers, credit_service, spy_picker, spotify_ready
) -> None:
    # `spotify_ready` bilerek eklendi: onsuz istek zaten "Spotify yapılandırılmamış"
    # 503'üne düşer ve `spy_picker` hiç çağrılmaz -- iddia YANLIŞ SEBEPLE geçer
    # (kredi bloğu değil, eksik yapılandırma). Spotify hazırken picker'a giden yol
    # gerçekten açık, bu yüzden call_count == 0 tek başına kredi bloğunu kanıtlıyor.
    async def _burn_all_credits() -> None:
        for i in range(25):
            await credit_service.spend(
                TEST_USER_ID, generation_id=f"bbbbbbbb-0000-0000-0000-{i:012d}"
            )

    asyncio.run(_burn_all_credits())

    client.post("/api/v1/generations", json={"prompt": "gece yürüyüşü"}, headers=auth_headers)

    # Kredi kontrolü LLM'den ÖNCE: yoksa parası olmayan kullanıcı için token
    # harcanırdı ve tavan işlevini görmezdi.
    assert spy_picker.call_count == 0


def test_successful_generation_spends_one_credit(client, auth_headers, spotify_ready) -> None:
    before = client.get("/api/v1/credits", headers=auth_headers).json()["total"]

    res = client.post(
        "/api/v1/generations", json={"prompt": "gece yürüyüşü"}, headers=auth_headers
    )
    assert res.status_code == 201

    after = client.get("/api/v1/credits", headers=auth_headers).json()["total"]
    assert after == before - 1


def test_failed_generation_refunds_the_credit(
    client, auth_headers, failing_pipeline, credit_repo
) -> None:
    before = client.get("/api/v1/credits", headers=auth_headers).json()["total"]

    res = client.post(
        "/api/v1/generations", json={"prompt": "gece yürüyüşü"}, headers=auth_headers
    )
    assert res.status_code == 502

    after = client.get("/api/v1/credits", headers=auth_headers).json()["total"]
    # 502 "havuz boş" canlıda görüldü; kullanıcı alamadığı playlist için ödememeli.
    assert after == before

    # Kontrolör bulgusu: yukarıdaki eşitlik TEK BAŞINA "hiç harcanmadı" ile
    # "harcanıp iade edildi"yi ayırt edemez. Gerçek `spend` + `refund` satır
    # çiftinin YAZILDIĞINI doğrudan ledger'da kanıtla -- aynı generation_id için.
    entries = _entries_for(credit_repo, TEST_USER_ID)
    spends = [e for e in entries if e.kind is LedgerKind.spend]
    refunds = [e for e in entries if e.kind is LedgerKind.refund]
    assert len(spends) == 1
    assert len(refunds) == 1
    assert spends[0].generation_id == refunds[0].generation_id
    assert spends[0].bucket == refunds[0].bucket


def test_enforcement_can_be_switched_off(
    client, auth_headers, credit_service, credit_repo, credits_disabled, spotify_ready, caplog
) -> None:
    async def _burn_all_credits() -> None:
        for i in range(25):
            await credit_service.spend(
                TEST_USER_ID, generation_id=f"cccccccc-0000-0000-0000-{i:012d}"
            )

    asyncio.run(_burn_all_credits())
    entries_before = len(_entries_for(credit_repo, TEST_USER_ID))

    with caplog.at_level("WARNING", logger="app.api.v1.generations"):
        res = client.post(
            "/api/v1/generations", json={"prompt": "gece yürüyüşü"}, headers=auth_headers
        )

    assert res.status_code == 201

    # Kontrolör bulgusu: yalnızca 201'i doğrulamak bu yolun asıl riskini (sessizce
    # ÖLÇÜLMEYEN bir üretim) test etmiyor. İki şey birden lazım: (1) uyarı GERÇEKTEN
    # loglandı, (2) bakiyesi 0 olan hesap için ledger'a YENİ bir satır YAZILAMADI
    # (DB CHECK negatif bakiyeyi zaten reddediyor -- burada bunun endpoint'ten
    # sessizce yutulduğunu, örn. hatalı bir `except` ile satırın var gibi
    # görünmediğini kanıtlıyoruz).
    warnings = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert any("credits_enforced=false" in w for w in warnings), warnings
    entries_after = len(_entries_for(credit_repo, TEST_USER_ID))
    assert entries_after == entries_before


# --- Kontrolör bulgusu 2: Idempotency-Key REPLAY (silinmeden önce bu depoda YOKTU) -
#
# `generation_id` her istekte taze üretildiği için `CreditService.spend`in kendi
# retry kontrolü (aynı generation_id -> aynı kova) bu endpoint'ten hiç
# tetiklenmiyordu: aynı Idempotency-Key ile gelen HER tekrar isteği
# `IdempotencyKeyConflict`e (409) düşüyordu -- spec'in vaadi ("yeni kredi
# harcamadan orijinal üretimi döndürür") tam tersiydi. Aşağıdaki testler, ESKİDEN
# burada duran "tekrar kullanım = 409" testinin YANLIŞ olduğunu (o davranış artık
# istemci hatası değil, spec'in tanımladığı normal bir replay) ve yerine geleni
# doğruluyor.


def test_idempotency_key_replay_returns_the_original_without_recharging(
    client, auth_headers, spotify_ready
) -> None:
    """Aynı anahtarla gelen ikinci istek -- gövdesi FARKLI olsa bile -- orijinal
    üretimi aynen döndürür, yeni bir üretim YAPMAZ ve ikinci bir kredi YAKMAZ."""
    headers = {**auth_headers, "Idempotency-Key": "ayni-anahtar"}

    first = client.post(
        "/api/v1/generations", json={"prompt": "gece yürüyüşü"}, headers=headers
    )
    assert first.status_code == 201
    balance_after_first = client.get("/api/v1/credits", headers=auth_headers).json()["total"]

    second = client.post(
        "/api/v1/generations", json={"prompt": "tamamen başka bir prompt"}, headers=headers
    )

    assert second.status_code == 201
    # Replay: ikinci gövdeki prompt YOK SAYILIYOR, orijinal (`first`) aynen dönüyor.
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["prompt"] == first.json()["prompt"] == "gece yürüyüşü"

    balance_after_second = client.get("/api/v1/credits", headers=auth_headers).json()["total"]
    assert balance_after_second == balance_after_first


def test_idempotency_key_replay_of_deleted_generation_is_a_conflict(
    client, auth_headers, spotify_ready
) -> None:
    """Orijinal üretim silinmişse (kullanıcı DELETE etmiş) replay'in dönecek bir
    şeyi kalmaz. Kontrolör kararı: sessizce yeniden ücretlendirip hattı yeniden
    koşturmak "aynı anahtar asla iki kez ücretlendirmez" sözünü bozar, 500 de
    yanlış (bu beklenen bir durum) -- 409 ile istemciye "bu anahtarla artık
    devam edemezsin, yeni bir anahtar kullan" denir."""
    headers = {**auth_headers, "Idempotency-Key": "silinecek-uretimin-anahtari"}

    created = client.post(
        "/api/v1/generations", json={"prompt": "gece yürüyüşü"}, headers=headers
    )
    assert created.status_code == 201
    generation_id = created.json()["id"]

    deleted = client.delete(f"/api/v1/generations/{generation_id}", headers=auth_headers)
    assert deleted.status_code == 204

    replay = client.post(
        "/api/v1/generations", json={"prompt": "gece yürüyüşü"}, headers=headers
    )

    assert replay.status_code == 409
    assert "silin" in replay.json()["detail"].lower()


def test_idempotency_key_reused_for_a_different_user_is_not_a_replay(
    client, auth_headers, spotify_ready, repos
) -> None:
    """Kova `user_id`ye göre (DB UNIQUE index'i de `(user_id, idempotency_key)`);
    başka bir kullanıcının aynı anahtarı kullanması bu kullanıcının üretimini
    ETKİLEMEMELİ ve ikinci kullanıcı KENDİ üretimini almalı -- ilk kullanıcının
    playlist'i ikinci kullanıcıya asla sessizce döndürülmemeli."""
    from app.repositories.memory import InMemoryListeningSnapshotRepository
    from tests.conftest import _CREDIT_TEST_SNAPSHOT, make_token

    other_user_id = "9b2c7d1a-5e3f-4a8b-b6c0-1d4e7f2a9c53"
    _, _, _, snapshots = repos
    assert isinstance(snapshots, InMemoryListeningSnapshotRepository)
    asyncio.run(snapshots.replace(other_user_id, "spotify", [_CREDIT_TEST_SNAPSHOT]))

    shared_key = "iki-kullanicinin-da-denedigi-anahtar"
    first = client.post(
        "/api/v1/generations",
        json={"prompt": "gece yürüyüşü"},
        headers={**auth_headers, "Idempotency-Key": shared_key},
    )
    assert first.status_code == 201

    other_headers = {
        "Authorization": f"Bearer {make_token(sub=other_user_id)}",
        "Idempotency-Key": shared_key,
    }
    second = client.post(
        "/api/v1/generations",
        json={"prompt": "başka bir kullanıcının isteği"},
        headers=other_headers,
    )

    assert second.status_code == 201
    assert second.json()["id"] != first.json()["id"]
