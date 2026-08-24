"""Customer opt-out registry.

A customer who says "stop contacting me" is honored immediately and
permanently: open cases close as `opted_out`, and the policy refuses every
further action for that customer (guardrail 0, checked before anything
else). Persisted as append-only JSONL so opt-outs survive restarts — delete
`data/optouts.jsonl` to reproduce clean benchmark numbers.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


class OptOutRegistry:
    def __init__(self, path: str | Path = "data/optouts.jsonl"):
        self.path = Path(path)
        self._customers: set[str] = set()
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    self._customers.add(json.loads(line)["customer_id"])

    def add(self, customer_id: str, source: str = "webhook") -> bool:
        """Register an opt-out. Returns False if it was already registered."""
        if customer_id in self._customers:
            return False
        self._customers.add(customer_id)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({
                "customer_id": customer_id,
                "source": source,
                "ts": datetime.now(timezone.utc).isoformat(),
            }) + "\n")
        return True

    def __contains__(self, customer_id: str) -> bool:
        return customer_id in self._customers

    def __len__(self) -> int:
        return len(self._customers)


REGISTRY = OptOutRegistry()
