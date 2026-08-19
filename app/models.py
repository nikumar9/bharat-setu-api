from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class WeatherSearchRequest(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class WeatherSearchAccepted(BaseModel):
    transaction_id: str
    message_id: str
    status: Literal["pending", "completed", "failed"]
    cached: bool = False


class WeatherTransaction(BaseModel):
    transaction_id: str
    message_id: str
    status: Literal["pending", "completed", "failed"]
    latitude: float | None = None
    longitude: float | None = None
    created_at: datetime
    updated_at: datetime
    request_payload: dict[str, Any] | None = None
    acknowledgement: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    error: str | None = None


class Coordinates(BaseModel):
    latitude: float
    longitude: float


class WeatherAdvisory(BaseModel):
    id: str
    name: str
    short_description: str | None = None
    long_description: str | None = None
    recommended: bool = False


class WeatherProviderResult(BaseModel):
    provider_id: str
    provider_name: str
    summary: str | None = None
    location: Coordinates
    advisories: list[WeatherAdvisory] = Field(default_factory=list)
    bpp_id: str | None = None
    bpp_uri: str | None = None


class WeatherProductResult(BaseModel):
    transaction_id: str
    status: Literal["pending", "completed", "failed"]
    requested_location: Coordinates | None = None
    observed_at: datetime | None = None
    expires_at: datetime | None = None
    cache_ttl_seconds: int
    providers: list[WeatherProviderResult] = Field(default_factory=list)
    error: str | None = None


class PlaceSuggestion(BaseModel):
    name: str
    coordinates: Coordinates
    country_code: str | None = None
    location_type: str | None = None


class SavedLocationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    coordinates: Coordinates


class SavedLocation(SavedLocationCreate):
    id: UUID
    created_at: datetime


class AssistantMessageRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    session_id: str | None = Field(default=None, max_length=128)
    source_lang: str = Field(default="en", min_length=2, max_length=12)
    target_lang: str = Field(default="en", min_length=2, max_length=12)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)


class BecknCallback(BaseModel):
    context: dict[str, Any]
    message: dict[str, Any]

    @field_validator("context")
    @classmethod
    def require_correlation_ids(cls, value: dict[str, Any]) -> dict[str, Any]:
        if not value.get("transaction_id"):
            raise ValueError("context.transaction_id is required")
        if not value.get("message_id"):
            raise ValueError("context.message_id is required")
        return value


class BecknAck(BaseModel):
    message: dict[str, dict[str, Literal["ACK"]]] = Field(
        default_factory=lambda: {"ack": {"status": "ACK"}}
    )
