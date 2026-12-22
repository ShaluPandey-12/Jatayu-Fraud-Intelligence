import { useEffect, useRef, useState } from "react";

export const riskTone = (r) => (r >= 0.8 ? "crit" : r >= 0.6 ? "high" : r >= 0.3 ? "med" : "low");
export const riskLabel = (r) => (r >= 0.8 ? "Critical" : r >= 0.6 ? "High" : r >= 0.3 ? "Medium" : "Low");

export function Risk({ v, big }) {
  return <span className={`risk ${riskTone(v)} ${big ? "big" : ""}`}>{Math.round((v || 0) * 100)}</span>;
}

export function Pill({ tone = "neutral", children, title }) {
  return <span className={`pill ${tone}`} title={title}>{children}</span>;
}

export function Meter({ value }) {
  return <div className="meter"><div style={{ width: `${Math.min(Math.max(value || 0, 0), 1) * 100}%` }} /></div>;
}

export function Spinner() {
  return <span className="spinner" role="status" aria-label="Loading" />;
}

export function Stat({ label, value, sub, tone }) {
  return (
    <div className={`glass card stat ${tone || ""}`}>
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      {sub && <div className="stat-sub">{sub}</div>}
    </div>
  );
}

// Tiny safe markdown: **bold**, "- " bullets, blank lines. No HTML injection.
export function Md({ text }) {
  const lines = String(text || "").split("\n");
  const inline = (s) => s.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? <b key={i}>{part.slice(2, -2)}</b> : part);
  const out = [];
  let bullets = [];
  const flush = () => { if (bullets.length) { out.push(<ul key={`u${out.length}`}>{bullets}</ul>); bullets = []; } };
  lines.forEach((l, i) => {
    if (/^\s*-\s+/.test(l)) bullets.push(<li key={i}>{inline(l.replace(/^\s*-\s+/, ""))}</li>);
    else { flush(); if (l.trim()) out.push(<p key={i}>{inline(l)}</p>); }
  });
  flush();
  return <>{out}</>;
}

// Poll an async function while `active`; stops when it returns true.
export function usePoll(fn, active, ms = 1000) {
  const ref = useRef(fn);
  ref.current = fn;
  useEffect(() => {
    if (!active) return undefined;
    let stop = false;
    const tick = async () => {
      try { if (await ref.current()) return; } catch { /* keep polling */ }
      if (!stop) timer = setTimeout(tick, ms);
    };
    let timer = setTimeout(tick, ms);
    return () => { stop = true; clearTimeout(timer); };
  }, [active, ms]);
}

export function useLoad(loader, deps) {
  const [state, setState] = useState({ data: null, error: "", loading: true });
  useEffect(() => {
    let live = true;
    setState((s) => ({ ...s, loading: true }));
    loader().then((data) => live && setState({ data, error: "", loading: false }))
      .catch((e) => live && setState({ data: null, error: e.message, loading: false }));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return state;
}

export function PageHead({ title, sub, children }) {
  return (
    <div className="page-head">
      <div><h2>{title}</h2>{sub && <p>{sub}</p>}</div>
      <div className="row">{children}</div>
    </div>
  );
}

export function Sev({ level }) {
  return <span className={`sev ${level}`}>{level}</span>;
}

export function Toggle({ on, onChange, label }) {
  return <button type="button" role="switch" aria-checked={on} aria-label={label} className={`toggle ${on ? "on" : ""}`} onClick={() => onChange(!on)} />;
}

export function Drawer({ onClose, children, title }) {
  useEffect(() => {
    const h = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onClose]);
  return (
    <>
      <div className="drawer-back" onClick={onClose} />
      <aside className="glass drawer" role="dialog" aria-label={title}>
        <div className="row between" style={{ marginBottom: 12 }}><h3 style={{ margin: 0 }}>{title}</h3><button className="btn sm" onClick={onClose}>Close ✕</button></div>
        {children}
      </aside>
    </>
  );
}

export function Empty({ children = "Nothing here yet." }) {
  return <div className="empty">{children}</div>;
}
