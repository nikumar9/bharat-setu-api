import logging
from time import perf_counter
from typing import Any

import httpx

logger = logging.getLogger("uvicorn.error")


class OANClient:
    def __init__(self, endpoint: str, timeout_seconds: float) -> None:
        self.search_url = f"{endpoint.rstrip('/')}/search"
        self.timeout = httpx.Timeout(timeout_seconds)

    async def search(self, payload: dict[str, Any]) -> dict[str, Any]:
        context = payload.get("context") or {}
        transaction_id = context.get("transaction_id")
        started_at = perf_counter()
        logger.info(
            "oan.search.request url=%s transaction_id=%s message_id=%s",
            self.search_url,
            transaction_id,
            context.get("message_id"),
        )
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                response = await client.post(self.search_url, json=payload)
            except httpx.HTTPError as exc:
                logger.warning(
                    "oan.search.transport_error url=%s transaction_id=%s duration_ms=%.2f error=%s: %s",
                    self.search_url,
                    transaction_id,
                    (perf_counter() - started_at) * 1000,
                    type(exc).__name__,
                    exc,
                )
                raise
            duration_ms = (perf_counter() - started_at) * 1000
            if response.is_error:
                logger.warning(
                    "oan.search.error_response transaction_id=%s status=%s duration_ms=%.2f body=%s",
                    transaction_id,
                    response.status_code,
                    duration_ms,
                    response.text[:500],
                )
                response.raise_for_status()
            logger.info(
                "oan.search.response transaction_id=%s status=%s duration_ms=%.2f",
                transaction_id,
                response.status_code,
                duration_ms,
            )
            body = response.json()
            logger.debug(
                "oan.search.body transaction_id=%s body=%s",
                transaction_id,
                body,
            )
            return body
