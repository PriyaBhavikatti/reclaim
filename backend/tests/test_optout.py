"""Opt-out registry: registration, idempotency, persistence across restarts."""
from __future__ import annotations

from app.optout import OptOutRegistry


def test_add_and_contains(tmp_path):
    reg = OptOutRegistry(tmp_path / "optouts.jsonl")
    assert "cust_1" not in reg
    assert reg.add("cust_1") is True
    assert "cust_1" in reg
    assert len(reg) == 1


def test_add_is_idempotent(tmp_path):
    reg = OptOutRegistry(tmp_path / "optouts.jsonl")
    assert reg.add("cust_1") is True
    assert reg.add("cust_1") is False
    assert len(reg) == 1


def test_optouts_survive_restart(tmp_path):
    path = tmp_path / "optouts.jsonl"
    OptOutRegistry(path).add("cust_1")
    reloaded = OptOutRegistry(path)
    assert "cust_1" in reloaded
