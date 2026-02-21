#!/usr/bin/env python3
"""
Aggregate multiple dashboard feeds into one centralized incident report.

Goal: show how one report reduces dashboard hopping and context switching.
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Set


@dataclass
class Alert:
    dashboard: str
    alert_id: str
    incident_key: str
    title: str
    severity: str
    timestamp: str
    order_id: str
    error_type: str
    error_message: str
    metadata: Dict[str, object]

    @classmethod
    def from_dict(cls, item: Dict[str, object]) -> "Alert":
        return cls(
            dashboard=str(item.get("dashboard", "unknown_dashboard")),
            alert_id=str(item.get("alert_id", "unknown_alert")),
            incident_key=str(item.get("incident_key", "unknown_incident")),
            title=str(item.get("title", "unknown_title")),
            severity=str(item.get("severity", "low")),
            timestamp=str(item.get("timestamp", "")),
            order_id=str(item.get("order_id", "")),
            error_type=str(item.get("error_type", "UnknownError")),
            error_message=str(item.get("error_message", "")),
            metadata=dict(item.get("metadata", {})),
        )


def load_dashboard(path: Path) -> List[Alert]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    alerts = [Alert.from_dict(item) for item in payload.get("alerts", [])]
    return alerts


def severity_rank(level: str) -> int:
    order = {"critical": 4, "high": 3, "medium": 2, "low": 1}
    return order.get(level, 0)


def owning_team(error_type: str) -> str:
    if error_type in {"TimeoutError", "ConnectionError"}:
        return "Platform"
    if error_type in {"RuntimeError"}:
        return "Inventory"
    if error_type in {"ValueError", "PermissionError"}:
        return "Payments"
    if error_type in {"KeyError"}:
        return "Identity"
    return "Checkout"


def central_report(dashboard_dir: Path, output: Path, top: int) -> Dict[str, float]:
    files = sorted(dashboard_dir.glob("*.json"))
    if not files:
        raise ValueError(f"No dashboard JSON files found in {dashboard_dir}")

    all_alerts: List[Alert] = []
    by_dashboard: Dict[str, List[Alert]] = defaultdict(list)
    for file in files:
        alerts = load_dashboard(file)
        all_alerts.extend(alerts)
        if alerts:
            by_dashboard[alerts[0].dashboard].extend(alerts)

    if not all_alerts:
        raise ValueError("Dashboards were loaded but contain no alerts.")

    incidents: Dict[str, List[Alert]] = defaultdict(list)
    dashboards_per_incident: Dict[str, Set[str]] = defaultdict(set)
    for alert in all_alerts:
        incidents[alert.incident_key].append(alert)
        dashboards_per_incident[alert.incident_key].add(alert.dashboard)

    total_alerts = len(all_alerts)
    unique_incidents = len(incidents)
    manual_switches = float(total_alerts)
    centralized_switches = float(1 + unique_incidents)
    switches_avoided = max(manual_switches - centralized_switches, 0.0)
    minutes_saved = switches_avoided * 5.5
    deep_work_blocks = minutes_saved / 25.0

    lines: List[str] = []
    lines.append("# Centralized Incident Report")
    lines.append("")
    lines.append("## Why This Exists")
    lines.append(
        "Three dashboards signal overlapping failures. This report merges them into one queue "
        "so responders do not bounce between tools."
    )
    lines.append("")
    lines.append("## Dashboard Snapshot")
    for dash, alerts in sorted(by_dashboard.items(), key=lambda kv: len(kv[1]), reverse=True):
        local_unique = len({a.incident_key for a in alerts})
        lines.append(f"- {dash}: {len(alerts)} alerts, {local_unique} unique incidents")
    lines.append("")
    lines.append("## Context Switching Impact")
    lines.append(f"- Raw alerts across dashboards: {total_alerts}")
    lines.append(f"- Unique incidents after aggregation: {unique_incidents}")
    lines.append(f"- Estimated switches without aggregation: {manual_switches:.0f}")
    lines.append(f"- Estimated switches with centralized report: {centralized_switches:.0f}")
    lines.append(f"- Switches avoided: {switches_avoided:.0f}")
    lines.append(f"- Time recovered: {minutes_saved:.0f} minutes ({minutes_saved / 60.0:.1f} hours)")
    lines.append(f"- Deep-work blocks recovered (25 min): {deep_work_blocks:.1f}")
    lines.append("")
    lines.append("## Duplicate Signals (Cross-Dashboard)")

    duplicate_ranked = sorted(
        [
            (key, alerts)
            for key, alerts in incidents.items()
            if len(dashboards_per_incident[key]) > 1
        ],
        key=lambda kv: len(kv[1]),
        reverse=True,
    )
    if not duplicate_ranked:
        lines.append("- No cross-dashboard duplicates found.")
    else:
        for i, (key, alerts) in enumerate(duplicate_ranked[:top], start=1):
            dashboards = sorted(dashboards_per_incident[key])
            sample = alerts[0]
            lines.append(
                f"- {i}. {sample.error_type}: {sample.error_message} "
                f"| alerts={len(alerts)} | dashboards={', '.join(dashboards)}"
            )
    lines.append("")
    lines.append("## Unified Incident Queue")
    incident_ranked = sorted(incidents.items(), key=lambda kv: len(kv[1]), reverse=True)
    for i, (key, alerts) in enumerate(incident_ranked[:top], start=1):
        sample = alerts[0]
        highest = max((a.severity for a in alerts), key=severity_rank)
        dashboards = sorted({a.dashboard for a in alerts})
        order_ids = len({a.order_id for a in alerts})
        team = owning_team(sample.error_type)
        lines.append(f"### {i}. {sample.error_type} ({highest})")
        lines.append(f"- Incident key: `{key}`")
        lines.append(f"- Alerts collapsed: {len(alerts)}")
        lines.append(f"- Dashboards collapsed: {', '.join(dashboards)}")
        lines.append(f"- Orders impacted: {order_ids}")
        lines.append(f"- Suggested owner: {team}")
        lines.append("")

    lines.append("## Workflow Recommendation")
    lines.append("- Triage only from this centralized queue.")
    lines.append("- Open source dashboards only after ownership is assigned.")
    lines.append("- Keep one incident thread per incident key.")
    lines.append("")

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines), encoding="utf-8")

    return {
        "total_alerts": float(total_alerts),
        "unique_incidents": float(unique_incidents),
        "switches_avoided": switches_avoided,
        "minutes_saved": minutes_saved,
        "deep_work_blocks": deep_work_blocks,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate centralized report from dashboard feeds.")
    parser.add_argument(
        "--dashboards",
        type=Path,
        default=Path("dashboards"),
        help="Directory containing dashboard JSON files.",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=Path("reports/centralized_incident_report.md"),
        help="Output markdown report path.",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=8,
        help="Number of top incidents to include in duplicate and unified sections.",
    )
    args = parser.parse_args()

    summary = central_report(args.dashboards, args.report, args.top)
    print("Centralized report generated")
    print(f"Report: {args.report}")
    print(
        "Switching impact: "
        f"alerts={summary['total_alerts']:.0f}, "
        f"unique_incidents={summary['unique_incidents']:.0f}, "
        f"switches_avoided={summary['switches_avoided']:.0f}, "
        f"time_saved={summary['minutes_saved']:.0f}min"
    )


if __name__ == "__main__":
    main()
