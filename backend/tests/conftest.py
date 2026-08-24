"""Shared factories for building cases in known states."""
from __future__ import annotations

from datetime import datetime

import pytest

from app.models import Case, Diagnosis, FailureCause, PaymentEvent
from app.optout import OptOutRegistry

BASE_TIME = datetime(2026, 8, 20, 11, 0, 0)  # a weekday, well inside send hours


def make_event(amount_paise: int = 150_000, method: str = "card",
               status: str = "failed", error_reason: str | None = "network_error",
               customer_id: str = "cust_1234") -> PaymentEvent:
    return PaymentEvent(
        event_id="evt_test", order_id="order_test", customer_id=customer_id,
        amount_paise=amount_paise, method=method, status=status,
        error_code="BAD_REQUEST_ERROR" if status == "failed" else None,
        error_reason=error_reason, created_at=BASE_TIME,
    )


def make_case(amount_paise: int = 150_000, cause: FailureCause = FailureCause.NETWORK_ERROR,
              attempts: int = 0, contact_count: int = 0,
              customer_id: str = "cust_1234") -> Case:
    case = Case(case_id="case_test", source_event=make_event(
        amount_paise=amount_paise, customer_id=customer_id))
    case.diagnosis = Diagnosis(cause=cause, confidence=0.95, retriable=True,
                               explanation="test")
    case.attempts = attempts
    case.contact_count = contact_count
    return case


@pytest.fixture(autouse=True)
def mock_mode_only(monkeypatch):
    """Tests must never create live API objects, even if keys are set."""
    monkeypatch.delenv("RAZORPAY_KEY_ID", raising=False)
    monkeypatch.delenv("RAZORPAY_KEY_SECRET", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


@pytest.fixture
def fresh_registry(tmp_path, monkeypatch):
    """Replace the global opt-out registry with an empty, isolated one."""
    registry = OptOutRegistry(tmp_path / "optouts.jsonl")
    monkeypatch.setattr("app.policy.REGISTRY", registry)
    return registry
