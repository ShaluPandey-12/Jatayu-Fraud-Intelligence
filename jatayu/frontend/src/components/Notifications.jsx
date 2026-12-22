import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";

export default function Notifications({ version, onOpenCase, onSummary }) {
  const [data, setData] = useState({ items: [], unread: 0 });
  const [open, setOpen] = useState(false);
  const [toasts, setToasts] = useState([]);
  const lastId = useRef(null);
  const box = useRef(null);

  const load = useCallback(async () => {
    try {
      const d = await api.notifications();
      setData(d);
      onSummary?.(d.open_summary);
      const maxId = Math.max(0, ...d.items.map((i) => i.id));
      if (lastId.current === null) { lastId.current = maxId; return; }  // do not toast the backlog on first load
      const fresh = d.items.filter((i) => i.id > lastId.current && (i.level === "critical" || i.level === "high"));
      lastId.current = Math.max(lastId.current, maxId);
      if (fresh.length) {
        setToasts((t) => [...fresh.slice(0, 3), ...t].slice(0, 4));
        fresh.slice(0, 3).forEach((f) => setTimeout(() => setToasts((t) => t.filter((x) => x.id !== f.id)), 9000));
      }
    } catch { /* offline or signed out: App handles it */ }
  }, [onSummary]);

  useEffect(() => {
    load();
    const t = setInterval(load, 8000);
    return () => clearInterval(t);
  }, [load, version]);

  useEffect(() => {
    if (!open) return undefined;
    const close = (e) => { if (box.current && !box.current.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  const click = async (n) => {
    if (!n.read) { await api.markRead({ ids: [n.id] }).catch(() => {}); load(); }
    if (n.account_id) { setOpen(false); onOpenCase(n.account_id); }
  };

  return (
    <div className="bell" ref={box}>
      <button className="btn" aria-label={`Notifications, ${data.unread} unread`} onClick={() => setOpen((o) => !o)}>
        🔔{data.unread > 0 && <span className="dot">{data.unread > 99 ? "99+" : data.unread}</span>}
      </button>
      {open && (
        <div className="glass notif-panel" role="dialog" aria-label="Notifications">
          <div className="row between" style={{ padding: "4px 6px 8px" }}>
            <b>Alerts</b>
            <button className="btn ghost sm" onClick={async () => { await api.markRead({ all: true }); load(); }}>Mark all read</button>
          </div>
          {data.items.length === 0 && <div className="empty">No notifications yet.</div>}
          {data.items.map((n) => (
            <div key={n.id} className={`notif ${n.read ? "" : "unread"}`} onClick={() => click(n)} role="button" tabIndex={0}
                 onKeyDown={(e) => e.key === "Enter" && click(n)}>
              <div className={`lvl ${n.level}`} />
              <div>
                <div style={{ fontWeight: 600 }}>{n.title}</div>
                <div className="small muted">{n.body}</div>
                <div className="small muted">{String(n.ts).replace("T", " ")}</div>
              </div>
            </div>
          ))}
        </div>
      )}
      <div className="toasts" aria-live="assertive">
        {toasts.map((t) => (
          <div key={t.id} className={`glass toast ${t.level}`} onClick={() => { setToasts((x) => x.filter((y) => y.id !== t.id)); click(t); }}>
            <b>{t.title}</b>
            <div className="small muted">{t.body}</div>
          </div>
        ))}
      </div>
    </div>
  );
}
