#!/usr/bin/env python3
"""
UT353B BLE reader — stores every dB reading to SQLite.

Usage:
    python reader.py              # auto-scan for UT353BT (up to 10s)
    python reader.py <MAC>        # connect directly, skip scan

Config:
    DB_PATH  — path to SQLite file (default: ../data/readings.db)
"""

import asyncio
import os
import re
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakDeviceNotFoundError, BleakError

DEVICE_NAME   = "UT353BT"
UUID_NOTIFY   = "0000ff02-0000-1000-8000-00805f9b34fb"
UUID_WRITE    = "0000ff01-0000-1000-8000-00805f9b34fb"
COMMAND       = b"^"
SEND_INTERVAL = 0.25  # seconds

RE_DB = re.compile(rb"(\d{1,3}\.\d{1,3})dBA")

_buffer: list = []
_total_saved: int = 0


# ── SQLite ────────────────────────────────────────────────────────────────────

def open_db(path: str) -> sqlite3.Connection:
    db_path = Path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS readings (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            ts        INTEGER NOT NULL,
            db_value  REAL    NOT NULL
        ) STRICT
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_readings_ts ON readings (ts)")
    conn.commit()
    return conn


def flush(conn: sqlite3.Connection, batch: list) -> int:
    if not batch:
        return 0
    conn.executemany("INSERT INTO readings (ts, db_value) VALUES (?, ?)", batch)
    conn.commit()
    return len(batch)


# ── BLE ───────────────────────────────────────────────────────────────────────

async def find_device() -> str:
    print(f"Scanning for {DEVICE_NAME}...", flush=True)
    device = await BleakScanner.find_device_by_name(DEVICE_NAME, timeout=10.0)
    if device is None:
        print(f"ERROR: {DEVICE_NAME} not found. Make sure the device is on and in range.",
              file=sys.stderr)
        sys.exit(1)
    print(f"Found {device.name} [{device.address}]")
    return device.address


async def batch_writer(conn: sqlite3.Connection, stop_event: asyncio.Event) -> None:
    global _buffer, _total_saved
    while not stop_event.is_set():
        await asyncio.sleep(1)
        batch, _buffer = _buffer, []
        n = flush(conn, batch)
        if n:
            _total_saved += n
            print(f"  Saved {n} readings ({_total_saved} total)", flush=True)


async def run(address: str, conn: sqlite3.Connection, stop_event: asyncio.Event) -> None:
    def on_notify(_sender, data: bytearray) -> None:
        ts = int(time.time() * 1000)
        match = RE_DB.search(bytes(data))
        if match:
            db_value = float(match.group(1))
            _buffer.append((ts, db_value))
            dt = datetime.fromtimestamp(ts / 1000).strftime("%H:%M:%S.%f")[:-3]
            print(f"[{dt}]  {db_value:6.1f} dBA", flush=True)

    writer_task = asyncio.create_task(batch_writer(conn, stop_event))
    try:
        async with BleakClient(address) as client:
            print("Connected. Recording readings (Ctrl+C to stop)...\n", flush=True)
            await client.start_notify(UUID_NOTIFY, on_notify)
            while not stop_event.is_set():
                await client.write_gatt_char(UUID_WRITE, COMMAND, response=False)
                await asyncio.sleep(SEND_INTERVAL)
            await client.stop_notify(UUID_NOTIFY)
    finally:
        writer_task.cancel()
        try:
            await writer_task
        except asyncio.CancelledError:
            pass


# ── Main ──────────────────────────────────────────────────────────────────────

async def main() -> None:
    global _buffer, _total_saved

    db_path = os.environ.get("DB_PATH", "../data/readings.db")
    conn = open_db(db_path)
    print(f"Database: {Path(db_path).resolve()}", flush=True)

    address = sys.argv[1] if len(sys.argv) > 1 else await find_device()

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(__import__("signal").SIGINT, stop_event.set)

    while not stop_event.is_set():
        try:
            await run(address, conn, stop_event)
        except (BleakDeviceNotFoundError, BleakError) as e:
            if stop_event.is_set():
                break
            print(f"BLE error: {e}. Retrying in 5s...", file=sys.stderr)
            await asyncio.sleep(5)

    # Final flush
    batch, _buffer = _buffer, []
    n = flush(conn, batch)
    _total_saved += n
    conn.close()
    print(f"\nStopped. {_total_saved} total readings saved.", file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(main())
