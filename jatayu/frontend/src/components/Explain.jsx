import { prettySignal } from "../api";

const COL = { model: "#7dd3fc", behavior: "#a78bfa", network: "#fb7185", anomaly: "#fbbf24", consensus_bonus: "#34d399", rules: "#0d9488" };

export default function Explain({ lead, mlExplain }) {
  if (!lead) return null;
  const contrib = lead.signals?.fusion?.contributions || {};
  const total = Object.values(contrib).reduce((a, b) => a + b, 0) || 1;
  const feats = mlExplain?.features || [];
  const max = Math.max(0.01, ...feats.map((f) => Math.abs(f.contribution)));
  return (
    <div className="glass card">
      <h3>Why was this flagged?</h3>
      <p className="muted small">How the {Math.round(lead.risk_score * 100)} risk score was built from four independent signals.</p>
      <div className="stackbar" role="img" aria-label="Risk score contributions">
        {Object.entries(contrib).filter(([, v]) => v > 0).map(([k, v]) => (
          <div key={k} style={{ width: `${(v / total) * 100}%`, background: COL[k] }} title={`${prettySignal(k)}: ${(v * 100).toFixed(1)}`}>
            {v / total > 0.12 ? prettySignal(k) : ""}
          </div>
        ))}
      </div>
      <div className="chips">
        {Object.entries(contrib).map(([k, v]) => (
          <span key={k} className="chip"><i style={{ background: COL[k], display: "inline-block", width: 8, height: 8, borderRadius: 4, marginRight: 6 }} />{prettySignal(k)} {(v * 100).toFixed(1)}</span>
        ))}
      </div>
      {lead.reasons?.length > 0 && <><h4>Reasons</h4><ul>{lead.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul></>}
      {feats.length > 0 && (
        <>
          <h4>What the {mlExplain.model} model reacted to</h4>
          <p className="muted small">Probability {(mlExplain.probability * 100).toFixed(0)}% (its threshold {(mlExplain.threshold * 100).toFixed(0)}%). Bars show how much the probability drops when a feature is removed.</p>
          {feats.map((f) => (
            <div key={f.feature} className="attr-row">
              <span>{f.feature} = <b>{String(f.value)}</b></span>
              <div className="attr-bar"><i style={{ background: f.contribution >= 0 ? "#fb7185" : "#34d399", left: f.contribution >= 0 ? "50%" : `${50 - (Math.abs(f.contribution) / max) * 50}%`, width: `${(Math.abs(f.contribution) / max) * 50}%` }} /></div>
              <span className="mono">{f.contribution > 0 ? "+" : ""}{(f.contribution * 100).toFixed(1)}</span>
            </div>
          ))}
        </>
      )}
    </div>
  );
}
