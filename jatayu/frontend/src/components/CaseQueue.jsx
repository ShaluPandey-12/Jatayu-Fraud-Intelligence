import { useEffect, useState } from "react";
import { api, inr } from "../api";
import { Pill, Risk } from "./ui.jsx";

export default function CaseQueue({ version, selected, onSelect }) {
  const [status, setStatus] = useState("open");
  const [cases, setCases] = useState([]);
  const [err, setErr] = useState("");

  useEffect(() => {
    api.cases(status).then((c) => { setCases(c); setErr(""); }).catch((e) => setErr(e.message));
  }, [status, version]);

  return (
    <aside className="queue" aria-label="Case queue">
      <div className="glass card" style={{ padding: 12 }}>
        <div className="row between">
          <h3 style={{ margin: 0 }}>Prioritised cases <span className="muted small">({cases.length})</span></h3>
          <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Filter cases">
            <option value="open">Open</option><option value="closed">Closed</option><option value="all">All</option>
          </select>
        </div>
        <p className="muted small" style={{ margin: "8px 0 0" }}>Alerts are grouped per customer and sorted by risk, amount and number of alerts.</p>
      </div>
      {err && <p className="bad small">{err}</p>}
      {cases.map((c) => (
        <div key={c.account_id} className={`glass case-card ${selected === c.account_id ? "selected" : ""}`}
             onClick={() => onSelect(c.account_id)} role="button" tabIndex={0} onKeyDown={(e) => e.key === "Enter" && onSelect(c.account_id)}>
          <div className="row between"><b>{c.customer_name}</b><Risk v={c.max_risk} /></div>
          <div className="muted small">{c.account_id} · {c.alert_count} alert{c.alert_count > 1 ? "s" : ""} · {inr(c.total_amount)}</div>
          <div className="chips">
            {c.top_reasons.slice(0, 2).map((r) => <span key={r} className="chip">{r.length > 50 ? r.slice(0, 48) + "…" : r}</span>)}
          </div>
          <div className="row small">
            {c.status === "confirmed" && <Pill tone="bad">fraud confirmed</Pill>}
            {c.status === "dismissed" && <Pill>dismissed</Pill>}
            {c.status === "escalated" && <Pill tone="info">escalated</Pill>}
            {c.frozen && <Pill tone="warn" title="Outgoing transactions on hold">on hold</Pill>}
            {!c.caught_by_rules && <Pill tone="warn" title="No static rule would have raised this">missed by rules</Pill>}
            {c.uncertain && <Pill tone="info" title="Close to the threshold: your decision teaches the model the most">label me</Pill>}
          </div>
        </div>
      ))}
      {cases.length === 0 && !err && <div className="glass card empty">No cases here.</div>}
    </aside>
  );
}
