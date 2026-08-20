from datetime import datetime, timezone
from uuid import uuid4

import httpx
import respx

from app.config import Settings
from app.assistant import AssistantClient, relay_stream
from app.geocoding import GeocodingClient
from app.models import (
    AssistantMessageRequest,
    Coordinates,
    SavedLocation,
    WeatherSearchRequest,
    WeatherTransaction,
)
from app.rate_limit import RateLimiter
from app.store import TransactionStore
from app.weather import (
    WeatherService,
    build_weather_search_payload,
    classify_oan_response,
    normalize_weather_result,
)


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    async def set(self, key: str, value: str, **options: object) -> bool | None:
        if options.get("nx") and key in self.values:
            return None
        self.values[key] = value
        return True

    async def get(self, key: str) -> str | None:
        return self.values.get(key)


class CompletedOANClient:
    async def search(self, payload: dict[str, object]) -> dict[str, object]:
        return {
            "context": payload["context"],
            "message": {"catalog": {"providers": []}},
        }


class RejectedOANClient:
    async def search(self, payload: dict[str, object]) -> dict[str, object]:
        request = httpx.Request("POST", "http://onix.example/search")
        response = httpx.Response(
            400,
            request=request,
            json={"error": {"message": "Unsupported weather intent"}},
        )
        raise httpx.HTTPStatusError("rejected", request=request, response=response)


class FakeRateRedis:
    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.ttls: dict[str, int] = {}

    async def incr(self, key: str) -> int:
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]

    async def expire(self, key: str, seconds: int) -> bool:
        self.ttls[key] = seconds
        return True

    async def ttl(self, key: str) -> int:
        return self.ttls.get(key, -1)


def test_weather_payload_uses_configured_schemes_domain() -> None:
    settings = Settings(
        oan_domain="schemes:vistaar",
        bap_id="test-seeker",
        bap_uri="https://seeker.example/api/v1/protocol",
    )
    payload = build_weather_search_payload(
        WeatherSearchRequest(latitude=28.6139, longitude=77.2090),
        settings,
        transaction_id="transaction-1",
        message_id="message-1",
    )

    assert payload["context"]["domain"] == "schemes:vistaar"
    assert payload["context"]["transaction_id"] == "transaction-1"
    assert payload["context"]["message_id"] == "message-1"
    assert payload["context"]["bap_id"] == "test-seeker"
    assert payload["message"]["intent"]["category"]["descriptor"]["code"] == "WFC"
    assert (
        payload["message"]["intent"]["fulfillment"]["stops"][0]["location"]["gps"]
        == "28.6139,77.209"
    )


async def test_rate_limiter_rejects_requests_over_fixed_window_limit() -> None:
    limiter = RateLimiter(FakeRateRedis(), prefix="test:")  # type: ignore[arg-type]

    first = await limiter.check("weather", "client-1", limit=2)
    second = await limiter.check("weather", "client-1", limit=2)
    third = await limiter.check("weather", "client-1", limit=2)

    assert first.allowed is True
    assert first.remaining == 1
    assert second.allowed is True
    assert second.remaining == 0
    assert third.allowed is False
    assert third.retry_after_seconds == 60


def test_default_domain_matches_local_weather_network() -> None:
    settings = Settings()
    assert settings.oan_domain == "weather-forecast:oan:kenya"
    assert settings.bap_id == "bharat-setu-bap"


def test_ack_is_pending() -> None:
    assert classify_oan_response({"message": {"ack": {"status": "ACK"}}}) == (
        "pending",
        None,
    )


def test_nack_is_failed() -> None:
    status, error = classify_oan_response(
        {
            "message": {
                "ack": {"status": "NACK"},
                "error": {"message": "Unsupported domain"},
            }
        }
    )
    assert status == "failed"
    assert error == "Unsupported domain"


def test_on_search_payload_is_completed() -> None:
    payload = {
        "context": {"action": "on_search", "transaction_id": "transaction-1"},
        "message": {"catalog": {"providers": []}},
    }
    assert classify_oan_response(payload) == ("completed", None)


async def test_delayed_callback_clears_transport_error() -> None:
    redis = FakeRedis()
    store = TransactionStore(redis, prefix="test:", ttl_seconds=60)  # type: ignore[arg-type]
    now = datetime.now(timezone.utc)
    await store.save(
        WeatherTransaction(
            transaction_id="transaction-1",
            message_id="message-1",
            status="failed",
            created_at=now,
            updated_at=now,
            error="OAN weather service is unavailable",
        )
    )

    transaction = await store.update(
        "transaction-1",
        status="completed",
        result={"message": {"catalog": {}}},
    )

    assert transaction.status == "completed"
    assert transaction.error is None


async def test_callback_message_can_only_be_claimed_once() -> None:
    store = TransactionStore(FakeRedis(), prefix="test:", ttl_seconds=60)  # type: ignore[arg-type]

    assert await store.claim_callback("callback-message-1") is True
    assert await store.claim_callback("callback-message-1") is False


async def test_completed_forecast_is_cached_by_rounded_coordinates() -> None:
    store = TransactionStore(FakeRedis(), prefix="test:", ttl_seconds=60)  # type: ignore[arg-type]
    now = datetime.now(timezone.utc)
    transaction = WeatherTransaction(
        transaction_id="transaction-1",
        message_id="message-1",
        status="completed",
        latitude=28.613912,
        longitude=77.209012,
        created_at=now,
        updated_at=now,
    )
    await store.save(transaction)
    await store.cache_forecast(transaction, ttl_seconds=600)

    cached = await store.get_cached_forecast(28.61391, 77.20901)

    assert cached is not None
    assert cached.transaction_id == "transaction-1"


async def test_saved_locations_round_trip_without_identity_in_redis_key() -> None:
    redis = FakeRedis()
    store = TransactionStore(redis, prefix="test:", ttl_seconds=60)  # type: ignore[arg-type]
    location = SavedLocation(
        id=uuid4(),
        name="Home farm",
        coordinates=Coordinates(latitude=18.5204, longitude=73.8567),
        created_at=datetime.now(timezone.utc),
    )

    await store.save_locations("+919999999999", [location])
    stored = await store.get_saved_locations("+919999999999")

    assert stored == [location]
    assert all("+919999999999" not in key for key in redis.values)


async def test_synchronous_completed_search_seeds_forecast_cache() -> None:
    store = TransactionStore(FakeRedis(), prefix="test:", ttl_seconds=60)  # type: ignore[arg-type]
    service = WeatherService(Settings(), store, CompletedOANClient())  # type: ignore[arg-type]

    transaction = await service.search(
        WeatherSearchRequest(latitude=18.5204, longitude=73.8567)
    )
    cached = await store.get_cached_forecast(18.5204, 73.8567)

    assert transaction.status == "completed"
    assert cached is not None
    assert cached.transaction_id == transaction.transaction_id


async def test_upstream_http_rejection_is_persisted_as_failed_transaction() -> None:
    store = TransactionStore(FakeRedis(), prefix="test:", ttl_seconds=60)  # type: ignore[arg-type]
    service = WeatherService(Settings(), store, RejectedOANClient())  # type: ignore[arg-type]

    transaction = await service.search(
        WeatherSearchRequest(latitude=18.5204, longitude=73.8567)
    )

    assert transaction.status == "failed"
    assert transaction.error == "Unsupported weather intent"


@respx.mock
async def test_geocoding_normalizes_india_place_results() -> None:
    route = respx.get("https://nominatim.example/search").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "display_name": "Bengaluru, Karnataka, India",
                    "lat": "12.9767936",
                    "lon": "77.590082",
                    "type": "city",
                    "address": {"country_code": "in"},
                },
                {"display_name": "Invalid result"},
            ],
        )
    )
    client = GeocodingClient("https://nominatim.example", 5, "test-client")

    results = await client.search("Bengaluru", limit=3)

    assert route.called
    request = route.calls.last.request
    assert request.url.params["countrycodes"] == "in"
    assert request.headers["User-Agent"] == "test-client"
    assert len(results) == 1
    assert results[0].coordinates.latitude == 12.9767936
    assert results[0].location_type == "city"


@respx.mock
async def test_assistant_relay_forwards_auth_context_and_streams_bytes() -> None:
    route = respx.get("http://sva.example/api/chat/").mock(
        return_value=httpx.Response(
            200,
            content=b"forecast stream",
            headers={"Content-Type": "text/event-stream", "X-QID": "qid-1"},
        )
    )
    assistant = AssistantClient("http://sva.example/api", 30)

    client, response = await assistant.open_stream(
        AssistantMessageRequest(
            query="Weather in Bengaluru",
            session_id="session-1",
            latitude=12.9716,
            longitude=77.5946,
        ),
        authorization="Bearer test-token",
        user_id="user-1",
    )
    chunks = [chunk async for chunk in relay_stream(client, response)]

    request = route.calls.last.request
    assert request.headers["Authorization"] == "Bearer test-token"
    assert request.url.params["session_id"] == "session-1"
    assert request.url.params["user_id"] == "user-1"
    assert request.url.params["latitude"] == "12.9716"
    assert response.headers["X-QID"] == "qid-1"
    assert b"".join(chunks) == b"forecast stream"


def test_completed_catalog_is_normalized_for_product_clients() -> None:
    updated_at = datetime(2026, 8, 18, 9, 37, 32, tzinfo=timezone.utc)
    transaction = WeatherTransaction(
        transaction_id="transaction-1",
        message_id="message-1",
        status="completed",
        latitude=12.9716,
        longitude=77.5946,
        created_at=updated_at,
        updated_at=updated_at,
        result={
            "context": {
                "timestamp": "2026-08-18T09:37:31Z",
                "bpp_id": "bpp-network",
                "bpp_uri": "http://onix:8081/bpp/receiver",
            },
            "message": {
                "catalog": {
                    "providers": [
                        {
                            "id": "provider-weather-1",
                            "descriptor": {
                                "name": "Mock Met Service",
                                "short_desc": "Live temperature: 29.6 C, Overcast",
                            },
                            "fulfillments": [
                                {
                                    "stops": [
                                        {
                                            "location": {
                                                "lat": "12.9716",
                                                "lon": "77.5946",
                                            }
                                        }
                                    ]
                                }
                            ],
                            "items": [
                                {
                                    "id": "advisory-general-000",
                                    "recommended": True,
                                    "descriptor": {
                                        "name": "General Weather Update",
                                        "short_desc": "No active alerts.",
                                        "long_desc": "Current conditions are overcast.",
                                    },
                                }
                            ],
                        }
                    ]
                }
            },
        },
    )

    result = normalize_weather_result(
        transaction,
        Settings(forecast_cache_ttl_seconds=600),
    )

    assert result.status == "completed"
    assert result.requested_location is not None
    assert result.requested_location.latitude == 12.9716
    assert result.observed_at == datetime(2026, 8, 18, 9, 37, 31, tzinfo=timezone.utc)
    assert result.expires_at == datetime(2026, 8, 18, 9, 47, 32, tzinfo=timezone.utc)
    assert result.providers[0].provider_name == "Mock Met Service"
    assert result.providers[0].bpp_id == "bpp-network"
    assert result.providers[0].advisories[0].recommended is True


def test_pending_transaction_has_no_provider_or_expiry() -> None:
    now = datetime.now(timezone.utc)
    transaction = WeatherTransaction(
        transaction_id="transaction-1",
        message_id="message-1",
        status="pending",
        latitude=28.6139,
        longitude=77.2090,
        created_at=now,
        updated_at=now,
    )

    result = normalize_weather_result(transaction, Settings())

    assert result.status == "pending"
    assert result.providers == []
    assert result.observed_at is None
    assert result.expires_at is None
