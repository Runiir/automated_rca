#!/usr/bin/env python3
"""
Single-file server for the incident dashboard demo frontend.

It exposes:
- Static UI at /
- POST /api/run to generate logs + dashboards + centralized report
- GET /api/state to fetch dashboards and aggregated view
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from typing import Dict, List, Set
from urllib.parse import urlparse

THIS_DIR = Path(__file__).resolve().parent
ROOT = THIS_DIR.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.chaos_orders import run_simulation
from tools.build_dashboard_feeds import build_feeds
from tools.centralized_incident_report import central_report


LOG_PATH = ROOT / "logs" / "chaos_orders.jsonl"
DASHBOARD_DIR = ROOT / "dashboards"
REPORT_PATH = ROOT / "reports" / "centralized_incident_report.md"
SUMMARY_PATH = ROOT / "reports" / "centralized_summary.json"

RUN_LOCK = Lock()


def now_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def severity_rank(level: str) -> int:
    return {"critical": 4, "high": 3, "medium": 2, "low": 1}.get(level, 0)


def owning_team(error_type: str) -> str:
    if error_type in {"TimeoutError", "ConnectionError"}:
        return "Platform"
    if error_type == "RuntimeError":
        return "Inventory"
    if error_type in {"ValueError", "PermissionError"}:
        return "Payments"
    if error_type == "KeyError":
        return "Identity"
    return "Checkout"


def load_json(path: Path) -> Dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))


def dashboard_state() -> Dict[str, object]:
    cards: List[Dict[str, object]] = []
    alerts_by_incident: Dict[str, List[Dict[str, object]]] = defaultdict(list)
    dashboards_per_incident: Dict[str, Set[str]] = defaultdict(set)
    all_alerts: List[Dict[str, object]] = []

    for file in sorted(DASHBOARD_DIR.glob("*.json")):
        payload = load_json(file)
        alerts = list(payload.get("alerts", []))
        if not alerts:
            # Keep unified view focused on dashboards that actually have incidents.
            continue
        all_alerts.extend(alerts)

        top_errors = Counter(str(a.get("error_type", "UnknownError")) for a in alerts).most_common(3)
        cards.append(
            {
                "dashboard": payload.get("dashboard", file.stem),
                "file": file.name,
                "feed_url": f"/dashboards/{file.name}",
                "description": payload.get("description", ""),
                "alert_count": payload.get("alert_count", len(alerts)),
                "unique_incidents": payload.get(
                    "unique_incidents", len({a.get("incident_key") for a in alerts})
                ),
                "top_errors": [{"name": name, "count": count} for name, count in top_errors],
                "sample_alerts": alerts[:6],
            }
        )

        for alert in alerts:
            key = str(alert.get("incident_key", "unknown_incident"))
            alerts_by_incident[key].append(alert)
            dashboards_per_incident[key].add(str(alert.get("dashboard", "unknown_dashboard")))

    incident_items = sorted(alerts_by_incident.items(), key=lambda kv: len(kv[1]), reverse=True)
    duplicates = []
    unified = []
    for key, alerts in incident_items:
        dashboards = sorted(dashboards_per_incident[key])
        sample = alerts[0]
        highest = max((str(a.get("severity", "low")) for a in alerts), key=severity_rank)
        duplicates.append(
            {
                "incident_key": key,
                "error_type": sample.get("error_type", "UnknownError"),
                "error_message": sample.get("error_message", ""),
                "alerts_collapsed": len(alerts),
                "dashboards": dashboards,
            }
        )
        unified.append(
            {
                "incident_key": key,
                "error_type": sample.get("error_type", "UnknownError"),
                "severity": highest,
                "alerts_collapsed": len(alerts),
                "dashboards": dashboards,
                "orders_impacted": len({str(a.get("order_id", "")) for a in alerts}),
                "owner": owning_team(str(sample.get("error_type", "UnknownError"))),
            }
        )

    total_alerts = len(all_alerts)
    unique_incidents = len(alerts_by_incident)
    manual_switches = float(total_alerts)
    centralized_switches = float(1 + unique_incidents) if unique_incidents else 0.0
    switches_avoided = max(manual_switches - centralized_switches, 0.0)
    minutes_saved = switches_avoided * 5.5

    cards.sort(key=lambda item: int(item.get("alert_count", 0)), reverse=True)
    active_dashboards = sorted(
        {name for names in dashboards_per_incident.values() for name in names}
    )

    return {
        "dashboard_cards": cards,
        "aggregate": {
            "total_alerts": total_alerts,
            "unique_incidents": unique_incidents,
            "manual_switches": manual_switches,
            "centralized_switches": centralized_switches,
            "switches_avoided": switches_avoided,
            "minutes_saved": minutes_saved,
            "deep_work_blocks": minutes_saved / 25.0,
            "active_dashboards": active_dashboards,
            "active_sources_count": len(active_dashboards),
            "duplicates": duplicates[:10],
            "unified_queue": unified[:10],
        },
    }


def run_pipeline(requests: int, seed: int, top: int) -> Dict[str, object]:
    with RUN_LOCK:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        DASHBOARD_DIR.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)

        run_simulation(LOG_PATH, requests, seed)
        feeds = build_feeds(LOG_PATH, DASHBOARD_DIR)
        central = central_report(DASHBOARD_DIR, REPORT_PATH, top)
        summary = {
            "generated_at": now_iso(),
            "inputs": {"requests": requests, "seed": seed, "top": top},
            "feeds": feeds,
            "central": central,
            "report": str(REPORT_PATH.relative_to(ROOT)),
        }
        SUMMARY_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        return summary


def load_state() -> Dict[str, object]:
    dashboard_data = dashboard_state() if DASHBOARD_DIR.exists() else {"dashboard_cards": [], "aggregate": {}}
    report_md = REPORT_PATH.read_text(encoding="utf-8") if REPORT_PATH.exists() else ""
    summary = load_json(SUMMARY_PATH) if SUMMARY_PATH.exists() else None
    return {
        "generated_at": now_iso(),
        "has_data": bool(dashboard_data["dashboard_cards"]),
        "dashboards": dashboard_data["dashboard_cards"],
        "aggregate": dashboard_data["aggregate"],
        "central_report_markdown": report_md,
        "last_run": summary,
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: object) -> None:
        return

    def _write_json(self, payload: Dict[str, object], code: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _write_file(self, path: Path, content_type: str) -> None:
        if not path.exists():
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return
        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        route = parsed.path
        if route in {"/", "/index.html"}:
            return self._write_file(THIS_DIR / "index.html", "text/html; charset=utf-8")
        if route == "/styles.css":
            return self._write_file(THIS_DIR / "styles.css", "text/css; charset=utf-8")
        if route == "/app.js":
            return self._write_file(THIS_DIR / "app.js", "application/javascript; charset=utf-8")
        if route == "/api/state":
            try:
                return self._write_json(load_state())
            except Exception as exc:
                return self._write_json({"error": str(exc)}, code=500)
        if route.startswith("/dashboards/"):
            file_name = Path(route).name
            file_path = DASHBOARD_DIR / file_name
            return self._write_file(file_path, "application/json; charset=utf-8")
        self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        route = parsed.path
        if route != "/api/run":
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            payload = json.loads(raw.decode("utf-8"))
            requests = max(50, min(int(payload.get("requests", 500)), 4000))
            seed = int(payload.get("seed", 42))
            top = max(3, min(int(payload.get("top", 8)), 20))

            run_summary = run_pipeline(requests=requests, seed=seed, top=top)
            state = load_state()
            self._write_json({"ok": True, "run": run_summary, "state": state}, code=200)
        except Exception as exc:
            self._write_json({"ok": False, "error": str(exc)}, code=500)


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve the incident dashboard frontend.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host")
    parser.add_argument("--port", type=int, default=8080, help="Bind port")
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Frontend available at http://{args.host}:{args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
