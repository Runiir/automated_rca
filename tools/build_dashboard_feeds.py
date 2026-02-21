#!/usr/bin/env python3
"""
Create multiple synthetic dashboard feeds from one incident stream.

This intentionally produces overlap across dashboards to simulate alert thrash
and context-switching during incident response.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, Iterable, List


def now_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def load_jsonl(path: Path) -> List[Dict[str, object]]:
    rows: List[Dict[str, object]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
    return rows


def normalize_message(msg: str) -> str:
    text = msg.lower()
    text = re.sub(r"ord-\d+", "ord-*", text)
    text = re.sub(r"cust-\d+", "cust-*", text)
    text = re.sub(r"\d+(\.\d+)?", "#", text)
    return text.strip()


def stack_frame(stack_trace: str) -> str:
    candidate = "unknown_frame"
    for line in str(stack_trace).splitlines():
        if "chaos_orders.py" in line and "in " in line:
            candidate = line.strip().split(" in ", 1)[-1]
    return candidate


def incident_key(record: Dict[str, object]) -> str:
    et = str(record.get("error_type", "UnknownError"))
    msg = normalize_message(str(record.get("error_message", "")))
    frame = stack_frame(str(record.get("stack_trace", "")))
    return f"{et}|{msg}|{frame}"


def severity(error_type: str) -> str:
    if error_type in {"RuntimeError", "TimeoutError", "ConnectionError"}:
        return "critical"
    if error_type in {"ValueError", "PermissionError"}:
        return "high"
    if error_type in {"KeyError"}:
        return "medium"
    return "low"


def build_alert(dashboard: str, prefix: str, idx: int, r: Dict[str, object]) -> Dict[str, object]:
    et = str(r.get("error_type", "UnknownError"))
    return {
        "dashboard": dashboard,
        "alert_id": f"{prefix}-{idx:05d}",
        "incident_key": incident_key(r),
        "title": f"{et} on checkout",
        "severity": severity(et),
        "timestamp": r.get("timestamp"),
        "service": r.get("service"),
        "order_id": r.get("order_id"),
        "error_type": et,
        "error_message": r.get("error_message"),
        "metadata": {
            "release": r.get("release"),
            "experiment": r.get("experiment"),
            "region": r.get("region"),
            "customer_tier": r.get("customer_tier"),
            "payment_gateway": r.get("payment_gateway"),
            "cart_value": r.get("cart_value"),
        },
    }


def write_dashboard(path: Path, name: str, description: str, alerts: List[Dict[str, object]]) -> None:
    payload = {
        "dashboard": name,
        "description": description,
        "generated_at": now_iso(),
        "alert_count": len(alerts),
        "unique_incidents": len({a["incident_key"] for a in alerts}),
        "alerts": alerts,
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def signal_snapshot(alerts: Iterable[Dict[str, object]]) -> str:
    ctr = Counter(a["error_type"] for a in alerts)
    top = ctr.most_common(3)
    if not top:
        return "no alerts"
    return ", ".join(f"{name}={count}" for name, count in top)


@dataclass
class DashboardSpec:
    name: str
    prefix: str
    description: str
    min_alerts: int
    include: Callable[[Dict[str, object]], bool]


def dashboard_specs() -> List[DashboardSpec]:
    return [
        DashboardSpec(
            name="app_observability",
            prefix="app",
            description="Engineering dashboard for app and infrastructure errors.",
            min_alerts=3,
            include=lambda r: str(r.get("error_type"))
            in {"TimeoutError", "RuntimeError", "ConnectionError", "KeyError"},
        ),
        DashboardSpec(
            name="payments_command_center",
            prefix="pay",
            description="Payments dashboard for gateway, risk, and checkout settlement errors.",
            min_alerts=3,
            include=lambda r: str(r.get("error_type")) in {"ValueError", "PermissionError"}
            or str(r.get("payment_gateway")) == "legacy-pay",
        ),
        DashboardSpec(
            name="customer_experience_watch",
            prefix="cx",
            description="Customer experience dashboard for user-facing and regional anomalies.",
            min_alerts=30,
            include=lambda r: str(r.get("region")) in {"eu-west", "ap-south"}
            or str(r.get("customer_tier")) == "enterprise"
            or str(r.get("error_type")) == "KeyError",
        ),
        DashboardSpec(
            name="identity_schema_watch",
            prefix="id",
            description="Identity/schema dashboard for contract and profile-field regressions.",
            min_alerts=2,
            include=lambda r: str(r.get("error_type")) == "KeyError"
            or "credit_band" in str(r.get("error_message", "")),
        ),
    ]


def build_feeds(log_path: Path, out_dir: Path) -> Dict[str, object]:
    rows = load_jsonl(log_path)
    errors = [r for r in rows if str(r.get("event")) == "error"]
    if not errors:
        raise ValueError("No error events found in log input.")

    out_dir.mkdir(parents=True, exist_ok=True)
    # Remove old feeds to keep each run seed-accurate (2/3/4 active dashboards).
    for file in out_dir.glob("*.json"):
        file.unlink()

    summary: Dict[str, object] = {}
    for spec in dashboard_specs():
        alerts = [
            build_alert(spec.name, spec.prefix, i + 1, r)
            for i, r in enumerate(errors)
            if spec.include(r)
        ]
        if len(alerts) < spec.min_alerts:
            continue
        write_dashboard(
            out_dir / f"{spec.name}.json",
            spec.name,
            spec.description,
            alerts,
        )
        summary[spec.name] = {
            "alerts": len(alerts),
            "signal_snapshot": signal_snapshot(alerts),
        }

    if not summary:
        # Safety fallback so UI and report always have at least one active board.
        fallback_spec = DashboardSpec(
            name="incident_overview_watch",
            prefix="all",
            description="Fallback dashboard with all incidents for this run.",
            min_alerts=1,
            include=lambda _: True,
        )
        alerts = [
            build_alert(fallback_spec.name, fallback_spec.prefix, i + 1, r)
            for i, r in enumerate(errors)
            if fallback_spec.include(r)
        ]
        write_dashboard(
            out_dir / f"{fallback_spec.name}.json",
            fallback_spec.name,
            fallback_spec.description,
            alerts,
        )
        summary[fallback_spec.name] = {
            "alerts": len(alerts),
            "signal_snapshot": signal_snapshot(alerts),
        }

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Build multiple dashboard feeds from logs.")
    parser.add_argument(
        "--log",
        type=Path,
        default=Path("logs/chaos_orders.jsonl"),
        help="Input JSONL log path.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("dashboards"),
        help="Output dashboard directory.",
    )
    args = parser.parse_args()

    summary = build_feeds(args.log, args.out)

    print("Dashboard feeds generated:")
    for dashboard, data in sorted(
        summary.items(), key=lambda item: int(item[1]["alerts"]), reverse=True
    ):
        print(
            f"- {args.out / f'{dashboard}.json'} "
            f"({data['alerts']} alerts | {data['signal_snapshot']})"
        )


if __name__ == "__main__":
    main()
