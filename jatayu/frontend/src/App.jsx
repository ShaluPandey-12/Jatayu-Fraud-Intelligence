import { useCallback, useEffect, useRef, useState } from "react";
import { api, session } from "./api";
import Login from "./components/Login.jsx";
import Notifications from "./components/Notifications.jsx";
import Home from "./components/Home.jsx";
import Dashboard from "./components/Dashboard.jsx";
import Transactions from "./components/Transactions.jsx";
import Alerts from "./components/Alerts.jsx";
import Behavioral from "./components/Behavioral.jsx";
import NetworkPage from "./components/NetworkPage.jsx";
import CaseQueue from "./components/CaseQueue.jsx";
import CaseDetail from "./components/CaseDetail.jsx";
import Cases from "./components/Cases.jsx";
import Reports from "./components/Reports.jsx";
import Models from "./components/Models.jsx";
import DatasetLab from "./components/DatasetLab.jsx";
import Upload from "./components/Upload.jsx";
import LiveScore from "./components/LiveScore.jsx";
import Rules from "./components/Rules.jsx";
import Admin from "./components/Admin.jsx";
import Copilot from "./components/Copilot.jsx";

// [key, icon, label, group]
const MANAGER_NAV = [
  ["home", "⌂", "Home", "Overview"], ["dashboard", "▦", "Dashboard", "Overview"],
  ["transactions", "⇄", "Transactions", "Monitor"], ["alerts", "⚑", "Fraud alerts", "Monitor"],
  ["behavior", "∿", "Behavioral intelligence", "Monitor"], ["network", "⛓", "Network analysis", "Monitor"],
  ["investigate", "✦", "AI investigation", "Investigate"], ["cases", "▤", "Case management", "Investigate"], ["live", "⚡", "Live scoring", "Investigate"],
  ["reports", "▥", "Reports", "Intelligence"], ["models", "◎", "Model performance", "Intelligence"], ["data", "⇪", "Dataset lab", "Intelligence"],
  ["rules", "☰", "Rules & scoring", "Configure"], ["admin", "⚙", "Administration", "Configure"],
];
const EMPLOYEE_NAV = [["upload", "⇪", "Upload data", "Employee portal"]];

const fmt = (s) => `${Math.floor(s / 60)}:${String(Math.max(Math.floor(s % 60), 0)).padStart(2, "0")}`;

export default function App() {
  const [sess, setSess] = useState(session.get());
  const [notice, setNotice] = useState("");
  const [page, setPage] = useState(sess?.role === "employee" ? "upload" : "dashboard");
  const [selected, setSelected] = useState(null);
  const [txnFocus, setTxnFocus] = useState(null);
  const [version, setVersion] = useState(0);
  const [summary, setSummary] = useState(null);
  const [left, setLeft] = useState(0);
  const [copilot, setCopilot] = useState(false);
  const refresh = useCallback(() => setVersion((v) => v + 1), []);

  const signOut = useCallback(async (msg = "") => {
    try { await api.logout(); } catch { /* already ended */ }
    session.clear(); setSess(null); setNotice(msg);
  }, []);

  // server says the session is over (expired / idle / revoked)
  useEffect(() => {
    const h = (e) => { setSess(null); setNotice(e.detail || "Please sign in again."); };
    window.addEventListener("jatayu-auth", h);
    return () => window.removeEventListener("jatayu-auth", h);
  }, []);

  // hard session limit countdown
  useEffect(() => {
    if (!sess) return undefined;
    const tick = () => {
      const remaining = sess.expires_in - (Date.now() - (sess.loginAt || Date.now())) / 1000;
      setLeft(remaining);
      if (remaining <= 0) signOut("Your session expired. Please sign in again.");
    };
    tick();
    const t = setInterval(tick, 1000);
    return () => clearInterval(t);
  }, [sess, signOut]);

  // inactivity: sign out locally, and tell the server we are active (at most once a minute)
  const activity = useRef({ last: Date.now(), dirty: false });
  useEffect(() => {
    if (!sess) return undefined;
    const mark = () => { activity.current.last = Date.now(); activity.current.dirty = true; };
    const evs = ["mousemove", "keydown", "click", "scroll", "touchstart"];
    evs.forEach((e) => window.addEventListener(e, mark, { passive: true }));
    const idleMs = (sess.idle_timeout || 900) * 1000;
    const check = setInterval(() => {
      if (Date.now() - activity.current.last > idleMs) signOut("You were signed out after a period of inactivity.");
    }, 5000);
    const keepAlive = setInterval(() => {
      if (activity.current.dirty) { activity.current.dirty = false; api.touch().catch(() => {}); }
    }, 60000);
    return () => { evs.forEach((e) => window.removeEventListener(e, mark)); clearInterval(check); clearInterval(keepAlive); };
  }, [sess, signOut]);

  if (!sess) {
    return <Login notice={notice} onLogin={(r) => {
      const s = { ...r, loginAt: Date.now() };
      session.set(s); setSess(s); setNotice("");
      setPage(r.role === "employee" ? "upload" : "dashboard");
    }} />;
  }

  const isManager = sess.role === "manager";
  const nav = isManager ? MANAGER_NAV : EMPLOYEE_NAV;
  const openCase = (id) => { setSelected(id); setPage("investigate"); };
  const openTxn = (id) => { setTxnFocus(id); setPage("transactions"); };
  const critical = summary?.critical || 0;
  const titles = Object.fromEntries(nav.map(([k, , l]) => [k, l]));
  let lastGroup = "";

  return (
    <div className="shell">
      <aside className="glass sidebar" aria-label="Main navigation">
        <div className="brand"><div className="logo">J</div><div><b>Jatayu</b><span>Fraud Intelligence</span></div></div>
        {nav.map(([k, icon, label, group]) => {
          const head = group !== lastGroup ? <div className="nav-group" key={`g${group}`}>{group}</div> : null;
          lastGroup = group;
          return (
            <div key={k} style={{ display: "contents" }}>
              {head}
              <button className={`nav-item ${page === k ? "active" : ""}`} onClick={() => setPage(k)}>
                <span aria-hidden>{icon}</span>{label}
                {k === "alerts" && summary?.open > 0 && <span className="count">{summary.open}</span>}
              </button>
            </div>
          );
        })}
        <div className="nav-spacer" />
        <button className="nav-item" onClick={() => signOut("You signed out.")}><span aria-hidden>⏻</span>Sign out</button>
      </aside>

      <div className="main">
        <header className="glass topbar">
          <div><h1>{titles[page] || "Jatayu"}</h1></div>
          <div className="row">
            <span className={`pill ${left < 120 ? "warn" : "neutral"} timer`} title="Time left in this session">⏱ {fmt(left)}</span>
            {isManager && <Notifications version={version} onOpenCase={openCase} onSummary={setSummary} />}
            <div className="userchip">
              <div className="avatar">{(sess.name || "?")[0]}</div>
              <div><div style={{ fontWeight: 600 }}>{sess.name}</div><div className="small muted">{isManager ? "Manager" : "Employee"} · {sess.phone}</div></div>
            </div>
          </div>
        </header>

        {isManager && critical > 0 && page !== "investigate" && page !== "alerts" && (
          <div className="banner" role="alert">
            <span className="pulse" />
            <b>{critical} critical case{critical > 1 ? "s" : ""} need your review</b>
            <span className="muted small">{summary.open} open in total</span>
            <button className="btn danger sm" style={{ marginLeft: "auto" }} onClick={() => setPage("alerts")}>Review now</button>
          </div>
        )}

        {page === "home" && isManager && <Home onGo={setPage} />}
        {page === "dashboard" && isManager && <Dashboard version={version} onChanged={refresh} onOpenCase={openCase} onOpenTxn={openTxn} />}
        {page === "transactions" && isManager && <Transactions focus={txnFocus} onClearFocus={() => setTxnFocus(null)} version={version} onOpenCase={openCase} />}
        {page === "alerts" && isManager && <Alerts version={version} onOpenCase={openCase} onOpenTxn={openTxn} />}
        {page === "behavior" && isManager && <Behavioral version={version} onOpenCase={openCase} />}
        {page === "network" && isManager && <NetworkPage version={version} onOpenCase={openCase} />}
        {page === "investigate" && isManager && (
          <div className="split">
            <CaseQueue version={version} selected={selected} onSelect={setSelected} />
            <CaseDetail accountId={selected} version={version} onChanged={refresh} onOpenTxn={openTxn} />
          </div>
        )}
        {page === "cases" && isManager && <Cases version={version} onChanged={refresh} onOpenCase={openCase} />}
        {page === "live" && isManager && <LiveScore onChanged={refresh} onOpenCase={openCase} />}
        {page === "reports" && isManager && <Reports version={version} />}
        {page === "models" && isManager && <Models version={version} />}
        {page === "data" && isManager && <DatasetLab onChanged={refresh} onOpenCase={openCase} />}
        {page === "rules" && isManager && <Rules onChanged={refresh} />}
        {page === "admin" && isManager && <Admin version={version} onChanged={refresh} onIdleChanged={(m) => setSess((x) => { const n = { ...x, idle_timeout: m * 60 }; session.set(n); return n; })} />}
        {page === "upload" && !isManager && <Upload role="employee" onChanged={refresh} onOpenCase={openCase} />}
      </div>

      {isManager && (
        <>
          <button className="btn primary fab" onClick={() => setCopilot((c) => !c)} aria-expanded={copilot}>
            {copilot ? "Close" : "Ask Jatayu"} ✦
          </button>
          {copilot && <div className="glass copilot-panel"><Copilot accountId={null} title="Portfolio copilot" /></div>}
        </>
      )}
    </div>
  );
}
