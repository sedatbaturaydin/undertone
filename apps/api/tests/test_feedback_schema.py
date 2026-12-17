"""Sebep kodlarının API sözleşmesi (spec 2026-09-03 §5).

Test edilen şey doğrulamanın YERİ: kural pydantic'te duruyor, uçta değil.
Sebep yalnızca `down` ile anlamlı ve yanlış gövde SESSİZCE düşürülmüyor.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.schemas.feedback import (
    ALL_REASONS,
    ItemFeedbackWrite,
    PlaylistFeedback,
    PlaylistFeedbackWrite,
)


def test_down_sebebiyle_kabul_ediliyor() -> None:
    write = ItemFeedbackWrite(value="down", reason="wrong_track")

    assert write.reason == "wrong_track"


def test_sebep_OPSIYONEL() -> None:
    """Zorunlu olsaydı kullanıcı ya vazgeçer ya rastgele seçerdi; `down` tek
    başına da sinyal (spec §5)."""
    assert ItemFeedbackWrite(value="down").reason is None


def test_up_ile_sebep_REDDEDILIYOR() -> None:
    with pytest.raises(ValidationError):
        ItemFeedbackWrite(value="up", reason="wrong_track")


def test_less_artist_ile_sebep_REDDEDILIYOR() -> None:
    with pytest.raises(ValidationError):
        ItemFeedbackWrite(value="less_artist", reason="wrong_stance")


def test_KALDIRMA_ile_sebep_REDDEDILIYOR() -> None:
    """Kaldırılan bir geri bildirimin sebebi olamaz."""
    with pytest.raises(ValidationError):
        ItemFeedbackWrite(value=None, reason="not_for_me")


def test_playlist_ucu_wrong_track_KABUL_ETMIYOR() -> None:
    """Bir liste için "sanatçı doğru, şarkı yanlış" anlamsız (spec §3)."""
    with pytest.raises(ValidationError):
        PlaylistFeedbackWrite.model_validate({"value": "down", "reason": "wrong_track"})


def test_playlist_ucu_diger_dort_kodu_kabul_ediyor() -> None:
    for reason in ("wrong_stance", "too_familiar", "too_random", "not_for_me"):
        assert PlaylistFeedbackWrite(value="down", reason=reason).reason == reason


def test_okuma_govdesi_sebepleri_AYRI_sozlukte_tasiyor() -> None:
    """`items` bugün `dict[int, FeedbackValue]` ve arayüz onu doğrudan okuyor;
    değeri nesneye çevirmek üç çağrı yerini ve mobil tipleri değiştirirdi."""
    body = PlaylistFeedback(
        playlist="down",
        playlist_reason="too_random",
        items={3: "down"},
        item_reasons={3: "wrong_track"},
    )

    assert body.items[3] == "down"
    assert body.item_reasons[3] == "wrong_track"


def test_okuma_govdesinin_varsayilani_bos() -> None:
    body = PlaylistFeedback()

    assert body.playlist is None
    assert body.playlist_reason is None
    assert body.items == {}
    assert body.item_reasons == {}


def test_ALL_REASONS_bes_kodu_tasiyor() -> None:
    """Migration ve CHECK bu diziyi okuyor: iki yerde iki liste tutmak birinin
    sessizce eskimesiyle sonuçlanırdı."""
    assert ALL_REASONS == (
        "wrong_stance",
        "wrong_track",
        "too_familiar",
        "too_random",
        "not_for_me",
    )


def test_migration_kod_setiyle_AYNI() -> None:
    """Migration uygulama kodundan import etmiyor (uygulanmış bir migration'ın
    anlamı, kod sonradan değişse bile sabit kalmalı), o yüzden kaymayı test
    tutuyor."""
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "migrations/versions/0015_feedback_reason.py"
    spec = importlib.util.spec_from_file_location("m0015", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module._REASONS == ALL_REASONS
