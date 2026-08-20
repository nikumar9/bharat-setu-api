# Architecture

## Responsibility

Bharat Setu API is an independent OAN Consumer Node application focused on weather discovery. It owns seeker-facing APIs, transaction state, callback correlation, and future weather normalization. ONIX owns protocol signing, verification, registry discovery, and network transport.

```mermaid
flowchart LR
    UI[Bharat Setu UI] --> API[Bharat Setu API :8010]
    API --> State[(Dedicated Redis)]
    API --> Caller[ONIX Consumer Node caller :8081]
    Caller --> Gateway[OAN gateway]
    Gateway --> BPPReceiver[ONIX BPP receiver]
    BPPReceiver --> Provider[Weather provider]
    Provider --> BPPCaller[ONIX BPP caller]
    BPPCaller --> Receiver[ONIX BAP receiver]
    Receiver --> Callback[POST /api/v1/protocol/on_search]
    Callback --> State
    UI --> Assistant[Assistant endpoint]
    Assistant --> ExistingAI[Existing Bharat OAN AI API]
```

## Isolation

- The service uses the Compose project `bharat-setu`.
- API host port is `8010`; container port is `8000`.
- Redis data is stored in the dedicated `seeker_redis_data` volume.
- Redis keys use the `bharat-setu:` prefix.
- Only the API joins `beckn_network` to call the externally managed BAP endpoint.
- ONIX, gateway, registry, and providers are existing shared services and are not part of this Compose project.
- Existing `bharat-oan-api` and `OAN-UI` services are not modified.

## Phase 1 Transaction States

```mermaid
stateDiagram-v2
    [*] --> pending: POST weather/search
    pending --> pending: OAN ACK
    pending --> completed: on_search
    pending --> failed: NACK or transport failure
    failed --> completed: delayed on_search
    completed --> completed: duplicate on_search
```

ONIX verifies network signatures before forwarding callbacks. The API validates callback action and domain, and claims each callback `message_id` once in Redis before updating transaction state.

## Domain Decision

`OAN_DOMAIN` defaults to `weather-forecast:oan:kenya` for Bharat Setu. Shared BPP/provider routing retains `weather-forecast:oan:kenya` for the existing Bharat OAN application and adds the India domain in parallel.

## Shared Infrastructure Boundary

Bharat Setu stores no signing or encryption keys. The shared ONIX owner supplies `BAP_ID`, `BAP_ENDPOINT`, and `BAP_URI`, manages registry enrollment and keys, and routes verified `on_search` callbacks to the seeker API.

The existing `bap-network` receiver currently routes callbacks to `sva_app`. Reusing that same receiver unchanged would send Bharat Setu results to the old application. The shared infrastructure therefore needs either a dedicated Bharat Setu participant handler or routing that can distinguish the Bharat Setu callback target. This is an infrastructure configuration task, not a new service in this repository.

## Authentication And AI Reuse

Bharat Setu verifies tokens from the existing Bharat OAN identity service using a read-only RS256 public key mount. It does not issue tokens and has no private JWT key. Its assistant endpoint similarly relays authenticated streaming requests to the existing Bharat OAN AI API, preserving session, language, location, and `X-QID` correlation.
