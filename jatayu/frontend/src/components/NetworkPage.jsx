import { useState } from "react";
import { api, inrShort } from "../api";
import { Empty, PageHead, Pill, Risk, Spinner, Stat, useLoad } from "./ui.jsx";
import GraphView from "./GraphView.jsx";

export default function NetworkPage({ version, onOpenCase }) {
  const { data: d, error } = useLoad(() => api.networkSummary(), [version]);
  const [sel, setSel] = useState(null);
  if (error) return <div className="glass card bad">{error}</div>;
  if (!d) return <div className="glass card"><Spinner /></div>;
  const focus = sel || d.clusters[0]?.example_account;
  const t = d.totals;
  return (
    <div className="stack">
      <PageHead title="Network analysis" sub="Accounts linked through shared devices, shared IP addresses and payments. Fraud rings show up as tight clusters." />
      <div className="grid4">
        <Stat label="Accounts in graph" value={t.accounts} /><Stat label="Devices" value={t.devices} /><Stat label="IP addresses" value={t.ips} />
        <Stat label="Flagged accounts" value={t.flagged_accounts} tone={t.flagged_accounts ? "bad" : "good"} sub={`${t.edges} links in total`} />
      </div>
      <div className="grid2">
        <div className="glass card">
          <h3>Suspicious clusters</h3>
          {d.clusters.length === 0 ? <Empty>No clusters of linked accounts with alerts.</Empty> : d.clusters.map((c) => (
            <div key={c.cluster_id} className="glass case-card" style={{ marginBottom: 10 }} onClick={() => setSel(c.example_account)} role="button" tabIndex={0} onKeyDown={(e) => e.key === "Enter" && setSel(c.example_account)}>
              <div className="row between"><b>Cluster {c.cluster_id} · {c.size} accounts</b><Risk v={c.max_risk} /></div>
              <div className="small muted">{c.flagged_accounts} flagged · {c.alerted_accounts} with alerts · {inrShort(c.alert_amount)} flagged value</div>
              <div className="chips">{c.devices.slice(0, 3).map((x) => <span key={x} className="chip">device {x}</span>)}{c.ips.slice(0, 2).map((x) => <span key={x} className="chip">IP {x}</span>)}</div>
              <div className="chips">{c.accounts.slice(0, 8).map((a) => <button key={a.account_id} className="chip" onClick={(e) => { e.stopPropagation(); onOpenCase(a.account_id); }}>{a.account_id}{a.flagged ? " ⚑" : ""}</button>)}{c.size > 8 && <span className="chip">+{c.size - 8}</span>}</div>
            </div>))}
        </div>
        <div className="stack">{focus && <GraphView accountId={focus} version={version} />}
          <div className="glass card">
            <h3>Most connected entities</h3>
            <div className="table-wrap"><table>
              <thead><tr><th>Entity</th><th>Kind</th><th>Links</th><th>Accounts</th><th></th></tr></thead>
              <tbody>{d.high_degree.map((h, i) => (
                <tr key={i}><td>{h.id}{h.name ? ` · ${h.name}` : ""}</td><td>{h.kind}</td><td>{h.degree}</td><td>{h.linked_accounts}</td>
                  <td>{h.flagged && <Pill tone="bad">flagged link</Pill>} {h.example_account && <button className="btn sm ghost" onClick={() => setSel(h.example_account)}>Graph</button>}</td></tr>))}</tbody>
            </table></div>
          </div>
        </div>
      </div>
    </div>
  );
}
