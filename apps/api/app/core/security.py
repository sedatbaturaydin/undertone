"""Supabase JWT doğrulama.

Üç mod, bu sırayla denenir:

1. **JWKS / asimetrik (varsayılan):** SUPABASE_URL varsa imzalama anahtarı Supabase'in
   JWKS endpoint'inden çekilir ve ES256/RS256 doğrulanır. Yeni Supabase projeleri
   varsayılan olarak asimetrik imzalıyor; paylaşılan secret artık üretilmiyor.
2. **HS256 legacy:** SUPABASE_JWT_SECRET ayarlıysa eski paylaşılan secret ile doğrulanır.
3. **Development fallback:** ikisi de yoksa ve APP_ENV dev ise imza doğrulanmadan decode
   edilir. Yalnızca yerel geliştirme; production'da asla.

Client'tan gelen user_id'ye asla güvenilmez; kimlik yalnızca token içinden alınır
(bkz. docs/TECH_STACK.md §4.2).
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

import jwt
from fastapi import HTTPException, status
from jwt import PyJWKClient

from app.core.config import Settings

# Not: aşağıdaki decode çağrılarında `verify_aud` kapalı. Supabase access token'ları
# 'authenticated' audience'ı ile gelir, ama self-hosted ve farklı proje
# yapılandırmalarında bu değer değişebiliyor; imza doğrulaması kimlik güvencesini zaten
# sağlıyor. Sözlük sabit olarak tutulmuyor çünkü pyjwt'nin Options TypedDict'i ancak
# çağrı yerinde doğru çıkarsanıyor.
_ASYMMETRIC_ALGORITHMS = ["ES256", "RS256"]


class AuthError(HTTPException):
    def __init__(self, detail: str) -> None:
        super().__init__(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)


class AuthUnavailableError(HTTPException):
    """Doğrulama altyapısına ulaşılamıyor — kullanıcı hatası değil, geçici arıza."""

    def __init__(self, detail: str) -> None:
        super().__init__(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail)


@lru_cache
def _jwk_client(jwks_url: str) -> PyJWKClient:
    # PyJWKClient anahtarları kendi içinde cache'ler; her istekte JWKS çekmemek için
    # istemcinin kendisi de süreç boyunca tekil tutuluyor.
    return PyJWKClient(jwks_url, cache_keys=True, lifespan=3600)


def _decode_with_jwks(token: str, jwks_url: str) -> dict[str, Any]:
    try:
        signing_key = _jwk_client(jwks_url).get_signing_key_from_jwt(token)
    except jwt.PyJWKClientConnectionError as exc:
        raise AuthUnavailableError("Kimlik doğrulama anahtarlarına ulaşılamıyor") from exc
    except jwt.PyJWKClientError as exc:
        raise AuthError("Token imzalama anahtarı bulunamadı") from exc
    except jwt.PyJWTError as exc:
        # Bozuk/parse edilemeyen token da buraya düşer (header okunamadığı için anahtar
        # araması başlamadan patlar); 500 değil 401 olmalı.
        raise AuthError("Token çözülemedi") from exc

    try:
        return jwt.decode(
            token,
            signing_key.key,
            algorithms=_ASYMMETRIC_ALGORITHMS,
            options={"verify_aud": False},
        )
    except jwt.PyJWTError as exc:
        raise AuthError("Geçersiz veya süresi dolmuş token") from exc


def _decode_with_secret(token: str, secret: str) -> dict[str, Any]:
    try:
        return jwt.decode(token, secret, algorithms=["HS256"], options={"verify_aud": False})
    except jwt.PyJWTError as exc:
        raise AuthError("Geçersiz veya süresi dolmuş token") from exc


def _decode_without_verification(token: str) -> dict[str, Any]:
    try:
        return jwt.decode(token, options={"verify_signature": False})
    except jwt.PyJWTError as exc:
        raise AuthError("Token çözülemedi") from exc


def decode_supabase_jwt(token: str, settings: Settings) -> dict[str, Any]:
    """Token'ı doğrula/çöz ve claim'leri döndür. Geçersizse AuthError fırlatır."""
    jwks_url = settings.supabase_jwks_url
    if jwks_url:
        return _decode_with_jwks(token, jwks_url)

    if settings.supabase_jwt_secret:
        return _decode_with_secret(token, settings.supabase_jwt_secret)

    if settings.is_dev:
        return _decode_without_verification(token)

    raise AuthError("Auth yapılandırılmamış (SUPABASE_URL veya SUPABASE_JWT_SECRET eksik)")
