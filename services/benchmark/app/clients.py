"""Calls to auth and transactions services on the user's behalf (JWT forwarded)."""
import httpx
from fastapi import HTTPException, status

from budgetcommon.settings import env


class UpstreamClient:
    def __init__(self, auth_url: str | None = None, tx_url: str | None = None) -> None:
        self.auth_url = (auth_url or env("AUTH_SERVICE_URL", "http://auth:8000")).rstrip("/")
        self.tx_url = (tx_url or env("TX_SERVICE_URL", "http://transactions:8000")).rstrip("/")
        self._client = httpx.AsyncClient(timeout=5.0)

    async def _get(self, url: str, token: str, params: dict | None = None):
        try:
            r = await self._client.get(url, params=params, headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"Upstream unavailable: {url}")
        if r.status_code != 200:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Upstream {url} returned {r.status_code}")
        return r.json()

    async def profile(self, token: str) -> dict:
        return await self._get(f"{self.auth_url}/auth/me", token)

    async def history(self, token: str, months: int, end_month: str) -> list[dict]:
        return await self._get(f"{self.tx_url}/tx/history", token, {"months": months, "end_month": end_month})

    async def aclose(self) -> None:
        await self._client.aclose()
