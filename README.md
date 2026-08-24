# Reclaim — AI Revenue Recovery Agent

[![tests](https://github.com/PriyaBhavikatti/reclaim/actions/workflows/tests.yml/badge.svg)](https://github.com/PriyaBhavikatti/reclaim/actions/workflows/tests.yml)

**Razorpay AI Buildathon · Track 03: AI Revenue Recovery**

Merchants lose revenue in small, silent ways: a card gets declined, a UPI app
times out, a checkout is abandoned, an invoice quietly goes overdue. Reclaim is
an agent that closes the loop — it **detects** revenue at risk, **diagnoses**
the root cause, **chooses** a bounded intervention, **executes** it under hard
guardrails, and **reports honest numbers** for what it actually recovered.

## Measured results (batch of 120, seed 42)

| Metric | Value |
|---|---|
| Revenue at risk | ₹11,14,270 |
| Recovered | ₹4,20,979 (37.8% by value, 54.2% by count) |
| Action cost | ₹50 (cost per recovery ₹1) |
| Net recovered | **₹4,20,930** |
| Promises to pay | 4 kept of 6 tracked |
| High-value cases escalated to human | 5 |
| Avg interventions per case | 1.26 |

Reproduce: `python run_batch.py --n 120 --seed 42` (deterministic under seed).

## Architecture

```mermaid
flowchart TB
    EV["At-risk payment events<br/>failed · abandoned · overdue<br/>(simulator or Razorpay test-mode)"]
    EV --> DET["Detector<br/><i>pipeline.py</i>"]
    DET --> DIA["Diagnoser<br/><i>diagnoser.py</i>"]
    DIA -->|"known error reason"| RULES["deterministic rules<br/>(the money path)"]
    DIA -->|"unclassifiable only"| LLM["Claude fallback<br/>classify + explain,<br/><b>never decides actions</b>"]
    RULES --> POL
    LLM --> POL

    subgraph POL["Policy — <i>policy.py</i> (guardrails checked in order, every decision)"]
        direction TB
        G0["0 · opt-out gate"] --> G1["1 · ₹50,000+ → human"]
        G1 --> G2["2 · max 3 attempts"] --> G3["3 · unknown cause → human"]
        G3 --> G4["4 · ≤2 contacts · 20h cooldown · quiet hours 9pm–9am"]
        G4 --> G5["5 · expected value = p(recovery)×amount − cost"]
    end

    POL -->|"bounded action"| EXE["Executor — <i>executor.py</i>"]
    EXE -->|mock| SIM["simulated customer<br/>conservative odds"]
    EXE -->|live| RZP["Razorpay test-mode APIs<br/>payment links · retry orders<br/>throttled + backoff + graceful degrade"]
    SIM --> OUT["recovered · promise-to-pay · no response"]
    RZP --> OUT
    OUT -->|"promise due → kept / broken"| MET["Metrics<br/>honest batch report"]

    HOOK["POST /api/webhooks/optout"] --> REG[("opt-out registry<br/>persistent JSONL")]
    REG --> G0

    DET -.-> AUD[("append-only audit trail<br/>every decision, guardrail<br/>checked, action NOT taken")]
    DIA -.-> AUD
    POL -.-> AUD
    EXE -.-> AUD
```

- **Detector** (`app/pipeline.py`) — turns failed/abandoned/overdue payment
  events into recovery cases.
- **Diagnoser** (`app/diagnoser.py`) — deterministic rules map gateway error
  reasons to a root cause; Claude handles only unclassifiable events and
  explanation text. **The LLM never decides whether to move money.**
- **Policy** (`app/policy.py`) — per-cause playbooks with hard guardrails:
  max 3 attempts, max 2 customer contacts with 20h cooldown, quiet hours
  (9pm–9am), ₹50,000+ always escalates to a human, unknown causes are never
  auto-recovered, paused mandates get consent-seeking reminders only. Every
  action must clear an expected-value gate — P(recovery | cause, action) ×
  amount − action cost — and the EV is recorded on the decision so the audit
  trail shows *why* each action was worth taking.
- **Executor** (`app/executor.py`) — mock mode simulates customer outcomes
  with conservative per-(cause, action) recovery odds; live mode creates real
  Razorpay test-mode payment links and retry orders (same interface). A
  contact can also yield a **promise to pay** ("I'll pay tomorrow") — tracked,
  followed up when due, and honestly reported as kept or broken.
- **Audit trail** (`app/audit.py`) — append-only JSONL of every decision,
  including the guardrails checked and the actions *not* taken.
- **Opt-out ingestion** (`app/optout.py`) — `POST /api/webhooks/optout`
  registers a customer opt-out: open cases close immediately as `opted_out`,
  and guardrail 0 in the policy refuses every future action for that customer.
  Opt-outs persist in `data/optouts.jsonl` (append-only) across restarts;
  delete that file to reproduce clean benchmark numbers.

## Run it

```bash
cd backend
python -m venv .venv && .venv/Scripts/activate   # or source .venv/bin/activate
pip install -r requirements.txt
python run_batch.py --n 120 --seed 42            # CLI evaluation harness
pytest                                           # guardrail + pipeline tests
uvicorn app.main:app --reload                    # API for the dashboard
```

The test suite (32 tests, `backend/tests/`) proves the guardrails hold: the
agent cannot exceed 3 attempts or 2 contacts, cannot message during quiet
hours or inside the 20h cooldown, always escalates ₹50,000+ and unknown
causes to a human, never re-charges a paused mandate, and never touches an
opted-out customer — plus batch determinism, metrics arithmetic, and audit
coverage for every case.

Optional live mode: copy `backend/.env.example` to `backend/.env` and fill
in `RAZORPAY_KEY_ID` / `RAZORPAY_KEY_SECRET` (test keys) to create real
payment-link and order objects, and `ANTHROPIC_API_KEY` for LLM diagnosis
of unclassified failures (plain environment variables work too). A committed live run
(`backend/data_live/`, 12 cases) contains real test-mode object ids — plus
one rate-limited action that degraded gracefully; see
[WHAT_BROKE.md](WHAT_BROKE.md) for that story.

## Honest limitations

- Customer responses are simulated by default; per-action odds are
  conservative and centralized in `executor.py` for scrutiny, though
  compounding over up to 3 attempts lifts per-case recovery to ~38% by
  value — real-world results would depend on the merchant's customer mix.
  **Reconciliation closes part of this gap**: pay any recovery link from a
  live batch with a [Razorpay test card](https://razorpay.com/docs/payments/payments/test-card-details/),
  run `python reconcile.py`, and the case is re-attributed as a *real*
  recovery from the live API event (`recoveries_real` in the metrics).
- Recovery attribution is optimistic: a recovered case counts its full amount.
- The opt-out webhook is unauthenticated (demo only); production would verify
  a Razorpay webhook signature before honoring the payload.
