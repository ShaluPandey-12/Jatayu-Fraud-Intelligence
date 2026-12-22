import { useEffect, useState } from "react";
import { api, inr, prettySignal } from "../api";
import { Pill, Risk, Spinner } from "./ui.jsx";

const TYPES = ["TRANSFER", "CASH_OUT", "PAYMENT", "DEBIT", "CASH_IN", "CARD_PURCHASE", "ONLINE_PURCHASE"];
const TONE = { ALLOW: "good", REVIEW: "warn", HOLD: "bad" };

export default function LiveScore({ onChanged, onOpenCase }) {
  const [accts, setAccts] = useState([]);
  const [f, setF] = useState({ account_id: "", amount: 25000, txn_type: "TRANSFER", dest_account_id: "", country: "", device_id: "" });
  const [res, setRes] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.accounts().then((a) => { setAccts(a); setF((x) => ({ ...x, account_id: x.account_id || a[0]?.account_id || "" })); }).catch((e) => setErr(e.message)); }, []);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });

  const submit = async (e) => {
    e.preventDefault(); setBusy(true); setErr(""); setRes(null);
    const body = { ...f, amount: Number(f.amount) };
    Object.keys(body).forEach((k) => body[k] === "" && delete body[k]);
    try { setRes(await api.scoreTxn(body)); onChanged(); } catch (x) { setErr(x.message); }
    setBusy(false);
  };

  return (
    <div className="grid2">
      <form className="glass card" onSubmit={submit}>
        <h3>Score a transaction in real time</h3>
        <p className="muted small">Simulates a payment arriving from the core banking system. The decision is explainable and non-fraud is never blocked silently: risky ones go to review.</p>
        <div className="form">
          <label>Account<select value={f.account_id} onChange={set("account_id")}>{accts.map((a) => <option key={a.account_id} value={a.account_id}>{a.account_id} · {a.customer_name}</option>)}</select></label>
          <label>Amount (₹)<input type="number" min="1" value={f.amount} onChange={set("amount")} required /></label>
          <label>Type<select value={f.txn_type} onChange={set("txn_type")}>{TYPES.map((t) => <option key={t}>{t}</option>)}</select></label>
          <label>Beneficiary account<input value={f.dest_account_id} onChange={set("dest_account_id")} placeholder="optional" /></label>
          <label>Country<input value={f.country} onChange={set("country")} placeholder="e.g. IN, AE (blank = home)" /></label>
          <label>Device id<input value={f.device_id} onChange={set("device_id")} placeholder="optional" /></label>
        </div>
        <button className="btn primary" disabled={busy || !f.account_id}>{busy ? <Spinner /> : "Score it"}</button>
        {err && <div className="callout warn">{err}</div>}
      </form>

      <div className="glass card">
        <h3>Decision</h3>
        {!res && <div className="empty">Submit a transaction to see its decision.</div>}
        {res && (
          <>
            <div className="row"><Pill tone={TONE[res.decision]}>{res.decision}</Pill><Risk v={res.risk_score} big /><span className="muted small">model: {res.model_name} · alert threshold {Math.round(res.threshold * 100)}</span></div>
            <p className="small">{inr(f.amount)} · {f.txn_type}</p>
            <div className="score-row">
              {[["ML", res.model_score], ["Behaviour", res.behavior_score], ["Network", res.network_score], ["Anomaly", res.anomaly_score]].map(([l, v]) => <div key={l} className="mini"><span className="small muted">{l}</span><span className="mono">{Math.round((v || 0) * 100)}</span></div>)}
            </div>
            <h4>Why</h4>
            <ul>{res.reasons.length ? res.reasons.map((r, i) => <li key={i}>{r}</li>) : <li>Consistent with this customer's normal behaviour.</li>}</ul>
            <div className="chips">{Object.entries(res.contributions).map(([k, v]) => <span key={k} className="chip">{prettySignal(k)} {(v * 100).toFixed(1)}</span>)}</div>
            {res.decision !== "ALLOW" && <button className="btn" style={{ marginTop: 10 }} onClick={() => onOpenCase(f.account_id)}>Open case</button>}
          </>
        )}
      </div>
    </div>
  );
}
