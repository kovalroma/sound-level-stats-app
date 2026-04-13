# Phase 2: pusher.py — SQLite → Grafana Cloud

## Purpose

Read readings from SQLite, aggregate into 1-second buckets, push to Grafana Cloud every 5 seconds. Runs independently from reader.py. Survives internet outages — retries automatically when connectivity returns.

## Files

```
phase2_pusher/
├── pusher.py          # SQLite → Grafana Cloud
└── requirements.txt   # requests>=2.31.0
```

Shared database: `../data/readings.db` (written by phase1).

## Steps

### Step 1 — Config validation

Read from env vars at startup. Fail immediately with clear error if missing.

| Env var | Required | Description |
|---|---|---|
| `GRAFANA_URL` | yes | Full Mimir InfluxDB endpoint |
| `GRAFANA_USER` | yes | Metrics Instance ID (numeric) |
| `GRAFANA_TOKEN` | yes | Cloud Access Policy token (`metrics:write` scope) |
| `DEVICE_LABEL` | no | Tag value for `device=` (default: `ut353b`) |
| `DB_PATH` | no | SQLite path (default: `../data/readings.db`) |
| `PUSH_INTERVAL` | no | Seconds between push cycles (default: `5`) |

### Step 2 — Push state tracking

Track last successfully pushed timestamp in a `push_state` table in the same SQLite file:

```sql
CREATE TABLE IF NOT EXISTS push_state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
```

On startup: read `last_pushed_ts`. If missing → use `0` (push all history).
After each successful push: update `last_pushed_ts` to `max(bucket_sec) * 1000`.
On push failure: do NOT update — retry same data next cycle.

### Step 3 — Aggregation query

Every `PUSH_INTERVAL` seconds:

```sql
SELECT
    (ts / 1000) AS bucket_sec,
    AVG(db_value) AS avg_db,
    COUNT(*) AS sample_count
FROM readings
WHERE ts > :last_pushed_ts
  AND (ts / 1000) < :current_second
GROUP BY bucket_sec
ORDER BY bucket_sec
```

The `< :current_second` guard excludes the in-progress second (more readings may still arrive for it).

### Step 4 — Grafana Cloud push

**Service:** Grafana Mimir via InfluxDB line protocol
**Endpoint:** `https://<stack>.grafana.net/api/v1/push/influx/write`
**Auth:** HTTP Basic (`GRAFANA_USER` : `GRAFANA_TOKEN`)

Line format per bucket:
```
sound_level,device=ut353b value=58.3 1743600000000000000
```

- Measurement: `sound_level`
- Tag: `device={DEVICE_LABEL}`
- Field: `value={avg_db:.1f}`
- Timestamp: `bucket_sec * 1_000_000_000` (nanoseconds)

Batch all buckets into one HTTP POST (newline-separated) — one request per cycle.

```python
body = "\n".join(lines)
resp = requests.post(cfg["url"], data=body.encode(),
                     headers={"Content-Type": "text/plain; charset=utf-8"},
                     auth=(cfg["user"], cfg["token"]), timeout=10)
resp.raise_for_status()
```

Push failures: log to stderr, continue — never crash.

### Step 5 — Push loop

```python
while True:
    try:
        push_cycle(db, cfg)
    except Exception as e:
        print(f"Push cycle error: {e}", file=sys.stderr)
    time.sleep(cfg["push_interval"])
```

Ctrl+C exits cleanly.

### Step 6 — Grafana Cloud credentials setup

1. `grafana.com` → My Account → Stacks → [stack] → **Prometheus** → Details
   - **Instance ID** (number) → `GRAFANA_USER`
   - Remote Write Endpoint URL → replace `/api/prom/push` with `/api/v1/push/influx/write` → `GRAFANA_URL`
2. My Account → Security → **Access Policies** → Create access policy
   - Scope: `metrics:write` only, restrict to your stack
   - Add token → copy once → `GRAFANA_TOKEN`

## Verification

```bash
cd phase2_pusher
pip install -r requirements.txt

# 1. Config validation
python pusher.py
# expect: ERROR: missing env vars: GRAFANA_URL, GRAFANA_USER, GRAFANA_TOKEN

# 2. No data case
DB_PATH=../data/readings.db GRAFANA_URL=... GRAFANA_USER=... GRAFANA_TOKEN=... python pusher.py
# expect: "No new readings to push" logged

# 3. With real data (run phase1 first for 30s)
GRAFANA_URL=... GRAFANA_USER=... GRAFANA_TOKEN=... python pusher.py
# expect: "Pushed N buckets" logged

# 4. Verify in Grafana
# Explore → Metrics → query: sound_level{device="ut353b"}
# expect: data points at 1-second resolution

# 5. Internet loss test
# Disconnect network → pusher logs errors but reader keeps writing
# Reconnect → pusher catches up automatically
```
