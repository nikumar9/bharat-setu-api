from functools import lru_cache
from pathlib import Path

from pydantic import AnyHttpUrl, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Bharat Setu API"
    environment: str = "development"
    api_prefix: str = "/api/v1"

    redis_url: str = "redis://redis:6379/0"
    redis_key_prefix: str = "bharat-setu:"
    transaction_ttl_seconds: int = 3600
    forecast_cache_ttl_seconds: int = 600
    geocoding_url: AnyHttpUrl = Field(default="https://nominatim.openstreetmap.org")
    geocoding_timeout_seconds: float = 10.0
    geocoding_user_agent: str = "bharat-setu-api/0.1"
    weather_rate_limit_per_minute: int = 30
    location_rate_limit_per_minute: int = 60
    auth_required: bool = True
    jwt_algorithm: str = "RS256"
    jwt_public_key_path: Path = Path("/run/secrets/bharat-oan-jwt-public.pem")
    allowed_origins: list[str] = ["http://localhost:5173"]
    trust_proxy_headers: bool = False
    assistant_rate_limit_per_minute: int = 20
    bharat_oan_api_url: AnyHttpUrl = Field(default="http://sva_app:8000/api")
    assistant_timeout_seconds: float = 120.0

    oan_domain: str = "weather-forecast:oan:kenya"
    oan_version: str = "0.0.1"
    bap_id: str = "bharat-setu-bap"
    bap_uri: AnyHttpUrl = Field(default="http://bap-onix-adapter:8081/bharat-setu/receiver")
    bap_endpoint: AnyHttpUrl = Field(default="http://bap-onix-adapter:8081/bharat-setu/caller")
    oan_country_code: str = "IND"
    oan_city_code: str = "std:080"
    oan_request_timeout_seconds: float = 15.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
