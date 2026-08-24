# What broke, and how we got out

## The break: a simulated clock meeting a real rate limiter

The recovery loop runs on a **simulated clock** — a 7-day retry schedule
(48-hour salary-day retries, 20-hour contact cooldowns, quiet hours) evaluates
in milliseconds, which is what makes a 120-case batch measurable in seconds.

The first time we switched the executor from mock to **live Razorpay test-mode
APIs**, that design decision bit back: actions that are *hours apart in
simulated time* hit the real API *milliseconds apart in wall-clock time*.
Razorpay's test-mode rate limiter answered with `BAD_REQUEST_ERROR: Too many
requests` — and because the executor treated API calls as infallible, one
throttled payment-link creation crashed the entire batch. Every case in
progress was lost. Worse, a naive re-run would re-create the API objects that
had already succeeded.

The root cause wasn't the rate limiter — it was our **implicit assumption that
simulated time and real time could be collapsed for side effects** the way
they can for scheduling decisions.

## The fix (executor.py)

1. **Spacing** — live API calls are separated by a minimum real-time interval
   (`LIVE_MIN_INTERVAL_S = 1.2s`), decoupling side-effect pacing from the
   simulated clock.
2. **Exponential backoff** — `Too many requests` is retried up to 4 times
   with 1s/2s/4s/8s waits (`_call_live`).
3. **Graceful degradation** — if the API still fails after all retries, the
   error is recorded on the action (`params.live_error`), the case **continues
   in mock mode instead of dying**, and the audit trail shows exactly which
   actions have real API objects behind them and which don't. A recovery agent
   that loses cases when its payment provider throttles it would be worse than
   no agent at all.
4. **A regression test** — `tests/test_executor_live.py` proves a raising API
   client still yields a progressed case with the failure recorded honestly.

## The evidence

The committed live run (`backend/data_live/`, 12 cases) contains **5 real
test-mode payment links and 5 real retry orders** (e.g.
`plink_TTVr9fe61hD98W`, `order_TTVrCV5OFAt2n0`) — and **one action that
exhausted its retries and degraded gracefully**, visible in the data as
`"live_error": "Too many requests"` on a case that still ran to a terminal
state. We kept that imperfect run deliberately: it shows the failure mode and
the recovery mechanism in the same artifact.

## The smaller break worth admitting

While setting up keys, authentication kept failing with valid-looking
credentials. The cause: template setup commands (`setx RAZORPAY_KEY_ID
"rzp_test_paste_yours_here"`) had been run literally, so the environment held
the placeholder string. The lesson made it into the runbook: the smoke test
now prints the key id (never the secret) before calling the API, so a
placeholder or truncated key is visible in one glance instead of masquerading
as an auth mystery.
