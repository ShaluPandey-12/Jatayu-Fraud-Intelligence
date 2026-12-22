import { useEffect, useRef, useState } from "react";
import { api, fmtTime, prettySignal } from "../api";
import { Pill, Spinner, useLoad } from "./ui.jsx";

const TABS = ["Team", "Policies", "Audit log", "Security", "System"];

export default function Admin({ version, onChanged, onIdleChanged }) {
  const [tab, setTab] = useState("Team");
  return (
    <div>
      <div className="tabs">{TABS.map((t) => <button key={t} className={`tab ${tab === t ? "active" : ""}`} onClick={() => setTab(t)}>{t}</button>)}</div>
      {tab === "Team" && <Team />}
      {tab === "Policies" && <Policies />}
      {tab === "Security" && <Security onIdleChanged={onIdleChanged} />}
      {tab === "Audit log" && <Audit version={version} />}
      {tab === "System" && <System />}
    </div>
  );
}

function Team() {
  const [n, setN] = useState(0);
  const { data } = useLoad(() => api.users(), [n]);
  const [phone, setPhone] = useState(""); const [name, setName] = useState(""); const [err, setErr] = useState("");
  const add = async (e) => { e.preventDefault(); setErr(""); try { await api.addUser(phone, name); setPhone(""); setName(""); setN(n + 1); } catch (x) { setErr(x.message); } };
  return (
    <div className="glass card">
      <h3>Team access</h3>
      <p className="muted small">One manager has full access. Employees can only upload data. Each signs in with their registered mobile number and an OTP.</p>
      <div className="table-wrap"><table><thead><tr><th>Name</th><th>Phone</th><th>Role</th><th>Status</th><th></th></tr></thead>
        <tbody>{(data || []).map((u) => (
          <tr key={u.phone}><td>{u.name}</td><td>{u.phone}</td><td>{u.role}</td><td><Pill tone={u.active ? "good" : "neutral"}>{u.active ? "active" : "disabled"}</Pill></td>
            <td>{u.role === "employee" && u.active ? <button className="btn ghost sm" onClick={async () => { await api.disableUser(u.phone); setN(n + 1); }}>Disable</button> : null}</td></tr>
        ))}</tbody></table></div>
      <form className="row" style={{ marginTop: 12 }} onSubmit={add}>
        <input placeholder="Employee name" value={name} onChange={(e) => setName(e.target.value)} required />
        <input placeholder="10-digit mobile" value={phone} onChange={(e) => setPhone(e.target.value)} inputMode="numeric" required />
        <button className="btn primary">Add employee</button>
      </form>
      {err && <div className="callout warn">{err}</div>}
    </div>
  );
}

function Policies() {
  const [n, setN] = useState(0);
  const { data } = useLoad(() => api.policies(), [n]);
  const [msg, setMsg] = useState(""); const [busy, setBusy] = useState(false); const inp = useRef(null);
  const up = async (f) => { if (!f) return; setBusy(true); setMsg(""); try { const r = await api.uploadPolicy(f); setMsg(`Indexed ${r.chunks ?? ""} sections from ${f.name}`); setN(n + 1); } catch (e) { setMsg(e.message); } setBusy(false); };
  return (
    <div className="glass card">
      <h3>Bank policy documents (RAG knowledge base)</h3>
      <p className="muted small">The investigation agent retrieves from these and cites them. Upload your own SOPs (.pdf, .md, .txt). The bundled ones are samples.</p>
      <ul>{(data?.files || []).map((f) => <li key={f}>{f}</li>)}</ul>
      {data && <p className="muted small">Vector store: {JSON.stringify(data)}</p>}
      <button className="btn primary" disabled={busy} onClick={() => inp.current.click()}>{busy ? <Spinner /> : "Upload policy"}</button>
      <input ref={inp} type="file" accept=".pdf,.md,.txt" hidden onChange={(e) => up(e.target.files[0])} />
      {msg && <div className="callout">{msg}</div>}
    </div>
  );
}

function Security({ onIdleChanged }) {
  const [n, setN] = useState(0);
  const { data } = useLoad(() => api.security(), [n]);
  const [idle, setIdle] = useState(null);
  const [msg, setMsg] = useState("");
  useEffect(() => { if (data) setIdle(data.idle_minutes); }, [data]);
  if (!data) return <div className="glass card muted"><Spinner /></div>;
  const save = async () => { try { await api.setIdle(idle); onIdleChanged?.(idle); setMsg("Saved. It applies to every session from now on."); setN(n + 1); } catch (e) { setMsg(e.message); } };
  return (
    <div className="stack">
      <div className="grid2">
        <div className="glass card">
          <h3>Session and access</h3>
          <dl className="kv">
            <dt>Bank</dt><dd>{data.bank}</dd><dt>Manager</dt><dd>{data.manager_name} · {data.manager_phone}</dd>
            <dt>Employees</dt><dd>{data.employees} active</dd><dt>Live sessions</dt><dd>{data.active_sessions}</dd>
            <dt>Hard session limit</dt><dd>{data.session_minutes} minutes</dd><dt>One-time code</dt><dd>{data.otp_demo_mode ? "Demo mode (shown on screen, no SMS)" : "Sent by SMS"} · expires in {data.otp_expiry_minutes} min · {data.otp_max_attempts} attempts</dd>
          </dl>
          <h4>Idle timeout</h4>
          <div className="row"><input type="range" min="2" max="60" step="1" value={idle ?? 15} onChange={(e) => setIdle(+e.target.value)} aria-label="Idle timeout in minutes" /><b>{idle} min</b><button className="btn primary" onClick={save}>Save</button></div>
          <p className="muted small">Signed out automatically after this long without activity.</p>
          {msg && <div className="callout">{msg}</div>}
        </div>
        <div className="glass card"><h3>Security policy</h3><ul>{data.policies.map((p) => <li key={p}>{p}</li>)}</ul></div>
      </div>
    </div>
  );
}

function Audit({ version }) {
  const { data } = useLoad(() => api.audit(), [version]);
  return (
    <div className="glass card"><h3>Audit log</h3>
      <div className="table-wrap"><table><thead><tr><th>Time</th><th>Who</th><th>Role</th><th>Action</th><th>Target</th><th>Detail</th></tr></thead>
        <tbody>{(data || []).map((a) => <tr key={a.id}><td>{fmtTime(a.ts)}</td><td>{a.actor}</td><td>{a.role}</td><td>{a.action}</td><td>{a.target}</td><td>{a.detail}</td></tr>)}</tbody></table></div></div>
  );
}

function System() {
  const { data } = useLoad(() => api.system(), []);
  if (!data) return <div className="glass card muted"><Spinner /></div>;
  return (
    <div className="glass card"><h3>System status</h3>
      <div className="table-wrap"><table><tbody>
        <tr><td>Bank</td><td>{data.bank}</td></tr>
        <tr><td>ML models</td><td>{Object.entries(data.models).map(([k, v]) => <div key={k}>{k}: {typeof v === "string" ? v : JSON.stringify(v)}</div>)}</td></tr>
        {Object.keys(data.model_errors || {}).length > 0 && <tr><td>Model errors</td><td className="bad">{JSON.stringify(data.model_errors)}</td></tr>}
        <tr><td>Vector store</td><td>{JSON.stringify(data.vector_store)}</td></tr>
        <tr><td>Anomaly detector</td><td>{data.anomaly_detector}</td></tr>
        <tr><td>Agent</td><td>{data.agent}</td></tr>
        <tr><td>OTP</td><td>{data.otp_demo_mode ? "Demo mode (OTP shown on screen; no SMS)" : "SMS"}</td></tr>
        <tr><td>Session</td><td>{data.session_minutes} min hard limit, {data.idle_minutes} min idle</td></tr>
      </tbody></table></div></div>
  );
}
