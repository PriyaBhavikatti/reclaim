# Reclaim — AI Revenue Recovery Agent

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
| Recovered | ₹3,00,471 (27.0% by value, 45.8% by count) |
| Action cost | ₹52 |
| Net recovered | **₹3,00,419** |
| High-value cases escalated to human | 5 |
| Avg interventions per case | 1.3 |

Reproduce: `python run_batch.py --n 120 --seed 42` (deterministic under seed).

## Architecture

```
                       ┌─────────────────────────────────────────────┐
 Razorpay test-mode    │                RECOVERY LOOP                │
 events / simulator ──▶│  detect ─▶ diagnose ─▶ decide ─▶ execute    │──▶ metrics
 (failed, abandoned,   │            (rules +     (policy   (retry /  │    (batch
  overdue)             │             LLM)         + guard-  link /   │     report)
                       │                          rails)    remind)  │
                       └───────────────────┬─────────────────────────┘
                                           │ every step
                                           ▼
                                  append-only audit trail
                                  (JSONL: decisions, guardrails
                                   checked, outcomes)
```

- **Detector** (`app/pipeline.py`) — turns failed/abandoned/overdue payment
  events into recovery cases.
- **Diagnoser** (`app/diagnoser.py`) — deterministic rules map gateway error
  reasons to a root cause; Claude handles only unclassifiable events and
  explanation text. **The LLM never decides whether to move money.**
- **Policy** (`app/policy.py`) — per-cause playbooks with hard guardrails:
  max 3 attempts, max 2 customer contacts with 20h cooldown, quiet hours
  (9pm–9am), ₹50,000+ always escalates to a human, unknown causes are never
  auto-recovered, paused mandates get consent-seeking reminders only.
- **Executor** (`app/executor.py`) — mock mode simulates customer outcomes
  with conservative per-(cause, action) recovery odds; live mode creates real
  Razorpay test-mode payment links and retry orders (same interface).
- **Audit trail** (`app/audit.py`) — append-only JSONL of every decision,
  including the guardrails checked and the actions *not* taken.

## Run it

```bash
cd backend
python -m venv .venv && .venv/Scripts/activate   # or source .venv/bin/activate
pip install -r requirements.txt
python run_batch.py --n 120 --seed 42            # CLI evaluation harness
uvicorn app.main:app --reload                    # API for the dashboard
```

Optional live mode: set `RAZORPAY_KEY_ID` / `RAZORPAY_KEY_SECRET` (test keys)
to create real payment-link and order objects, and `ANTHROPIC_API_KEY` for
LLM diagnosis of unclassified failures.

## Honest limitations

- Customer responses are simulated (no real customer clicks a test-mode
  link); odds are conservative and centralized in `executor.py` for scrutiny.
- Recovery attribution is optimistic: a recovered case counts its full amount.
- No opt-out ingestion yet — planned as a webhook that immediately closes the
  case as `opted_out`.
