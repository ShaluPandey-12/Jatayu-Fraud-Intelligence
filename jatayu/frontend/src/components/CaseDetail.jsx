import { useEffect, useState } from "react";
import { api, fmtTime, inr } from "../api";
import { Meter, Pill, Risk, Spinner } from "./ui.jsx";
import AgentReport from "./AgentReport.jsx";
import Explain from "./Explain.jsx";
import GraphView from "./GraphView.jsx";
import Copilot from "./Copilot.jsx";

const ACTIONS = {
  approve_block: ["Confirmed fraud: approve block", "danger", "Freezes the account, flags linked beneficiaries and devices, and teaches the system."],
  dismiss: ["Genuine: false positive", "", "Closes the case as a false alarm and lowers the weight of the signals that fired."],
  escalate: ["Needs further investigation", "ghost", "Keeps it open for senior review without a final verdict."],
};

export default function CaseDetail({ accountId, version, onChanged, onOpenTxn }) {
  const [d, setD] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState(null);
  const [notes, setNotes] = useState("");
  const [local, setLocal] = useState(0);

  useEffect(() => {
    if (!accountId) return;
    setErr(""); setPending(null); setNotes("");
    api.caseDetail(accountId).then(setD).catch((e) => setErr(e.message));
  }, [accountId, version, local]);

  if (!accountId) return <div className="glass card empty">Select a case from the queue to investigate.</div>;
  if (err) return <div className="glass card bad">{err}</div>;
  if (!d) return <div className="glass card muted"><Spinner /> Loading…</div>;

  const { account: a, lead } = d;
  const investigate = async () => { setBusy(true); try { await api.investigate(accountId); setLocal((x) => x + 1); } catch (e) { setErr(e.message); } setBusy(false); };
  const decide = async () => {
    try { await api.decide(accountId, pending, notes); setPending(null); setNotes(""); onChanged(); setLocal((x) => x + 1); } catch (e) { setErr(e.message); }
  };

  return (
    <div className="stack">
      <div className="glass card">
        <div className="row between">
          <div><h2 style={{ margin: 0 }}>{a.customer_name}</h2><div className="muted small">{a.account_id} · {a.home_country} · balance {inr(a.balance)}</div></div>
          <div className="row">{a.frozen ? <Pill tone="warn">on hold</Pill> : null}{lead && <Risk v={lead.risk_score} big />}</div>
        </div>
        {lead && (
          <div className="score-row">
            {[["ML models", lead.model_score], ["Behaviour", lead.behavior_score], ["Network", lead.network_score], ["Anomaly", lead.anomaly_score]].map(([l, v]) => (
              <div key={l} className="mini"><span className="small muted">{l}</span><Meter value={v} /><span className="mono">{Math.round((v || 0) * 100)}</span></div>
            ))}
          </div>
        )}
        <h4>Your decision (human in the loop)</h4>
        <p className="muted small">The AI only recommends. Nothing is blocked until you decide.</p>
        {d.is_open ? (
          <>
            <div className="row">
              {Object.entries(ACTIONS).map(([k, [label, cls]]) => (
                <button key={k} className={`btn ${cls}`} onClick={() => setPending(k)} disabled={!!pending && pending !== k}>{label}</button>
              ))}
            </div>
            {pending && (
              <div className="callout warn">
                <b>{ACTIONS[pending][0]}?</b> {ACTIONS[pending][2]}
                <textarea style={{ width: "100%", marginTop: 8 }} rows={2} placeholder="Notes (kept in the audit log and memory)" value={notes} onChange={(e) => setNotes(e.target.value)} />
                <div className="row" style={{ marginTop: 8 }}>
                  <button className="btn primary" onClick={decide}>Confirm</button>
                  <button className="btn ghost" onClick={() => setPending(null)}>Cancel</button>
                </div>
              </div>
            )}
          </>
        ) : <p className="muted small">This case is closed.</p>}
        {d.decisions?.length > 0 && (
          <div className="small" style={{ marginTop: 10 }}>{d.decisions.map((x, i) => <div key={i}><b>{x.verdict}</b> by {x.actor} · {fmtTime(x.ts)} {x.notes && `· ${x.notes}`}</div>)}</div>
        )}
      </div>

      <AgentReport report={d.report} busy={busy} onRun={investigate} />
      <Explain lead={lead} mlExplain={d.ml_explain} />
      <GraphView accountId={accountId} version={version} />
      <div className="glass card"><Copilot accountId={accountId} title="Ask about this case" /></div>

      <div className="glass card">
        <h3>Flagged transactions</h3>
        <div className="table-wrap"><table>
          <thead><tr><th>Time</th><th>Type</th><th>Amount</th><th>To</th><th>Country</th><th>Device</th><th>Risk</th></tr></thead>
          <tbody>{d.alerts.map((t) => (
            <tr key={t.txn_id} className="click" onClick={() => onOpenTxn?.(t.txn_id)}><td>{fmtTime(t.ts)}</td><td>{t.txn_type}</td><td>{inr(t.amount)}</td><td>{t.dest_account_id || t.merchant || "-"}</td><td>{t.country}</td><td>{t.device_id}</td><td><Risk v={t.risk_score} /></td></tr>
          ))}</tbody>
        </table></div>
      </div>
      <div className="glass card">
        <h3>Recent activity</h3>
        <div className="table-wrap"><table>
          <thead><tr><th>Time</th><th>Type</th><th>Amount</th><th>To</th><th>Country</th><th>Risk</th></tr></thead>
          <tbody>{d.recent.map((t) => (
            <tr key={t.txn_id}><td>{fmtTime(t.ts)}</td><td>{t.txn_type}</td><td>{inr(t.amount)}</td><td>{t.dest_account_id || t.merchant || "-"}</td><td>{t.country}</td><td>{Math.round((t.risk_score || 0) * 100)}</td></tr>
          ))}</tbody>
        </table></div>
      </div>
    </div>
  );
}
