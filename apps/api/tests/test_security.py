"""JWT doğrulama modlarının testleri.

JWKS modu normalde ağ çağrısı yapar; testte `_jwk_client` sahte bir nesneyle
değiştirilir ve yerel olarak üretilmiş bir EC anahtar çifti kullanılır. Böylece gerçek
ES256 imza doğrulaması test edilirken ağa çıkılmaz.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app.core import security
from app.core.config import Settings

USER_ID = "3f1b9c4e-8a2d-4c7f-9e51-2b6d0a7c1e84"


def make_settings(**overrides: Any) -> Settings:
    """`.env`'i okumadan ayar üretir; geliştiricinin gerçek anahtarları testi etkilemesin."""
    return Settings(_env_file=None, **overrides)  # type: ignore[call-arg]


@pytest.fixture
def ec_key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


def make_es256_token(key: ec.EllipticCurvePrivateKey, **claims: Any) -> str:
    payload: dict[str, Any] = {
        "sub": USER_ID,
        "email": "t@example.com",
        "aud": "authenticated",
        "exp": datetime.now(UTC) + timedelta(hours=1),
    }
    payload.update(claims)
    return jwt.encode(payload, key, algorithm="ES256")


@pytest.fixture
def jwks_settings(
    monkeypatch: pytest.MonkeyPatch, ec_key: ec.EllipticCurvePrivateKey
) -> Settings:
    """JWKS modunu açar ve anahtar çekmeyi yerel anahtara yönlendirir."""

    class StubSigningKey:
        key = ec_key.public_key()

    class StubJWKClient:
        def get_signing_key_from_jwt(self, token: str) -> StubSigningKey:
            return StubSigningKey()

    monkeypatch.setattr(security, "_jwk_client", lambda url: StubJWKClient())
    return make_settings(app_env="production", supabase_url="https://example.supabase.co")


def test_jwks_mode_accepts_valid_token(
    jwks_settings: Settings, ec_key: ec.EllipticCurvePrivateKey
) -> None:
    claims = security.decode_supabase_jwt(make_es256_token(ec_key), jwks_settings)
    assert claims["sub"] == USER_ID


def test_jwks_mode_rejects_expired_token(
    jwks_settings: Settings, ec_key: ec.EllipticCurvePrivateKey
) -> None:
    token = make_es256_token(ec_key, exp=datetime.now(UTC) - timedelta(hours=1))
    with pytest.raises(security.AuthError):
        security.decode_supabase_jwt(token, jwks_settings)


def test_jwks_mode_rejects_wrong_key(jwks_settings: Settings) -> None:
    other_key = ec.generate_private_key(ec.SECP256R1())
    with pytest.raises(security.AuthError):
        security.decode_supabase_jwt(make_es256_token(other_key), jwks_settings)


def test_jwks_mode_rejects_malformed_token(jwks_settings: Settings) -> None:
    """Anahtar araması bile başlamadan patlayan girdi 401 dönmeli, 500 değil."""
    with pytest.raises(security.AuthError):
        security.decode_supabase_jwt("not-a-jwt", jwks_settings)


def test_hs256_mode_still_works() -> None:
    secret = "dev-secret-key-at-least-32-bytes-long!!"
    settings = make_settings(app_env="production", supabase_jwt_secret=secret)
    token = jwt.encode({"sub": USER_ID, "aud": "authenticated"}, secret, algorithm="HS256")

    claims = security.decode_supabase_jwt(token, settings)
    assert claims["sub"] == USER_ID


def test_hs256_mode_rejects_wrong_secret() -> None:
    settings = make_settings(app_env="production", supabase_jwt_secret="a" * 40)
    token = jwt.encode({"sub": USER_ID}, "b" * 40, algorithm="HS256")

    with pytest.raises(security.AuthError):
        security.decode_supabase_jwt(token, settings)


def test_dev_fallback_decodes_without_verification() -> None:
    settings = make_settings(app_env="development")
    token = jwt.encode({"sub": USER_ID}, "herhangi-bir-secret", algorithm="HS256")

    claims = security.decode_supabase_jwt(token, settings)
    assert claims["sub"] == USER_ID


def test_production_without_config_refuses() -> None:
    settings = make_settings(app_env="production")
    token = jwt.encode({"sub": USER_ID}, "y" * 40, algorithm="HS256")

    with pytest.raises(security.AuthError):
        security.decode_supabase_jwt(token, settings)
