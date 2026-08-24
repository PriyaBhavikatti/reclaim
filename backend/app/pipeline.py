"""Orchestration: detect → diagnose → decide → execute → measure.

Runs a batch of at-risk events through the full recovery loop with a
simulated clock, so multi-day retry schedules complete in milliseconds
while preserving realistic ordering (cooldowns, quiet hours, salary-day
retries all use the simulated time).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from .audit import AuditTrail
from .diagnoser import diagnose
from .executor import Executor
from .models import ActionType, Case, CaseStatus, PaymentEvent
from .policy import decide

AT_RISK_STATUSES = {"failed", "abandoned", "overdue"}


def detect(events: list[PaymentEvent], audit: AuditTrail) -> list[Case]:
    cases = []
    for ev in events:
        if ev.status not in AT_RISK_STATUSES:
            continue
        case = Case(case_id=f"case_{uuid.uuid4().hex[:12]}", source_event=ev)
        audit.record("detected", case.case_id, ev.created_at,
                     amount_paise=ev.amount_paise, method=ev.method,
                     status=ev.status, error_reason=ev.error_reason)
        cases.append(case)
    return cases


def run_case(case: Case, executor: Executor, audit: AuditTrail,
             horizon: timedelta = timedelta(days=7)) -> Case:
    """Drive one case through diagnosis and the bounded recovery loop."""
    now = case.source_event.created_at
    deadline = now + horizon

    case.diagnosis = diagnose(case.source_event)
    case.status = CaseStatus.DIAGNOSED
    audit.record("diagnosed", case.case_id, now,
                 cause=case.diagnosis.cause.value,
                 confidence=case.diagnosis.confidence,
                 retriable=case.diagnosis.retriable,
                 explanation=case.diagnosis.explanation)

    while now < deadline:
        decision = decide(case, now)
        if decision.action is None:
            case.status = (CaseStatus.OPTED_OUT
                           if decision.stop_reason == "customer_opted_out"
                           else CaseStatus.EXHAUSTED)
            case.closed_at = now
            audit.record("stopped", case.case_id, now,
                         stop_reason=decision.stop_reason,
                         guardrails_checked=decision.guardrails_checked)
            break

        action = decision.action
        audit.record("decision", case.case_id, now,
                     action_type=action.type.value,
                     scheduled_at=action.scheduled_at.isoformat(),
                     params=action.params,
                     guardrails_checked=decision.guardrails_checked)

        if action.type == ActionType.ESCALATE_HUMAN:
            case.status = CaseStatus.ESCALATED
            case.closed_at = now
            case.actions.append(action)
            executor.execute(case, action, now)
            audit.record("escalated", case.case_id, now, **action.params)
            break

        # Advance the simulated clock to when the action actually fires.
        now = max(now, action.scheduled_at)
        executor.execute(case, action, now)
        case.actions.append(action)
        case.attempts += 1
        if action.type in {ActionType.PAYMENT_LINK, ActionType.REMINDER,
                           ActionType.INVOICE_ESCALATION}:
            case.contact_count += 1
        case.status = CaseStatus.IN_RECOVERY
        audit.record("executed", case.case_id, now,
                     action_type=action.type.value, outcome=action.outcome,
                     cost_paise=action.cost_paise)

        if action.outcome == "promised_to_pay":
            # Track the promise and check back when it comes due.
            due = datetime.fromisoformat(action.params["promised_at"])
            now = max(now, due)
            if executor.resolve_promise(case, now):
                action.outcome = "recovered"
                action.params["promise_kept"] = True
                audit.record("promise_kept", case.case_id, now)
            else:
                action.params["promise_kept"] = False
                audit.record("promise_broken", case.case_id, now)

        if action.outcome == "recovered":
            case.status = CaseStatus.RECOVERED
            case.recovered_paise = case.at_risk_paise
            case.closed_at = now
            audit.record("recovered", case.case_id, now,
                         amount_paise=case.recovered_paise)
            break
        # Small gap before the policy considers the next step.
        now += timedelta(minutes=30)

    if case.status == CaseStatus.IN_RECOVERY:
        case.status = CaseStatus.EXHAUSTED
        case.closed_at = now
        audit.record("stopped", case.case_id, now, stop_reason="horizon_elapsed")
    return case


def run_batch(events: list[PaymentEvent], seed: int = 7,
              audit_path: str = "data/audit.jsonl") -> tuple[list[Case], AuditTrail]:
    audit = AuditTrail(audit_path)
    executor = Executor(seed=seed)
    cases = detect(events, audit)
    for case in cases:
        run_case(case, executor, audit)
    return cases, audit
