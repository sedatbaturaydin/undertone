"""Supabase Admin API istemcisi.

Yalnızca service role key ile çalışır ve bu key asla client'a gönderilmez
(bkz. docs/TECH_STACK.md §4.3). Şimdilik tek işi kullanıcı silmek.
"""

from __future__ import annotations

import httpx

# 20 sn: yavaş DNS çözümlemesi olan geliştirme makinelerinde 10 sn yetmiyordu
# (bkz. Settings.prefer_ipv4_egress). Admin çağrıları kullanıcı akışında nadir.
_TIMEOUT = httpx.Timeout(20.0)


class SupabaseAdminClient:
    def __init__(
        self, supabase_url: str, service_role_key: str, prefer_ipv4: bool = False
    ) -> None:
        self._base_url = supabase_url.rstrip("/")
        self._key = service_role_key
        self._prefer_ipv4 = prefer_ipv4

    def _client(self) -> httpx.AsyncClient:
        if not self._prefer_ipv4:
            return httpx.AsyncClient(timeout=_TIMEOUT)
        # Yerel adresi IPv4'e bağlamak, çözümlemeyi AF_INET'e indirger ve AAAA
        # sorgusunun zaman aşımını beklemekten kurtarır.
        return httpx.AsyncClient(
            timeout=_TIMEOUT,
            transport=httpx.AsyncHTTPTransport(local_address="0.0.0.0"),
        )

    async def delete_user(self, user_id: str) -> None:
        """auth.users kaydını kalıcı olarak siler. Hata durumunda httpx hatası fırlatır."""
        async with self._client() as client:
            response = await client.delete(
                f"{self._base_url}/auth/v1/admin/users/{user_id}",
                headers={
                    "apikey": self._key,
                    "Authorization": f"Bearer {self._key}",
                },
            )
            # 404, silinecek kayıt yok demek; bizim için başarı sayılır (idempotent).
            if response.status_code != httpx.codes.NOT_FOUND:
                response.raise_for_status()
