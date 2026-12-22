import { useState } from "react";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, fmtTime, inrShort, pct, qs } from "../api";
import { AX, GRID, PALETTE, RISK_COLORS, SERIES, TIP } from "./charts.js";
import { Empty, Meter, PageHead, Risk, Spinner, Stat, useLoad } from "./ui.jsx";

const RANGES = [["7", "7 days"], ["30", "30 days"], ["90", "90 days"], ["", "All time"]];

export default function Dashboard({ version, onChanged, onOpenCase, onOpenTxn }) {
  const [range, setRange] = useState("");
  const [custom, setCustom] = useState({ from: "", to: "" });
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState("");
  const q = custom.from || custom.to ? "?" + qs({ date_from: custom.from, date_to: custom.to }) : range ? `?days=${range}` : "";
  const { data: d, error } = useLoad(() => api.dashboard(q), [q, version]);
  const { data: s } = useLoad(() => api.stats(), [version]);

  const act = async (name, fn, text) => {
    if (name === "seed" && !window.confirm("Reset all demo data? Cases, decisions and uploads will be cleared.")) return;
    setBusy(name); setMsg("");
    try { setMsg(text(await fn())); onChanged(); } catch (e) { setMsg(e.message); }
    setBusy("");
  };

  if (error) return <div className="glass card bad">{error}</div>;
  if (!d) return <div className="glass card muted"><Spinner /> Loading…</div>;
  const k = d.kpis;

  return (
    <div className="stack">
      <PageHead title="Manager dashboard" sub="Live view of everything the models have scored for your bank.">
        <div className="seg" role="group" aria-label="Date range">
          {RANGES.map(([v, l]) => <button key={l} className={!custom.from && !custom.to && range === v ? "on" : ""} onClick={() => { setCustom({ from: "", to: "" }); setRange(v); }}>{l}</button>)}
        </div>
        <input type="date" aria-label="From" value={custom.from} onChange={(e) => setCustom({ ...custom, from: e.target.value })} />
        <input type="date" aria-label="To" value={custom.to} onChange={(e) => setCustom({ ...custom, to: e.target.value })} />
      </PageHead>

      <div className="grid4">
        <Stat label="Transactions monitored" value={k.total_transactions.toLocaleString("en-IN")} sub={`${inrShort(k.total_value)} total value`} />
        <Stat label="Suspicious transactions" value={k.suspicious.toLocaleString("en-IN")} tone={k.suspicious ? "warn" : ""} sub={`${inrShort(k.flagged_value)} flagged · ${k.total_transactions ? ((k.suspicious / k.total_transactions) * 100).toFixed(1) : 0}% of traffic`} />
        <Stat label="Pending investigations" value={k.pending_investigations} tone={k.pending_investigations ? "bad" : "good"} sub={`${k.confirmed_fraud_cases} confirmed fraud so far`} />
        <Stat label="High-risk accounts" value={k.high_risk_accounts} tone={k.high_risk_accounts ? "bad" : "good"} sub="risk 60 or above" />
      </div>

      {d.recent_alerts.length > 0 && (
        <div className="glass card">
          <h3>Latest alerts</h3>
          <div className="table-wrap"><table>
            <thead><tr><th>Time</th><th>Customer</th><th>Amount</th><th>Why</th><th>Risk</th><th></th></tr></thead>
            <tbody>{d.recent_alerts.map((a) => (
              <tr key={a.txn_id} className="click" onClick={() => onOpenTxn(a.txn_id)}>
                <td>{fmtTime(a.ts)}</td><td>{a.customer} <span className="muted">{a.account_id}</span></td><td>{inrShort(a.amount)}</td>
                <td style={{ whiteSpace: "normal", maxWidth: 360 }}>{a.reason}</td><td><Risk v={a.risk_score} /></td>
                <td><button className="btn sm" onClick={(e) => { e.stopPropagation(); onOpenCase(a.account_id); }}>Investigate</button></td>
              </tr>))}</tbody>
          </table></div>
        </div>
      )}

      <div className="grid2">
        <div className="glass card">
          <h3>Transaction volume and flagged activity</h3>
          {d.volume.length === 0 ? <Empty>No transactions in this period.</Empty> : (
            <ResponsiveContainer width="100%" height={250}>
              <AreaChart data={d.volume}>
                <CartesianGrid strokeDasharray="3 3" stroke={GRID} />
                <XAxis dataKey="date" stroke={AX} fontSize={11} /><YAxis stroke={AX} allowDecimals={false} />
                <Tooltip contentStyle={TIP} /><Legend />
                <Area type="monotone" dataKey="txns" name="Transactions" stroke={PALETTE.blue} fill={PALETTE.blue} fillOpacity={0.15} />
                <Area type="monotone" dataKey="alerts" name="Flagged" stroke={PALETTE.red} fill={PALETTE.red} fillOpacity={0.25} />
              </AreaChart>
            </ResponsiveContainer>)}
        </div>
        <div className="glass card">
          <h3>Risk distribution</h3>
          <ResponsiveContainer width="100%" height={250}>
            <BarChart data={d.risk_distribution}>
              <CartesianGrid strokeDasharray="3 3" stroke={GRID} />
              <XAxis dataKey="name" stroke={AX} /><YAxis scale="sqrt" stroke={AX} /><Tooltip contentStyle={TIP} />
              <Bar dataKey="value" name="Transactions" radius={[6, 6, 0, 0]}>{d.risk_distribution.map((r) => <Cell key={r.name} fill={RISK_COLORS[r.name]} />)}</Bar>
            </BarChart>
          </ResponsiveContainer>
          <p className="muted small">Low below 30, Medium 30-59, High 60-79, Critical 80 and above. Square-root scale so small bars stay visible.</p>
        </div>
      </div>

      <div className="grid3">
        <div className="glass card">
          <h3>Transaction types</h3>
          <ResponsiveContainer width="100%" height={210}>
            <PieChart><Pie data={d.type_distribution} dataKey="value" nameKey="name" innerRadius={45} outerRadius={78} paddingAngle={2}>
              {d.type_distribution.map((_, i) => <Cell key={i} fill={SERIES[i % SERIES.length]} />)}</Pie><Tooltip contentStyle={TIP} /><Legend /></PieChart>
          </ResponsiveContainer>
        </div>
        <div className="glass card">
          <h3>Investigation status</h3>
          <ResponsiveContainer width="100%" height={210}>
            <BarChart data={d.investigation_status} layout="vertical" margin={{ left: 30 }}>
              <CartesianGrid strokeDasharray="3 3" stroke={GRID} /><XAxis type="number" stroke={AX} allowDecimals={false} /><YAxis type="category" dataKey="name" stroke={AX} width={100} fontSize={11} />
              <Tooltip contentStyle={TIP} /><Bar dataKey="value" name="Cases" fill={PALETTE.violet} radius={[0, 6, 6, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
        <div className="glass card">
          <h3>Relationship telemetry</h3>
          <dl className="kv">
            <dt>Payment links</dt><dd>{d.relationships.transfer_links}</dd>
            <dt>Shared devices</dt><dd>{d.relationships.shared_device_links}</dd>
            <dt>Shared IPs</dt><dd>{d.relationships.shared_ip_links}</dd>
            <dt>Unusual hubs</dt><dd><b className={d.relationships.unusual_markers ? "bad" : ""}>{d.relationships.unusual_markers}</b> <span className="muted small">used by 3+ accounts</span></dd>
          </dl>
        </div>
      </div>

      <div className="grid2">
        <div className="glass card">
          <h3>Highest-risk accounts</h3>
          {d.top_accounts.length === 0 ? <Empty>No flagged accounts.</Empty> : d.top_accounts.map((a) => (
            <div key={a.account_id} className="row between" style={{ padding: "6px 0", cursor: "pointer" }} onClick={() => onOpenCase(a.account_id)}>
              <div><b>{a.customer_name}</b> <span className="muted small">{a.account_id} · {a.alerts} alerts · {inrShort(a.amount)}</span></div><Risk v={a.max_risk} />
            </div>))}
        </div>
        <div className="glass card">
          <h3>Most flagged merchants</h3>
          {d.top_merchants.length === 0 ? <Empty>No merchant data in flagged activity.</Empty> : d.top_merchants.map((m) => (
            <div key={m.merchant} className="row between" style={{ padding: "6px 0" }}><span>{m.merchant}</span><span className="muted small">{m.alerts} alerts · {inrShort(m.amount)}</span></div>))}
        </div>
      </div>

      <div className="grid2">
        {s && (
          <div className="glass card">
            <h3>Static rules vs Jatayu AI</h3>
            <p className="muted small">On the labelled transactions in the database.</p>
            {[["Fraud caught (recall)", s.rules.recall, s.system.recall], ["Alert precision", s.rules.precision, s.system.precision]].map(([l, a, b]) => (
              <div key={l} style={{ margin: "10px 0" }}><div className="small muted">{l}</div>
                <div className="row"><span style={{ width: 90 }} className="small">Static rules</span><Meter value={a} /><b className="mono">{pct(a)}</b></div>
                <div className="row"><span style={{ width: 90 }} className="small">Jatayu AI</span><Meter value={b} /><b className="mono">{pct(b)}</b></div></div>))}
          </div>)}
        <div className="glass card">
          <h3>Learning from investigators</h3>
          <p className="muted small">Decisions shift the signal weights, flag mule accounts and re-score the book.</p>
          {s && Object.entries(s.weights).map(([key, v]) => (
            <div key={key} className="weight-row"><span className="weight-name">{key === "model" ? "ML models" : key}</span><Meter value={v / 0.6} /><span className="weight-val">{(v * 100).toFixed(1)}%</span></div>))}
          <div className="row" style={{ marginTop: 10 }}>
            <button className="btn primary" disabled={!!busy} onClick={() => act("retrain", api.retrain, (r) => `Re-scored: ${r.newly_alerted} new alerts, ${r.cleared} cleared.`)}>{busy === "retrain" ? <Spinner /> : "Retrain from feedback"}</button>
            <button className="btn ghost" disabled={!!busy} onClick={() => act("seed", api.seed, (r) => `Demo data reset: ${r.transactions} transactions.`)}>{busy === "seed" ? <Spinner /> : "Reset demo data"}</button>
          </div>
          {msg && <div className="callout" style={{ marginTop: 8 }}>{msg}</div>}
        </div>
      </div>

      <div className="glass card">
        <h3>Employee upload activity</h3>
        {d.employee_uploads.length === 0 ? <Empty>No employee uploads yet. Employees upload data from their own portal.</Empty> : (
          <div className="table-wrap"><table>
            <thead><tr><th>Employee</th><th>Files</th><th>Valid rows</th><th>Flagged</th><th>Last upload</th></tr></thead>
            <tbody>{d.employee_uploads.map((e) => <tr key={e.phone}><td>{e.employee}</td><td>{e.batches}</td><td>{(e.rows || 0).toLocaleString("en-IN")}</td><td>{e.flagged || 0}</td><td>{fmtTime(e.last_upload)}</td></tr>)}</tbody>
          </table></div>)}
      </div>
    </div>
  );
}
