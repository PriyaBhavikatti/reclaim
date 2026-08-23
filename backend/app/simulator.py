"""Synthetic merchant traffic generator.

Produces a Razorpay-shaped stream of payment events with realistic failure
modes so the whole pipeline can run and be measured without live keys.
Deterministic under a seed so evaluation runs are reproducible.
"""
from __future__ import annotations

import random
import uuid
from datetime import datetime, timedelta

from .models import PaymentEvent

# (status, method, error_reason, weight)
# Distribution loosely modelled on published India payment-failure patterns:
# UPI dominates volume, drop-offs and issuer declines dominate failures.
FAILURE_MIX = [
    ("failed", "card", "payment_declined_by_issuer", 18),
    ("failed", "card", "insufficient_funds", 14),
    ("failed", "card", "card_expired", 5),
    ("failed", "upi", "upi_app_crash_or_timeout", 16),
    ("failed", "upi", "network_error", 10),
    ("failed", "netbanking", "network_error", 4),
    ("abandoned", "upi", None, 15),            # checkout opened, never completed
    ("abandoned", "card", None, 6),
    ("failed", "emandate", "mandate_paused_by_customer", 6),
    ("overdue", "invoice", None, 6),
]

AMOUNT_BUCKETS = [
    (49_900, 299_900, 55),      # ₹499–₹2,999  — typical D2C order
    (300_000, 999_900, 30),     # ₹3,000–₹9,999
    (1_000_000, 4_999_900, 12), # ₹10,000–₹49,999
    (5_000_000, 15_000_000, 3), # ₹50,000+     — should trigger human escalation
]


def _pick_weighted(rng: random.Random, rows: list[tuple]) -> tuple:
    weights = [r[-1] for r in rows]
    return rng.choices(rows, weights=weights, k=1)[0]


def generate_batch(n: int = 120, seed: int = 42, start: datetime | None = None) -> list[PaymentEvent]:
    """Generate n at-risk payment events spread over the preceding 72 hours."""
    rng = random.Random(seed)
    start = start or datetime(2026, 8, 20, 9, 0, 0)
    events: list[PaymentEvent] = []
    for i in range(n):
        status, method, reason, _ = _pick_weighted(rng, FAILURE_MIX)
        lo, hi, _ = _pick_weighted(rng, AMOUNT_BUCKETS)
        amount = rng.randrange(lo, hi, 100)
        created = start + timedelta(minutes=rng.randrange(0, 72 * 60))
        events.append(PaymentEvent(
            event_id=f"evt_{uuid.UUID(int=rng.getrandbits(128)).hex[:14]}",
            order_id=f"order_{uuid.UUID(int=rng.getrandbits(128)).hex[:14]}",
            customer_id=f"cust_{rng.randrange(1000, 9999)}",
            amount_paise=amount,
            method=method,
            status=status,
            error_code="BAD_REQUEST_ERROR" if status == "failed" else None,
            error_reason=reason,
            created_at=created,
            metadata={"sim": True, "index": i},
        ))
    events.sort(key=lambda e: e.created_at)
    return events
