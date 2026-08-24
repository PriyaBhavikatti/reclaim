"""Reconcile simulated outcomes against real Razorpay test-mode payments.

The executor's outcome sampling is honest about being a simulation — but a
recovery payment link it created is a real API object, and in test mode a
real person can pay it with a test card. Reconciliation closes that gap:
it fetches every created link's live status, and a link that was actually
paid turns its case into a *real* recovery, attributed from the API event
rather than the simulator. Actions confirmed this way are flagged
``real_payment`` so metrics can report simulated and real recoveries
separately.
"""
from __future__ import annotations

import os
import time
from datetime import datetime

from .models import Case, CaseStatus

FETCH_INTERVAL_S = 0.35  # gentle pacing for the same test-mode rate limits


def _client():
    import razorpay
    return razorpay.Client(auth=(os.environ["RAZORPAY_KEY_ID"],
                                 os.environ["RAZORPAY_KEY_SECRET"]))


def reconcile_cases(cases: list[Case], client=None, audit=None,
                    interval_s: float = FETCH_INTERVAL_S) -> list[dict]:
    """Check each recovery link against the real API; return confirmed payments."""
    if client is None:
        client = _client()
    confirmed = []
    for case in cases:
        for action in case.actions:
            link_id = action.params.get("payment_link_id")
            if not link_id:
                continue
            link = client.payment_link.fetch(link_id)
            if interval_s:
                time.sleep(interval_s)
            if link.get("status") != "paid":
                continue
            was_simulated = case.status == CaseStatus.RECOVERED
            case.status = CaseStatus.RECOVERED
            case.recovered_paise = case.at_risk_paise
            case.closed_at = case.closed_at or datetime.now()
            action.params["real_payment"] = True
            if audit:
                audit.record("reconciled_real_payment", case.case_id,
                             datetime.now(), payment_link_id=link_id,
                             amount_paise=case.at_risk_paise,
                             previously_simulated=was_simulated)
            confirmed.append({
                "case_id": case.case_id,
                "payment_link_id": link_id,
                "amount_paise": case.at_risk_paise,
                "previously_simulated_recovered": was_simulated,
            })
    return confirmed
