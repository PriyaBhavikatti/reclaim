"""End-to-end batch behaviour: determinism, terminal states, audit coverage."""
from __future__ import annotations

import pytest

from app.audit import AuditTrail
from app.metrics import summarize
from app.models import CaseStatus
from app.pipeline import run_batch, run_case
from app.policy import HUMAN_REVIEW_THRESHOLD_PAISE
from app.simulator import generate_batch
from app.executor import Executor
from conftest import make_case

TERMINAL = {CaseStatus.RECOVERED, CaseStatus.ESCALATED,
            CaseStatus.EXHAUSTED, CaseStatus.OPTED_OUT}


@pytest.fixture
def batch(tmp_path, fresh_registry):
    events = generate_batch(n=60, seed=11)
    cases, audit = run_batch(events, seed=11, audit_path=str(tmp_path / "audit.jsonl"))
    return cases, audit


def test_same_seed_reproduces_identical_metrics(tmp_path, fresh_registry):
    events = generate_batch(n=60, seed=11)
    cases_a, _ = run_batch(events, seed=11, audit_path=str(tmp_path / "a.jsonl"))
    cases_b, _ = run_batch(generate_batch(n=60, seed=11), seed=11,
                           audit_path=str(tmp_path / "b.jsonl"))
    assert summarize(cases_a) == summarize(cases_b)


def test_every_case_reaches_a_terminal_state(batch):
    cases, _ = batch
    assert all(c.status in TERMINAL for c in cases)
    assert all(c.closed_at is not None for c in cases)


def test_recovered_amount_never_exceeds_at_risk(batch):
    cases, _ = batch
    for c in cases:
        assert 0 <= c.recovered_paise <= c.at_risk_paise
        if c.status == CaseStatus.RECOVERED:
            assert c.recovered_paise == c.at_risk_paise
        else:
            assert c.recovered_paise == 0


def test_attempt_ceiling_holds_across_the_whole_batch(batch):
    cases, _ = batch
    assert all(c.attempts <= 3 for c in cases)
    assert all(c.contact_count <= 2 for c in cases)


def test_high_value_cases_all_escalate(batch):
    cases, _ = batch
    big = [c for c in cases if c.at_risk_paise >= HUMAN_REVIEW_THRESHOLD_PAISE]
    assert big, "batch should contain high-value cases"
    assert all(c.status == CaseStatus.ESCALATED for c in big)
    assert all(c.attempts == 0 for c in big)


def test_audit_covers_every_case(batch):
    cases, audit = batch
    for c in cases:
        events = [e["event"] for e in audit.for_case(c.case_id)]
        assert events[0] == "detected"
        assert events[1] == "diagnosed"
        assert len(events) >= 3  # something decided/stopped after diagnosis


class PromisingExecutor(Executor):
    """Every contact yields a promise-to-pay; kept/broken is fixed."""

    def __init__(self, kept: bool):
        super().__init__(seed=1)
        self._kept = kept

    def _execute_mock(self, case, action):
        from datetime import timedelta
        action.outcome = "promised_to_pay"
        action.params["promised_at"] = (action.executed_at + timedelta(hours=24)).isoformat()
        return action

    def resolve_promise(self, case, now):
        return self._kept


def test_kept_promise_recovers_the_case(tmp_path, fresh_registry):
    from app.models import FailureCause
    case = make_case(cause=FailureCause.CUSTOMER_DROPOFF)
    audit = AuditTrail(tmp_path / "audit.jsonl")
    run_case(case, PromisingExecutor(kept=True), audit)
    assert case.status == CaseStatus.RECOVERED
    assert case.recovered_paise == case.at_risk_paise
    assert "promise_kept" in [e["event"] for e in audit.for_case("case_test")]


def test_broken_promise_does_not_count_as_recovered(tmp_path, fresh_registry):
    from app.models import FailureCause
    case = make_case(cause=FailureCause.CUSTOMER_DROPOFF)
    audit = AuditTrail(tmp_path / "audit.jsonl")
    run_case(case, PromisingExecutor(kept=False), audit)
    assert case.status != CaseStatus.RECOVERED
    assert case.recovered_paise == 0
    assert "promise_broken" in [e["event"] for e in audit.for_case("case_test")]


def test_opted_out_customer_closes_without_any_action(tmp_path, fresh_registry):
    fresh_registry.add("cust_1234")
    case = make_case(customer_id="cust_1234")
    audit = AuditTrail(tmp_path / "audit.jsonl")
    run_case(case, Executor(seed=1), audit)
    assert case.status == CaseStatus.OPTED_OUT
    assert case.attempts == 0
    assert case.actions == []
    assert audit.for_case("case_test")[-1]["stop_reason"] == "customer_opted_out"
