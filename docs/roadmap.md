# Development Roadmap

## Phase 1: Backend Foundation

Status: implemented

- Standalone FastAPI project
- Docker image and Compose stack
- Dedicated Redis transaction storage
- Weather search payload using configurable OAN domain
- Async `/search` call to Consumer Node adapter
- `on_search` callback and transaction retrieval
- Health probes and contract tests

## Phase 2: OAN Integration Contract

Status: backend complete; shared infrastructure onboarding pending

- External BAP endpoint, identity, and callback URI are configurable
- Existing gateway, registry, ONIX, and provider flow was verified with a temporary integration harness
- Inbound signature verification remains owned by shared ONIX
- Callback action/domain validation and message-level idempotency
- End-to-end `/search` to `/on_search` test with live Open-Meteo data

Infrastructure prerequisite: the shared ONIX owner must provision a Bharat Setu participant handler/identity and route verified callbacks to `/api/v1/protocol/on_search`. The existing `bap-network` receiver routes to `sva_app` and cannot be reused unchanged.

Exit criterion: a real provider forecast reaches a Bharat Setu transaction without polling or manual callback injection.

## Phase 3: Weather Product API

Status: backend-owned scope complete

- [x] Normalize provider catalogs into stable client response models
- [x] Add requested location, observation time, cache expiry, and provider metadata
- [x] Preserve raw transactions separately for protocol diagnostics
- [x] Add India place-name geocoding
- [x] Add short-lived coordinate forecast caching and cache-hit signaling
- [ ] Normalize current conditions into numeric fields and units (provider contract required)
- [ ] Normalize daily forecast periods (provider contract required)

The existing provider returns current conditions inside human-readable descriptor text and does not publish daily periods. Bharat Setu preserves that summary but does not scrape prose or fabricate numeric data. Saved locations and durable per-user history move to Phase 4 because they require identity and retention controls.

## Phase 4: Production Controls

Status: core API controls implemented

- [x] Reuse existing RS256 token issuer through public-key verification
- [x] Per-user and per-IP rate limits
- [x] Request IDs, security headers, explicit CORS, and privacy-safe audit logs
- [x] Authenticated saved locations with hashed identity keys
- [x] Integration, callback replay, and failure-mode tests
- [ ] Managed PostgreSQL transaction/history retention
- [ ] Metrics, distributed traces, dashboards, and deployment alerts
- [ ] Production secret manager and public ingress policy

## Phase 5: AI Weather Assistant

Status: shared-service integration implemented

- [x] Reuse the existing Bharat OAN multilingual AI and moderation service
- [x] Forward shared JWT, session, language, coordinates, user identity, and `X-QID`
- [x] Relay streaming responses without buffering
- [x] Apply assistant rate limits and upstream failure handling
- [ ] Validate provider freshness/citation presentation with the future UI

## Phase 6: UI

Status: complete

- [x] Connect `bharat-setu-ui` to weather, identity, saved-location, and assistant APIs
- [x] Build India place search, verified current conditions, advisories, loading, empty, and error states
- [x] Add authenticated saved locations and streaming assistant views
- [x] Validate responsive desktop/mobile layouts, accessibility structure, and overflow behavior
