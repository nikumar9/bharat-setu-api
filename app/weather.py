from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

import httpx

from app.config import Settings
from app.models import (
    Coordinates,
    WeatherAdvisory,
    WeatherProductResult,
    WeatherProviderResult,
    WeatherSearchRequest,
    WeatherTransaction,
)
from app.oan import OANClient
from app.store import TransactionStore


def build_weather_search_payload(
    request: WeatherSearchRequest,
    settings: Settings,
    *,
    transaction_id: str | None = None,
    message_id: str | None = None,
) -> dict[str, Any]:
    return {
        "context": {
            "domain": settings.oan_domain,
            "action": "search",
            "version": settings.oan_version,
            "bap_id": settings.bap_id,
            "bap_uri": str(settings.bap_uri).rstrip("/"),
            "transaction_id": transaction_id or str(uuid4()),
            "message_id": message_id or str(uuid4()),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "ttl": "PT10M",
            "location": {
                "country": {"code": settings.oan_country_code},
                "city": {"code": settings.oan_city_code},
            },
        },
        "message": {
            "intent": {
                "category": {
                    "descriptor": {
                        "name": "Weather-Forecast-Mausamgram",
                        "code": "WFC",
                    }
                },
                "fulfillment": {
                    "stops": [
                        {"location": {"gps": f"{request.latitude},{request.longitude}"}}
                    ]
                },
            }
        },
    }


def classify_oan_response(payload: dict[str, Any]) -> tuple[str, str | None]:
    ack = (payload.get("message") or {}).get("ack") or {}
    ack_status = ack.get("status")
    if ack_status == "NACK":
        error = (payload.get("error") or {}).get("message")
        error = error or (payload.get("message") or {}).get("error", {}).get("message")
        return "failed", str(error or "OAN search was rejected")
    if ack_status == "ACK" and "responses" not in payload:
        return "pending", None
    return "completed", None


def _as_float(value: Any, fallback: float | None) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def _callback_payload(result: dict[str, Any] | None) -> dict[str, Any]:
    if not result:
        return {}
    responses = result.get("responses")
    if isinstance(responses, list) and responses and isinstance(responses[0], dict):
        return responses[0]
    return result


def normalize_weather_result(
    transaction: WeatherTransaction,
    settings: Settings,
) -> WeatherProductResult:
    requested_location = None
    if transaction.latitude is not None and transaction.longitude is not None:
        requested_location = Coordinates(
            latitude=transaction.latitude,
            longitude=transaction.longitude,
        )

    callback = _callback_payload(transaction.result)
    context = callback.get("context") or {}
    message = callback.get("message") or {}
    catalog = message.get("catalog") or {}
    raw_providers = catalog.get("providers") or []
    providers: list[WeatherProviderResult] = []

    for raw_provider in raw_providers:
        if not isinstance(raw_provider, dict):
            continue
        descriptor = raw_provider.get("descriptor") or {}
        fulfillments = raw_provider.get("fulfillments") or []
        location: dict[str, Any] = {}
        if fulfillments:
            stops = (fulfillments[0] or {}).get("stops") or []
            if stops:
                location = (stops[0] or {}).get("location") or {}

        latitude = _as_float(location.get("lat"), transaction.latitude)
        longitude = _as_float(
            location.get("lon", location.get("longitude")),
            transaction.longitude,
        )
        if latitude is None or longitude is None:
            continue

        advisories: list[WeatherAdvisory] = []
        for raw_item in raw_provider.get("items") or []:
            if not isinstance(raw_item, dict):
                continue
            item_descriptor = raw_item.get("descriptor") or {}
            advisories.append(
                WeatherAdvisory(
                    id=str(raw_item.get("id") or "unknown"),
                    name=str(item_descriptor.get("name") or "Weather advisory"),
                    short_description=item_descriptor.get("short_desc"),
                    long_description=item_descriptor.get("long_desc"),
                    recommended=bool(raw_item.get("recommended")),
                )
            )

        providers.append(
            WeatherProviderResult(
                provider_id=str(raw_provider.get("id") or "unknown"),
                provider_name=str(descriptor.get("name") or "Weather provider"),
                summary=descriptor.get("short_desc"),
                location=Coordinates(latitude=latitude, longitude=longitude),
                advisories=advisories,
                bpp_id=context.get("bpp_id"),
                bpp_uri=context.get("bpp_uri"),
            )
        )

    observed_at = None
    if context.get("timestamp"):
        try:
            observed_at = datetime.fromisoformat(str(context["timestamp"]).replace("Z", "+00:00"))
        except ValueError:
            observed_at = None

    expires_at = None
    if transaction.status == "completed":
        expires_at = transaction.updated_at + timedelta(
            seconds=settings.forecast_cache_ttl_seconds
        )

    return WeatherProductResult(
        transaction_id=transaction.transaction_id,
        status=transaction.status,
        requested_location=requested_location,
        observed_at=observed_at,
        expires_at=expires_at,
        cache_ttl_seconds=settings.forecast_cache_ttl_seconds,
        providers=providers,
        error=transaction.error,
    )


class WeatherService:
    def __init__(
        self,
        settings: Settings,
        store: TransactionStore,
        client: OANClient,
    ) -> None:
        self.settings = settings
        self.store = store
        self.client = client

    async def search(self, request: WeatherSearchRequest) -> WeatherTransaction:
        cached = await self.store.get_cached_forecast(request.latitude, request.longitude)
        if cached is not None:
            return cached

        payload = build_weather_search_payload(request, self.settings)
        context = payload["context"]
        now = datetime.now(timezone.utc)
        transaction = WeatherTransaction(
            transaction_id=context["transaction_id"],
            message_id=context["message_id"],
            status="pending",
            latitude=request.latitude,
            longitude=request.longitude,
            created_at=now,
            updated_at=now,
            request_payload=payload,
        )
        await self.store.save(transaction)

        try:
            response = await self.client.search(payload)
        except httpx.HTTPStatusError as exc:
            detail = "OAN weather search was rejected"
            try:
                response_payload = exc.response.json()
                detail = (
                    (response_payload.get("error") or {}).get("message")
                    or (response_payload.get("message") or {}).get("error", {}).get("message")
                    or detail
                )
            except ValueError:
                pass
            return await self.store.update(
                transaction.transaction_id,
                status="failed",
                error=str(detail),
            )
        except httpx.TimeoutException:
            return await self.store.update(
                transaction.transaction_id,
                status="failed",
                error="OAN weather search timed out",
            )
        except httpx.RequestError:
            return await self.store.update(
                transaction.transaction_id,
                status="failed",
                error="OAN weather service is unavailable",
            )

        status, error = classify_oan_response(response)
        transaction = await self.store.update(
            transaction.transaction_id,
            status=status,
            acknowledgement=response if status == "pending" else None,
            result=response if status == "completed" else None,
            error=error,
        )
        if transaction.status == "completed":
            await self.store.cache_forecast(
                transaction,
                ttl_seconds=self.settings.forecast_cache_ttl_seconds,
            )
        return transaction
