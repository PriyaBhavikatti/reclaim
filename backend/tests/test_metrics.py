"""Metrics honesty: the report's arithmetic must be internally consistent."""
from __future__ import annotations

from app.metrics import summarize
from app.pipeline import run_batch
from app.simulator import generate_batch


def test_summary_arithmetic_is_consistent(tmp_path, fresh_registry):
    cases, _ = run_batch(generate_batch(n=60, seed=11), seed=11,
                         audit_path=str(tmp_path / "audit.jsonl"))
    m = summarize(cases)

    assert m["net_recovered_paise"] == m["total_recovered_paise"] - m["action_cost_paise"]
    assert m["total_recovered_paise"] <= m["total_at_risk_paise"]
    assert 0.0 <= m["recovery_rate_by_value"] <= 1.0
    assert 0.0 <= m["recovery_rate_by_count"] <= 1.0
    assert sum(m["status_counts"].values()) == m["cases_total"] == len(cases)

    assert 0 <= m["promises_kept"] <= m["promises_made"]
    if m["status_counts"].get("recovered"):
        assert m["cost_per_recovery_paise"] == round(
            m["action_cost_paise"] / m["status_counts"]["recovered"])

    by_cause_at_risk = sum(r["at_risk_paise"] for r in m["by_cause"].values())
    by_cause_recovered = sum(r["recovered_paise"] for r in m["by_cause"].values())
    assert by_cause_at_risk == m["total_at_risk_paise"]
    assert by_cause_recovered == m["total_recovered_paise"]


def test_empty_batch_reports_zeros():
    m = summarize([])
    assert m["cases_total"] == 0
    assert m["total_recovered_paise"] == 0
    assert m["recovery_rate_by_value"] == 0.0
