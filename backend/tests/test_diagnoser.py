"""Diagnosis rules: deterministic mapping, honest fallback without an LLM key."""
from __future__ import annotations

import sys
import types

from app.diagnoser import diagnose
from app.models import FailureCause
from conftest import make_event


def _fake_anthropic(reply_text: str):
    """Build a fake `anthropic` module whose client returns reply_text."""
    mod = types.ModuleType("anthropic")

    class Anthropic:
        class messages:
            @staticmethod
            def create(**kwargs):
                return types.SimpleNamespace(
                    content=[types.SimpleNamespace(text=reply_text)])

        def __init__(self):
            pass

    mod.Anthropic = Anthropic
    return mod


def test_known_error_reasons_map_deterministically():
    expected = {
        "payment_declined_by_issuer": FailureCause.ISSUER_DECLINE,
        "insufficient_funds": FailureCause.INSUFFICIENT_FUNDS,
        "card_expired": FailureCause.EXPIRED_CARD,
        "upi_app_crash_or_timeout": FailureCause.UPI_APP_FAILURE,
        "network_error": FailureCause.NETWORK_ERROR,
        "mandate_paused_by_customer": FailureCause.MANDATE_PAUSED,
    }
    for reason, cause in expected.items():
        d = diagnose(make_event(error_reason=reason))
        assert d.cause == cause
        assert d.confidence >= 0.9


def test_abandoned_checkout_is_customer_dropoff():
    d = diagnose(make_event(status="abandoned", error_reason=None))
    assert d.cause == FailureCause.CUSTOMER_DROPOFF


def test_overdue_invoice_is_invoice_overdue():
    d = diagnose(make_event(status="overdue", error_reason=None, method="invoice"))
    assert d.cause == FailureCause.INVOICE_OVERDUE


def test_unrecognised_failure_without_llm_key_is_unknown(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    d = diagnose(make_event(error_reason="some_new_gateway_error"))
    assert d.cause == FailureCause.UNKNOWN
    assert d.confidence < 0.5  # honest low confidence, never a confident guess
    assert d.retriable is False


def test_llm_fallback_parses_a_valid_classification(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setitem(sys.modules, "anthropic",
                        _fake_anthropic("network_error|yes|Transient network fault."))
    d = diagnose(make_event(error_reason="some_new_gateway_error"))
    assert d.cause == FailureCause.NETWORK_ERROR
    assert d.retriable is True
    assert d.confidence < 0.95  # LLM diagnoses stay below rule confidence


def test_llm_garbage_reply_degrades_to_unknown(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setitem(sys.modules, "anthropic",
                        _fake_anthropic("sorry, I cannot classify this"))
    d = diagnose(make_event(error_reason="some_new_gateway_error"))
    assert d.cause == FailureCause.UNKNOWN  # never guess with money
    assert d.retriable is False
