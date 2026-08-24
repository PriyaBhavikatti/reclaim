"""Guardrail tests: prove the agent CANNOT exceed its bounds.

Each test corresponds to a guardrail the policy claims to enforce. If any
of these fail, the agent is not safe to point at money.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta

from app.models import ActionType, FailureCause
from app.policy import (CONTACT_COOLDOWN, HUMAN_REVIEW_THRESHOLD_PAISE,
                        MAX_ATTEMPTS, MAX_CONTACTS, QUIET_HOURS, decide)
from conftest import BASE_TIME, make_case


def test_high_value_always_escalates_to_human(fresh_registry):
    case = make_case(amount_paise=HUMAN_REVIEW_THRESHOLD_PAISE)
    decision = decide(case, BASE_TIME)
    assert decision.action.type == ActionType.ESCALATE_HUMAN
    assert "high_value_gate" in decision.guardrails_checked


def test_max_attempts_is_a_hard_stop(fresh_registry):
    case = make_case(attempts=MAX_ATTEMPTS)
    decision = decide(case, BASE_TIME)
    assert decision.action is None
    assert decision.stop_reason == "max_attempts_reached"


def test_unknown_cause_is_never_auto_recovered(fresh_registry):
    case = make_case(cause=FailureCause.UNKNOWN)
    decision = decide(case, BASE_TIME)
    assert decision.action.type == ActionType.ESCALATE_HUMAN


def test_contact_cap_stops_customer_facing_actions(fresh_registry):
    case = make_case(cause=FailureCause.CUSTOMER_DROPOFF,
                     contact_count=MAX_CONTACTS)
    decision = decide(case, BASE_TIME)
    assert decision.action is None
    assert decision.stop_reason == "contact_cap_reached"


def test_no_messages_during_quiet_hours(fresh_registry):
    late_night = BASE_TIME.replace(hour=23)
    case = make_case(cause=FailureCause.CUSTOMER_DROPOFF)
    decision = decide(case, late_night)
    scheduled = decision.action.scheduled_at
    assert decision.action.type == ActionType.REMINDER
    assert QUIET_HOURS[1] <= scheduled.time() < QUIET_HOURS[0]
    assert scheduled > late_night

    early_morning = BASE_TIME.replace(hour=3)
    scheduled = decide(case, early_morning).action.scheduled_at
    assert QUIET_HOURS[1] <= scheduled.time() < QUIET_HOURS[0]


def test_contact_cooldown_between_messages(fresh_registry):
    case = make_case(cause=FailureCause.UPI_APP_FAILURE, attempts=1,
                     contact_count=1)
    first_contact = decide(case, BASE_TIME)  # attempts=1 → step 2: REMINDER
    # Simulate the first contact having just happened.
    prior = first_contact.action.model_copy()
    prior.type = ActionType.PAYMENT_LINK
    prior.executed_at = BASE_TIME
    case.actions = [prior]

    decision = decide(case, BASE_TIME + timedelta(hours=1))
    gap = decision.action.scheduled_at - BASE_TIME
    assert gap >= CONTACT_COOLDOWN
    assert "contact_cooldown" in decision.guardrails_checked


def test_paused_mandate_gets_consent_reminder_never_recharge(fresh_registry):
    case = make_case(cause=FailureCause.MANDATE_PAUSED)
    decision = decide(case, BASE_TIME)
    assert decision.action.type == ActionType.REMINDER
    assert decision.action.type != ActionType.SMART_RETRY


def test_every_action_carries_its_expected_value(fresh_registry):
    case = make_case()  # ₹1,500 network error → smart retry at p=0.65
    decision = decide(case, BASE_TIME)
    assert decision.action.params["recovery_odds"] > 0
    assert decision.action.params["expected_value_paise"] == int(0.65 * 150_000)
    assert "expected_value" in decision.guardrails_checked


def test_near_zero_amounts_are_not_worth_a_retry(fresh_registry):
    case = make_case(amount_paise=400, cause=FailureCause.NETWORK_ERROR)
    decision = decide(case, BASE_TIME)
    assert decision.action is None
    assert decision.stop_reason == "below_min_expected_value"


def test_opted_out_customer_is_never_touched(fresh_registry):
    fresh_registry.add("cust_1234")
    case = make_case(customer_id="cust_1234")
    decision = decide(case, BASE_TIME)
    assert decision.action is None
    assert decision.stop_reason == "customer_opted_out"
    assert decision.guardrails_checked == ["opt_out_gate"]


def test_opt_out_outranks_even_high_value_escalation(fresh_registry):
    fresh_registry.add("cust_1234")
    case = make_case(amount_paise=HUMAN_REVIEW_THRESHOLD_PAISE,
                     customer_id="cust_1234")
    decision = decide(case, BASE_TIME)
    assert decision.action is None
    assert decision.stop_reason == "customer_opted_out"
