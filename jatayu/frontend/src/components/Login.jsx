import { useEffect, useState } from "react";
import { api, session } from "../api";
import { Spinner } from "./ui.jsx";

export default function Login({ onLogin, notice }) {
  const [health, setHealth] = useState(null);
  const [phone, setPhone] = useState("");
  const [step, setStep] = useState("phone");
  const [otp, setOtp] = useState("");
  const [demoOtp, setDemoOtp] = useState(null);
  const [ttl, setTtl] = useState(0);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => { api.health().then(setHealth).catch(() => setErr("Cannot reach the server. Start the backend first.")); }, []);
  useEffect(() => {
    if (step !== "otp" || ttl <= 0) return undefined;
    const t = setTimeout(() => setTtl((x) => x - 1), 1000);
    return () => clearTimeout(t);
  }, [step, ttl]);

  const send = async (e) => {
    e?.preventDefault();
    setBusy(true); setErr("");
    try {
      const r = await api.requestOtp(phone);
      setDemoOtp(r.demo_otp || null); setTtl(r.ttl || 300); setStep("otp"); setOtp("");
    } catch (ex) { setErr(ex.message); }
    setBusy(false);
  };

  const verify = async (e) => {
    e?.preventDefault();
    setBusy(true); setErr("");
    try {
      const r = await api.verifyOtp(phone, otp);
      session.set(r);
      onLogin(r);
    } catch (ex) { setErr(ex.message); }
    setBusy(false);
  };

  return (
    <div className="login-wrap">
      <div className="glass login">
        <div className="brand" style={{ padding: 0, marginBottom: 18 }}>
          <div className="logo">J</div>
          <div><b>Jatayu</b><span>{health?.bank || "Fraud Intelligence"}</span></div>
        </div>
        <h2>Secure sign in</h2>
        <p className="muted small">Authorised bank staff only. We verify your mobile number with a one-time code.</p>
        {notice && <div className="callout warn small">{notice}</div>}

        {step === "phone" ? (
          <form onSubmit={send} className="stack" style={{ gap: 12, marginTop: 14 }}>
            <label className="small muted" htmlFor="phone">Mobile number</label>
            <input id="phone" inputMode="numeric" autoFocus placeholder="10-digit mobile number" value={phone}
                   onChange={(e) => setPhone(e.target.value)} maxLength={14} />
            <button className="btn primary" disabled={busy || phone.replace(/\D/g, "").length < 10}>
              {busy ? <Spinner /> : "Send one-time code"}
            </button>
            {health?.otp_demo_mode && (
              <div className="callout small">
                <b>Demo mode.</b> Default numbers: Manager <span className="mono">{health.demo_manager_phone || "9000000001"}</span>,
                Employee <span className="mono">9000000002</span>. The code is shown on screen because no SMS provider is connected.
              </div>
            )}
          </form>
        ) : (
          <form onSubmit={verify} className="stack" style={{ gap: 12, marginTop: 14 }}>
            <label className="small muted" htmlFor="otp">Enter the 6-digit code sent to {phone}</label>
            <input id="otp" className="otp-input" inputMode="numeric" autoFocus maxLength={6} value={otp}
                   onChange={(e) => setOtp(e.target.value.replace(/\D/g, ""))} placeholder="••••••" autoComplete="one-time-code" />
            {demoOtp && <div className="callout small">Demo OTP: <b className="mono" style={{ fontSize: 15 }}>{demoOtp}</b></div>}
            <button className="btn primary" disabled={busy || otp.length !== 6}>{busy ? <Spinner /> : "Verify and sign in"}</button>
            <div className="row between small muted">
              <span>{ttl > 0 ? `Code expires in ${Math.floor(ttl / 60)}:${String(ttl % 60).padStart(2, "0")}` : "Code expired"}</span>
              <button type="button" className="btn ghost sm" onClick={() => { setStep("phone"); setErr(""); }}>Change number</button>
              <button type="button" className="btn ghost sm" disabled={busy} onClick={send}>Resend</button>
            </div>
          </form>
        )}
        {err && <p className="bad small" role="alert" style={{ marginTop: 12 }}>{err}</p>}
        <p className="muted small" style={{ marginTop: 16 }}>
          Sessions end automatically after {health?.session_minutes ?? 60} minutes, or {health?.idle_minutes ?? 15} minutes of inactivity.
        </p>
      </div>
    </div>
  );
}
