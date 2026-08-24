"""Action executor.

Mock mode simulates customer outcomes with per-(cause, action) recovery
probabilities drawn from published industry recovery benchmarks, seeded for
reproducible evaluation. Live mode (RAZORPAY_KEY_ID set) will create real
test-mode payment links / retries via the Razorpay SDK — same interface.
"""
from __future__ import annotations

import os
import random
import time
from datetime import datetime, timedelta

from .models import Action, ActionType, Case, FailureCause

# The batch runs on a simulated clock, so actions hours apart in simulation
# hit the real API milliseconds apart — which trips Razorpay's test-mode
# rate limiter. Live calls are therefore spaced and retried with backoff.
LIVE_MIN_INTERVAL_S = 1.2
LIVE_MAX_RETRIES = 4

# P(recovery) for (cause, action). Deliberately conservative.
RECOVERY_ODDS: dict[tuple[FailureCause, ActionType], float] = {
    (FailureCause.NETWORK_ERROR, ActionType.SMART_RETRY): 0.65,
    (FailureCause.NETWORK_ERROR, ActionType.PAYMENT_LINK): 0.35,
    (FailureCause.ISSUER_DECLINE, ActionType.SMART_RETRY): 0.30,
    (FailureCause.ISSUER_DECLINE, ActionType.PAYMENT_LINK): 0.35,
    (FailureCause.INSUFFICIENT_FUNDS, ActionType.SMART_RETRY): 0.40,  # salary-day retry
    (FailureCause.INSUFFICIENT_FUNDS, ActionType.REMINDER): 0.15,
    (FailureCause.EXPIRED_CARD, ActionType.PAYMENT_LINK): 0.45,
    (FailureCause.UPI_APP_FAILURE, ActionType.PAYMENT_LINK): 0.55,
    (FailureCause.UPI_APP_FAILURE, ActionType.REMINDER): 0.20,
    (FailureCause.CUSTOMER_DROPOFF, ActionType.REMINDER): 0.22,
    (FailureCause.MANDATE_PAUSED, ActionType.REMINDER): 0.18,
    (FailureCause.INVOICE_OVERDUE, ActionType.INVOICE_ESCALATION): 0.30,
}

# Chance a customer-facing nudge yields a promise to pay ("I'll pay tomorrow")
# instead of an immediate payment, and the rate at which promises are kept
# when they come due. Conservative, like the recovery odds above.
PROMISE_ODDS: dict[ActionType, float] = {
    ActionType.REMINDER: 0.12,
    ActionType.INVOICE_ESCALATION: 0.20,
    ActionType.PAYMENT_LINK: 0.08,
}
PROMISE_KEPT_RATE = 0.5


class Executor:
    def __init__(self, seed: int = 7):
        self._rng = random.Random(seed)
        self.live = bool(os.environ.get("RAZORPAY_KEY_ID"))
        self._client = None
        self._last_live_call = 0.0

    def execute(self, case: Case, action: Action, now: datetime) -> Action:
        """Execute the action and record its outcome on the Action itself."""
        action.executed_at = max(now, action.scheduled_at)
        if action.type == ActionType.ESCALATE_HUMAN:
            action.outcome = "n/a"
            return action
        if self.live:
            return self._execute_live(case, action)
        return self._execute_mock(case, action)

    def _execute_mock(self, case: Case, action: Action) -> Action:
        odds = RECOVERY_ODDS.get((case.diagnosis.cause, action.type), 0.0)
        if self._rng.random() < odds:
            action.outcome = "recovered"
            return action
        if self._rng.random() < PROMISE_ODDS.get(action.type, 0.0):
            action.outcome = "promised_to_pay"
            action.params["promised_at"] = (action.executed_at + timedelta(hours=24)).isoformat()
            return action
        action.outcome = "failed_again" if action.type == ActionType.SMART_RETRY else "no_response"
        return action

    def resolve_promise(self, case: Case, now: datetime) -> bool:
        """Whether the customer keeps a promise-to-pay when it comes due."""
        return self._rng.random() < PROMISE_KEPT_RATE

    def _razorpay(self):
        if self._client is None:
            import razorpay  # lazy import; mock mode needs no SDK
            self._client = razorpay.Client(auth=(os.environ["RAZORPAY_KEY_ID"],
                                                 os.environ["RAZORPAY_KEY_SECRET"]))
        return self._client

    def _call_live(self, fn, payload: dict) -> dict:
        """Rate-limited API call with exponential backoff on 'Too many requests'."""
        for attempt in range(LIVE_MAX_RETRIES):
            wait = self._last_live_call + LIVE_MIN_INTERVAL_S - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last_live_call = time.monotonic()
            try:
                return fn(payload)
            except Exception as e:
                if "Too many requests" not in str(e) or attempt == LIVE_MAX_RETRIES - 1:
                    raise
                time.sleep(2 ** attempt)

    def _execute_live(self, case: Case, action: Action) -> Action:
        """Razorpay test-mode execution: real API objects, simulated customer."""
        try:
            if action.type in (ActionType.PAYMENT_LINK, ActionType.REMINDER,
                               ActionType.INVOICE_ESCALATION):
                link = self._call_live(self._razorpay().payment_link.create, {
                    "amount": case.at_risk_paise,
                    "currency": "INR",
                    "description": f"Recovery for {case.source_event.order_id}",
                    "notes": {"case_id": case.case_id, "agent": "revenue-recovery"},
                })
                action.params["payment_link_id"] = link["id"]
                action.params["short_url"] = link.get("short_url")
            elif action.type == ActionType.SMART_RETRY:
                order = self._call_live(self._razorpay().order.create, {
                    "amount": case.at_risk_paise,
                    "currency": "INR",
                    "notes": {"case_id": case.case_id, "retry_of": case.source_event.order_id},
                })
                action.params["retry_order_id"] = order["id"]
        except Exception as e:
            # Graceful degradation: a live API failure must never lose the
            # case — record the error honestly and continue in mock mode.
            action.params["live_error"] = str(e)
        # Customer behaviour still needs simulating in test mode — no real
        # customer will click the link — so outcome sampling stays shared.
        return self._execute_mock(case, action)
