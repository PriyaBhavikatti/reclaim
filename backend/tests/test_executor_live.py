"""Live-mode resilience: an API failure must never lose a case."""
from __future__ import annotations

from app.executor import Executor
from app.models import ActionType
from app.policy import decide
from conftest import BASE_TIME, make_case


def test_live_api_failure_degrades_to_mock_and_keeps_the_case(fresh_registry, monkeypatch):
    case = make_case()
    action = decide(case, BASE_TIME).action
    assert action.type == ActionType.SMART_RETRY

    executor = Executor(seed=1)
    executor.live = True

    def boom():
        raise RuntimeError("Too many requests")

    monkeypatch.setattr(executor, "_razorpay", boom)
    executor.execute(case, action, BASE_TIME)

    assert "live_error" in action.params            # failure recorded honestly
    assert action.outcome is not None               # case still progressed
    assert action.outcome in {"recovered", "failed_again", "no_response",
                              "promised_to_pay"}
