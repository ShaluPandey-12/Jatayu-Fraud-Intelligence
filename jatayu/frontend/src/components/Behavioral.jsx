import { useState } from "react";
import { api, fmtTime, inr, prettySignal } from "../api";
import { Empty, PageHead, Pill, Risk, Spinner, useLoad } from "./ui.jsx";

const TABS = ["Feature vectors", "Customer baselines", "New patterns", "Feature dictionary"];
const CAT_TONE = { Behavioural: "info", Transaction: "neutral", Device: "warn", Geographic: "warn", Network: "bad" };
const fmt = (v) => (typeof v === "number" ? (Number.isInteger(v) ? v : Math.round(v * 100) / 100) : v === true ? "yes" : v === false ? "no" : String(v));

export default function Behavioral({ version, onOpenCase }) {
  const [tab, setTab] = useState(TABS[0]);
  return (
    <div className="stack">
      <PageHead title="Behavioral intelligence" sub="How Jatayu measures what is normal for each customer, and what it found that no rule covers." />
      <div className="tabs">{TABS.map((t) => <button key={t} className={`tab ${tab === t ? "active" : ""}`} onClick={() => setTab(t)}>{t}</button>)}</div>
      {tab === TABS[0] && <Vectors version={version} onOpenCase={onOpenCase} />}
      {tab === TABS[1] && <Baselines version={version} onOpenCase={onOpenCase} />}
      {tab === TABS[2] && <Patterns version={version} onOpenCase={onOpenCase} />}
      {tab === TABS[3] && <Dictionary />}
    </div>
  );
}

function useFeatures(version) { return useLoad(() => api.featurePreview(25), [version]); }

function Vectors({ version, onOpenCase }) {
  const { data, error } = useFeatures(version);
  if (error) return <div className="glass card bad">{error}</div>;
  if (!data) return <div className="glass card"><Spinner /></div>;
  const cols = ["amount_z", "hist_mean", "txn_count_1h", "new_device", "new_dest", "is_international", "geo_jump", "balance_drain", "unusual_hour", "device_shared_accounts"];
  return (
    <div className="glass card">
      <h3>Feature vectors for the riskiest flagged transactions</h3>
      <p className="muted small">The numbers the behavioural model actually sees. Every value is computed from the customer's earlier transactions only.</p>
      {data.rows.length === 0 ? <Empty>No flagged transactions yet.</Empty> : (
        <div className="table-wrap"><table>
          <thead><tr><th>Transaction</th><th>Account</th><th>Risk</th>{cols.map((c) => <th key={c}>{prettySignal(c)}</th>)}</tr></thead>
          <tbody>{data.rows.map((r) => (
            <tr key={r.txn_id} className="click" onClick={() => onOpenCase(r.account_id)}>
              <td className="mono">{r.txn_id}</td><td>{r.account_id}</td><td><Risk v={r.risk_score} /></td>
              {cols.map((c) => <td key={c}>{r.features[c] === undefined ? "-" : fmt(r.features[c])}</td>)}
            </tr>))}</tbody>
        </table></div>)}
    </div>
  );
}

function Baselines({ version, onOpenCase }) {
  const { data } = useFeatures(version);
  if (!data) return <div className="glass card"><Spinner /></div>;
  return (
    <div className="glass card">
      <h3>Customer baselines (accounts with alerts)</h3>
      <p className="muted small">The customer's own normal. A transaction is judged against this, not against everyone else.</p>
      <div className="table-wrap"><table>
        <thead><tr><th>Customer</th><th>Transactions</th><th>Average amount</th><th>Largest</th><th>Alerts</th></tr></thead>
        <tbody>{data.baselines.map((b) => (
          <tr key={b.account_id} className="click" onClick={() => onOpenCase(b.account_id)}><td>{b.customer_name} <span className="muted">{b.account_id}</span></td><td>{b.n}</td><td>{inr(b.mean)}</td><td>{inr(b.mx)}</td><td>{b.alerts}</td></tr>))}</tbody>
      </table></div>
    </div>
  );
}

function Patterns({ version, onOpenCase }) {
  const { data, error } = useLoad(() => api.patterns(), [version]);
  if (error) return <div className="glass card bad">{error}</div>;
  if (!data) return <div className="glass card"><Spinner /></div>;
  return (
    <div className="stack">
      <div className="glass card">
        <h3>Emerging patterns</h3>
        <p className="muted small">Alerts grouped by the combination of signals that fired. Groups no static rule would catch are marked.</p>
        <div className="table-wrap"><table>
          <thead><tr><th>Signals</th><th>Alerts</th><th>Accounts</th><th>Amount</th><th>Avg risk</th><th></th></tr></thead>
          <tbody>{data.patterns.map((p, i) => (
            <tr key={i}><td style={{ whiteSpace: "normal", minWidth: 220 }}>{p.signals.slice(0, 4).map(prettySignal).join(" + ") || "-"}{p.signals.length > 4 ? ` + ${p.signals.length - 4} more` : ""}</td>
              <td>{p.count}</td><td>{p.accounts}</td><td>{inr(p.total_amount)}</td><td>{Math.round(p.avg_risk * 100)}</td>
              <td>{p.novel && <Pill tone="warn">missed by rules</Pill>} <button className="btn ghost sm" onClick={() => onOpenCase(p.example_account)}>Example</button></td></tr>))}</tbody>
        </table></div>
      </div>
      <div className="glass card">
        <h3>Unknown-pattern discovery (Isolation Forest)</h3>
        <p className="muted small">Statistically unusual transactions with few known fraud signals. Review them: confirmed ones become new knowledge.</p>
        {data.outliers.length === 0 ? <Empty>No outliers yet.</Empty> : (
          <div className="table-wrap"><table>
            <thead><tr><th>Time</th><th>Account</th><th>Type</th><th>Amount</th><th>Anomaly</th><th>Known signals</th><th></th></tr></thead>
            <tbody>{data.outliers.map((o) => (
              <tr key={o.txn_id}><td>{fmtTime(o.ts)}</td><td>{o.account_id}</td><td>{o.txn_type}</td><td>{inr(o.amount)}</td><td>{Math.round(o.anomaly * 100)}</td>
                <td>{o.known_signals.map(prettySignal).join(", ") || "none"}</td>
                <td>{o.novel && <Pill tone="info">novel</Pill>} <button className="btn ghost sm" onClick={() => onOpenCase(o.account_id)}>Open</button></td></tr>))}</tbody>
          </table></div>)}
      </div>
    </div>
  );
}

function Dictionary() {
  const { data, error } = useLoad(() => api.featureDictionary(), []);
  if (error) return <div className="glass card bad">{error}</div>;
  if (!data) return <div className="glass card"><Spinner /></div>;
  return (
    <div className="glass card">
      <h3>Feature dictionary and leakage controls</h3>
      <p className="muted small">Every feature the platform computes, how it is calculated, and what it is allowed to look at.</p>
      <div className="table-wrap"><table>
        <thead><tr><th>Feature</th><th>Group</th><th>Definition</th><th>Source fields</th><th>Available when</th><th>Leakage control</th></tr></thead>
        <tbody>{data.map((f) => (
          <tr key={f.key}><td className="mono">{f.key}</td><td><Pill tone={CAT_TONE[f.category]}>{f.category}</Pill></td>
            <td style={{ whiteSpace: "normal", minWidth: 240 }}>{f.formula}</td><td style={{ whiteSpace: "normal" }}>{f.source}</td>
            <td style={{ whiteSpace: "normal" }}>{f.availability}</td><td style={{ whiteSpace: "normal", minWidth: 240 }} className="muted">{f.leakage}</td></tr>))}</tbody>
      </table></div>
    </div>
  );
}
