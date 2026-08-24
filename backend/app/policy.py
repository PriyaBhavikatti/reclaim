"""Recovery policy: which bounded action to take next for a case.

Every decision passes through explicit guardrails before it is allowed to
execute. Guardrail checks are returned alongside the decision so the audit
trail records not just what was done, but what was verified first.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

from .executor import RECOVERY_ODDS
from .models import Action, ActionType, Case, CaseStatus, FailureCause
from .optout import REGISTRY

# --- Hard limits (the "bounded" in bounded recovery) -----------------------
MAX_ATTEMPTS = 3                 # total interventions per case
MAX_CONTACTS = 2                 # customer-facing messages per case
CONTACT_COOLDOWN = timedelta(hours=20)
QUIET_HOURS = (time(21, 0), time(9, 0))   # no messages 9pm–9am IST
HUMAN_REVIEW_THRESHOLD_PAISE = 5_000_000  # ₹50,000+ goes to a human
MESSAGE_COST_PAISE = 50                   # ~₹0.50 per WhatsApp/SMS message
MIN_EXPECTED_VALUE_PAISE = 500            # don't spend actions on near-zero EV


@dataclass
class Decision:
    action: Action | None
    stop_reason: str | None = None
    guardrails_checked: list[str] = field(default_factory=list)


def _next_send_window(now: datetime) -> datetime:
    """Defer customer-facing messages out of quiet hours."""
    if QUIET_HOURS[0] <= now.time() or now.time() < QUIET_HOURS[1]:
        base = now if now.time() < QUIET_HOURS[1] else now + timedelta(days=1)
        return base.replace(hour=9, minute=5, second=0)
    return now


def _mk(case: Case, type_: ActionType, at: datetime, cost: int = 0, **params) -> Action:
    return Action(
        action_id=f"act_{uuid.uuid4().hex[:12]}",
        case_id=case.case_id, type=type_, scheduled_at=at,
        params=params, cost_paise=cost,
    )


PLAYBOOK: dict[FailureCause, list[ActionType]] = {
    FailureCause.NETWORK_ERROR:      [ActionType.SMART_RETRY, ActionType.PAYMENT_LINK],
    FailureCause.ISSUER_DECLINE:     [ActionType.SMART_RETRY, ActionType.PAYMENT_LINK],
    FailureCause.INSUFFICIENT_FUNDS: [ActionType.SMART_RETRY, ActionType.REMINDER],
    FailureCause.EXPIRED_CARD:       [ActionType.PAYMENT_LINK],
    FailureCause.UPI_APP_FAILURE:    [ActionType.PAYMENT_LINK, ActionType.REMINDER],
    FailureCause.CUSTOMER_DROPOFF:   [ActionType.REMINDER],
    FailureCause.MANDATE_PAUSED:     [ActionType.REMINDER],           # consent-seeking only
    FailureCause.INVOICE_OVERDUE:    [ActionType.INVOICE_ESCALATION,
                                      ActionType.INVOICE_ESCALATION],
    FailureCause.UNKNOWN:            [],                              # never guess with money
}

CUSTOMER_FACING = {ActionType.PAYMENT_LINK, ActionType.REMINDER, ActionType.INVOICE_ESCALATION}


def decide(case: Case, now: datetime) -> Decision:
    """Return the next action for a case, or a stop decision with its reason."""
    checked: list[str] = []

    # Guardrail 0: opt-out — a customer who said stop is never touched again.
    checked.append("opt_out_gate")
    if case.source_event.customer_id in REGISTRY:
        return Decision(None, stop_reason="customer_opted_out", guardrails_checked=checked)

    # Guardrail 1: value gate — big money goes to a human, always.
    checked.append("high_value_gate")
    if case.at_risk_paise >= HUMAN_REVIEW_THRESHOLD_PAISE and case.status != CaseStatus.ESCALATED:
        return Decision(_mk(case, ActionType.ESCALATE_HUMAN, now,
                            reason=f"amount ₹{case.at_risk_paise/100:,.0f} exceeds auto-recovery threshold"),
                        guardrails_checked=checked)

    # Guardrail 2: attempt ceiling.
    checked.append("max_attempts")
    if case.attempts >= MAX_ATTEMPTS:
        return Decision(None, stop_reason="max_attempts_reached", guardrails_checked=checked)

    # Guardrail 3: unknown causes are never auto-recovered.
    checked.append("unknown_cause_gate")
    playbook = PLAYBOOK.get(case.diagnosis.cause, []) if case.diagnosis else []
    if not playbook:
        return Decision(_mk(case, ActionType.ESCALATE_HUMAN, now,
                            reason="cause unknown or not auto-recoverable"),
                        guardrails_checked=checked)

    step = min(case.attempts, len(playbook) - 1)
    if case.attempts >= len(playbook):
        return Decision(None, stop_reason="playbook_exhausted", guardrails_checked=checked)
    action_type = playbook[step]

    # Guardrail 4: contact frequency cap + cooldown for anything customer-facing.
    cost = 0
    if action_type in CUSTOMER_FACING:
        checked.append("contact_cap")
        if case.contact_count >= MAX_CONTACTS:
            return Decision(None, stop_reason="contact_cap_reached", guardrails_checked=checked)
        checked.append("contact_cooldown")
        last_contact = max((a.executed_at for a in case.actions
                            if a.type in CUSTOMER_FACING and a.executed_at), default=None)
        send_at = _next_send_window(now)
        if last_contact and send_at - last_contact < CONTACT_COOLDOWN:
            send_at = _next_send_window(last_contact + CONTACT_COOLDOWN)
        checked.append("quiet_hours")
        cost = MESSAGE_COST_PAISE
    else:
        # Smart retry scheduling: insufficient funds waits ~48h, transient ~2h.
        delay = timedelta(hours=48) if case.diagnosis.cause == FailureCause.INSUFFICIENT_FUNDS \
            else timedelta(hours=2)
        send_at = now + delay

    # Guardrail 5: the action must be worth more than it costs — expected value
    # is P(recovery | cause, action) × amount − action cost, from the same
    # conservative odds table the executor samples outcomes from.
    checked.append("expected_value")
    odds = RECOVERY_ODDS.get((case.diagnosis.cause, action_type), 0.0)
    expected_value = int(odds * case.at_risk_paise) - cost
    if expected_value < MIN_EXPECTED_VALUE_PAISE:
        return Decision(None, stop_reason="below_min_expected_value", guardrails_checked=checked)

    return Decision(_mk(case, action_type, send_at, cost=cost,
                        recovery_odds=odds, expected_value_paise=expected_value),
                    guardrails_checked=checked)
