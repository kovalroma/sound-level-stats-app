# Plan Review

## Findings

### 1. Medium: Raw reads need a response-size guard

The plan allows `bucket=0` to return raw rows for any valid time range, but it does not define any cap on raw result size. A large custom range could return a very large JSON payload, slow the API response, and overwhelm the browser.

This should be made explicit in the plan before implementation. Reasonable options include:

- reject raw requests above a fixed time window
- reject raw requests above a maximum row count
- automatically require bucketing for larger ranges

Relevant sections:

- `GET /api/readings?from=&to=&bucket=` in `PLAN.md`
- query strategy for `bucket == 0`

### 2. Medium: Health response still needs exact nullability semantics

The plan defines three health states, including `"starting"` when no rows exist yet, but it does not specify the exact response shape for `last_reading_ts` and `seconds_since_last` in that state.

That matters because the frontend and API implementation need one consistent contract. If the DB is empty, those fields should be explicitly defined, most likely as `null`, rather than left for the implementation to decide later.

Relevant section:

- `GET /api/health` in `PLAN.md`
