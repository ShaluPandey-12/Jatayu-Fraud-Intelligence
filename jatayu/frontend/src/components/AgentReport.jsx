import { Pill, Spinner, riskTone } from "./ui.jsx";

const LEVEL = { critical: 0.9, high: 0.65, medium: 0.45, low: 0.1 };

export default function AgentReport({ report, busy, onRun }) {
  return (
    <div className="glass card">
      <div className="row between">
        <h3>AI investigation (LangGraph agent)</h3>
        <button className="btn primary" disabled={busy} onClick={onRun}>
          {busy ? <><Spinner /> Investigating…</> : report ? "Re-run" : "Run AI investigation"}
        </button>
      </div>
      {!report && !busy && <p className="muted small">The agent pulls the customer baseline, devices, linked accounts, bank policies (RAG) and similar past cases, writes a report, then a guardrail checks every cited figure against the data.</p>}
      {busy && <p className="muted">Calling tools and retrieving policies…</p>}
      {report && !busy && (
        <>
          <div className="row">
            <span className={`risk big ${riskTone(LEVEL[report.risk_level] ?? 0.1)}`}>{String(report.risk_level).toUpperCase()}</span>
            <b>{report.fraud_type}</b>
            {report.confidence != null && <span className="muted small">confidence {Math.round(report.confidence * 100)}%</span>}
            <Pill tone={report.grounding_score >= 0.95 ? "good" : "warn"} title="Share of identifiers and figures in the report found in the source data">grounding {Math.round((report.grounding_score ?? 1) * 100)}%</Pill>
          </div>
          <p>{report.summary}</p>
          {report.findings && (
            <div className="cols c2" style={{ marginTop: 6 }}>
              {[["Behavioural deviations", "behavioral"], ["Device analysis", "device"], ["Geographic analysis", "geographic"], ["Network analysis", "network"]].map(([t, k]) => (
                <div key={k} className="note" style={{ whiteSpace: "normal" }}><b>{t}</b><ul style={{ margin: "4px 0 0" }}>{report.findings[k].map((x, i) => <li key={i}>{x}</li>)}</ul></div>))}
            </div>)}
          <h4>Evidence</h4>
          <ul>{(report.evidence || []).map((e, i) => <li key={i}>{e}</li>)}</ul>
          {report.timeline?.length > 0 && (<><h4>Timeline</h4><ul className="timeline">{report.timeline.map((t, i) => <li key={i}><span className="muted small">{String(t.time).replace("T", " ")}</span> {t.event}</li>)}</ul></>)}
          <div className="callout"><b>Recommended action:</b> {report.recommended_action}<div className="small muted">Final approval stays with you.</div></div>
          {report.customer_questions?.length > 0 && (<><h4>Questions for the customer</h4><ul>{report.customer_questions.map((q, i) => <li key={i}>{q}</li>)}</ul></>)}
          {report.policy_citations?.length > 0 && (<><h4>Policies cited</h4><div className="chips">{report.policy_citations.map((p, i) => <span key={i} className="chip" title={p.source}>{p.title}{p.section ? ` · ${p.section}` : ""}</span>)}</div></>)}
          {report.similar_cases?.length > 0 && (<><h4>Similar past cases</h4><ul>{report.similar_cases.map((c, i) => <li key={i}><b>{c.account_id}</b> ({c.verdict}) {c.notes}</li>)}</ul></>)}
          {report.warnings?.length > 0 && <div className="callout warn">{report.warnings.map((w, i) => <div key={i}>{w}</div>)}</div>}
          {report.findings?.limitations?.length > 0 && <div className="callout warn"><b>Limitations</b><ul style={{ margin: "4px 0 0" }}>{report.findings.limitations.map((x, i) => <li key={i}>{x}</li>)}</ul></div>}
          <div className="chips">{(report.graph_trace || []).map((n, i) => <span key={i} className="chip">{n}</span>)}</div>
          <div className="muted small">Source: {report.source} · {report.latency_ms} ms · {String(report.generated_at).replace("T", " ")}</div>
        </>
      )}
    </div>
  );
}
