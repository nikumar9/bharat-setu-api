# Bharat Setu API

Standalone, weather-focused seeker backend for the Open Agri Network (OAN). It is deployed independently from `bharat-oan-api` and uses its own Redis data and configuration.

## Implemented Phases

Implemented:

- FastAPI application and OpenAPI documentation
- `weather-forecast:oan:kenya` as the dedicated Bharat Setu weather domain
- Weather search by latitude and longitude
- Async OAN `/search` transport
- `on_search` callback correlation by `transaction_id`
- Redis-backed transaction status and raw result storage
- Docker Compose service with an isolated Redis volume
- Liveness and readiness probes
- Weather payload contract tests
- External ONIX/BAP client contract configured through environment variables
- Signed search and `on_search` flow verified against the existing local fabric
- Callback action/domain validation and message replay protection
- Normalized provider results for seeker clients
- Shared RS256 authentication using the existing Bharat OAN token issuer
- Per-user/IP rate limits, CORS, security headers, and request correlation
- Authenticated saved locations with hashed Redis identity keys
- Streaming assistant proxy that reuses the existing Bharat OAN AI service

Bharat Setu does not deploy ONIX, gateway, registry, or weather providers. Those are shared OAN infrastructure dependencies. The infrastructure owner must supply a BAP endpoint and configure its receiver to forward Bharat Setu callbacks to `/api/v1/protocol/on_search`.

The existing provider and ONIX routes support both `weather-forecast:oan:kenya` and `weather-forecast:oan:kenya` in parallel. The existing Bharat OAN application remains on the Kenya domain; Bharat Setu uses `bharat-setu-bap` on the India domain.

The shared BAP ONIX deployment must expose dedicated handlers at `/bharat-setu/caller/` and `/bharat-setu/receiver/` using the `bharat-setu-bap` signer. Do not point Bharat Setu at the existing `/bap/*` handlers because those sign and route as `bap-network` for the old application.

## Run

```bash
cp .env.example .env
docker compose up --build -d
```

API documentation: <http://localhost:8010/docs>

Check readiness:

```bash
curl http://localhost:8010/api/v1/health/ready
```

Create a weather search:

```bash
curl -X POST http://localhost:8010/api/v1/weather/search \
  -H 'Content-Type: application/json' \
  -d '{"latitude":28.6139,"longitude":77.2090}'
```

Find Indian places before creating a coordinate search:

```bash
curl 'http://localhost:8010/api/v1/weather/locations?q=Bengaluru&limit=5'
```

Retrieve the transaction using the returned ID:

```bash
curl http://localhost:8010/api/v1/weather/search/TRANSACTION_ID
```

Retrieve the normalized product result intended for UI clients:

```bash
curl http://localhost:8010/api/v1/weather/search/TRANSACTION_ID/result
```

The normalized response includes requested coordinates, observation and cache-expiry timestamps, providers, advisories, and BPP provenance. The original transaction endpoint remains available for protocol diagnostics.

Completed forecasts are cached by rounded coordinates for `FORECAST_CACHE_TTL_SECONDS`. A repeated search returns the existing transaction with `cached: true` instead of creating another OAN request.

Protected endpoints accept bearer tokens issued by the existing Bharat OAN `/api/token` service. Bharat Setu mounts only its RS256 public key and cannot issue tokens.

Saved locations:

```text
GET    /api/v1/me/locations
POST   /api/v1/me/locations
DELETE /api/v1/me/locations/{location_id}
```

Streaming assistant, backed by the existing Bharat OAN AI service:

```text
POST /api/v1/assistant/messages
```

## Configuration

Copy `.env.example` to `.env` and configure the shared `BAP_ID`, `BAP_ENDPOINT`, and `BAP_URI` supplied by the OAN infrastructure owner. Signing keys remain with ONIX and are never stored by this application.

## Planned Phases

1. **Phase 1:** Docker foundation and weather search vertical slice. Complete.
2. **Phase 2:** OAN protocol contract, callbacks, and replay protection. Backend complete; shared infrastructure onboarding is pending.
3. **Phase 3:** Weather product APIs. Backend-owned scope complete; structured numeric/daily data awaits the shared provider contract.
4. **Phase 4:** Production controls. Core API controls implemented; managed persistence, metrics, and deployment alerts remain.
5. **Phase 5:** AI assistant integration. Streaming reuse of the existing Bharat OAN service is implemented.
6. **Phase 6:** Bharat Setu UI integration.

## Tests

```bash
docker build --target runtime -t bharat-setu-api:test .
docker run --rm --user root \
  -v "$PWD/tests:/app/tests:ro" \
  --entrypoint sh bharat-setu-api:test -c \
  "pip install '.[dev]' && pytest -q"
```
