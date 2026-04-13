# Sound Level Stats

Console utility and persistent data pipeline for a UNI-T UT353B Bluetooth noise meter.

```
UT353B → phase1_reader/ → SQLite → phase2_pusher/ → Grafana Cloud
                                 → phase3_visualizer/ → Browser
```

---

## Requirements

- Python 3.11 or newer (3.12 recommended)
- UNI-T UT353B Bluetooth noise meter, powered on and in range
- macOS or Linux with Bluetooth support

---

## monitor.py — Console Monitor

Connects to the UT353B and prints live dB readings to the terminal. Useful for quickly checking the device is working.

### Setup

```bash
pip install -r requirements.txt
```

### Usage

```bash
# Auto-scan: scans for UT353BT in range (up to 10 seconds)
python monitor.py

# Direct connect: skip scan, connect by MAC address (faster)
python monitor.py E8:D0:3C:AF:EC:AF
```

### Output

```
Scanning for UT353BT...
Found UT353BT [E8:D0:3C:AF:EC:AF]
Connected. Streaming readings (Ctrl+C to stop)...

[14:23:01.123]    58.3 dBA  [next avg → 1m:  47s | 5m: 4m12s]
[14:23:01.373]    57.9 dBA  [next avg → 1m:  46s | 5m: 4m11s]
```

Every **1 minute**, a rolling average is printed:
```
  ── 1-min avg [14:24:00]:    57.4 dBA  (238 samples)
```

Every **5 minutes**, a rolling average over the full 5-minute window is printed:
```
  ══ 5-min avg [14:25:00]:    58.1 dBA  (1190 samples)
```

Press `Ctrl+C` to stop. Reconnects automatically if the device drops.

---

## Phase 1 — reader.py (BLE → SQLite)

Reads the UT353B continuously and stores every reading to SQLite. Runs as a long-lived background process.

### Setup

```bash
cd phase1_reader
pip install -r requirements.txt
```

### Usage

```bash
# Auto-scan
python reader.py

# Direct connect (recommended — skips 10s scan)
python reader.py E8:D0:3C:AF:EC:AF
```

### Config

| Env var  | Default               | Description              |
|----------|-----------------------|--------------------------|
| `DB_PATH`| `../data/readings.db` | Path to SQLite database  |

```bash
DB_PATH=/var/data/readings.db python reader.py E8:D0:3C:AF:EC:AF
```

### What it does

- Creates `../data/readings.db` (and the `data/` directory) on first run
- Stores every BLE notification: ~4 readings per second
- Timestamps captured at packet arrival (millisecond precision)
- Batches inserts every 1 second to avoid excessive SQLite writes
- On `Ctrl+C`: flushes remaining buffer, prints total readings saved
- Reconnects automatically on BLE drop (retries every 5 seconds)

### Database schema

```sql
CREATE TABLE readings (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        INTEGER NOT NULL,   -- Unix epoch milliseconds
    db_value  REAL    NOT NULL
);
```

### Verify it's working

```bash
sqlite3 ../data/readings.db "SELECT COUNT(*), MIN(db_value), MAX(db_value) FROM readings;"
# expect: row count growing, dB values in valid range (30–130)
```

---

## Phase 2 — pusher.py (SQLite → Grafana Cloud)

Reads from SQLite, aggregates into 1-second buckets, and pushes to Grafana Cloud every 5 seconds. Runs independently from reader.py.

Survives internet outages — when connectivity returns it automatically pushes all missed data.

### Setup

```bash
cd phase2_pusher
pip install -r requirements.txt
```

### Grafana Cloud credentials

1. `grafana.com` → My Account → Stacks → [your stack] → **Prometheus** → Details
   - Copy the **Instance ID** (numeric) → `GRAFANA_USER`
   - Copy the **Remote Write Endpoint** URL, replace `/api/prom/push` with `/api/v1/push/influx/write` → `GRAFANA_URL`
2. My Account → Security → **Access Policies** → Create access policy
   - Scope: `metrics:write` only
   - Add token → copy it once → `GRAFANA_TOKEN`

### Usage

```bash
GRAFANA_URL=https://<stack>.grafana.net/api/v1/push/influx/write \
GRAFANA_USER=<instance-id> \
GRAFANA_TOKEN=<token> \
python pusher.py
```

### Config

| Env var         | Required | Default               | Description                        |
|-----------------|----------|-----------------------|------------------------------------|
| `GRAFANA_URL`   | yes      | —                     | Full Mimir InfluxDB endpoint       |
| `GRAFANA_USER`  | yes      | —                     | Metrics Instance ID (numeric)      |
| `GRAFANA_TOKEN` | yes      | —                     | Access Policy token (metrics:write)|
| `DEVICE_LABEL`  | no       | `ut353b`              | Value for `device=` tag            |
| `DB_PATH`       | no       | `../data/readings.db` | Path to SQLite database            |
| `PUSH_INTERVAL` | no       | `5`                   | Seconds between push cycles        |

### What it does

- Aggregates raw readings into 1-second average buckets
- Pushes via InfluxDB line protocol: `sound_level,device=ut353b value=58.3 <ts_ns>`
- Tracks last successfully pushed timestamp in a `push_state` table in the same SQLite DB
- On push failure: logs error, retries same data next cycle (no data loss)
- Verify in Grafana: Explore → Metrics → `sound_level{device="ut353b"}`

---

## Running all phases together

```bash
# Terminal 1 — read from device
cd phase1_reader && python reader.py E8:D0:3C:AF:EC:AF

# Terminal 2 — push to Grafana Cloud
cd phase2_pusher && GRAFANA_URL=... GRAFANA_USER=... GRAFANA_TOKEN=... python pusher.py

# Terminal 3 — local web dashboard (phase 3)
cd phase3_visualizer && python visualizer.py
# open http://localhost:5000
```

---

## Running as systemd services (Linux)

To run reader.py and pusher.py as persistent background services that start on boot:

### 1. Create a dedicated user (optional but recommended)

```bash
sudo useradd --system --no-create-home sound-stats
sudo usermod -aG bluetooth sound-stats
```

### 2. reader.service

Create `/etc/systemd/system/sound-reader.service`:

```ini
[Unit]
Description=UT353B BLE reader — writes sound levels to SQLite
After=bluetooth.target
Wants=bluetooth.target

[Service]
Type=simple
User=sound-stats
WorkingDirectory=/opt/sound-level-stats/phase1_reader
ExecStart=/opt/sound-level-stats/.venv/bin/python reader.py E8:D0:3C:AF:EC:AF
Environment=DB_PATH=/var/lib/sound-stats/readings.db
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
```

### 3. pusher.service

Create `/etc/systemd/system/sound-pusher.service`:

```ini
[Unit]
Description=UT353B pusher — SQLite to Grafana Cloud
After=network-online.target sound-reader.service
Wants=network-online.target

[Service]
Type=simple
User=sound-stats
WorkingDirectory=/opt/sound-level-stats/phase2_pusher
ExecStart=/opt/sound-level-stats/.venv/bin/python pusher.py
Environment=DB_PATH=/var/lib/sound-stats/readings.db
Environment=GRAFANA_URL=https://<stack>.grafana.net/api/v1/push/influx/write
Environment=GRAFANA_USER=<instance-id>
Environment=GRAFANA_TOKEN=<token>
Environment=DEVICE_LABEL=ut353b
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
```

### 4. Enable and start

```bash
# Create data directory
sudo mkdir -p /var/lib/sound-stats
sudo chown sound-stats:sound-stats /var/lib/sound-stats

# Reload systemd and enable services
sudo systemctl daemon-reload
sudo systemctl enable sound-reader sound-pusher
sudo systemctl start sound-reader sound-pusher
```

### 5. Useful commands

```bash
# Check status
sudo systemctl status sound-reader
sudo systemctl status sound-pusher

# View live logs
sudo journalctl -fu sound-reader
sudo journalctl -fu sound-pusher

# Restart a service
sudo systemctl restart sound-reader
```

> **Tip:** Store Grafana credentials in `/etc/sound-stats.env` (chmod 600, owned by root) and use `EnvironmentFile=/etc/sound-stats.env` in the service file instead of hardcoding them.

---

## Troubleshooting

**Device not found during scan**
- Make sure the UT353B is powered on
- Keep the device within ~5 metres
- On macOS, grant Bluetooth access to your terminal in System Preferences → Privacy & Security → Bluetooth

**`ModuleNotFoundError: No module named 'bleak'`**
- Activate the virtual environment: `source .venv/bin/activate`
- Re-run `pip install -r requirements.txt`

**`ERROR: missing env vars: GRAFANA_URL, GRAFANA_USER, GRAFANA_TOKEN`**
- Export the required environment variables before running pusher.py

**Readings stop appearing but script stays running**
- The device may have disconnected; the script will retry automatically
- Check the UT353B battery

**pusher.py logs push errors repeatedly**
- Check internet connectivity
- Verify `GRAFANA_URL`, `GRAFANA_USER`, `GRAFANA_TOKEN` are correct
- All readings are safely buffered in SQLite and will be pushed when the issue is resolved
