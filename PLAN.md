# Sound Level Stats — Project Overview

## Architecture

```
UT353B → phase1_reader/ → SQLite → phase2_pusher/ → Grafana Cloud
                                 → phase3_visualizer/ → Browser
```

## Phases

| Phase | Folder | Purpose |
|---|---|---|
| 1 | `phase1_reader/` | BLE → SQLite. Reads device, stores every reading. |
| 2 | `phase2_pusher/` | SQLite → Grafana Cloud. Aggregates 1s buckets, pushes metrics. |
| 3 | `phase3_visualizer/` | SQLite → Browser. Flask dashboard with charts and CSV export. |

## Shared Data

All phases share `../data/readings.db` (relative to each phase folder).
Configurable via `DB_PATH` env var.

## Running All Three

```bash
# Terminal 1
cd phase1_reader && python reader.py E8:D0:3C:AF:EC:AF

# Terminal 2
cd phase2_pusher && GRAFANA_URL=... GRAFANA_USER=... GRAFANA_TOKEN=... python pusher.py

# Terminal 3
cd phase3_visualizer && python visualizer.py
# open http://localhost:5000
```

## Detailed Plans

- [Phase 1 — Reader](phase1_reader/PLAN.md)
- [Phase 2 — Pusher](phase2_pusher/PLAN.md)
- [Phase 3 — Visualizer](phase3_visualizer/PLAN.md)
