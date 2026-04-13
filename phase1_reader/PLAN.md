# Phase 1: reader.py — BLE → SQLite

## Purpose

Connect to the UT353B Bluetooth noise meter, read dB measurements, and store every reading persistently in SQLite. No knowledge of Grafana or visualization.

## Files

```
phase1_reader/
├── reader.py          # BLE → SQLite
└── requirements.txt   # bleak>=0.21.1
```

Shared database: `../data/readings.db` (created on first run).

## SQLite Schema

```sql
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

CREATE TABLE IF NOT EXISTS readings (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        INTEGER NOT NULL,   -- Unix epoch milliseconds
    db_value  REAL    NOT NULL
) STRICT;

CREATE INDEX IF NOT EXISTS idx_readings_ts ON readings (ts);
```

## Steps

### Step 1 — SQLite setup

On startup, open `../data/readings.db` and apply schema above.
Use `sqlite3` (stdlib, synchronous) — no aiosqlite needed.
Create `../data/` directory if it does not exist.

### Step 2 — BLE reading

BLE constants (from reference: https://github.com/koivunen/ut353bt):
- `DEVICE_NAME = "UT353BT"`
- `UUID_NOTIFY = "0000ff02-0000-1000-8000-00805f9b34fb"`
- `UUID_WRITE  = "0000ff01-0000-1000-8000-00805f9b34fb"`
- `COMMAND = b"^"` — sent every 0.25s to trigger measurements
- `RE_DB = re.compile(rb"(\d{1,3}\.\d{1,3})dBA")` — parse response

`on_notify` callback:
- Captures `ts = int(time.time() * 1000)` at packet arrival (not at insert time)
- Extracts `db_value` via `RE_DB`
- Appends `(ts, db_value)` to `_buffer: list`

### Step 3 — Batch writer

Asyncio task runs every 1 second:
- Swaps `_buffer` to empty list atomically
- If non-empty: `executemany("INSERT INTO readings (ts, db_value) VALUES (?, ?)", batch)`
- Commit

### Step 4 — CLI and config

```bash
python reader.py              # auto-scan for UT353BT (up to 10s)
python reader.py <MAC>        # connect directly, skip scan
```

Config:
- `DB_PATH` env var — path to SQLite file (default: `../data/readings.db`)

### Step 5 — Graceful shutdown

On SIGINT/Ctrl+C:
1. Stop BLE notify
2. Flush remaining `_buffer` to SQLite
3. Close DB connection
4. Print `Stopped. {n} total readings saved.` to stderr

### Retry loop

Catches `BleakDeviceNotFoundError` and `BleakError`, retries every 5 seconds.
Same pattern as `monitor.py`.

## Verification

```bash
cd phase1_reader
pip install -r requirements.txt
python reader.py E8:D0:3C:AF:EC:AF
# wait 10 seconds, Ctrl+C

sqlite3 ../data/readings.db "SELECT COUNT(*), MIN(db_value), MAX(db_value) FROM readings;"
# expect: ~40 rows, valid dB range (30–130)

sqlite3 ../data/readings.db "SELECT ts, db_value FROM readings ORDER BY ts DESC LIMIT 5;"
# expect: ms timestamps (13 digits), 4 distinct rows per second
```
