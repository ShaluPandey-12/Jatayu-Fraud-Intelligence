import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, fmtTime, pct } from "../api";
import { AX, GRID, PALETTE, TIP } from "./charts.js";
import { Empty, PageHead, Pill, Spinner, useLoad } from "./ui.jsx";

const Matrix = ({ m }) => (
  <div className="matrix" aria-label="Confusion matrix">
    <div style={{ background: "#dcfce7" }}>TN {m.tn}</div><div style={{ background: "#ffedd5" }}>FP {m.fp}</div>
    <div style={{ background: "#fee2e2" }}>FN {m.fn}</div><div style={{ background: "#dbeafe" }}>TP {m.tp}</div>
  </div>
);

export default function Models({ version }) {
  const { data: d, error } = useLoad(() => api.models(), [version]);
  if (error) return <div className="glass card bad">{error}</div>;
  if (!d) return <div className="glass card"><Spinner /></div>;
  const chart = d.comparison.map((c) => ({ name: c.name.replace(/ \(.*\)/, ""), Precision: Math.round(c.precision * 100), Recall: Math.round(c.recall * 100), F1: Math.round(c.f1 * 100) }));
  const sys = d.comparison.find((c) => c.kind === "system");
  return (
    <div className="stack">
      <PageHead title="Model performance" sub="What is loaded, how each signal performs, and how the fused score compares." />
      <div className="callout warn">{d.evaluation_note}</div>
      <div className="grid3">
        {d.models.map((m) => (
          <div key={m.name} className="glass card">
            <div className="row between"><h3 style={{ margin: 0 }}>{m.label}</h3><Pill tone={m.loaded ? "good" : "bad"}>{m.loaded ? "loaded" : "not loaded"}</Pill></div>
            {m.card && <p className="muted small">{m.card.dataset}<br />{m.card.algorithm}</p>}
            {m.loaded ? <p className="small">Decision threshold {(m.threshold * 100).toFixed(1)}% · {m.n_features} input features</p> : <p className="small bad">{m.error || "File not found in backend/models. The heuristic fallback is used for this type."}</p>}
            {m.card?.notebook_metrics && Object.keys(m.card.notebook_metrics).length > 0 && (
              <div className="chips" title="Taken from the Kaggle training notebook">{Object.entries(m.card.notebook_metrics).map(([k, v]) => <span key={k} className="chip">{k.replace(/_/g, " ")} {v}</span>)}</div>)}
            {m.evaluation ? (<><h4>On the data in this system</h4><div className="row small"><span>Precision <b>{pct(m.evaluation.precision)}</b></span><span>Recall <b>{pct(m.evaluation.recall)}</b></span><span>F1 <b>{pct(m.evaluation.f1)}</b></span></div><Matrix m={m.evaluation} /></>) : <p className="muted small">Not used on any transaction yet.</p>}
            {m.card?.note && <p className="muted small" style={{ marginTop: 8 }}>{m.card.note}</p>}
          </div>))}
      </div>

      <div className="glass card">
        <h3>Rules vs models vs fused score</h3>
        <ResponsiveContainer width="100%" height={280}>
          <BarChart data={chart}><CartesianGrid strokeDasharray="3 3" stroke={GRID} /><XAxis dataKey="name" stroke={AX} fontSize={11} interval={0} /><YAxis unit="%" stroke={AX} domain={[0, 100]} /><Tooltip contentStyle={TIP} /><Legend />
            <Bar dataKey="Precision" fill={PALETTE.blue} radius={[4, 4, 0, 0]} /><Bar dataKey="Recall" fill={PALETTE.teal} radius={[4, 4, 0, 0]} /><Bar dataKey="F1" fill={PALETTE.violet} radius={[4, 4, 0, 0]} /></BarChart>
        </ResponsiveContainer>
        <div className="table-wrap"><table><thead><tr><th>Approach</th><th>Precision</th><th>Recall</th><th>F1</th><th>False-alarm rate</th><th>Caught / missed</th></tr></thead>
          <tbody>{d.comparison.map((c) => <tr key={c.name} className={c.kind === "system" ? "hl" : ""}><td><b>{c.name}</b></td><td>{pct(c.precision)}</td><td>{pct(c.recall)}</td><td>{pct(c.f1)}</td><td>{pct(c.fpr)}</td><td>{c.tp} / {c.fn}</td></tr>)}</tbody></table></div>
        {sys && <p className="muted small">{d.fraud_rows} fraud rows among {d.labelled_rows.toLocaleString("en-IN")} labelled transactions.</p>}
      </div>

      <div className="grid2">
        <div className="glass card">
          <h3>Learning and feedback</h3>
          <p className="muted small">Manager decisions are the labels the system learns from. Confirmed and dismissed cases update the signal weights and the case memory.</p>
          <div className="row small"><Pill tone="info">Isolation Forest: unsupervised</Pill><Pill tone="neutral">memory: {d.memory.case_memories ?? "?"} cases · {d.memory.policy_chunks ?? "?"} policy chunks</Pill></div>
          {Object.entries(d.weights).map(([k, v]) => <div key={k} className="row between small" style={{ padding: "2px 0" }}><span style={{ textTransform: "capitalize" }}>{k}</span><b>{(v * 100).toFixed(1)}%</b></div>)}
        </div>
        <div className="glass card">
          <h3>Feedback log</h3>
          {d.feedback.length === 0 ? <Empty>No decisions yet.</Empty> : <div className="table-wrap" style={{ maxHeight: 260, overflowY: "auto" }}><table><thead><tr><th>When</th><th>Account</th><th>Decision</th><th>Used for learning</th></tr></thead>
            <tbody>{d.feedback.map((f, i) => <tr key={i}><td>{fmtTime(f.ts)}</td><td>{f.account_id}</td><td>{f.verdict}</td><td>{f.eligible ? "yes" : "no (escalation)"}</td></tr>)}</tbody></table></div>}
        </div>
      </div>
    </div>
  );
}
