import { useCallback, useEffect, useState } from "react";
import "./App.css";

const API = "http://localhost:8000";
const inr = (p) => "₹" + (p / 100).toLocaleString("en-IN", { maximumFractionDigits: 0 });

const STATUS_COLORS = {
  recovered: "var(--ok)",
  escalated: "var(--warn)",
  exhausted: "var(--muted)",
  in_recovery: "var(--accent)",
  detected: "var(--muted)",
  opted_out: "var(--bad)",
};

function Stat({ label, value, sub }) {
  return (
    <div className="stat">
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      {sub && <div className="stat-sub">{sub}</div>}
    </div>
  );
}

function CauseBars({ byCause }) {
  const rows = Object.entries(byCause).sort((a, b) => b[1].at_risk_paise - a[1].at_risk_paise);
  const max = Math.max(...rows.map(([, r]) => r.at_risk_paise), 1);
  return (
    <div className="panel">
      <h2>At-risk vs recovered, by root cause</h2>
      {rows.map(([cause, r]) => (
        <div key={cause} className="bar-row">
          <span className="bar-label">{cause.replaceAll("_", " ")}</span>
          <div className="bar-track">
            <div className="bar risk" style={{ width: `${(r.at_risk_paise / max) * 100}%` }} />
            <div className="bar rec" style={{ width: `${(r.recovered_paise / max) * 100}%` }} />
          </div>
          <span className="bar-val">
            {inr(r.recovered_paise)} / {inr(r.at_risk_paise)} ({Math.round(r.recovery_rate * 100)}%)
          </span>
        </div>
      ))}
    </div>
  );
}

function CaseTimeline({ detail, onClose, onOptOut }) {
  if (!detail) return null;
  const { case: c, audit } = detail;
  return (
    <div className="drawer">
      <button className="close" onClick={onClose}>✕ close</button>
      <h2>{c.case_id}</h2>
      <p>
        <b>{inr(c.source_event.amount_paise)}</b> · {c.source_event.method} ·{" "}
        <span className="pill" style={{ background: STATUS_COLORS[c.status] }}>{c.status}</span>
        {" "}· <span className="mono">{c.source_event.customer_id}</span>
      </p>
      {c.status !== "opted_out" && (
        <button className="optout" onClick={() => onOptOut(c.source_event.customer_id)}>
          Simulate opt-out webhook for {c.source_event.customer_id}
        </button>
      )}
      {c.diagnosis && (
        <p className="diagnosis">
          <b>{c.diagnosis.cause.replaceAll("_", " ")}</b> ({Math.round(c.diagnosis.confidence * 100)}%
          confidence) — {c.diagnosis.explanation}
        </p>
      )}
      <h3>Audit trail</h3>
      <ol className="timeline">
        {audit.map((e, i) => (
          <li key={i}>
            <span className="ts">{e.ts.slice(0, 16).replace("T", " ")}</span>
            <b>{e.event}</b>
            {e.action_type && <> — {e.action_type}</>}
            {e.outcome && <> → {e.outcome}</>}
            {e.stop_reason && <> ({e.stop_reason})</>}
            {e.params?.expected_value_paise != null && (
              <div className="guardrails">
                expected value {inr(e.params.expected_value_paise)} at p(recovery)=
                {e.params.recovery_odds}
              </div>
            )}
            {e.guardrails_checked && (
              <div className="guardrails">guardrails: {e.guardrails_checked.join(", ")}</div>
            )}
          </li>
        ))}
      </ol>
    </div>
  );
}

export default function App() {
  const [metrics, setMetrics] = useState(null);
  const [cases, setCases] = useState([]);
  const [detail, setDetail] = useState(null);
  const [running, setRunning] = useState(false);

  const runBatch = useCallback(async () => {
    setRunning(true);
    try {
      const r = await fetch(`${API}/api/run?n=120&seed=42`, { method: "POST" });
      const data = await r.json();
      setMetrics(data.metrics);
      setCases(await (await fetch(`${API}/api/cases`)).json());
    } finally {
      setRunning(false);
    }
  }, []);

  useEffect(() => { runBatch(); }, [runBatch]);

  const openCase = async (id) =>
    setDetail(await (await fetch(`${API}/api/cases/${id}`)).json());

  const optOutCustomer = async (customerId) => {
    await fetch(`${API}/api/webhooks/optout`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ customer_id: customerId, reason: "simulated_from_dashboard" }),
    });
    setDetail(null);
    await runBatch(); // same seed → same customers: their cases now close as opted_out
  };

  return (
    <div className="app">
      <header>
        <h1>Reclaim <span className="tag">AI Revenue Recovery Agent</span></h1>
        <button onClick={runBatch} disabled={running}>
          {running ? "Running…" : "Re-run batch"}
        </button>
      </header>

      {metrics && (
        <>
          <div className="stats">
            <Stat label="Revenue at risk" value={inr(metrics.total_at_risk_paise)}
                  sub={`${metrics.cases_total} cases`} />
            <Stat label="Recovered" value={inr(metrics.total_recovered_paise)}
                  sub={`${Math.round(metrics.recovery_rate_by_value * 100)}% by value`} />
            <Stat label="Net (after action cost)" value={inr(metrics.net_recovered_paise)}
                  sub={`cost ${inr(metrics.action_cost_paise)}`} />
            <Stat label="Escalated to human" value={metrics.status_counts.escalated || 0}
                  sub="high-value / unknown cause" />
            <Stat label="Promises kept" value={`${metrics.promises_kept}/${metrics.promises_made}`}
                  sub="promise-to-pay follow-ups" />
          </div>
          <CauseBars byCause={metrics.by_cause} />
        </>
      )}

      <div className="panel">
        <h2>Cases</h2>
        <table>
          <thead>
            <tr><th>case</th><th>customer</th><th>amount</th><th>method</th><th>cause</th>
                <th>attempts</th><th>status</th></tr>
          </thead>
          <tbody>
            {cases.map((c) => (
              <tr key={c.case_id} onClick={() => openCase(c.case_id)}>
                <td className="mono">{c.case_id}</td>
                <td className="mono">{c.customer_id}</td>
                <td>{inr(c.amount_paise)}</td>
                <td>{c.method}</td>
                <td>{c.cause?.replaceAll("_", " ")}</td>
                <td>{c.attempts}</td>
                <td><span className="pill" style={{ background: STATUS_COLORS[c.status] }}>
                  {c.status}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <CaseTimeline detail={detail} onClose={() => setDetail(null)} onOptOut={optOutCustomer} />
    </div>
  );
}
