import json
from hashlib import sha256
from datetime import datetime, timezone
from typing import Any

from redis.asyncio import Redis

from app.models import SavedLocation, WeatherTransaction


class TransactionStore:
    def __init__(self, redis: Redis, *, prefix: str, ttl_seconds: int) -> None:
        self.redis = redis
        self.prefix = prefix
        self.ttl_seconds = ttl_seconds

    def _key(self, transaction_id: str) -> str:
        return f"{self.prefix}weather:{transaction_id}"

    def _callback_key(self, message_id: str) -> str:
        return f"{self.prefix}callback:{message_id}"

    def _forecast_key(self, latitude: float, longitude: float) -> str:
        return f"{self.prefix}forecast:{latitude:.4f}:{longitude:.4f}"

    def _saved_locations_key(self, user_id: str) -> str:
        user_hash = sha256(user_id.encode("utf-8")).hexdigest()
        return f"{self.prefix}user:{user_hash}:locations"

    async def claim_callback(self, message_id: str) -> bool:
        claimed = await self.redis.set(
            self._callback_key(message_id),
            "1",
            ex=self.ttl_seconds,
            nx=True,
        )
        return bool(claimed)

    async def cache_forecast(
        self,
        transaction: WeatherTransaction,
        *,
        ttl_seconds: int,
    ) -> None:
        if transaction.latitude is None or transaction.longitude is None:
            return
        await self.redis.set(
            self._forecast_key(transaction.latitude, transaction.longitude),
            transaction.transaction_id,
            ex=ttl_seconds,
        )

    async def get_cached_forecast(
        self,
        latitude: float,
        longitude: float,
    ) -> WeatherTransaction | None:
        transaction_id = await self.redis.get(self._forecast_key(latitude, longitude))
        if not transaction_id:
            return None
        transaction = await self.get(transaction_id)
        if transaction is None or transaction.status != "completed":
            return None
        return transaction

    async def get_saved_locations(self, user_id: str) -> list[SavedLocation]:
        value = await self.redis.get(self._saved_locations_key(user_id))
        if not value:
            return []
        return [SavedLocation.model_validate(item) for item in json.loads(value)]

    async def save_locations(
        self,
        user_id: str,
        locations: list[SavedLocation],
    ) -> None:
        await self.redis.set(
            self._saved_locations_key(user_id),
            json.dumps([location.model_dump(mode="json") for location in locations]),
        )

    async def save(self, transaction: WeatherTransaction) -> None:
        await self.redis.set(
            self._key(transaction.transaction_id),
            transaction.model_dump_json(),
            ex=self.ttl_seconds,
        )

    async def get(self, transaction_id: str) -> WeatherTransaction | None:
        value = await self.redis.get(self._key(transaction_id))
        if value is None:
            return None
        return WeatherTransaction.model_validate_json(value)

    async def update(
        self,
        transaction_id: str,
        *,
        status: str,
        acknowledgement: dict[str, Any] | None = None,
        result: dict[str, Any] | None = None,
        error: str | None = None,
        callback_message_id: str | None = None,
    ) -> WeatherTransaction:
        transaction = await self.get(transaction_id)
        now = datetime.now(timezone.utc)
        if transaction is None:
            transaction = WeatherTransaction(
                transaction_id=transaction_id,
                message_id=callback_message_id or "unknown",
                status="pending",
                created_at=now,
                updated_at=now,
            )

        changes: dict[str, Any] = {"status": status, "updated_at": now}
        if status == "completed":
            changes["error"] = None
        if acknowledgement is not None:
            changes["acknowledgement"] = acknowledgement
        if result is not None:
            changes["result"] = result
        if error is not None:
            changes["error"] = error
        transaction = transaction.model_copy(update=changes)
        await self.save(transaction)
        return transaction
