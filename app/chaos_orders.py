#!/usr/bin/env python3
"""
Chaos Orders: a tiny app that intentionally throws varied production-like errors.

It writes JSONL logs with request context and stack traces so an automated RCA tool
can cluster incidents and infer root causes.
"""

from __future__ import annotations

import argparse
import json
import random
import traceback
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict


REGIONS = ["us-east", "us-west", "eu-west", "ap-south"]
TIERS = ["free", "pro", "enterprise"]
PAYMENT_GATEWAYS = ["stripe", "adyen", "legacy-pay"]
RELEASES = ["2026.02.15", "2026.02.19", "2026.02.21"]
EXPERIMENTS = ["control", "smart-tax", "async-inventory", "new-checkout"]


@dataclass
class OrderContext:
    order_id: str
    customer_id: str
    cart_value: float
    region: str
    customer_tier: str
    payment_gateway: str
    release: str
    experiment: str
    sku_count: int

    def to_dict(self) -> Dict[str, object]:
        return {
            "order_id": self.order_id,
            "customer_id": self.customer_id,
            "cart_value": self.cart_value,
            "region": self.region,
            "customer_tier": self.customer_tier,
            "payment_gateway": self.payment_gateway,
            "release": self.release,
            "experiment": self.experiment,
            "sku_count": self.sku_count,
        }


def now_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def choose_release(rng: random.Random) -> str:
    roll = rng.random()
    if roll < 0.2:
        return RELEASES[0]
    if roll < 0.6:
        return RELEASES[1]
    return RELEASES[2]


def make_order_context(i: int, rng: random.Random) -> OrderContext:
    region = rng.choices(REGIONS, weights=[0.4, 0.25, 0.2, 0.15], k=1)[0]
    tier = rng.choices(TIERS, weights=[0.65, 0.28, 0.07], k=1)[0]
    gateway = rng.choices(PAYMENT_GATEWAYS, weights=[0.55, 0.35, 0.1], k=1)[0]
    experiment = rng.choices(EXPERIMENTS, weights=[0.45, 0.25, 0.2, 0.1], k=1)[0]
    return OrderContext(
        order_id=f"ord-{i:06d}",
        customer_id=f"cust-{rng.randint(1000, 9999)}",
        cart_value=round(rng.uniform(18.0, 650.0), 2),
        region=region,
        customer_tier=tier,
        payment_gateway=gateway,
        release=choose_release(rng),
        experiment=experiment,
        sku_count=rng.randint(1, 8),
    )


def tax_service(ctx: OrderContext, rng: random.Random) -> float:
    # Intentional bug profile: smart-tax rollout is unstable in eu-west.
    if ctx.experiment == "smart-tax" and ctx.region == "eu-west" and rng.random() < 0.65:
        raise TimeoutError("tax service timed out after 3.2s in eu-west")
    if ctx.release == "2026.02.21" and rng.random() < 0.03:
        raise ConnectionError("tax endpoint returned malformed chunked response")
    return round(ctx.cart_value * 0.08, 2)


def inventory_service(ctx: OrderContext, rng: random.Random) -> None:
    # Intentional race: async inventory in latest release can overdraw stock.
    if ctx.experiment == "async-inventory" and ctx.release == "2026.02.21" and rng.random() < 0.5:
        raise RuntimeError("inventory race condition: reserved -1 units for sku")
    if ctx.sku_count > 6 and rng.random() < 0.08:
        raise RuntimeError("inventory lock wait timeout")


def payment_service(ctx: OrderContext, total: float, rng: random.Random) -> str:
    # Intentional integration issue on legacy-pay in newest release.
    if ctx.payment_gateway == "legacy-pay" and ctx.release == "2026.02.21" and rng.random() < 0.6:
        raise ValueError("currency mismatch: expected USD, got US$")
    if total > 500 and rng.random() < 0.12:
        raise PermissionError("payment risk engine soft-declined transaction")
    return f"txn-{rng.randint(100000, 999999)}"


def customer_profile(ctx: OrderContext, rng: random.Random) -> Dict[str, object]:
    # Intentional schema drift for enterprise users in new-checkout.
    if ctx.customer_tier == "enterprise" and ctx.experiment == "new-checkout" and rng.random() < 0.58:
        profile: Dict[str, object] = {"id": ctx.customer_id}
        return profile
    return {"id": ctx.customer_id, "credit_band": rng.choice(["A", "B", "C"])}


def process_order(ctx: OrderContext, rng: random.Random) -> str:
    profile = customer_profile(ctx, rng)
    if "credit_band" not in profile:
        raise KeyError("credit_band missing from customer profile")
    tax = tax_service(ctx, rng)
    inventory_service(ctx, rng)
    total = round(ctx.cart_value + tax, 2)
    return payment_service(ctx, total, rng)


def log_event(path: Path, payload: Dict[str, object]) -> None:
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(payload, sort_keys=True))
        f.write("\n")


def run_simulation(output: Path, requests: int, seed: int) -> None:
    rng = random.Random(seed)
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        output.unlink()

    for i in range(requests):
        ctx = make_order_context(i, rng)
        base = {
            "timestamp": now_iso(),
            "service": "chaos-orders",
            "endpoint": "/api/checkout",
            "event": "request",
            **ctx.to_dict(),
        }
        try:
            tx_id = process_order(ctx, rng)
            log_event(
                output,
                {
                    **base,
                    "event": "success",
                    "transaction_id": tx_id,
                },
            )
        except Exception as exc:  # intentionally broad for synthetic incident logs
            stack = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
            log_event(
                output,
                {
                    **base,
                    "event": "error",
                    "error_type": type(exc).__name__,
                    "error_message": str(exc),
                    "stack_trace": stack,
                },
            )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate synthetic failures for RCA demo.")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("logs/chaos_orders.jsonl"),
        help="Path to JSONL output log file",
    )
    parser.add_argument(
        "--requests",
        type=int,
        default=400,
        help="Number of synthetic checkout requests",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Random seed for reproducibility",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    run_simulation(args.output, args.requests, args.seed)
    print(f"Wrote synthetic app logs to {args.output}")


if __name__ == "__main__":
    main()
