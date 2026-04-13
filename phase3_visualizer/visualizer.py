#!/usr/bin/env python3
"""
UT353B Flask web dashboard — visualizes sound level history from SQLite.

Usage:
    python visualizer.py       # starts on http://localhost:5000

Config (env vars):
    DB_PATH  — path to SQLite file (default: ../data/readings.db)
    PORT     — server port (default: 5000)
"""

import os
import sqlite3
import time
from datetime import datetime, timezone

from flask import Flask, Response, jsonify, request, stream_with_context

DB_PATH = os.environ.get("DB_PATH", "../data/readings.db")
PORT    = int(os.environ.get("PORT", "5000"))

app = Flask(__name__, static_folder="static", static_url_path="")

RAW_MAX_RANGE_MS = 3_600_000  # 1 hour


# ── DB helpers ────────────────────────────────────────────────────────────────

def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


# ── Routes ────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return app.send_static_file("index.html")


@app.route("/api/health")
def health():
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT ts FROM readings ORDER BY ts DESC LIMIT 1"
        ).fetchone()
    finally:
        conn.close()

    if row is None:
        return jsonify({"status": "starting", "last_reading_ts": None, "seconds_since_last": None})

    last_ts = row["ts"]
    seconds_since = int((time.time() * 1000 - last_ts) / 1000)
    status = "ok" if seconds_since < 30 else "stale"
    return jsonify({"status": status, "last_reading_ts": last_ts, "seconds_since_last": seconds_since})


@app.route("/api/readings")
def readings():
    try:
        from_ms = int(request.args["from"])
        to_ms   = int(request.args["to"])
    except (KeyError, ValueError):
        return jsonify({"error": "from and to are required integer ms timestamps"}), 400

    if from_ms >= to_ms:
        return jsonify({"error": "from must be less than to"}), 400

    bucket = int(request.args.get("bucket", 0))

    if bucket == 0 and (to_ms - from_ms) > RAW_MAX_RANGE_MS:
        return jsonify({"error": "raw range exceeds 1 hour — use bucket parameter"}), 400

    conn = get_db()
    try:
        if bucket > 0:
            rows = conn.execute("""
                SELECT (ts / :bucket) * :bucket AS ts,
                       AVG(db_value) AS avg,
                       MIN(db_value) AS min,
                       MAX(db_value) AS max,
                       COUNT(*)      AS count
                FROM readings
                WHERE ts BETWEEN :from_ms AND :to_ms
                GROUP BY (ts / :bucket)
                ORDER BY ts
            """, {"bucket": bucket, "from_ms": from_ms, "to_ms": to_ms}).fetchall()

            if not rows:
                return jsonify({"stats": {"min": None, "avg": None, "max": None, "count": None}, "rows": []})

            total_count = sum(r["count"] for r in rows)
            stats = {
                "min":   min(r["min"] for r in rows),
                "avg":   sum(r["avg"] * r["count"] for r in rows) / total_count,
                "max":   max(r["max"] for r in rows),
                "count": total_count,
            }
            result_rows = [
                {"ts": r["ts"], "avg": r["avg"], "min": r["min"], "max": r["max"], "count": r["count"]}
                for r in rows
            ]
        else:
            rows = conn.execute("""
                SELECT ts, db_value
                FROM readings
                WHERE ts BETWEEN :from_ms AND :to_ms
                ORDER BY ts
            """, {"from_ms": from_ms, "to_ms": to_ms}).fetchall()

            if not rows:
                return jsonify({"stats": {"min": None, "avg": None, "max": None, "count": None}, "rows": []})

            values = [r["db_value"] for r in rows]
            stats = {
                "min":   min(values),
                "avg":   sum(values) / len(values),
                "max":   max(values),
                "count": len(values),
            }
            result_rows = [{"ts": r["ts"], "db_value": r["db_value"]} for r in rows]
    finally:
        conn.close()

    return jsonify({"stats": stats, "rows": result_rows})


@app.route("/api/readings/export")
def export():
    try:
        from_ms = int(request.args["from"])
        to_ms   = int(request.args["to"])
    except (KeyError, ValueError):
        return jsonify({"error": "from and to are required integer ms timestamps"}), 400

    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    filename = f"readings-{date_str}.csv"

    def generate():
        yield "timestamp_utc,ts_ms,db_value\n"
        conn = get_db()
        try:
            cursor = conn.execute("""
                SELECT ts, db_value
                FROM readings
                WHERE ts BETWEEN :from_ms AND :to_ms
                ORDER BY ts
            """, {"from_ms": from_ms, "to_ms": to_ms})
            for row in cursor:
                dt = datetime.fromtimestamp(row["ts"] / 1000, tz=timezone.utc)
                yield f"{dt.strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3]}Z,{row['ts']},{row['db_value']}\n"
        finally:
            conn.close()

    return Response(
        stream_with_context(generate()),
        mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print(f"Database: {os.path.abspath(DB_PATH)}")
    print(f"Starting on http://localhost:{PORT}")
    app.run(host="0.0.0.0", port=PORT, debug=False)
