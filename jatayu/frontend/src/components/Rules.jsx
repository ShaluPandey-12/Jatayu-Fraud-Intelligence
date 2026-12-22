import { useEffect, useState } from "react";
import { api, fmtTime, prettySignal } from "../api";
import { Empty, PageHead, Sev, Spinner, Toggle, useLoad } from "./ui.jsx";

const BLANK = { name: "", description: "", condition_type: "HIGH_AMOUNT", threshold: 100000, severity: "MEDIUM", weight: 5, enabled: true };

export default function Rules({ onChanged }) {
  const [n, setN] = useState(0);
  const { data, error } = useLoad(() => api.rules(), [n]);
  const [form, setForm] = useState(null);       // rule being edited/created
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState("");
  const [thr, setThr] = useState(null);
  const [w, setW] = useState(null);
  useEffect(() => { if (data) { setThr(data.threshold); setW(data.weights); } }, [data]);

  if (error) return <div className="glass card bad">{error}</div>;
  if (!data || !w) return <div className="glass card"><Spinner /></div>;

  const guard = async (name, fn, ok) => { setBusy(name); setMsg(""); try { const r = await fn(); setMsg(typeof ok === "function" ? ok(r) : ok); setN((x) => x + 1); } catch (e) { setMsg(e.message); } setBusy(""); };
  const save = () => guard("save", () => (form.rule_id ? api.updateRule(form.rule_id, form) : api.createRule(form)).then((r) => { setForm(null); return r; }), "Rule saved. Use “Apply rules to existing data” to re-score.");
  const toggle = (r, on) => guard("t" + r.rule_id, () => api.updateRule(r.rule_id, { ...r, enabled: on }), "Updated. Apply rules to re-score existing data.");
  const apply = () => guard("apply", async () => { const r = await api.applyRules(); onChanged(); return r; }, (r) => `Re-scored ${r.rows} transactions. ${r.new_alerts} new alerts.`);
  const saveScoring = () => guard("scoring", async () => { const r = await api.saveSettings({ threshold: thr, weights: w }); onChanged(); return r; }, (r) => `Saved. ${r.newly_alerted ?? 0} new alerts, ${r.cleared ?? 0} cleared.`);
  const isNumeric = form && !["NEW_DEVICE", "INTERNATIONAL", "IMPOSSIBLE_TRAVEL", "UNUSUAL_HOUR", "LINKED_TO_FLAGGED"].includes(form.condition_type);

  return (
    <div className="stack">
      <PageHead title="Rules and scoring" sub="Encode the bank's own policy as rules, and tune how the signals are combined.">
        <button className="btn" onClick={() => setForm({ ...BLANK })}>+ New rule</button>
        <button className="btn primary" disabled={!!busy} onClick={apply}>{busy === "apply" ? <Spinner /> : "Apply rules to existing data"}</button>
      </PageHead>
      {msg && <div className="callout">{msg}</div>}

      <div className="glass card">
        <h3>Detection rules</h3>
        <p className="muted small">A triggered rule adds its weight (in points, capped at 10 in total) to the fused score and appears in the explanation. Rules never block anything alone.</p>
        {data.rules.length === 0 ? <Empty>No rules yet.</Empty> : (
          <div className="table-wrap"><table>
            <thead><tr><th>On</th><th>Rule</th><th>Condition</th><th>Threshold</th><th>Severity</th><th>Weight</th><th>Last edited</th><th></th></tr></thead>
            <tbody>{data.rules.map((r) => (
              <tr key={r.rule_id}><td><Toggle on={r.enabled} label={`Enable ${r.name}`} onChange={(v) => toggle(r, v)} /></td>
                <td style={{ whiteSpace: "normal", minWidth: 200 }}><b>{r.name}</b><div className="muted small">{r.description}</div></td>
                <td style={{ whiteSpace: "normal" }}>{r.condition_label}</td><td>{r.threshold}</td><td><Sev level={r.severity} /></td><td>{r.weight}</td>
                <td className="muted small">{r.updated_by}<br />{fmtTime(r.updated_at)}</td>
                <td><button className="btn sm" onClick={() => setForm({ ...r })}>Edit</button> <button className="btn sm ghost" onClick={() => window.confirm(`Delete “${r.name}”?`) && guard("d", () => api.deleteRule(r.rule_id), "Rule deleted.")}>Delete</button></td></tr>))}</tbody>
          </table></div>)}
      </div>

      {form && (
        <div className="glass card">
          <h3>{form.rule_id ? "Edit rule" : "New rule"}</h3>
          <div className="form">
            <label>Name<input value={form.name} maxLength={80} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
            <label>Condition<select value={form.condition_type} onChange={(e) => setForm({ ...form, condition_type: e.target.value })}>{Object.entries(data.conditions).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
            <label>Description<input value={form.description} maxLength={300} onChange={(e) => setForm({ ...form, description: e.target.value })} /></label>
            {isNumeric ? <label>Threshold<input type="number" step="any" value={form.threshold} onChange={(e) => setForm({ ...form, threshold: +e.target.value })} /></label> : <div />}
            <label>Severity<select value={form.severity} onChange={(e) => setForm({ ...form, severity: e.target.value })}>{["LOW", "MEDIUM", "HIGH", "CRITICAL"].map((s) => <option key={s}>{s}</option>)}</select></label>
            <label>Weight (0-20 points)<input type="number" min="0" max="20" value={form.weight} onChange={(e) => setForm({ ...form, weight: +e.target.value })} /></label>
          </div>
          <div className="row"><button className="btn primary" disabled={!!busy || !form.name.trim()} onClick={save}>Save rule</button><button className="btn ghost" onClick={() => setForm(null)}>Cancel</button></div>
        </div>)}

      <div className="glass card">
        <h3>Sensitivity and signal weights</h3>
        <p className="muted small">Lower threshold means more alerts. Weights are normalised to 100% and also adapt from manager decisions.</p>
        <label className="small muted">Alert threshold: <b>{Math.round(thr * 100)}</b></label>
        <input type="range" min="0.1" max="0.9" step="0.01" value={thr} onChange={(e) => setThr(Number(e.target.value))} style={{ width: "100%" }} aria-label="Alert threshold" />
        {Object.keys(w).map((k) => (
          <div key={k} className="weight-row"><span className="weight-name">{k === "model" ? "ML models" : prettySignal(k)}</span>
            <input type="range" min="0.01" max="0.8" step="0.01" value={w[k]} onChange={(e) => setW({ ...w, [k]: Number(e.target.value) })} aria-label={`${k} weight`} /><span className="weight-val">{w[k].toFixed(2)}</span></div>))}
        <button className="btn primary" disabled={!!busy} onClick={saveScoring}>{busy === "scoring" ? <Spinner /> : "Save and re-score"}</button>
      </div>
    </div>
  );
}
