import { useEffect, useState } from "react";
import { api, fmtTime, inrShort } from "../api";
import { Drawer, Empty, PageHead, Pill, Risk, Sev, Spinner, useLoad } from "./ui.jsx";

const COLS = ["Open", "In Progress", "Awaiting Review", "Closed"];

function Workflow({ id, onClose, onChanged, onOpenCase }) {
  const [wf, setWf] = useState(null);
  const [text, setText] = useState("");
  const [kind, setKind] = useState("note");
  const [err, setErr] = useState("");
  const { data: users } = useLoad(() => api.users(), []);
  const TEAM = ["", ...(users || []).filter((u) => u.active).map((u) => u.name)];
  const load = () => api.workflow(id).then(setWf).catch((e) => setErr(e.message));
  useEffect(() => { setWf(null); load(); }, [id]);  // eslint-disable-line react-hooks/exhaustive-deps
  const run = async (fn) => { try { await fn(); setErr(""); await load(); onChanged(); } catch (e) { setErr(e.message); } };
  return (
    <Drawer onClose={onClose} title={`Case ${id}`}>
      {!wf ? <Spinner /> : (
        <div className="stack">
          {err && <div className="callout bad">{err}</div>}
          <div className="row"><Pill tone={wf.status === "Closed" ? "good" : "info"}>{wf.status}</Pill><button className="btn sm primary" onClick={() => { onClose(); onOpenCase(id); }}>Open investigation</button></div>
          {wf.status !== "Closed" && (
            <div className="filters">
              <label>Status<select value={wf.status} onChange={(e) => run(() => api.setCaseStatus(id, { status: e.target.value }))}>{COLS.slice(0, 3).map((c) => <option key={c}>{c}</option>)}</select></label>
              <label>Assigned to<select value={wf.assignee || ""} onChange={(e) => run(() => api.setCaseStatus(id, { assignee: e.target.value }))}>{TEAM.map((t) => <option key={t} value={t}>{t || "Unassigned"}</option>)}</select></label>
            </div>)}
          <p className="muted small">Cases close through a decision on the AI investigation page (approve block, false positive, escalate).</p>
          <div>
            <h4>Add a note or evidence</h4>
            <div className="seg" style={{ marginBottom: 8 }}><button className={kind === "note" ? "on" : ""} onClick={() => setKind("note")}>Note</button><button className={kind === "evidence" ? "on" : ""} onClick={() => setKind("evidence")}>Evidence reference</button></div>
            <textarea value={text} maxLength={1500} onChange={(e) => setText(e.target.value)} placeholder={kind === "note" ? "What did you find or do?" : "Reference e.g. call recording ID, branch CCTV, email thread"} />
            <button className="btn primary" style={{ marginTop: 8 }} disabled={!text.trim()} onClick={() => run(async () => { await api.addNote(id, text, kind); setText(""); })}>Add {kind}</button>
          </div>
          {wf.evidence.length > 0 && <div><h4>Evidence</h4><ul>{wf.evidence.map((e) => <li key={e.id}>{e.text} <span className="muted small">· {e.author}, {fmtTime(e.ts)}</span></li>)}</ul></div>}
          <div><h4>Timeline</h4>
            <ul className="timeline">{wf.timeline.map((t, i) => <li key={i}><span className="muted small">{fmtTime(t.ts)} · {t.who}</span><div>{t.text}</div></li>)}</ul></div>
        </div>)}
    </Drawer>
  );
}

export default function Cases({ version, onChanged, onOpenCase }) {
  const [cases, setCases] = useState(null);
  const [open, setOpen] = useState(null);
  const [err, setErr] = useState("");
  useEffect(() => { api.caseBoard().then((c) => { setCases(c); setErr(""); }).catch((e) => setErr(e.message)); }, [version]);
  return (
    <div className="stack">
      <PageHead title="Case management" sub="One case per customer. Track status, owner, notes and evidence from first alert to final decision." />
      {err && <div className="callout bad">{err}</div>}
      {!cases ? <Spinner /> : cases.length === 0 ? <div className="glass card"><Empty>No cases yet. Upload data to generate alerts.</Empty></div> : (
        <div className="board">
          {COLS.map((col) => {
            const items = cases.filter((c) => c.workflow_status === col);
            return (
              <div key={col} className="stack" style={{ gap: 10 }}>
                <div className="col-head"><span>{col}</span><span className="muted">{items.length}</span></div>
                {items.length === 0 && <div className="glass card empty small">None</div>}
                {items.slice(0, 40).map((c) => (
                  <div key={c.account_id} className="glass case-card" role="button" tabIndex={0} onClick={() => setOpen(c.account_id)} onKeyDown={(e) => e.key === "Enter" && setOpen(c.account_id)}>
                    <div className="row between"><b>{c.customer_name}</b><Risk v={c.max_risk} /></div>
                    <div className="small muted">{c.account_id} · {c.alert_count} alerts · {inrShort(c.total_amount)}</div>
                    <div className="row"><Sev level={c.category} />{c.status === "confirmed" && <Pill tone="bad">fraud</Pill>}{c.status === "dismissed" && <Pill tone="good">false positive</Pill>}{c.status === "escalated" && <Pill tone="info">escalated</Pill>}</div>
                    <div className="small muted">{c.assignee ? `Owner: ${c.assignee}` : "Unassigned"}{c.note_count ? ` · ${c.note_count} notes` : ""}</div>
                  </div>))}
              </div>);
          })}
        </div>)}
      {open && <Workflow id={open} onClose={() => setOpen(null)} onChanged={onChanged} onOpenCase={onOpenCase} />}
    </div>
  );
}
