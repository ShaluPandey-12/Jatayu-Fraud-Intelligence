import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { Md, Spinner } from "./ui.jsx";

const CASE_Q = ["Why was this account flagged?", "Which accounts are connected to it?", "What does policy say to do?"];
const ALL_Q = ["Which cases are most urgent?", "Show suspicious accounts sharing devices", "Any new patterns the rules missed?"];

export default function Copilot({ accountId, title = "Ask the copilot" }) {
  const [log, setLog] = useState([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef(null);
  useEffect(() => { setLog([]); }, [accountId]);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [log]);

  const ask = async (text) => {
    const question = (text ?? q).trim();
    if (!question || busy) return;
    setQ(""); setBusy(true);
    const history = log.map((m) => ({ role: m.role === "user" ? "user" : "assistant", content: m.text }));
    setLog((l) => [...l, { role: "user", text: question }]);
    try {
      const r = await api.chat(question, accountId, history);
      setLog((l) => [...l, { role: "bot", text: r.answer, sources: r.sources, source: r.source }]);
    } catch (e) { setLog((l) => [...l, { role: "bot", text: `Sorry: ${e.message}` }]); }
    setBusy(false);
  };

  return (
    <div className="chat">
      <h3 style={{ margin: 0 }}>{title}</h3>
      <div className="chat-log">
        {log.length === 0 && <div className="chips">{(accountId ? CASE_Q : ALL_Q).map((s) => <button key={s} className="chip" onClick={() => ask(s)}>{s}</button>)}</div>}
        {log.map((m, i) => (
          <div key={i} className={`msg ${m.role}`}>
            {m.role === "bot" ? <Md text={m.text} /> : m.text}
            {m.sources?.length > 0 && <div className="small muted">Sources: {m.sources.join(", ")}</div>}
          </div>
        ))}
        {busy && <div className="msg bot"><Spinner /></div>}
        <div ref={end} />
      </div>
      <form className="row" onSubmit={(e) => { e.preventDefault(); ask(); }}>
        <input style={{ flex: 1 }} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask about this data…" maxLength={500} aria-label="Question" />
        <button className="btn primary" disabled={busy || !q.trim()}>Send</button>
      </form>
    </div>
  );
}
