import { useEffect, useState } from "react";
import { api, fmtTime, inr } from "../api";
import { Empty, PageHead, Pill, Risk, Sev, Spinner } from "./ui.jsx";

const ACTION = { Critical: "Hold and call customer", High: "Review today", Medium: "Monitor", Low: "None" };

export default function Alerts({ version, onOpenCase, onOpenTxn }) {
  const [status, setStatus] = useState("open");
  const [risk, setRisk] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [d, setD] = useState(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    setD(null);
    const p = { alerts_only: "true", sort: "risk", page, page_size: 20, risk, search, status: status === "all" ? "" : status };
    api.transactions(p).then((x) => { setD(x); setErr(""); }).catch((e) => setErr(e.message));
  }, [status, risk, search, page, version]);
  const reset = (fn) => (e) => { setPage(1); fn(e.target.value); };

  return (
    <div className="stack">
      <PageHead title="Fraud alerts" sub="Every transaction the system flagged, highest risk first. The manager decides what happens next." />
      <div className="glass card">
        <div className="filters">
          <label>Status<select value={status} onChange={reset(setStatus)}><option value="open">Open</option><option value="escalated">Escalated</option><option value="confirmed">Confirmed fraud</option><option value="dismissed">False positive</option><option value="all">All</option></select></label>
          <label>Risk<select value={risk} onChange={reset(setRisk)}><option value="">All</option><option value="critical">Critical</option><option value="high">High</option><option value="medium">Medium</option></select></label>
          <label>Search<input placeholder="Account, name or txn id" value={search} onChange={reset(setSearch)} /></label>
        </div>
      </div>
      {err && <div className="callout bad">{err}</div>}
      <div className="glass card">
        {!d ? <Spinner /> : d.items.length === 0 ? <Empty>No alerts match. That is good news if you were hoping for none.</Empty> : (
          <>
            <div className="table-wrap"><table>
              <thead><tr><th>Severity</th><th>Time</th><th>Customer</th><th>Amount</th><th>Type</th><th>Status</th><th>Recommended</th><th></th></tr></thead>
              <tbody>{d.items.map((t) => (
                <tr key={t.txn_id} className="click" onClick={() => onOpenTxn(t.txn_id)}>
                  <td><Sev level={t.risk_category} /> <Risk v={t.risk_score} /></td><td>{fmtTime(t.ts)}</td>
                  <td>{t.customer_name} <span className="muted">{t.account_id}</span></td><td>{inr(t.amount)}</td><td>{t.txn_type}</td>
                  <td><Pill tone={t.status === "confirmed" ? "bad" : t.status === "dismissed" ? "good" : t.status === "escalated" ? "info" : "warn"}>{t.status === "dismissed" ? "false positive" : t.status}</Pill></td>
                  <td>{ACTION[t.risk_category]}</td>
                  <td><button className="btn sm primary" onClick={(e) => { e.stopPropagation(); onOpenCase(t.account_id); }}>Investigate</button></td>
                </tr>))}</tbody>
            </table></div>
            <div className="pager"><span className="muted small">{d.total} alerts · page {d.page} of {d.pages}</span>
              <button className="btn sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</button>
              <button className="btn sm" disabled={page >= d.pages} onClick={() => setPage(page + 1)}>Next</button></div>
          </>)}
      </div>
    </div>
  );
}
