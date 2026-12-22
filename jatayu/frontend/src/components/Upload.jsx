import { useRef, useState } from "react";
import { api, download, downloadPost, fmtTime } from "../api";
import { Empty, PageHead, Pill, Spinner, useLoad, usePoll } from "./ui.jsx";

const SOURCE = { PAYSIM: "PaySim format", SPARKOV: "Sparkov format", IEEE_CIS: "IEEE-CIS format", CUSTOM_SYNTHETIC: "Generic / synthetic format" };

export function Diagnostics({ d }) {
  if (!d?.columns) return null;
  return (
    <div className="stack" style={{ gap: 10 }}>
      <h4>Data quality</h4>
      <div className="row small">
        <Pill tone="info">{SOURCE[d.source_type] || d.source_type}</Pill><Pill>{d.rows?.toLocaleString("en-IN")} rows · {d.n_columns} columns</Pill>
        <Pill tone={d.missing_cells ? "warn" : "good"}>{d.missing_cells} missing cells</Pill><Pill tone={d.duplicates ? "warn" : "good"}>{d.duplicates} duplicates</Pill>
        {d.fraud_count != null && <Pill tone="info">{d.fraud_count} fraud / {d.genuine_count} genuine labels</Pill>}
      </div>
      <div className="table-wrap" style={{ maxHeight: 200, overflowY: "auto" }}><table><thead><tr><th>Column</th><th>Type</th><th>Missing</th></tr></thead>
        <tbody>{d.columns.map((c) => <tr key={c.name}><td>{c.name}</td><td className="muted">{c.dtype}</td><td>{c.missing}</td></tr>)}</tbody></table></div>
      {d.preview?.length > 0 && (<><h4>First rows</h4><div className="table-wrap"><table><thead><tr>{Object.keys(d.preview[0]).slice(0, 12).map((k) => <th key={k}>{k}</th>)}</tr></thead>
        <tbody>{d.preview.map((r, i) => <tr key={i}>{Object.values(r).slice(0, 12).map((v, j) => <td key={j}>{v ?? "-"}</td>)}</tr>)}</tbody></table></div></>)}
    </div>
  );
}

export default function Upload({ role, onChanged, onOpenCase, onUploaded, embedded }) {
  const [file, setFile] = useState(null);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [info, setInfo] = useState(null);
  const [status, setStatus] = useState(null);
  const [tick, setTick] = useState(0);
  const [synth, setSynth] = useState({ customers: 12, fraud_ring: 4 });
  const inp = useRef(null);
  const manager = role === "manager";
  const { data: history } = useLoad(() => api.uploads(), [tick]);

  usePoll(async () => {
    const s = await api.uploadStatus(info.batch_id);
    setStatus(s);
    if (s.status !== "processing") { setTick((t) => t + 1); onChanged?.(); onUploaded?.(); return true; }
    return false;
  }, !!info && (!status || status.status === "processing"), 1200);

  const pick = (f) => { setErr(""); setInfo(null); setStatus(null); if (f && !/\.(csv|txt)$/i.test(f.name)) { setErr("Please choose a .csv file"); return; } setFile(f); };
  const send = async () => {
    setBusy(true); setErr("");
    try { setInfo(await api.upload(file)); setStatus(null); } catch (e) { setErr(e.message); }
    setBusy(false);
  };
  const done = status && status.status !== "processing";

  return (
    <div className="stack">
      {!embedded && <PageHead title={manager ? "Upload data" : "Upload transactions"} sub={manager ? "Add a transaction file for scoring." : "Send today's transaction file to the bank's fraud team. You will get a receipt; analysis stays with the manager."} />}
      <div className="glass card">
        <h3>Choose a file</h3>
        <p className="muted small">CSV only, up to 25 MB. PaySim, Sparkov, IEEE-CIS and generic layouts are recognised automatically. Missing columns are filled where possible.</p>
        <div className={`dropzone ${over ? "over" : ""}`} onClick={() => inp.current.click()} role="button" tabIndex={0}
             onKeyDown={(e) => e.key === "Enter" && inp.current.click()}
             onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
             onDrop={(e) => { e.preventDefault(); setOver(false); pick(e.dataTransfer.files[0]); }}>
          {file ? <><b>{file.name}</b><div className="muted small">{(file.size / 1024).toFixed(0)} KB</div></> : <><b>Drop a CSV here</b><div className="muted small">or click to browse</div></>}
          <input ref={inp} type="file" accept=".csv,.txt" hidden onChange={(e) => pick(e.target.files[0])} />
        </div>
        <div className="row" style={{ marginTop: 12 }}>
          <button className="btn primary" disabled={!file || busy || (info && !done)} onClick={send}>{busy ? <Spinner /> : manager ? "Upload and analyse" : "Submit to fraud team"}</button>
          <button className="btn ghost" onClick={() => download("/api/upload/template", "jatayu_upload_template.csv").catch((e) => setErr(e.message))}>Download template</button>
          <button className="btn ghost" onClick={() => download("/api/upload/sample", "jatayu_sample_upload.csv").catch((e) => setErr(e.message))}>Download sample data</button>
        </div>
        {err && <div className="callout bad">{err}</div>}
      </div>

      {!manager && (
        <div className="glass card">
          <h3>Need test data?</h3>
          <p className="muted small">Generate a synthetic transaction file (no real customer data) to try the upload.</p>
          <div className="row">
            <label className="small muted">Customers <input type="number" min="5" max="200" value={synth.customers} onChange={(e) => setSynth({ ...synth, customers: +e.target.value })} style={{ width: 80 }} /></label>
            <button className="btn" onClick={() => downloadPost("/api/synthetic/generate", { customers: synth.customers, fraud_ring: 3, seed: Math.floor(Math.random() * 9000) + 10 }, "synthetic_transactions.csv").catch((e) => setErr(e.message))}>Generate and download</button>
          </div>
        </div>)}

      {info && (
        <div className="glass card">
          <h3>{done ? (status.status === "done" ? (manager ? "Analysis complete" : "Submitted") : "Processing failed") : <><Spinner /> {manager ? "Analysing…" : "Submitting…"}</>}</h3>
          <div className="row small">
            <Pill>{info.rows_total} rows</Pill><Pill tone="good">{info.rows_ok} accepted</Pill>
            {info.rows_rejected > 0 && <Pill tone="warn">{info.rows_rejected} rejected</Pill>}
            <Pill tone="info">{SOURCE[info.source_type] || info.source_type}</Pill>
            {manager && info.has_labels && <Pill tone="info">fraud labels found</Pill>}
          </div>
          {manager && done && status.status === "done" && (
            <div className={`callout ${status.new_alerts ? "warn" : "good"}`}>
              {status.new_alerts ? <><b>{status.new_alerts} suspicious transactions</b> across {status.accounts_alerted} account(s).</> : "No abnormal activity detected."}
              {status.summary?.top_accounts?.length > 0 && <div className="chips" style={{ marginTop: 6 }}>{status.summary.top_accounts.map((t) => <button key={t.account_id} className="chip" onClick={() => onOpenCase(t.account_id)}>{t.account_id} · {Math.round(t.risk * 100)}</button>)}</div>}
            </div>)}
          {!manager && done && status.status === "done" && <div className="callout good">Your file was received and is being reviewed by the fraud team. Reference <b>{info.batch_id}</b>.</div>}
          {done && status.status === "failed" && <div className="callout bad">{status.summary?.error || "Processing failed."}</div>}
          {info.warnings?.map((w, i) => <div key={i} className="callout warn">{w}</div>)}
          <h4>Column mapping</h4>
          <div className="table-wrap"><table><thead><tr><th>Your column</th><th>Used as</th></tr></thead>
            <tbody>{Object.entries(info.mapping).map(([k, v]) => <tr key={k}><td>{v}</td><td>{k}</td></tr>)}</tbody></table></div>
          {info.unmapped_columns?.length > 0 && <p className="muted small">Ignored columns: {info.unmapped_columns.join(", ")}</p>}
          {info.rejected_examples?.length > 0 && (<><h4>Rejected rows (examples)</h4><ul className="small">{info.rejected_examples.map((r, i) => <li key={i}>{typeof r === "string" ? r : JSON.stringify(r)}</li>)}</ul></>)}
          {manager && <Diagnostics d={info.diagnostics} />}
        </div>)}

      {!embedded && (
        <div className="glass card">
          <h3>{manager ? "All uploads" : "Your uploads"}</h3>
          {history?.length === 0 ? <Empty>Nothing uploaded yet.</Empty> : (
            <div className="table-wrap"><table>
              <thead><tr><th>When</th>{manager && <th>By</th>}<th>File</th><th>Rows</th><th>Status</th>{manager && <th>Alerts</th>}</tr></thead>
              <tbody>{(history || []).map((b) => (
                <tr key={b.batch_id}><td>{fmtTime(b.ts)}</td>{manager && <td>{b.uploader_name}</td>}<td>{b.filename}</td><td>{b.rows_ok}/{b.rows_total}</td>
                  <td><Pill tone={b.status === "done" ? "good" : b.status === "failed" ? "bad" : "info"}>{!manager && b.status === "done" ? "received" : b.status}</Pill></td>{manager && <td>{b.new_alerts}</td>}</tr>))}</tbody>
            </table></div>)}
        </div>)}
    </div>
  );
}
