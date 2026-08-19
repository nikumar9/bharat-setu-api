from collections.abc import AsyncIterator

import httpx

from app.models import AssistantMessageRequest


class AssistantClient:
    def __init__(self, base_url: str, timeout_seconds: float) -> None:
        self.chat_url = f"{base_url.rstrip('/')}/chat/"
        self.timeout = httpx.Timeout(timeout_seconds)

    async def open_stream(
        self,
        request: AssistantMessageRequest,
        *,
        authorization: str,
        user_id: str,
    ) -> tuple[httpx.AsyncClient, httpx.Response]:
        params = {
            "query": request.query,
            "source_lang": request.source_lang,
            "target_lang": request.target_lang,
            "user_id": user_id,
        }
        if request.session_id:
            params["session_id"] = request.session_id
        if request.latitude is not None:
            params["latitude"] = str(request.latitude)
        if request.longitude is not None:
            params["longitude"] = str(request.longitude)

        client = httpx.AsyncClient(timeout=self.timeout)
        upstream_request = client.build_request(
            "GET",
            self.chat_url,
            params=params,
            headers={"Authorization": authorization},
        )
        response = await client.send(upstream_request, stream=True)
        return client, response


async def relay_stream(
    client: httpx.AsyncClient,
    response: httpx.Response,
) -> AsyncIterator[bytes]:
    try:
        async for chunk in response.aiter_bytes():
            yield chunk
    finally:
        await response.aclose()
        await client.aclose()