import { useEffect, useState } from "react";
import { api, download, fmtTime, inr, prettySignal, qs } from "../api";
import { Drawer, Empty, Meter, PageHead, Pill, Risk, Sev, Spinner } from "./ui.jsx";

const EMPTY = { search: "", risk: "", txn_type: "", min_amount: "", max_amount: "", date_from: "", date_to: "", employee: "", alerts_only: "", sort: "risk" };

export function TxnDrawer({ id, onClose, onOpenCase }) {
  const [t, setT] = useState(null);
  const [err, setErr] = useState("");
  useEffect(() => { setT(null); api.txn(id).then(setT).catch((e) => setErr(e.message)); }, [id]);
  return (
    <Drawer onClose={onClose} title={`Transaction ${id}`}>
      {err && <div className="callout bad">{err}</div>}
      {!t && !err && <Spinner />}
      {t && (
        <div className="stack">
          <div className="row between">
            <div><Sev level={t.risk_category} /> <Pill tone={t.status === "none" ? "neutral" : "warn"}>{t.classification}</Pill></div>
            <Risk v={t.risk_score} big />
          </div>
          <div className="callout"><b>Recommended action:</b> {t.recommended_action}</div>
          <dl className="kv">
            <dt>Customer</dt><dd>{t.customer_name} <span className="muted">{t.account_id}</span></dd>
            <dt>Amount</dt><dd><b>{inr(t.amount)}</b> · {t.txn_type}</dd>
            <dt>Time</dt><dd>{fmtTime(t.ts)}</dd>
            <dt>Beneficiary / merchant</dt><dd>{t.dest_account_id || t.merchant || "-"}</dd>
            <dt>Country</dt><dd>{t.country || "-"}</dd>
            <dt>Device</dt><dd>{t.device_id || "-"} {t.device_type ? `(${t.device_type})` : ""} {t.shared_device_accounts > 1 && <Pill tone="warn">used by {t.shared_device_accounts} accounts</Pill>}</dd>
            <dt>IP address</dt><dd>{t.ip || "-"}</dd>
            <dt>Source</dt><dd>{t.uploaded_by}</dd>
          </dl>

          <div><h4>Why it was flagged</h4>
            {t.reasons.length ? <ul>{t.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul> : <p className="muted">Nothing unusual about this transaction.</p>}</div>

          <div><h4>Signals (0-100)</h4>
            {[["Trained ML models", t.model_score], ["Behavioural deviation", t.behavior_score], ["Network", t.network_score], ["Unsupervised anomaly", t.anomaly_score]].map(([l, v]) => (
              <div key={l} className="weight-row"><span style={{ width: 150 }}>{l}</span><Meter value={v} /><span className="weight-val">{Math.round((v || 0) * 100)}</span></div>))}
            <p className="muted small">Model used: {t.model_name}</p>
          </div>

          {Object.keys(t.ml_detail || {}).length > 0 && (
            <div><h4>Individual model outputs</h4>
              <div className="table-wrap"><table><thead><tr><th>Model</th><th>Fraud probability</th><th>Its decision threshold</th><th>Verdict</th></tr></thead>
                <tbody>{Object.entries(t.ml_detail).map(([n, d]) => (
                  <tr key={n}><td>{n}</td><td>{(d.probability * 100).toFixed(1)}%</td><td>{(d.threshold * 100).toFixed(1)}%</td>
                    <td><Pill tone={d.probability >= d.threshold ? "bad" : "good"}>{d.probability >= d.threshold ? "fraud" : "genuine"}</Pill></td></tr>))}</tbody></table></div></div>)}

          {t.rules?.length > 0 && <div><h4>Rules triggered</h4><div className="chips">{t.rules.map((r) => <span key={r.id} className="chip"><Sev level={r.severity} /> {r.name}</span>)}</div></div>}

          <div><h4>Behavioural features</h4>
            <div className="table-wrap"><table><tbody>{Object.entries(t.behavior || {}).filter(([k]) => !["hour"].includes(k)).map(([k, v]) => (
              <tr key={k}><td className="muted">{prettySignal(k)}</td><td>{typeof v === "number" ? Math.round(v * 100) / 100 : String(v)}</td></tr>))}</tbody></table></div></div>

          <div><h4>Customer history</h4>
            <p className="small">{t.history.n} transactions since {fmtTime(t.history.first)}, average {inr(t.history.mean)}, largest {inr(t.history.mx)}, {t.history.alerts} flagged.</p>
            {t.previous.length > 0 ? (
              <div className="table-wrap"><table><thead><tr><th>Time</th><th>Type</th><th>Amount</th><th>To</th><th>Risk</th></tr></thead>
                <tbody>{t.previous.map((p) => <tr key={p.txn_id}><td>{fmtTime(p.ts)}</td><td>{p.txn_type}</td><td>{inr(p.amount)}</td><td>{p.dest_account_id || p.merchant || "-"}</td><td>{Math.round(p.risk_score * 100)}</td></tr>)}</tbody></table></div>
            ) : <Empty>No earlier transactions.</Empty>}</div>

          {t.related_alerts.length > 0 && <div><h4>Other alerts on this account</h4><div className="chips">{t.related_alerts.map((r) => <span key={r.txn_id} className="chip">{r.txn_id} · {inr(r.amount)} · {Math.round(r.risk_score * 100)}</span>)}</div></div>}

          {t.status !== "none" && <button className="btn primary" onClick={() => { onClose(); onOpenCase(t.account_id); }}>Open AI investigation</button>}
        </div>)}
    </Drawer>
  );
}

export default function Transactions({ focus, onClearFocus, version, onOpenCase }) {
  const [f, setF] = useState(EMPTY);
  const [page, setPage] = useState(1);
  const [data, setData] = useState(null);
  const [types, setTypes] = useState([]);
  const [open, setOpen] = useState(focus);
  const [err, setErr] = useState("");
  useEffect(() => { api.txnTypes().then(setTypes).catch(() => {}); }, []);
  useEffect(() => { if (focus) setOpen(focus); }, [focus]);
  useEffect(() => { setData(null); api.transactions({ ...f, page, page_size: 25 }).then((d) => { setData(d); setErr(""); }).catch((e) => setErr(e.message)); }, [f, page, version]);
  const set = (k) => (e) => { setPage(1); setF({ ...f, [k]: e.target.value }); };
  const close = () => { setOpen(null); onClearFocus?.(); };

  return (
    <div className="stack">
      <PageHead title="Transaction monitoring" sub="Every scored transaction. Click a row for the full explanation.">
        <button className="btn" onClick={() => download(`/api/transactions?${qs({ ...f, fmt: "csv" })}`, "jatayu_transactions.csv").catch((e) => setErr(e.message))}>Export CSV</button>
      </PageHead>
      <div className="glass card">
        <div className="filters">
          <label>Search<input placeholder="Txn id, account or name" value={f.search} onChange={set("search")} /></label>
          <label>Risk<select value={f.risk} onChange={set("risk")}><option value="">All</option><option value="critical">Critical</option><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option></select></label>
          <label>Type<select value={f.txn_type} onChange={set("txn_type")}><option value="">All</option>{types.map((t) => <option key={t}>{t}</option>)}</select></label>
          <label>Show<select value={f.alerts_only} onChange={set("alerts_only")}><option value="">All transactions</option><option value="true">Flagged only</option></select></label>
          <label>Min ₹<input type="number" min="0" value={f.min_amount} onChange={set("min_amount")} style={{ width: 110 }} /></label>
          <label>Max ₹<input type="number" min="0" value={f.max_amount} onChange={set("max_amount")} style={{ width: 110 }} /></label>
          <label>From<input type="date" value={f.date_from} onChange={set("date_from")} /></label>
          <label>To<input type="date" value={f.date_to} onChange={set("date_to")} /></label>
          <label>Uploaded by<input placeholder="Employee name" value={f.employee} onChange={set("employee")} /></label>
          <label>Sort<select value={f.sort} onChange={set("sort")}><option value="risk">Highest risk</option><option value="time">Newest</option><option value="amount">Largest amount</option></select></label>
          <button className="btn ghost" onClick={() => { setF(EMPTY); setPage(1); }}>Reset</button>
        </div>
      </div>
      {err && <div className="callout bad">{err}</div>}
      <div className="glass card">
        {!data ? <Spinner /> : data.items.length === 0 ? <Empty>No transactions match these filters.</Empty> : (
          <>
            <div className="table-wrap"><table>
              <thead><tr><th>Time</th><th>Transaction</th><th>Customer</th><th>Type</th><th>Amount</th><th>To</th><th>Country</th><th>Risk</th><th>Status</th></tr></thead>
              <tbody>{data.items.map((t) => (
                <tr key={t.txn_id} className={`click ${t.risk_score >= 0.8 ? "hl" : ""}`} onClick={() => setOpen(t.txn_id)}>
                  <td>{fmtTime(t.ts)}</td><td className="mono">{t.txn_id}</td><td>{t.customer_name} <span className="muted">{t.account_id}</span></td><td>{t.txn_type}</td>
                  <td>{inr(t.amount)}</td><td>{t.dest_account_id || t.merchant || "-"}</td><td>{t.country}</td><td><Risk v={t.risk_score} /></td>
                  <td><Pill tone={t.status === "none" ? "neutral" : t.status === "confirmed" ? "bad" : t.status === "dismissed" ? "good" : "warn"}>{t.status === "none" ? "normal" : t.status}</Pill></td>
                </tr>))}</tbody>
            </table></div>
            <div className="pager"><span className="muted small">{data.total.toLocaleString("en-IN")} transactions · page {data.page} of {data.pages}</span>
              <button className="btn sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</button>
              <button className="btn sm" disabled={page >= data.pages} onClick={() => setPage(page + 1)}>Next</button></div>
          </>)}
      </div>
      {open && <TxnDrawer id={open} onClose={close} onOpenCase={onOpenCase} />}
    </div>
  );
}
