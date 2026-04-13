#!/usr/bin/env python3
"""
UT353B console monitor — scans for the device and prints dB readings to stdout.

Usage:
    python monitor.py              # auto-scan for UT353BT
    python monitor.py <MAC>        # connect directly by MAC address
"""

import asyncio
import re
import sys
import time
from collections import deque
from datetime import datetime

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakDeviceNotFoundError, BleakError

DEVICE_NAME = "UT353BT"
UUID_NOTIFY = "0000ff02-0000-1000-8000-00805f9b34fb"
UUID_WRITE  = "0000ff01-0000-1000-8000-00805f9b34fb"
COMMAND     = b"^"
SEND_INTERVAL = 0.25  # seconds

RE_DB = re.compile(rb"(\d{1,3}\.\d{1,3})dBA")

# Rolling windows: store (timestamp_ms, db_value) tuples
readings_1m: deque = deque()
readings_5m: deque = deque()

WINDOW_1M = 60_000   # ms
WINDOW_5M = 300_000  # ms

# Next average timestamps — read by on_notify to render the countdown
next_1m_at: float = 0.0
next_5m_at: float = 0.0


def countdown_str() -> str:
    now = time.time()
    s1 = max(0, int(next_1m_at - now))
    s5 = max(0, int(next_5m_at - now))
    fmt5 = f"{s5 // 60}m{s5 % 60:02d}s" if s5 >= 60 else f"{s5}s"
    return f"  [next avg → 1m: {s1:3d}s | 5m: {fmt5}]"


def record(ts: int, db_value: float) -> None:
    readings_1m.append((ts, db_value))
    readings_5m.append((ts, db_value))


def trim(buf: deque, window_ms: int, now: int) -> None:
    cutoff = now - window_ms
    while buf and buf[0][0] < cutoff:
        buf.popleft()


def avg(buf: deque) -> float:
    return sum(v for _, v in buf) / len(buf)


async def print_averages() -> None:
    """Print 1-minute and 5-minute averages on their respective intervals."""
    global next_1m_at, next_5m_at
    next_1m = time.time() + 60
    next_5m = time.time() + 300
    next_1m_at = next_1m
    next_5m_at = next_5m

    while True:
        now_f = time.time()
        next_tick = min(next_1m, next_5m)
        await asyncio.sleep(max(0, next_tick - now_f))

        now_ms = int(time.time() * 1000)
        now_f  = time.time()

        if now_f >= next_1m:
            trim(readings_1m, WINDOW_1M, now_ms)
            if readings_1m:
                ts_str = datetime.now().strftime("%H:%M:%S")
                print(f"\n  ── 1-min avg [{ts_str}]:  {avg(readings_1m):6.1f} dBA  ({len(readings_1m)} samples)\n")
            next_1m += 60
            next_1m_at = next_1m

        if now_f >= next_5m:
            trim(readings_5m, WINDOW_5M, now_ms)
            if readings_5m:
                ts_str = datetime.now().strftime("%H:%M:%S")
                print(f"\n  ══ 5-min avg [{ts_str}]:  {avg(readings_5m):6.1f} dBA  ({len(readings_5m)} samples)\n")
            next_5m += 300
            next_5m_at = next_5m


async def find_device() -> str:
    print(f"Scanning for {DEVICE_NAME}...", flush=True)
    device = await BleakScanner.find_device_by_name(DEVICE_NAME, timeout=10.0)
    if device is None:
        print(f"ERROR: {DEVICE_NAME} not found. Make sure the device is on and in range.")
        sys.exit(1)
    print(f"Found {device.name} [{device.address}]")
    return device.address


async def run(address: str) -> None:
    def on_notify(_sender, data: bytearray) -> None:
        ts = int(time.time() * 1000)
        match = RE_DB.search(bytes(data))
        if match:
            db_value = float(match.group(1))
            record(ts, db_value)
            ts_str = datetime.fromtimestamp(ts / 1000).strftime("%H:%M:%S.%f")[:-3]
            print(f"[{ts_str}]  {db_value:6.1f} dBA{countdown_str()}")

    async with BleakClient(address) as client:
        print("Connected. Streaming readings (Ctrl+C to stop)...\n")
        await client.start_notify(UUID_NOTIFY, on_notify)

        while True:
            await client.write_gatt_char(UUID_WRITE, COMMAND, response=False)
            await asyncio.sleep(SEND_INTERVAL)


async def main() -> None:
    address = sys.argv[1] if len(sys.argv) > 1 else await find_device()

    asyncio.get_event_loop().create_task(print_averages())

    while True:
        try:
            await run(address)
        except (BleakDeviceNotFoundError, BleakError) as e:
            print(f"BLE error: {e}. Retrying in 5s...")
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            break


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nStopped.")
