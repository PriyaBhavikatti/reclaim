"""FastAPI server for the revenue recovery agent dashboard."""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from .metrics import summarize
from .pipeline import run_batch
from .simulator import generate_batch

app = FastAPI(title="Revenue Recovery Agent", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

DATA_DIR = Path("data")
_state: dict = {"cases": [], "audit": None}


@app.post("/api/run")
def run(n: int = 120, seed: int = 42) -> dict:
    """Run a fresh batch through the full recovery loop."""
    audit_path = DATA_DIR / "audit.jsonl"
    DATA_DIR.mkdir(exist_ok=True)
    audit_path.unlink(missing_ok=True)
    events = generate_batch(n=n, seed=seed)
    cases, audit = run_batch(events, seed=seed, audit_path=str(audit_path))
    _state["cases"] = cases
    _state["audit"] = audit
    metrics = summarize(cases)
    (DATA_DIR / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    return {"ok": True, "metrics": metrics}


@app.get("/api/metrics")
def metrics() -> dict:
    if not _state["cases"]:
        raise HTTPException(404, "No batch has been run yet. POST /api/run first.")
    return summarize(_state["cases"])


@app.get("/api/cases")
def cases() -> list[dict]:
    return [
        {
            "case_id": c.case_id,
            "status": c.status.value,
            "amount_paise": c.at_risk_paise,
            "recovered_paise": c.recovered_paise,
            "method": c.source_event.method,
            "cause": c.diagnosis.cause.value if c.diagnosis else None,
            "attempts": c.attempts,
            "created_at": c.source_event.created_at.isoformat(),
        }
        for c in _state["cases"]
    ]


@app.get("/api/cases/{case_id}")
def case_detail(case_id: str) -> dict:
    for c in _state["cases"]:
        if c.case_id == case_id:
            return {
                "case": c.model_dump(mode="json"),
                "audit": _state["audit"].for_case(case_id) if _state["audit"] else [],
            }
    raise HTTPException(404, f"case {case_id} not found")


@app.get("/api/audit")
def audit(limit: int = 200) -> list[dict]:
    if not _state["audit"]:
        return []
    return _state["audit"].entries[-limit:]
