"""Batch metrics: the honest numbers the submission is judged on."""
from __future__ import annotations

from collections import defaultdict

from .models import Case, CaseStatus


def summarize(cases: list[Case]) -> dict:
    total_at_risk = sum(c.at_risk_paise for c in cases)
    recovered = sum(c.recovered_paise for c in cases)
    action_cost = sum(a.cost_paise for c in cases for a in c.actions)

    by_cause: dict[str, dict] = defaultdict(lambda: {
        "cases": 0, "at_risk_paise": 0, "recovered_paise": 0, "recovered_cases": 0,
    })
    status_counts: dict[str, int] = defaultdict(int)
    for c in cases:
        cause = c.diagnosis.cause.value if c.diagnosis else "undiagnosed"
        row = by_cause[cause]
        row["cases"] += 1
        row["at_risk_paise"] += c.at_risk_paise
        row["recovered_paise"] += c.recovered_paise
        row["recovered_cases"] += int(c.status == CaseStatus.RECOVERED)
        status_counts[c.status.value] += 1

    for row in by_cause.values():
        row["recovery_rate"] = round(row["recovered_cases"] / row["cases"], 3) if row["cases"] else 0.0

    recovered_cases = status_counts[CaseStatus.RECOVERED.value]
    promises = [a for c in cases for a in c.actions if "promised_at" in a.params]
    promises_kept = sum(1 for a in promises if a.params.get("promise_kept"))

    return {
        "cases_total": len(cases),
        "total_at_risk_paise": total_at_risk,
        "total_recovered_paise": recovered,
        "recovery_rate_by_value": round(recovered / total_at_risk, 3) if total_at_risk else 0.0,
        "recovery_rate_by_count": round(
            status_counts[CaseStatus.RECOVERED.value] / len(cases), 3) if cases else 0.0,
        "action_cost_paise": action_cost,
        "net_recovered_paise": recovered - action_cost,
        "cost_per_recovery_paise": round(action_cost / recovered_cases) if recovered_cases else 0,
        "promises_made": len(promises),
        "promises_kept": promises_kept,
        "recoveries_real": sum(1 for c in cases for a in c.actions
                               if a.params.get("real_payment")),
        "avg_attempts": round(sum(c.attempts for c in cases) / len(cases), 2) if cases else 0.0,
        "status_counts": dict(status_counts),
        "by_cause": dict(by_cause),
    }


def format_report(m: dict) -> str:
    inr = lambda p: f"₹{p/100:,.0f}"
    lines = [
        "=" * 62,
        "REVENUE RECOVERY — BATCH REPORT",
        "=" * 62,
        f"Cases detected:        {m['cases_total']}",
        f"Revenue at risk:       {inr(m['total_at_risk_paise'])}",
        f"Revenue recovered:     {inr(m['total_recovered_paise'])}"
        f"  ({m['recovery_rate_by_value']:.1%} by value, {m['recovery_rate_by_count']:.1%} by count)",
        f"Action cost:           {inr(m['action_cost_paise'])}",
        f"Net recovered:         {inr(m['net_recovered_paise'])}",
        f"Cost per recovery:     {inr(m['cost_per_recovery_paise'])}",
        f"Promises to pay:       {m['promises_kept']} kept of {m['promises_made']}",
        f"Real (API-confirmed):  {m['recoveries_real']} recoveries",
        f"Avg attempts / case:   {m['avg_attempts']}",
        "",
        "Case outcomes: " + ", ".join(f"{k}={v}" for k, v in sorted(m["status_counts"].items())),
        "",
        f"{'cause':24} {'cases':>5} {'at risk':>12} {'recovered':>12} {'rate':>6}",
        "-" * 62,
    ]
    for cause, row in sorted(m["by_cause"].items(), key=lambda kv: -kv[1]["at_risk_paise"]):
        lines.append(
            f"{cause:24} {row['cases']:>5} {inr(row['at_risk_paise']):>12} "
            f"{inr(row['recovered_paise']):>12} {row['recovery_rate']:>6.1%}"
        )
    lines.append("=" * 62)
    return "\n".join(lines)
