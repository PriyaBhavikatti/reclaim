"""Core domain models for the revenue recovery agent."""
from __future__ import annotations

import enum
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class FailureCause(str, enum.Enum):
    ISSUER_DECLINE = "issuer_decline"
    INSUFFICIENT_FUNDS = "insufficient_funds"
    NETWORK_ERROR = "network_error"
    CUSTOMER_DROPOFF = "customer_dropoff"      # abandoned checkout / OTP timeout
    EXPIRED_CARD = "expired_card"
    UPI_APP_FAILURE = "upi_app_failure"
    MANDATE_PAUSED = "mandate_paused"          # subscription e-mandate paused/failed
    INVOICE_OVERDUE = "invoice_overdue"
    UNKNOWN = "unknown"


class ActionType(str, enum.Enum):
    SMART_RETRY = "smart_retry"                # re-attempt charge on a schedule
    PAYMENT_LINK = "payment_link"              # send fresh link, suggest alternate method
    REMINDER = "reminder"                      # nudge message (email/WhatsApp simulated)
    INVOICE_ESCALATION = "invoice_escalation"  # reminder ladder for B2B receivables
    ESCALATE_HUMAN = "escalate_human"          # hand off to merchant, agent stops
    STOP = "stop"                              # no further action (stopping rule hit)


class CaseStatus(str, enum.Enum):
    DETECTED = "detected"
    DIAGNOSED = "diagnosed"
    IN_RECOVERY = "in_recovery"
    RECOVERED = "recovered"
    ESCALATED = "escalated"
    EXHAUSTED = "exhausted"                    # stopping rules ended recovery
    OPTED_OUT = "opted_out"


class PaymentEvent(BaseModel):
    """A raw event from the merchant's payment stream (Razorpay-shaped)."""
    event_id: str
    order_id: str
    customer_id: str
    amount_paise: int
    method: str                                # card | upi | netbanking | emandate | invoice
    status: str                                # failed | abandoned | overdue | paid
    error_code: Optional[str] = None           # gateway error code, e.g. BAD_REQUEST_ERROR
    error_reason: Optional[str] = None         # e.g. payment_declined_by_issuer
    created_at: datetime
    metadata: dict = Field(default_factory=dict)


class Diagnosis(BaseModel):
    cause: FailureCause
    confidence: float
    retriable: bool
    explanation: str


class Action(BaseModel):
    action_id: str
    case_id: str
    type: ActionType
    scheduled_at: datetime
    executed_at: Optional[datetime] = None
    params: dict = Field(default_factory=dict)
    outcome: Optional[str] = None              # recovered | no_response | failed_again | n/a
    cost_paise: int = 0                        # cost of taking this action (msg fees etc.)


class Case(BaseModel):
    """One unit of revenue at risk, tracked from detection to resolution."""
    case_id: str
    source_event: PaymentEvent
    status: CaseStatus = CaseStatus.DETECTED
    diagnosis: Optional[Diagnosis] = None
    actions: list[Action] = Field(default_factory=list)
    recovered_paise: int = 0
    attempts: int = 0
    contact_count: int = 0
    closed_at: Optional[datetime] = None

    @property
    def at_risk_paise(self) -> int:
        return self.source_event.amount_paise
