"""Sağlayıcı entegrasyonu modelleri.

`ProviderConnection` repository sınırındaki tiptir: ORM nesnesi bu katmanın dışına
çıkmaz (app/repositories/sql.py'nin Faz 1'deki yaklaşımıyla aynı). API request/response
modelleri de burada; ikisi de küçük ve birlikte değişiyor.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class ProviderConnection(BaseModel):
    provider: str
    provider_user_id: str
    encrypted_refresh_token: str | None = None
    encrypted_access_token: str | None = None
    access_token_expires_at: datetime | None = None
    scopes: list[str] = Field(default_factory=list)
    scope_version: int = 1
    capabilities: dict[str, Any] = Field(default_factory=dict)
    connected_at: datetime
    disconnected_at: datetime | None = None

    @property
    def is_active(self) -> bool:
        return self.disconnected_at is None


class SpotifyConnectConfig(BaseModel):
    """Mobilin PKCE isteğini kurabilmesi için gereken yapılandırma.

    Authorize URL'i backend üretmiyor: code_verifier mobilde üretiliyor ve orada
    kalıyor. Scope listesini yine de sunucu veriyor ki mobil güncellemesi olmadan
    değiştirilebilsin (docs/TECH_STACK.md §7.3 scope versiyonlama).
    """

    client_id: str
    scopes: list[str]
    scope_version: int
    authorize_endpoint: str


class SpotifyCallbackRequest(BaseModel):
    code: str = Field(min_length=1, max_length=1024)
    # PKCE verifier uzunluğu RFC 7636 §4.1'de 43-128 karakter olarak sabitlenmiş.
    code_verifier: str = Field(min_length=43, max_length=128)
    redirect_uri: str = Field(min_length=1, max_length=512)


class SpotifyStatus(BaseModel):
    # configured: sunucuda anahtar var mı. connected: kullanıcı bağlamış mı.
    # Mobil ikisine farklı ekran gösteriyor, o yüzden ayrı alanlar.
    configured: bool
    connected: bool
    provider_user_id: str | None = None
    scopes: list[str] = Field(default_factory=list)
    scope_version: int | None = None
    connected_at: datetime | None = None
    capabilities: dict[str, Any] = Field(default_factory=dict)
