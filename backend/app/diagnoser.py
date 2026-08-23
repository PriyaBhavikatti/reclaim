"""Root-cause diagnosis for at-risk revenue.

Deterministic rules map gateway error reasons to a failure cause; an optional
LLM layer (Claude) writes the merchant-facing explanation and handles events
the rules can't classify. Rules-first keeps the money path deterministic —
the LLM never decides *whether* to act, only helps explain and classify.
"""
from __future__ import annotations

import os

from .models import Diagnosis, FailureCause, PaymentEvent

RULES: dict[str, tuple[FailureCause, bool, str]] = {
    # error_reason -> (cause, retriable, explanation)
    "payment_declined_by_issuer": (
        FailureCause.ISSUER_DECLINE, True,
        "The customer's bank declined the charge. Issuer declines are often transient; a delayed retry or an alternate payment method usually recovers these.",
    ),
    "insufficient_funds": (
        FailureCause.INSUFFICIENT_FUNDS, True,
        "The customer's account lacked funds at charge time. Retrying near the start of the month (salary credit) has the best recovery odds.",
    ),
    "card_expired": (
        FailureCause.EXPIRED_CARD, False,
        "The card on file has expired. Retrying the same card cannot succeed; the customer needs a payment link to pay with a different method.",
    ),
    "upi_app_crash_or_timeout": (
        FailureCause.UPI_APP_FAILURE, True,
        "The UPI app failed or timed out mid-payment. The customer intended to pay; a fresh payment link converts well here.",
    ),
    "network_error": (
        FailureCause.NETWORK_ERROR, True,
        "A network error interrupted the payment. An automatic retry shortly after is safe and usually succeeds.",
    ),
    "mandate_paused_by_customer": (
        FailureCause.MANDATE_PAUSED, False,
        "The customer paused their e-mandate. Automatic re-charges are not permitted; only a consent-seeking reminder is compliant.",
    ),
}


def diagnose(event: PaymentEvent) -> Diagnosis:
    if event.status == "abandoned":
        return Diagnosis(
            cause=FailureCause.CUSTOMER_DROPOFF, confidence=0.9, retriable=False,
            explanation="Checkout was opened but never completed. A single gentle reminder with a one-tap payment link is the appropriate intervention.",
        )
    if event.status == "overdue":
        return Diagnosis(
            cause=FailureCause.INVOICE_OVERDUE, confidence=1.0, retriable=False,
            explanation="The invoice is past its due date. A polite reminder ladder with fixed escalation steps applies.",
        )
    rule = RULES.get(event.error_reason or "")
    if rule:
        cause, retriable, explanation = rule
        return Diagnosis(cause=cause, confidence=0.95, retriable=retriable, explanation=explanation)
    return _llm_fallback(event)


def _llm_fallback(event: PaymentEvent) -> Diagnosis:
    """Classify an unrecognised failure with Claude, or mark unknown without a key."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return Diagnosis(
            cause=FailureCause.UNKNOWN, confidence=0.3, retriable=False,
            explanation=f"Unrecognised failure ({event.error_reason!r}). Escalating to a human rather than guessing.",
        )
    import anthropic  # imported lazily so mock mode needs no key

    client = anthropic.Anthropic()
    causes = ", ".join(c.value for c in FailureCause)
    msg = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=200,
        messages=[{
            "role": "user",
            "content": (
                "Classify this failed payment into exactly one cause from: "
                f"{causes}.\nEvent: method={event.method}, status={event.status}, "
                f"error_reason={event.error_reason}.\n"
                "Reply as: cause|retriable(yes/no)|one-sentence explanation"
            ),
        }],
    )
    try:
        cause_s, retriable_s, explanation = msg.content[0].text.strip().split("|", 2)
        return Diagnosis(
            cause=FailureCause(cause_s.strip()),
            confidence=0.7,
            retriable=retriable_s.strip().lower() == "yes",
            explanation=explanation.strip(),
        )
    except (ValueError, KeyError):
        return Diagnosis(
            cause=FailureCause.UNKNOWN, confidence=0.3, retriable=False,
            explanation="LLM classification failed to parse; escalating to a human rather than guessing.",
        )
