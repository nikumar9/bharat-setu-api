import httpx
import logging
from datetime import datetime, timezone
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse

from app.assistant import relay_stream
from app.auth import require_user
from app.models import (
    BecknAck,
    BecknCallback,
    AssistantMessageRequest,
    PlaceSuggestion,
    SavedLocation,
    SavedLocationCreate,
    WeatherProductResult,
    WeatherSearchAccepted,
    WeatherSearchRequest,
    WeatherTransaction,
)
from app.oan import OANClient
from app.store import TransactionStore
from app.weather import WeatherService, normalize_weather_result

router = APIRouter()
logger = logging.getLogger("uvicorn.error")


def get_store(request: Request) -> TransactionStore:
    return request.app.state.transaction_store


def get_oan_client(request: Request) -> OANClient:
    return request.app.state.oan_client


def authenticated_user_id(request: Request) -> str:
    user = getattr(request.state, "user", None) or {}
    user_id = user.get("sub") or user.get("mobile") or user.get("unique_id")
    if not user_id:
        raise HTTPException(status_code=403, detail="Token has no stable user identity")
    return str(user_id)


async def enforce_rate_limit(
    request: Request,
    *,
    bucket: str,
    limit: int,
) -> None:
    user = getattr(request.state, "user", None) or {}
    user_id = user.get("sub") or user.get("mobile") or user.get("unique_id")
    if user_id:
        client_id = f"user:{user_id}"
    elif request.app.state.settings.trust_proxy_headers:
        forwarded_for = request.headers.get("X-Forwarded-For", "")
        client_id = f"ip:{forwarded_for.split(',')[0].strip() or 'unknown'}"
    else:
        client_id = f"ip:{request.client.host if request.client else 'unknown'}"
    result = await request.app.state.rate_limiter.check(
        bucket,
        client_id,
        limit=limit,
    )
    if not result.allowed:
        logger.warning(
            "rate_limit.exceeded bucket=%s client=%s limit=%s retry_after_s=%s request_id=%s",
            bucket,
            client_id,
            limit,
            result.retry_after_seconds,
            getattr(request.state, "request_id", None),
        )
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded",
            headers={"Retry-After": str(result.retry_after_seconds)},
        )


@router.post(
    "/weather/search",
    response_model=WeatherSearchAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["weather"],
    dependencies=[Depends(require_user)],
)
async def search_weather(
    body: WeatherSearchRequest,
    request: Request,
    store: TransactionStore = Depends(get_store),
    client: OANClient = Depends(get_oan_client),
) -> WeatherSearchAccepted:
    request_id = getattr(request.state, "request_id", None)
    user = getattr(request.state, "user", None) or {}
    logger.info(
        "weather.search.received request_id=%s user=%s lat=%s lon=%s",
        request_id,
        user.get("sub") or user.get("mobile") or user.get("unique_id"),
        body.latitude,
        body.longitude,
    )
    await enforce_rate_limit(
        request,
        bucket="weather-search",
        limit=request.app.state.settings.weather_rate_limit_per_minute,
    )
    service = WeatherService(request.app.state.settings, store, client)

    transaction = await service.search(body)
    logger.info(
        "weather.search.accepted request_id=%s transaction_id=%s status=%s error=%s",
        request_id,
        transaction.transaction_id,
        transaction.status,
        transaction.error,
    )
    return WeatherSearchAccepted(
        transaction_id=transaction.transaction_id,
        message_id=transaction.message_id,
        status=transaction.status,
    )


@router.get(
    "/weather/locations",
    response_model=list[PlaceSuggestion],
    tags=["weather"],
)
async def search_locations(
    request: Request,
    query: str = Query(alias="q", min_length=2, max_length=120),
    limit: int = Query(default=5, ge=1, le=10),
) -> list[PlaceSuggestion]:
    await enforce_rate_limit(
        request,
        bucket="location-search",
        limit=request.app.state.settings.location_rate_limit_per_minute,
    )
    try:
        return await request.app.state.geocoding_client.search(query, limit=limit)
    except (httpx.TimeoutException, httpx.RequestError) as exc:
        raise HTTPException(status_code=503, detail="Location search is unavailable") from exc


@router.get(
    "/weather/locations/reverse",
    response_model=PlaceSuggestion,
    tags=["weather"],
)
async def reverse_location(
    request: Request,
    latitude: float = Query(ge=-90, le=90),
    longitude: float = Query(ge=-180, le=180),
) -> PlaceSuggestion:
    await enforce_rate_limit(
        request,
        bucket="location-search",
        limit=request.app.state.settings.location_rate_limit_per_minute,
    )
    try:
        location = await request.app.state.geocoding_client.reverse(latitude, longitude)
    except (httpx.TimeoutException, httpx.RequestError) as exc:
        raise HTTPException(status_code=503, detail="Location lookup is unavailable") from exc
    if location is None:
        raise HTTPException(status_code=404, detail="No place found for these coordinates")
    return location


@router.get(
    "/me/locations",
    response_model=list[SavedLocation],
    tags=["weather"],
    dependencies=[Depends(require_user)],
)
async def get_saved_locations(
    request: Request,
    store: TransactionStore = Depends(get_store),
) -> list[SavedLocation]:
    return await store.get_saved_locations(authenticated_user_id(request))


@router.post(
    "/me/locations",
    response_model=SavedLocation,
    status_code=status.HTTP_201_CREATED,
    tags=["weather"],
    dependencies=[Depends(require_user)],
)
async def save_location(
    body: SavedLocationCreate,
    request: Request,
    store: TransactionStore = Depends(get_store),
) -> SavedLocation:
    user_id = authenticated_user_id(request)
    locations = await store.get_saved_locations(user_id)
    location = SavedLocation(
        id=uuid4(),
        created_at=datetime.now(timezone.utc),
        **body.model_dump(),
    )
    await store.save_locations(user_id, [*locations, location])
    return location


@router.delete(
    "/me/locations/{location_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["weather"],
    dependencies=[Depends(require_user)],
)
async def delete_saved_location(
    location_id: UUID,
    request: Request,
    store: TransactionStore = Depends(get_store),
) -> None:
    user_id = authenticated_user_id(request)
    locations = await store.get_saved_locations(user_id)
    remaining = [location for location in locations if location.id != location_id]
    if len(remaining) == len(locations):
        raise HTTPException(status_code=404, detail="Saved location not found")
    await store.save_locations(user_id, remaining)


@router.post(
    "/assistant/messages",
    tags=["assistant"],
    dependencies=[Depends(require_user)],
)
async def stream_assistant_message(
    body: AssistantMessageRequest,
    request: Request,
) -> StreamingResponse:
    await enforce_rate_limit(
        request,
        bucket="assistant",
        limit=request.app.state.settings.assistant_rate_limit_per_minute,
    )
    authorization = request.headers.get("Authorization", "")
    user_id = authenticated_user_id(request)
    try:
        client, response = await request.app.state.assistant_client.open_stream(
            body,
            authorization=authorization,
            user_id=user_id,
        )
    except (httpx.TimeoutException, httpx.RequestError) as exc:
        raise HTTPException(status_code=503, detail="Assistant service is unavailable") from exc

    if not response.is_success:
        status_code = response.status_code
        await response.aclose()
        await client.aclose()
        raise HTTPException(status_code=502, detail=f"Assistant returned HTTP {status_code}")

    headers = {}
    if response.headers.get("X-QID"):
        headers["X-QID"] = response.headers["X-QID"]
        headers["Access-Control-Expose-Headers"] = "X-QID, X-Request-ID"
    return StreamingResponse(
        relay_stream(client, response),
        media_type=response.headers.get("content-type", "text/event-stream").split(";")[0],
        headers=headers,
    )


@router.get(
    "/weather/search/{transaction_id}",
    response_model=WeatherTransaction,
    tags=["weather"],
    dependencies=[Depends(require_user)],
)
async def get_weather_search(
    transaction_id: str,
    store: TransactionStore = Depends(get_store),
) -> WeatherTransaction:
    transaction = await store.get(transaction_id)
    if transaction is None:
        raise HTTPException(status_code=404, detail="Weather transaction not found")
    return transaction


@router.get(
    "/weather/search/{transaction_id}/result",
    response_model=WeatherProductResult,
    tags=["weather"],
    dependencies=[Depends(require_user)],
)
async def get_weather_result(
    transaction_id: str,
    request: Request,
    store: TransactionStore = Depends(get_store),
) -> WeatherProductResult:
    transaction = await store.get(transaction_id)
    if transaction is None:
        raise HTTPException(status_code=404, detail="Weather transaction not found")
    return normalize_weather_result(transaction, request.app.state.settings)


@router.post(
    "/bap-webhook/on_search",
    response_model=BecknAck,
    tags=["OAN protocol"],
)
async def on_search(
    callback: BecknCallback,
    request: Request,
    store: TransactionStore = Depends(get_store),
) -> BecknAck:
    context = callback.context
    if context.get("action") != "on_search":
        raise HTTPException(status_code=400, detail="Expected on_search action")
    if context.get("domain") != request.app.state.settings.oan_domain:
        raise HTTPException(status_code=400, detail="Unexpected OAN domain")
    if not await store.claim_callback(context["message_id"]):
        return BecknAck()

    transaction = await store.update(
        context["transaction_id"],
        status="completed",
        result=callback.model_dump(),
        callback_message_id=context["message_id"],
    )
    await store.cache_forecast(
        transaction,
        ttl_seconds=request.app.state.settings.forecast_cache_ttl_seconds,
    )
    return BecknAck()
