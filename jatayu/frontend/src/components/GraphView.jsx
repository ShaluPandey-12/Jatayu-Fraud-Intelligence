import { useEffect, useRef, useState } from "react";
import ForceGraph2D from "react-force-graph-2d";
import { api } from "../api";

const COLORS = { account: "#a78bfa", device: "#f59e0b", ip: "#10b981" };
const colorOf = (n) => (n.center ? "#38bdf8" : n.flagged ? "#ef4444" : COLORS[n.kind] || "#94a3b8");

export default function GraphView({ accountId, version }) {
  const [data, setData] = useState(null);
  const [width, setWidth] = useState(600);
  const box = useRef(null);
  useEffect(() => { api.graph(accountId).then((d) => setData(JSON.parse(JSON.stringify(d)))).catch(() => setData({ nodes: [], links: [] })); }, [accountId, version]);
  useEffect(() => { if (box.current) setWidth(box.current.clientWidth); }, [data]);
  return (
    <div className="glass card">
      <div className="row between"><h3>Connection graph</h3>
        <div className="legend small">{[["#38bdf8", "this account"], ["#ef4444", "flagged"], ["#a78bfa", "account"], ["#f59e0b", "device"], ["#10b981", "IP"]].map(([c, l]) => <span key={l}><i style={{ background: c }} />{l}</span>)}</div>
      </div>
      <div ref={box} className="graph-box">
        {data?.nodes.length > 0 && (
          <ForceGraph2D graphData={data} width={width} height={320} backgroundColor="rgba(8,13,34,0.6)" linkColor={() => "rgba(255,255,255,.25)"} cooldownTicks={80}
            nodeCanvasObject={(n, ctx, s) => {
              const r = n.center ? 7 : 5;
              ctx.beginPath(); ctx.arc(n.x, n.y, r, 0, 2 * Math.PI); ctx.fillStyle = colorOf(n); ctx.fill();
              if (n.kind === "account" || s > 1.6) { ctx.font = `${10 / s}px sans-serif`; ctx.fillStyle = "#cbd5e1"; ctx.textAlign = "center"; ctx.fillText(n.label, n.x, n.y + r + 8 / s); }
            }}
            nodePointerAreaPaint={(n, c, ctx) => { ctx.fillStyle = c; ctx.beginPath(); ctx.arc(n.x, n.y, 8, 0, 2 * Math.PI); ctx.fill(); }} />
        )}
        {data && data.nodes.length === 0 && <p className="muted">No connections found.</p>}
      </div>
    </div>
  );
}
