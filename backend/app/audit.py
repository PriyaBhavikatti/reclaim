"""Append-only audit trail.

Every detection, diagnosis, decision (including the guardrails checked and
actions NOT taken), execution and outcome is a JSONL record. Nothing is
mutated or deleted — the trail is the source of truth for 'why did the agent
do that with money'.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path


class AuditTrail:
    def __init__(self, path: str | Path = "data/audit.jsonl"):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._entries: list[dict] = []

    def record(self, event_type: str, case_id: str, at: datetime, **detail) -> None:
        entry = {
            "ts": at.isoformat(),
            "event": event_type,
            "case_id": case_id,
            **detail,
        }
        self._entries.append(entry)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, default=str) + "\n")

    def for_case(self, case_id: str) -> list[dict]:
        return [e for e in self._entries if e["case_id"] == case_id]

    @property
    def entries(self) -> list[dict]:
        return list(self._entries)
