import { useState } from "react";
import { api, downloadPost, fmtTime } from "../api";
import { Empty, PageHead, Pill, Spinner, useLoad } from "./ui.jsx";
import Upload, { Diagnostics } from "./Upload.jsx";

const ADAPTERS = [
  ["Sparkov", "Card purchases", "Merchant, category, amount, customer job and location. Scored by the Sparkov model."],
  ["IEEE-CIS", "Online purchases", "Amount, product, device type and card identity. Scored by the IEEE-CIS model. Each card becomes one customer."],
  ["PaySim", "Mobile-money transfers", "Transfers, cash-out, payments with balances before and after. Scored by the PaySim model."],
  ["Generic", "Any other CSV", "Columns are matched by name (account, amount, time, device, country...). Scored by behaviour, network and anomaly signals plus the nearest model."],
];

export default function DatasetLab({ onChanged, onOpenCase }) {
  const [n, setN] = useState(0);
  const { data: sets } = useLoad(() => api.datasets(), [n]);
  const [synth, setSynth] = useState({ customers: 40, fraud_ring: 5, seed: 11 });
  const [msg, setMsg] = useState("");
  const [open, setOpen] = useState(null);

  const remove = async (b) => {
    if (!window.confirm(`Remove ${b.filename} and the ${b.rows_ok} transactions it added? Remaining data is re-scored.`)) return;
    try { const r = await api.deleteDataset(b.batch_id); setMsg(`Removed ${r.removed_transactions} transactions from ${r.filename}.`); setN((x) => x + 1); onChanged(); } catch (e) { setMsg(e.message); }
  };

  return (
    <div className="stack">
      <PageHead title="Dataset lab" sub="Bring data in, check its quality, remove it again, or generate synthetic data." />
      <div className="cols c2">{ADAPTERS.map(([t, s, d]) => <div key={t} className="glass card"><b>{t}</b> <span className="muted small">· {s}</span><div className="muted small">{d}</div></div>)}</div>
      <Upload role="manager" embedded onChanged={() => setN((x) => x + 1)} onOpenCase={onOpenCase} onUploaded={() => onChanged()} />

      <div className="glass card">
        <h3>Synthetic data generator</h3>
        <p className="muted small">Creates a labelled transaction file with realistic customers, a fraud ring sharing devices, and tricky legitimate cases. No real data involved. Download it, then upload it above.</p>
        <div className="filters">
          <label>Customers<input type="number" min="5" max="500" value={synth.customers} onChange={(e) => setSynth({ ...synth, customers: +e.target.value })} /></label>
          <label>Fraud ring size<input type="number" min="1" max="50" value={synth.fraud_ring} onChange={(e) => setSynth({ ...synth, fraud_ring: +e.target.value })} /></label>
          <label>Seed<input type="number" value={synth.seed} onChange={(e) => setSynth({ ...synth, seed: +e.target.value })} /></label>
          <button className="btn primary" onClick={() => downloadPost("/api/synthetic/generate", synth, `synthetic_${synth.customers}c_seed${synth.seed}.csv`).catch((e) => setMsg(e.message))}>Generate CSV</button>
        </div>
      </div>

      {msg && <div className="callout">{msg}</div>}
      <div className="glass card">
        <h3>Import history</h3>
        {!sets ? <Spinner /> : sets.length === 0 ? <Empty>No imports yet. The built-in demo data is not an import.</Empty> : (
          <div className="table-wrap"><table>
            <thead><tr><th>When</th><th>File</th><th>Format</th><th>By</th><th>Rows</th><th>Flagged</th><th>Quality</th><th></th></tr></thead>
            <tbody>{sets.map((b) => {
              const d = b.summary?.diagnostics;
              return (
                <tr key={b.batch_id}><td>{fmtTime(b.ts)}</td><td>{b.filename}</td><td>{b.summary?.source_type || "-"}</td><td>{b.uploader_name}</td><td>{b.rows_ok}/{b.rows_total}</td><td>{b.new_alerts ?? "-"}</td>
                  <td>{d ? <button className="btn sm ghost" onClick={() => setOpen(open === b.batch_id ? null : b.batch_id)}>{d.missing_cells} missing · {d.duplicates} dup</button> : "-"}</td>
                  <td><Pill tone={b.status === "done" ? "good" : b.status === "failed" ? "bad" : "info"}>{b.status}</Pill> <button className="btn sm danger" onClick={() => remove(b)}>Remove</button></td></tr>);
            })}</tbody>
          </table></div>)}
        {open && <Diagnostics d={sets.find((b) => b.batch_id === open)?.summary?.diagnostics} />}
      </div>
    </div>
  );
}
