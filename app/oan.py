from typing import Any

import httpx


class OANClient:
    def __init__(self, endpoint: str, timeout_seconds: float) -> None:
        self.search_url = f"{endpoint.rstrip('/')}/search"
        self.timeout = httpx.Timeout(timeout_seconds)

    async def search(self, payload: dict[str, Any]) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(self.search_url, json=payload)
            response.raise_for_status()
            return response.json()
