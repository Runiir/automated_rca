#!/usr/bin/env python3
"""
Automated RCA with hidden ROI focused on incident-tracker cognitive health.

Input: JSONL logs from app/chaos_orders.py
Output: console summary + markdown report
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from statistics import mean
from typing import Dict, Iterable, List, Tuple


RCA_FIELDS = ["release", "experiment", "region", "payment_gateway", "customer_tier"]


@dataclass
class ErrorEvent:
    order_id: str
    error_type: str
    error_message: str
    stack_trace: str
    cart_value: float
    release: str
    experiment: str
    region: str
    payment_gateway: str
    customer_tier: str

    @classmethod
    def from_record(cls, r: Dict[str, object]) -> "ErrorEvent":
        return cls(
            order_id=str(r.get("order_id", "")),
            error_type=str(r.get("error_type", "UnknownError")),
            error_message=str(r.get("error_message", "")),
            stack_trace=str(r.get("stack_trace", "")),
            cart_value=float(r.get("cart_value", 0.0)),
            release=str(r.get("release", "unknown")),
            experiment=str(r.get("experiment", "unknown")),
            region=str(r.get("region", "unknown")),
            payment_gateway=str(r.get("payment_gateway", "unknown")),
            customer_tier=str(r.get("customer_tier", "unknown")),
        )


def normalize_message(msg: str) -> str:
    text = msg.lower()
    text = re.sub(r"ord-\d+", "ord-*", text)
    text = re.sub(r"cust-\d+", "cust-*", text)
    text = re.sub(r"\d+(\.\d+)?", "#", text)
    return text.strip()


def first_relevant_frame(stack_trace: str) -> str:
    candidate = ""
    for line in stack_trace.splitlines():
        if "chaos_orders.py" in line and "in " in line:
            part = line.strip().split(" in ", 1)[-1]
            candidate = part
    return candidate or "unknown_frame"


def fingerprint(e: ErrorEvent) -> str:
    return "|".join(
        [
            e.error_type,
            normalize_message(e.error_message),
            first_relevant_frame(e.stack_trace),
        ]
    )


def load_jsonl(path: Path) -> List[Dict[str, object]]:
    rows: List[Dict[str, object]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
    return rows


def cluster_events(errors: Iterable[ErrorEvent]) -> Dict[str, List[ErrorEvent]]:
    clusters: Dict[str, List[ErrorEvent]] = defaultdict(list)
    for e in errors:
        clusters[fingerprint(e)].append(e)
    return clusters


def baseline_distribution(records: List[Dict[str, object]], field: str) -> Dict[str, float]:
    ctr = Counter(str(r.get(field, "unknown")) for r in records)
    total = sum(ctr.values()) or 1
    return {k: v / total for k, v in ctr.items()}


def dominant_signal(
    events: List[ErrorEvent], records: List[Dict[str, object]]
) -> List[Tuple[str, str, float, float]]:
    signals: List[Tuple[str, str, float, float]] = []
    for field in RCA_FIELDS:
        cluster_ctr = Counter(str(getattr(e, field)) for e in events)
        value, count = cluster_ctr.most_common(1)[0]
        cluster_share = count / len(events)
        baseline = baseline_distribution(records, field)
        base_share = baseline.get(value, 0.0001)
        lift = cluster_share / base_share if base_share else 0.0
        if cluster_share >= 0.45 and lift >= 1.35:
            signals.append((field, value, cluster_share, lift))
    signals.sort(key=lambda item: item[3], reverse=True)
    return signals


def rca_hypothesis(events: List[ErrorEvent]) -> Tuple[str, str, float]:
    sample = events[0]
    msg = sample.error_message.lower()
    et = sample.error_type
    if et == "TimeoutError" and "tax service" in msg:
        return (
            "Smart-tax rollout overloaded regional endpoint",
            "Enable tax call circuit breaker and pre-warm eu-west tax workers",
            0.87,
        )
    if et == "RuntimeError" and "race condition" in msg:
        return (
            "Async inventory reservation race introduced in latest release",
            "Use idempotent reservation token and DB atomic compare-and-swap",
            0.9,
        )
    if et == "ValueError" and "currency mismatch" in msg:
        return (
            "Legacy payment adapter normalizes currency symbol incorrectly",
            "Normalize to ISO-4217 before signing gateway request",
            0.84,
        )
    if et == "KeyError" and "credit_band" in msg:
        return (
            "Customer schema drift in new-checkout removed required field",
            "Apply schema contract validation before checkout path",
            0.82,
        )
    if et == "PermissionError":
        return (
            "Risk engine too strict on high-value carts",
            "Tune risk threshold and route manual review asynchronously",
            0.74,
        )
    return (
        "Cross-service integration regression with incomplete observability",
        "Add span-level tags and deploy canary guardrails",
        0.62,
    )


def severity_weight(error_type: str) -> float:
    if error_type in {"RuntimeError", "TimeoutError", "ConnectionError"}:
        return 1.0
    if error_type in {"ValueError", "PermissionError", "KeyError"}:
        return 0.75
    return 0.6


def health_roi(
    total_errors: int, total_clusters: int, deduped_alerts: int, avg_confidence: float
) -> Dict[str, float]:
    # Manual incident flow assumptions.
    manual_switches_per_alert = 4.7
    auto_switches_per_alert = 1.6
    context_reload_min = 8.5

    manual_after_hours_pages = 0.26
    auto_after_hours_pages = 0.09

    manual_switches = total_errors * manual_switches_per_alert
    auto_switches = deduped_alerts * auto_switches_per_alert
    switches_avoided = max(manual_switches - auto_switches, 0.0)

    focus_hours_recovered = (switches_avoided * context_reload_min) / 60.0
    pages_avoided = max(
        (total_errors * manual_after_hours_pages) - (deduped_alerts * auto_after_hours_pages),
        0.0,
    )
    quiet_nights = pages_avoided / 2.0

    # Burnout risk proxy (0-100): noisy alerts + pages + low confidence.
    manual_risk = min(
        100.0,
        18.0 + total_clusters * 4.5 + (manual_switches / 14.0) + (total_errors * 0.23),
    )
    auto_risk = min(
        100.0,
        14.0 + total_clusters * 2.2 + (auto_switches / 18.0) + (deduped_alerts * 0.15),
    )
    auto_risk += max(0.0, 12.0 * (0.75 - avg_confidence))
    risk_drop = max(manual_risk - auto_risk, 0.0)

    # Team Health ROI Index (higher is better): weighted by recovered focus and risk reduction.
    raw_index = (focus_hours_recovered * 0.62) + (risk_drop * 0.56) + (quiet_nights * 1.25)
    health_index = min(100.0, raw_index)

    return {
        "manual_switches": manual_switches,
        "auto_switches": auto_switches,
        "switches_avoided": switches_avoided,
        "focus_hours_recovered": focus_hours_recovered,
        "pages_avoided": pages_avoided,
        "quiet_nights_recovered": quiet_nights,
        "burnout_risk_manual": manual_risk,
        "burnout_risk_auto": auto_risk,
        "burnout_risk_drop": risk_drop,
        "team_health_roi_index": health_index,
    }


def analyze(log_path: Path, top_n: int) -> Tuple[str, Dict[str, float]]:
    records = load_jsonl(log_path)
    errors = [ErrorEvent.from_record(r) for r in records if str(r.get("event")) == "error"]
    if not records:
        raise ValueError("Log file is empty.")
    if not errors:
        raise ValueError("No error events found. Increase failure rate or request count.")

    clusters = cluster_events(errors)
    ranked_clusters = sorted(clusters.items(), key=lambda kv: len(kv[1]), reverse=True)

    # Deduped alerts = one primary alert per cluster + overflow for high-volume incidents.
    deduped_alerts = 0
    confidences: List[float] = []
    weighted_severity = 0.0
    for _, events in ranked_clusters:
        deduped_alerts += 1 + (len(events) // 30)
        hypothesis, fix, conf = rca_hypothesis(events)
        _ = hypothesis, fix
        confidences.append(conf)
        weighted_severity += len(events) * severity_weight(events[0].error_type)

    avg_confidence = mean(confidences) if confidences else 0.0
    health = health_roi(
        total_errors=len(errors),
        total_clusters=len(clusters),
        deduped_alerts=deduped_alerts,
        avg_confidence=avg_confidence,
    )

    lines: List[str] = []
    lines.append("# Automated RCA Report")
    lines.append("")
    lines.append("## Incident Overview")
    lines.append(f"- Total requests: {len(records)}")
    lines.append(f"- Total failed requests: {len(errors)}")
    lines.append(f"- Unique incident clusters: {len(clusters)}")
    lines.append(f"- Severity-weighted failure load: {weighted_severity:.1f}")
    lines.append(f"- RCA confidence (avg): {avg_confidence:.2f}")
    lines.append("")
    lines.append("## Hidden ROI: Incident Tracker Health")
    lines.append(f"- Context switches avoided: {health['switches_avoided']:.0f}")
    lines.append(f"- Focus hours recovered: {health['focus_hours_recovered']:.1f} hours")
    lines.append(f"- After-hours pages avoided: {health['pages_avoided']:.1f}")
    lines.append(f"- Quiet nights recovered: {health['quiet_nights_recovered']:.1f}")
    lines.append(f"- Burnout risk score: {health['burnout_risk_manual']:.1f} -> {health['burnout_risk_auto']:.1f}")
    lines.append(f"- Team Health ROI Index (0-100): {health['team_health_roi_index']:.1f}")
    lines.append("")
    lines.append("## Top Incident Clusters")

    for i, (fp, events) in enumerate(ranked_clusters[:top_n], start=1):
        sample = events[0]
        hypothesis, fix, confidence = rca_hypothesis(events)
        signals = dominant_signal(events, records)
        blast_radius = sum(e.cart_value for e in events)
        signal_text = ", ".join(
            f"{field}={value} ({share:.0%}, lift {lift:.2f}x)"
            for field, value, share, lift in signals[:3]
        )
        if not signal_text:
            signal_text = "No dominant metadata trigger found"
        lines.append(f"### {i}. {sample.error_type}: {sample.error_message}")
        lines.append(f"- Fingerprint: `{fp}`")
        lines.append(f"- Count: {len(events)} incidents")
        lines.append(f"- Estimated customer impact (cart at risk): ${blast_radius:,.2f}")
        lines.append(f"- Likely root cause: {hypothesis}")
        lines.append(f"- Trigger signals: {signal_text}")
        lines.append(f"- Recommended fix: {fix}")
        lines.append(f"- Confidence: {confidence:.2f}")
        lines.append("")

    lines.append("## Operational Guidance")
    lines.append("- Route duplicate incidents to an existing RCA thread, not a new one.")
    lines.append("- Enforce a 25-minute no-interruption triage block after each page.")
    lines.append("- Auto-attach correlated stack traces and release metadata to each alert.")
    lines.append("- Promote fixes that remove entire alert classes over one-off runbook steps.")
    lines.append("")

    return "\n".join(lines), health


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Run automated RCA on synthetic JSONL logs.")
    p.add_argument(
        "--log",
        type=Path,
        default=Path("logs/chaos_orders.jsonl"),
        help="Path to app log file (JSONL).",
    )
    p.add_argument(
        "--report",
        type=Path,
        default=Path("reports/automated_rca_report.md"),
        help="Path to write markdown report.",
    )
    p.add_argument(
        "--top",
        type=int,
        default=5,
        help="Number of top incident clusters to include in the report.",
    )
    return p.parse_args()


def main() -> None:
    args = parse_args()
    report, health = analyze(args.log, args.top)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(report, encoding="utf-8")

    print("Automated RCA completed")
    print(f"Report: {args.report}")
    print(
        "Team health ROI: "
        f"{health['team_health_roi_index']:.1f}/100 | "
        f"context switches avoided={health['switches_avoided']:.0f} | "
        f"focus hours recovered={health['focus_hours_recovered']:.1f}"
    )


if __name__ == "__main__":
    main()
