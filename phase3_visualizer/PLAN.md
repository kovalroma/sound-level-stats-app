# Phase 3: visualizer.py — Flask Web Dashboard

## Purpose

Local web dashboard that reads from SQLite and visualizes sound level history in the browser. No external services required. Runs on localhost.

## Files

```
phase3_visualizer/
├── visualizer.py      # Flask app + API endpoints
├── requirements.txt   # flask>=3.0.0
└── static/
    ├── index.html
    ├── app.js
    └── style.css
```

Shared database: `../data/readings.db` (written by phase1).

## Steps

### Step 1 — Flask app setup

Single file `visualizer.py`. Serves static files from `./static/`.

```bash
python visualizer.py       # starts on http://localhost:5000
```

Config:
- `DB_PATH` — SQLite path (default: `../data/readings.db`)
- `PORT` — server port (default: `5000`)

### Step 2 — API endpoints

#### `GET /api/readings?from=&to=&bucket=`

- `from`, `to`: Unix timestamps in **milliseconds** (required, `from` < `to`)
- `bucket`: ms per bucket (optional, default `0` = raw rows)
- Raw guard: `bucket == 0` and range > 1 hour → `400` (prevents huge JSON responses)

Response:
```json
{
  "stats": {"min": 42.1, "avg": 51.8, "max": 71.4, "count": 5200},
  "rows": [{"ts": 1743600000123, "db_value": 58.3}, ...]
}
```

When `bucket > 0`, `rows` are bucketed `{ts, avg, min, max, count}`.
Stats derived in Python from bucket rows — no second DB query:
- `avg` = weighted average (`sum(avg * count) / sum(count)`)
- `min` = min of bucket mins
- `max` = max of bucket maxes

Empty range → `stats` fields are `null`, `rows` is `[]`.

**Bucketed SQL:**
```sql
SELECT (ts / :bucket) * :bucket AS ts,
       AVG(db_value) AS avg, MIN(db_value) AS min,
       MAX(db_value) AS max, COUNT(*) AS count
FROM readings
WHERE ts BETWEEN :from AND :to
GROUP BY (ts / :bucket)
ORDER BY ts
```

#### `GET /api/readings/export?from=&to=`

Streams CSV using `stream_with_context` — avoids loading all rows into memory.

Headers: `Content-Disposition: attachment; filename="readings-YYYY-MM-DD.csv"`

Format:
```
timestamp_utc,ts_ms,db_value
2026-04-12T10:00:00.123Z,1744452000123,58.3
```

#### `GET /api/health`

Three states:

| Status | Condition | `last_reading_ts` | `seconds_since_last` |
|---|---|---|---|
| `"starting"` | No rows in DB | `null` | `null` |
| `"ok"` | Last reading < 30s ago | ms timestamp | integer |
| `"stale"` | Last reading ≥ 30s ago | ms timestamp | integer |

### Step 3 — Frontend layout

Single HTML page, no build step. CDN dependencies (loaded from jsDelivr):
- Chart.js v4
- chartjs-adapter-date-fns v3

```
+--------------------------------------------------+
|  Sound Level Monitor          [last reading: 2s] |
+--------------------------------------------------+
|  [1h] [6h] [24h] [7d] [Custom: from─to] [Go]    |
+--------------------------------------------------+
|          Chart.js line chart (time × dB)         |
+--------------------------------------------------+
|  Min: 42.1 dB  |  Avg: 58.3 dB  |  Max: 71.4 dB |
+--------------------------------------------------+
|                   [Export CSV]                   |
+--------------------------------------------------+
```

### Step 4 — app.js behaviour

- Time presets with bucket sizes (ms): `1h→raw`, `6h→30_000`, `24h→60_000`, `7d→300_000`
- `ts` used directly on Chart.js time axis (already in ms)
- Stats bar reads `response.stats` — never aggregates `rows` directly
- Export: `window.location.href = '/api/readings/export?from=...&to=...'`
- Health poll every 10s → updates header badge colour (green/amber)
- Auto-refresh chart every 30s

## Verification

```bash
cd phase3_visualizer
pip install -r requirements.txt
python visualizer.py

open http://localhost:5000

# Verify endpoints
curl "http://localhost:5000/api/health"
# expect: {"status": "starting"|"ok"|"stale", ...}

curl "http://localhost:5000/api/readings?from=0&to=9999999999999&bucket=60000"
# expect: {"stats": {...}, "rows": [...]}

curl "http://localhost:5000/api/readings/export?from=0&to=9999999999999" -o test.csv
# expect: CSV file with headers and data rows

# UI checks
# - Chart renders with data points
# - Time range buttons reload chart
# - Stats bar shows correct min/avg/max
# - Export CSV button downloads file
# - Header badge updates every 10s
```
