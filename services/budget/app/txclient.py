"""REST client for the transactions service, called on the user's behalf (JWT forwarded)."""
import httpx
from fastapi import HTTPException, status

from budgetcommon.settings import env


class TransactionsClient:
    def __init__(self, base_url: str | None = None) -> None:
        self.base_url = (base_url or env("TX_SERVICE_URL", "http://transactions:8000")).rstrip("/")
        self._client = httpx.AsyncClient(timeout=5.0)

    async def _get(self, path: str, token: str, params: dict | None = None):
        try:
            r = await self._client.get(f"{self.base_url}{path}", params=params,
                                       headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Transactions service unavailable")
        if r.status_code != 200:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Transactions service returned {r.status_code}")
        return r.json()

    async def recurring(self, token: str) -> list[dict]:
        return await self._get("/tx/recurring", token)

    async def history(self, token: str, months: int, end_month: str) -> list[dict]:
        return await self._get("/tx/history", token, {"months": months, "end_month": end_month})

    async def aclose(self) -> None:
        await self._client.aclose()
