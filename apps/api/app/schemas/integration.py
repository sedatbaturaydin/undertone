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
