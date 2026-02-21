# Hidden ROI Demo: Stop Dashboard Hopping with One Incident Report

This repo demonstrates:

- A tiny app that intentionally throws production-style errors.
- Multiple synthetic dashboards that each signal different slices of the same failures.
- One centralized report that aggregates and deduplicates those dashboards.
- Hidden ROI in team health: fewer context switches and more uninterrupted focus time.

## Web App (Recommended)

Run a local UI that generates data and displays everything in one place:

```bash
python3 frontend/server.py --port 8080
```

Then open `http://127.0.0.1:8080`.

The UI lets you:

- Generate synthetic incidents
- Open individual dashboard feeds from direct links
- Start on the dashboard with the most alerts, then step through others
- End on a unified deduplicated dashboard and centralized report
- See context-switch and focus-time recovery in the same screen

Dashboard count is dynamic per seed and run volume. Depending on incident mix, you can see 2, 3, or 4 active source dashboards.

## Script Flow (Optional)

## 1) Generate synthetic failures

```bash
python3 app/chaos_orders.py --requests 500 --seed 42
```

This writes logs to `logs/chaos_orders.jsonl`.

## 2) Create multiple dashboard feeds

```bash
python3 tools/build_dashboard_feeds.py --log logs/chaos_orders.jsonl --out dashboards
```

This generates:

- `dashboards/app_observability.json`
- `dashboards/payments_command_center.json`
- `dashboards/customer_experience_watch.json`
- `dashboards/identity_schema_watch.json` (when active)

Only dashboards with incident volume above threshold are emitted for each run, so output is dynamic by seed.

## 3) Generate one centralized report

```bash
python3 tools/centralized_incident_report.py --dashboards dashboards --report reports/centralized_incident_report.md
```

This outputs a unified report at `reports/centralized_incident_report.md` with:

- cross-dashboard duplicate incidents
- a single unified incident queue
- estimated context switches avoided
- estimated focus time recovered

## Why this is "hidden ROI"

Most ROI models only show direct financial outcomes. This demo models the less visible cost to responders:

- How many dashboard switches disappear after alert deduplication.
- How many minutes/hours of focus time are recovered.
- How many deep-work triage blocks are regained.

Optional: `python3 tools/auto_rca.py --log logs/chaos_orders.jsonl --top 5` still generates the deeper RCA view at `reports/automated_rca_report.md`.
