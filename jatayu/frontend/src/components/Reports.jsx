import { useState } from "react";
import { api, fmtTime, inrShort, prettySignal } from "../api";
import { Empty, PageHead, Pill, Spinner, Stat, useLoad } from "./ui.jsx";

async function makePdf(r) {
  const { jsPDF } = await import("jspdf");
  const doc = new jsPDF({ unit: "pt", format: "a4" });
  const W = 515; let y = 50;
  const line = (txt, size = 10, bold = false, gap = 4) => {
    doc.setFont("helvetica", bold ? "bold" : "normal"); doc.setFontSize(size);
    doc.splitTextToSize(String(txt).replace(/₹/g, "Rs "), W).forEach((l) => { if (y > 780) { doc.addPage(); y = 50; } doc.text(l, 40, y); y += size + gap; });
  };
  line("Jatayu - Fraud intelligence report", 18, true, 8);
  line(`${r.bank} · generated ${fmtTime(r.generated_at)}`, 10, false, 10);
  line("Executive summary", 13, true, 6); line(r.narrative, 10, false, 6); y += 8;
  const k = r.kpis;
  line("Key figures", 13, true, 6);
  [`Transactions monitored: ${k.total_transactions}`, `Suspicious transactions: ${k.suspicious} (${(r.flag_rate * 100).toFixed(2)}%)`,
    `Confirmed fraud cases: ${r.confirmed}`, `Closed as false positive: ${r.false_positives}`, `Pending investigations: ${k.pending_investigations}`,
    `High-risk accounts: ${k.high_risk_accounts}`, `Value flagged: ${inrShort(k.flagged_value)}`].forEach((t) => line("- " + t));
  y += 8; line("Recommended manager actions", 13, true, 6); r.recommended_actions.forEach((a) => line("- " + a, 10, false, 5));
  y += 8; line("Detected patterns", 13, true, 6);
  r.patterns.forEach((p) => line(`- ${p.signals.slice(0, 4).map(prettySignal).join(" + ")}: ${p.count} alerts on ${p.accounts} accounts${p.novel ? " (not covered by any static rule)" : ""}`));
  if (r.employee_uploads.length) { y += 8; line("Employee upload activity", 13, true, 6); r.employee_uploads.forEach((e) => line(`- ${e.employee}: ${e.batches} files, ${e.rows} rows, ${e.flagged || 0} flagged`)); }
  y += 10; line(r.disclaimer, 8, false, 3);
  doc.save("jatayu_fraud_report.pdf");
}

export default function Reports({ version }) {
  const { data: r, error } = useLoad(() => api.report(), [version]);
  const [busy, setBusy] = useState(false);
  if (error) return <div className="glass card bad">{error}</div>;
  if (!r) return <div className="glass card"><Spinner /> Preparing report…</div>;
  const k = r.kpis;
  return (
    <div className="stack">
      <PageHead title="Reports and analytics" sub={`${r.bank} · generated ${fmtTime(r.generated_at)}`}>
        <button className="btn" onClick={() => window.print()}>Print</button>
        <button className="btn primary" disabled={busy} onClick={async () => { setBusy(true); try { await makePdf(r); } finally { setBusy(false); } }}>{busy ? <Spinner /> : "Download PDF"}</button>
      </PageHead>
      <div className="glass card">
        <div className="row between"><h3>Executive summary</h3><Pill tone="neutral">written by {r.narrative_source === "Claude" ? "Claude" : "template (add an API key for Claude)"}</Pill></div>
        <p>{r.narrative}</p>
      </div>
      <div className="grid4">
        <Stat label="Flag rate" value={`${(r.flag_rate * 100).toFixed(2)}%`} sub={`${k.suspicious} of ${k.total_transactions.toLocaleString("en-IN")}`} />
        <Stat label="Confirmed fraud" value={r.confirmed} tone={r.confirmed ? "bad" : ""} sub="cases approved for block" />
        <Stat label="False positives" value={r.false_positives} sub="dismissed by the manager" />
        <Stat label="Case closure rate" value={`${Math.round(r.closure_rate * 100)}%`} sub={`${k.pending_investigations} pending`} />
      </div>
      <div className="grid2">
        <div className="glass card">
          <h3>Recommended manager actions</h3>
          <ol>{r.recommended_actions.map((a, i) => <li key={i}>{a}</li>)}</ol>
        </div>
        <div className="glass card">
          <h3>Highest-risk accounts</h3>
          {r.high_risk.length === 0 ? <Empty>None.</Empty> : <div className="table-wrap"><table><thead><tr><th>Customer</th><th>Alerts</th><th>Flagged value</th><th>Risk</th></tr></thead>
            <tbody>{r.high_risk.map((a) => <tr key={a.account_id}><td>{a.customer_name} <span className="muted">{a.account_id}</span></td><td>{a.alerts}</td><td>{inrShort(a.amount)}</td><td>{Math.round(a.max_risk * 100)}</td></tr>)}</tbody></table></div>}
        </div>
      </div>
      <div className="glass card">
        <h3>Detected patterns</h3>
        <div className="table-wrap"><table><thead><tr><th>Signals</th><th>Alerts</th><th>Accounts</th><th>Flagged value</th><th></th></tr></thead>
          <tbody>{r.patterns.map((p, i) => <tr key={i}><td style={{ whiteSpace: "normal" }}>{p.signals.slice(0, 4).map(prettySignal).join(" + ")}</td><td>{p.count}</td><td>{p.accounts}</td><td>{inrShort(p.total_amount)}</td><td>{p.novel && <Pill tone="warn">not covered by rules</Pill>}</td></tr>)}</tbody></table></div>
      </div>
      <div className="glass card">
        <h3>Employee data contribution</h3>
        {r.employee_uploads.length === 0 ? <Empty>No employee uploads yet.</Empty> : <div className="table-wrap"><table><thead><tr><th>Employee</th><th>Files</th><th>Rows</th><th>Flagged</th><th>Last upload</th></tr></thead>
          <tbody>{r.employee_uploads.map((e) => <tr key={e.phone}><td>{e.employee}</td><td>{e.batches}</td><td>{e.rows}</td><td>{e.flagged || 0}</td><td>{fmtTime(e.last_upload)}</td></tr>)}</tbody></table></div>}
      </div>
      <p className="muted small">{r.disclaimer}</p>
    </div>
  );
}
