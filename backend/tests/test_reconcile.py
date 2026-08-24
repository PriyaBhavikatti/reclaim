"""Reconciliation: real paid links flip cases; unpaid links change nothing."""
from __future__ import annotations

from datetime import datetime

from app.audit import AuditTrail
from app.models import Action, ActionType, CaseStatus
from app.reconcile import reconcile_cases
from conftest import BASE_TIME, make_case


class FakeClient:
    """Minimal razorpay client double: payment_link.fetch by canned status."""

    def __init__(self, statuses: dict[str, str]):
        outer = self

        class _Links:
            @staticmethod
            def fetch(link_id):
                return {"id": link_id, "status": outer.statuses.get(link_id, "created")}

        self.statuses = statuses
        self.payment_link = _Links()


def _case_with_link(link_id: str, status: CaseStatus):
    case = make_case()
    case.status = status
    case.actions.append(Action(
        action_id="act_test", case_id=case.case_id, type=ActionType.PAYMENT_LINK,
        scheduled_at=BASE_TIME, executed_at=BASE_TIME,
        params={"payment_link_id": link_id}))
    return case


def test_paid_link_turns_exhausted_case_into_real_recovery(tmp_path):
    case = _case_with_link("plink_paid", CaseStatus.EXHAUSTED)
    audit = AuditTrail(tmp_path / "audit.jsonl")
    confirmed = reconcile_cases([case], client=FakeClient({"plink_paid": "paid"}),
                                audit=audit, interval_s=0)
    assert case.status == CaseStatus.RECOVERED
    assert case.recovered_paise == case.at_risk_paise
    assert case.actions[-1].params["real_payment"] is True
    assert confirmed[0]["previously_simulated_recovered"] is False
    assert audit.entries[-1]["event"] == "reconciled_real_payment"


def test_unpaid_link_changes_nothing(tmp_path):
    case = _case_with_link("plink_unpaid", CaseStatus.EXHAUSTED)
    confirmed = reconcile_cases([case], client=FakeClient({}), interval_s=0)
    assert confirmed == []
    assert case.status == CaseStatus.EXHAUSTED
    assert case.recovered_paise == 0


def test_already_recovered_case_is_flagged_as_previously_simulated(tmp_path):
    case = _case_with_link("plink_paid", CaseStatus.RECOVERED)
    case.recovered_paise = case.at_risk_paise
    case.closed_at = datetime(2026, 8, 21, 9, 0)
    confirmed = reconcile_cases([case], client=FakeClient({"plink_paid": "paid"}),
                                interval_s=0)
    assert confirmed[0]["previously_simulated_recovered"] is True
    assert case.status == CaseStatus.RECOVERED
