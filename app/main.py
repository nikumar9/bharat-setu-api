from contextlib import asynccontextmanager
import logging
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis

from app.auth import JWTAuthenticator
from app.assistant import AssistantClient
from app.config import get_settings
from app.geocoding import GeocodingClient
from app.oan import OANClient
from app.rate_limit import RateLimiter
from app.routes import router
from app.store import TransactionStore

settings = get_settings()
logger = logging.getLogger("uvicorn.error")
logger.setLevel(logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI):
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    app.state.settings = settings
    app.state.authenticator = (
        JWTAuthenticator(settings.jwt_public_key_path, settings.jwt_algorithm)
        if settings.auth_required
        else None
    )
    app.state.redis = redis
    app.state.transaction_store = TransactionStore(
        redis,
        prefix=settings.redis_key_prefix,
        ttl_seconds=settings.transaction_ttl_seconds,
    )
    app.state.rate_limiter = RateLimiter(redis, prefix=settings.redis_key_prefix)
    app.state.oan_client = OANClient(
        str(settings.bap_endpoint),
        settings.oan_request_timeout_seconds,
    )
    app.state.geocoding_client = GeocodingClient(
        str(settings.geocoding_url),
        settings.geocoding_timeout_seconds,
        settings.geocoding_user_agent,
    )
    app.state.assistant_client = AssistantClient(
        str(settings.bharat_oan_api_url),
        settings.assistant_timeout_seconds,
    )
    yield
    await redis.aclose()


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Weather-focused seeker API for the Open Agri Network",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    expose_headers=["X-Request-ID"],
)
app.include_router(router, prefix=settings.api_prefix)


@app.middleware("http")
async def request_context(request: Request, call_next):
    started_at = perf_counter()
    supplied_id = request.headers.get("X-Request-ID", "").strip()
    request_id = supplied_id[:128] if supplied_id else str(uuid4())
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    logger.info(
        "request method=%s path=%s status=%s duration_ms=%.2f request_id=%s",
        request.method,
        request.url.path,
        response.status_code,
        (perf_counter() - started_at) * 1000,
        request_id,
    )
    return response


@app.get("/")
async def root() -> dict[str, str]:
    return {
        "app": settings.app_name,
        "environment": settings.environment,
        "domain": settings.oan_domain,
    }


@app.get(f"{settings.api_prefix}/health/live", tags=["health"])
async def liveness() -> dict[str, str]:
    return {"status": "alive"}


@app.get(f"{settings.api_prefix}/health/ready", tags=["health"])
async def readiness() -> dict[str, str]:
    try:
        await app.state.redis.ping()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Redis is unavailable") from exc
    return {"status": "ready"}
