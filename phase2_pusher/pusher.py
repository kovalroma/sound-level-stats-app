#!/usr/bin/env python3
"""
UT353B SQLite → Grafana Cloud pusher.

Reads readings from SQLite, aggregates into 1-second buckets, and pushes
to Grafana Cloud (Mimir) via InfluxDB line protocol every PUSH_INTERVAL seconds.

Survives internet outages — retries automatically when connectivity returns.

Config (env vars):
    GRAFANA_URL    — Full Mimir InfluxDB endpoint (required)
    GRAFANA_USER   — Metrics Instance ID, numeric (required)
    GRAFANA_TOKEN  — Cloud Access Policy token with metrics:write scope (required)
    DEVICE_LABEL   — Tag value for device= label (default: ut353b)
    DB_PATH        — Path to SQLite file (default: ../data/readings.db)
    PUSH_INTERVAL  — Seconds between push cycles (default: 5)
"""

import os
import sqlite3
import sys
import time


# ── Config ────────────────────────────────────────────────────────────────────

def load_config() -> dict:
    missing = [v for v in ("GRAFANA_URL", "GRAFANA_USER", "GRAFANA_TOKEN")
               if not os.environ.get(v)]
    if missing:
        print(f"ERROR: missing env vars: {', '.join(missing)}", file=sys.stderr)
        sys.exit(1)

    return {
        "url":           os.environ["GRAFANA_URL"],
        "user":          os.environ["GRAFANA_USER"],
        "token":         os.environ["GRAFANA_TOKEN"],
        "device_label":  os.environ.get("DEVICE_LABEL", "ut353b"),
        "db_path":       os.environ.get("DB_PATH", "../data/readings.db"),
        "push_interval": int(os.environ.get("PUSH_INTERVAL", "5")),
    }


# ── SQLite ────────────────────────────────────────────────────────────────────

def open_db(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS push_state (
            key   TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)
    conn.commit()
    return conn


def get_last_pushed_ts(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        "SELECT value FROM push_state WHERE key = 'last_pushed_ts'"
    ).fetchone()
    return int(row["value"]) if row else 0


def set_last_pushed_ts(conn: sqlite3.Connection, ts_ms: int) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO push_state (key, value) VALUES ('last_pushed_ts', ?)",
        (str(ts_ms),),
    )
    conn.commit()


def fetch_buckets(conn: sqlite3.Connection, last_pushed_ts: int, current_second: int) -> list:
    return conn.execute("""
        SELECT
            (ts / 1000) AS bucket_sec,
            AVG(db_value) AS avg_db,
            COUNT(*) AS sample_count
        FROM readings
        WHERE ts > :last_pushed_ts
          AND (ts / 1000) < :current_second
        GROUP BY bucket_sec
        ORDER BY bucket_sec
    """, {"last_pushed_ts": last_pushed_ts, "current_second": current_second}).fetchall()


# ── Grafana push ──────────────────────────────────────────────────────────────

def build_line(bucket_sec: int, avg_db: float, device_label: str) -> str:
    ts_ns = bucket_sec * 1_000_000_000
    return f"sound_level,device={device_label} value={avg_db:.1f} {ts_ns}"


def push_to_grafana(lines: list[str], cfg: dict) -> None:
    import requests
    body = "\n".join(lines)
    resp = requests.post(
        cfg["url"],
        data=body.encode(),
        headers={"Content-Type": "text/plain; charset=utf-8"},
        auth=(cfg["user"], cfg["token"]),
        timeout=10,
    )
    resp.raise_for_status()


# ── Push cycle ────────────────────────────────────────────────────────────────

def push_cycle(conn: sqlite3.Connection, cfg: dict) -> None:
    last_pushed_ts = get_last_pushed_ts(conn)
    current_second = int(time.time())

    buckets = fetch_buckets(conn, last_pushed_ts, current_second)

    if not buckets:
        print("No new readings to push", flush=True)
        return

    lines = [
        build_line(row["bucket_sec"], row["avg_db"], cfg["device_label"])
        for row in buckets
    ]

    push_to_grafana(lines, cfg)

    max_ts_ms = max(row["bucket_sec"] for row in buckets) * 1000
    set_last_pushed_ts(conn, max_ts_ms)

    print(f"Pushed {len(buckets)} buckets "
          f"(ts range: {buckets[0]['bucket_sec']} – {buckets[-1]['bucket_sec']})",
          flush=True)


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    cfg = load_config()
    conn = open_db(cfg["db_path"])
    print(f"Database: {cfg['db_path']}", flush=True)
    print(f"Push interval: {cfg['push_interval']}s  Device label: {cfg['device_label']}",
          flush=True)

    while True:
        try:
            push_cycle(conn, cfg)
        except Exception as e:
            print(f"Push cycle error: {e}", file=sys.stderr)
        time.sleep(cfg["push_interval"])


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
