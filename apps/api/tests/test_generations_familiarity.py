"""Pass 0'ın uca bağlanması: istek metni motor kollarına ULAŞIYOR mu.

Kusurun kendisi tam olarak buydu (2026-08-29 ölçümü): kollar vardı, testleri de
vardı, ama onları yalnızca yeniden üretme düğmeleri basabiliyordu. Kullanıcının
yazdığı "hiç bilmediğim şeyler keşfetmek istiyorum" cümlesiyle `Steering`
arasında hiçbir kablo yoktu ve liste kullanıcının 1 numaralı sanatçısıyla açıldı.

Sahteler `test_generations.py`/`test_generations_retry.py`'den geliyor: aynı
gövde (`_run_generation`) koşuluyor.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_familiarity_reader
from app.main import app
from app.services.generation.llm_familiarity import FamiliarityRead, FamiliarityResult
from app.services.generation.steering import DEFAULT, RetryVariant, for_variant
from app.services.llm.usage import LlmUsage
from tests.test_generations_retry import _create, _retry, _v2_ready


class _StubReader:
    """Pass 0 sahtesi: ne okuduğunu ve KAÇ KEZ okunduğunu sayar."""

    def __init__(self, read: FamiliarityRead) -> None:
        self._read = read
        self.prompts: list[str] = []

    async def read(self, prompt: str) -> FamiliarityResult:
        self.prompts.append(prompt)
        return FamiliarityResult(
            read=self._read, usage=LlmUsage(prompt_tokens=180, completion_tokens=5)
        )


def _reader(monkeypatch: pytest.MonkeyPatch, read: FamiliarityRead) -> _StubReader:
    reader = _StubReader(read)
    monkeypatch.setitem(app.dependency_overrides, get_familiarity_reader, lambda: reader)
    return reader


def test_kesif_okunan_istek_capayi_kapatiyor(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """İlk üretimde keşif isteği deterministik kola basıyor."""
    picker, curator = _v2_ready(monkeypatch)
    reader = _reader(monkeypatch, FamiliarityRead.discovery)

    _create(client, auth_headers, prompt="hiç bilmediğim şeyler keşfetmek istiyorum")

    assert reader.prompts == ["hiç bilmediğim şeyler keşfetmek istiyorum"]
    assert picker.steering is not None
    assert picker.steering.familiar_artists == 0
    assert picker.steering.max_known_ratio < DEFAULT.max_known_ratio
    # Kürator da aynı kolu görüyor: tanıdık tavanı yalnızca pass 1'e uygulansaydı
    # havuz keşif dolu, seçim tanıdık olurdu.
    assert curator.steering is not None
    assert curator.steering.max_known_ratio < DEFAULT.max_known_ratio


def test_talep_tasimayan_istek_motoru_OYNATMIYOR(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bugünkü davranış korunuyor: pass 0 yalnızca açık talepte kol basar."""
    picker, _curator = _v2_ready(monkeypatch)
    _reader(monkeypatch, FamiliarityRead.default)

    _create(client, auth_headers, prompt="sisli bir sey")

    assert picker.steering == DEFAULT


def test_yeniden_uretmede_istek_OKUNMUYOR(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Kullanıcı düğmeye bastıysa karar VERİLMİŞTİR.

    Yeniden üretimde promptu yeniden okumak, "daha tanıdık" düğmesine basan
    kullanıcıya keşif listesi verebilirdi: kaynak prompt keşif cümlesi taşıyorsa
    okuma varyantın kolunu ezerdi.
    """
    picker, _curator = _v2_ready(monkeypatch)
    kaynak = _create(
        client, auth_headers, prompt="hiç bilmediğim şeyler keşfetmek istiyorum"
    )
    reader = _reader(monkeypatch, FamiliarityRead.discovery)

    _retry(client, auth_headers, kaynak["id"], "familiar")

    assert reader.prompts == []
    beklenen = for_variant(RetryVariant.familiar)
    assert picker.steering is not None
    assert picker.steering.max_known_ratio == beklenen.max_known_ratio
    assert picker.steering.directive == beklenen.directive


def test_okuyucu_yokken_uretim_dusmuyor(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pass 0 bir KALİTE KATMANI, bağımlılık değil (kürator/denetim ilkesi).

    Anahtarsız kurulumda `get_familiarity_reader` None döner; hat varsayılan
    kolla koşar.
    """
    picker, _curator = _v2_ready(monkeypatch)
    monkeypatch.setitem(app.dependency_overrides, get_familiarity_reader, lambda: None)

    body = _create(client, auth_headers, prompt="hiç bilmediğim şeyler")

    assert body["playlist"]["items"]
    assert picker.steering == DEFAULT
