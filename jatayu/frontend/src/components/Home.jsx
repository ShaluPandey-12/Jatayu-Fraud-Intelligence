const MODULES = [
  ["▦", "Dashboard", "dashboard", "Live KPIs, trends, risk mix and employee upload activity."],
  ["⇄", "Transactions", "transactions", "Search, filter and open any transaction with its full explanation."],
  ["⚑", "Fraud alerts", "alerts", "Every flagged transaction with the recommended action."],
  ["∿", "Behavioral intelligence", "behavior", "How each customer's normal behaviour is measured, and new patterns."],
  ["⛓", "Network analysis", "network", "Shared devices, shared IPs and mule-account rings."],
  ["✦", "AI investigation", "investigate", "A LangGraph agent writes an evidence-backed report. You decide."],
  ["▤", "Case management", "cases", "Status, assignee, notes, evidence and a full timeline per case."],
  ["▥", "Reports", "reports", "Executive summary with recommended actions, exportable as PDF."],
  ["◎", "Model performance", "models", "The three trained models, rules and fused score, side by side."],
  ["⇪", "Dataset lab", "data", "Upload data, see data quality, remove imports, generate synthetic data."],
  ["☰", "Rules & scoring", "rules", "Edit bank rules, signal weights and the alert threshold."],
  ["⚙", "Administration", "admin", "Team access, policy documents, audit log, security and session timeout."],
];
const PIPE = [
  ["Upload", "An employee uploads a transaction file. Columns from PaySim, Sparkov, IEEE-CIS or any generic layout are mapped automatically."],
  ["Score", "Three trained models, the customer's own behaviour, the account network and an unsupervised detector each produce a signal."],
  ["Fuse and explain", "Signals are combined into one 0-100 risk score with a plain-language reason for every alert."],
  ["Alert", "The manager is notified at once. Employees never see risk information."],
  ["Investigate", "An AI agent gathers evidence and retrieves the bank's own policies, then recommends an action."],
  ["Decide and learn", "The manager approves, dismisses or escalates. Every decision teaches the system."],
];

export default function Home({ onGo }) {
  return (
    <div className="stack">
      <div className="glass hero">
        <span className="pill info">Virtusa Jatayu · Behavioral Fraud Intelligence</span>
        <h1 style={{ marginTop: 12 }}>Fraud intelligence that explains itself and leaves the final call to you.</h1>
        <p>Jatayu watches every transaction your team uploads, learns what is normal for each customer, spots rings of connected accounts,
          and tells the manager exactly why something looks wrong, in words a human can act on.</p>
        <div className="row" style={{ marginTop: 14 }}>
          <button className="btn primary" onClick={() => onGo("dashboard")}>Open dashboard</button>
          <button className="btn" onClick={() => onGo("alerts")}>Review alerts</button>
          <button className="btn ghost" onClick={() => onGo("data")}>Upload data</button>
        </div>
      </div>

      <div className="glass card">
        <h3>How it works</h3>
        <div className="cols c3">
          {PIPE.map(([t, d], i) => (
            <div key={t} className="step"><div className="n">{i + 1}</div><div><b>{t}</b><div className="muted small">{d}</div></div></div>))}
        </div>
      </div>

      <div className="grid4">
        {MODULES.map(([ic, t, key, d]) => (
          <button key={key} className="glass feat" style={{ textAlign: "left", cursor: "pointer", font: "inherit", color: "inherit" }} onClick={() => onGo(key)}>
            <div className="ic" aria-hidden>{ic}</div><b>{t}</b><div className="muted small">{d}</div>
          </button>))}
      </div>

      <div className="grid2">
        <div className="glass card">
          <h3>Security model</h3>
          <ul>
            <li>One bank, one authorised manager. Everything sensitive is manager-only.</li>
            <li>Sign in with a registered mobile number and a one-time code.</li>
            <li>Sessions end after a hard limit and after inactivity.</li>
            <li>Employees see an upload receipt, never scores or alerts.</li>
            <li>The AI recommends. A human approves every block.</li>
            <li>Every sensitive action is in the audit log.</li>
          </ul>
        </div>
        <div className="glass card">
          <h3>About the data</h3>
          <p className="muted">The demo runs on synthetic data and models trained on public benchmark datasets (PaySim, Sparkov, IEEE-CIS).
            Results illustrate how the platform works. They are not a measure of accuracy on a real bank's customers.</p>
        </div>
      </div>
    </div>
  );
}
