"""CLI evaluation harness: run a full batch and print the honest numbers.

Usage:
    python run_batch.py [--n 120] [--seed 42]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.metrics import format_report, summarize
from app.pipeline import run_batch
from app.simulator import generate_batch


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=120, help="events in the batch")
    parser.add_argument("--seed", type=int, default=42, help="simulator seed")
    parser.add_argument("--out", default="data", help="output directory")
    args = parser.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    audit_path = out / "audit.jsonl"
    audit_path.unlink(missing_ok=True)  # fresh trail per run

    events = generate_batch(n=args.n, seed=args.seed)
    cases, _audit = run_batch(events, seed=args.seed, audit_path=str(audit_path))

    metrics = summarize(cases)
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    (out / "cases.json").write_text(
        json.dumps([c.model_dump(mode="json") for c in cases], indent=2),
        encoding="utf-8",
    )
    print(format_report(metrics))
    print(f"\nAudit trail: {audit_path} | Cases: {out/'cases.json'} | Metrics: {out/'metrics.json'}")


if __name__ == "__main__":
    main()
