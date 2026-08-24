"""CLI: reconcile a saved live batch against real Razorpay payments.

Usage:
    python reconcile.py [--data data_live]

Pay one of the batch's payment links (short_url in <data>/cases.json) with
a Razorpay test card, then run this — the paid case is re-attributed as a
real recovery and the saved metrics/audit are updated.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.audit import AuditTrail
from app.metrics import format_report, summarize
from app.models import Case
from app.reconcile import reconcile_cases


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", default="data_live", help="batch output directory")
    args = parser.parse_args()

    out = Path(args.data)
    cases = [Case.model_validate(c)
             for c in json.loads((out / "cases.json").read_text(encoding="utf-8"))]
    audit = AuditTrail(out / "audit.jsonl")  # appends to the existing trail

    confirmed = reconcile_cases(cases, audit=audit)
    if not confirmed:
        print("No real payments found — every recovery in this batch is still simulated.")
        return

    for r in confirmed:
        tag = "(was simulated-recovered)" if r["previously_simulated_recovered"] \
            else "(was NOT recovered in simulation)"
        print(f"REAL recovery confirmed: {r['case_id']}  "
              f"₹{r['amount_paise'] / 100:,.0f}  via {r['payment_link_id']} {tag}")

    metrics = summarize(cases)
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    (out / "cases.json").write_text(
        json.dumps([c.model_dump(mode="json") for c in cases], indent=2),
        encoding="utf-8")
    print()
    print(format_report(metrics))


if __name__ == "__main__":
    main()
