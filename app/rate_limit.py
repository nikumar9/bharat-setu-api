from dataclasses import dataclass

from redis.asyncio import Redis


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    remaining: int
    retry_after_seconds: int


class RateLimiter:
    def __init__(self, redis: Redis, *, prefix: str) -> None:
        self.redis = redis
        self.prefix = prefix

    async def check(
        self,
        bucket: str,
        client_id: str,
        *,
        limit: int,
        window_seconds: int = 60,
    ) -> RateLimitResult:
        key = f"{self.prefix}rate:{bucket}:{client_id}"
        count = await self.redis.incr(key)
        if count == 1:
            await self.redis.expire(key, window_seconds)
        ttl = await self.redis.ttl(key)
        retry_after = ttl if ttl > 0 else window_seconds
        return RateLimitResult(
            allowed=count <= limit,
            remaining=max(limit - count, 0),
            retry_after_seconds=retry_after,
        )