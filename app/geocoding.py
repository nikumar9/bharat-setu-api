from typing import Any

import httpx

from app.models import Coordinates, PlaceSuggestion


class GeocodingClient:
    def __init__(self, base_url: str, timeout_seconds: float, user_agent: str) -> None:
        self.search_url = f"{base_url.rstrip('/')}/search"
        self.reverse_url = f"{base_url.rstrip('/')}/reverse"
        self.timeout = httpx.Timeout(timeout_seconds)
        self.headers = {"User-Agent": user_agent}

    async def search(self, query: str, *, limit: int = 5) -> list[PlaceSuggestion]:
        params = {
            "q": query,
            "format": "jsonv2",
            "addressdetails": 1,
            "limit": limit,
            "countrycodes": "in",
        }
        async with httpx.AsyncClient(timeout=self.timeout, headers=self.headers) as client:
            response = await client.get(self.search_url, params=params)
            response.raise_for_status()
            payload: list[dict[str, Any]] = response.json()

        return [suggestion for item in payload if (suggestion := self._to_suggestion(item))]

    async def reverse(self, latitude: float, longitude: float) -> PlaceSuggestion | None:
        params = {
            "lat": latitude,
            "lon": longitude,
            "format": "jsonv2",
            "addressdetails": 1,
        }
        async with httpx.AsyncClient(timeout=self.timeout, headers=self.headers) as client:
            response = await client.get(self.reverse_url, params=params)
            response.raise_for_status()
            payload: dict[str, Any] = response.json()
        return self._to_suggestion(payload, prefer_locality=True)

    @staticmethod
    def _to_suggestion(
        item: dict[str, Any],
        *,
        prefer_locality: bool = False,
    ) -> PlaceSuggestion | None:
        try:
            coordinates = Coordinates(
                latitude=float(item["lat"]),
                longitude=float(item["lon"]),
            )
        except (KeyError, TypeError, ValueError):
            return None
        address = item.get("address") or {}
        locality = next(
            (str(address[key]) for key in ("city", "town", "village", "municipality") if address.get(key)),
            "",
        )
        region = str(address.get("state") or address.get("state_district") or "").strip()
        country = str(address.get("country") or "").strip()
        location_name = ", ".join(part for part in (locality, region, country) if part) if prefer_locality and locality else str(item.get("display_name") or "Unknown place")
        return PlaceSuggestion(
            name=location_name,
            coordinates=coordinates,
            country_code=address.get("country_code"),
            location_type=item.get("type"),
        )