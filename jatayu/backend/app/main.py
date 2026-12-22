import re
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import BackgroundTasks, Depends, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel

from . import agent, auth, ingest, rag
from .anomaly import detector
from .auth import audit, current_user, require_manager
from .config import (ANTHROPIC_API_KEY, ANTHROPIC_MODEL, BANK_NAME, FRONTEND_ORIGINS, IDLE_MINUTES, MAX_UPLOAD_MB,
                     OTP_DEMO_MODE, POLICIES_DIR, SESSION_MINUTES)
from .db import fetch_all, fetch_one, get_threshold, get_weights, init_db, run, set_setting
from .graph import build_graph, ego_json
from .insights import case_detail, compute_stats, emerging_patterns, list_cases, outliers
from .models_loader import registry
from .scoring import apply_decision, recombine_all, score_live
from .rules import seed_rules
from .routes_extra import router as extra_router
from .seed import sample_csv_bytes, seed


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    auth.seed_users()
    seed_rules()
    n = rag.load_policies()
    print(f"[startup] {n} policy chunks indexed ({rag.store.backend})")
    if not fetch_one("SELECT 1 AS x FROM transactions LIMIT 1"):
        print("[startup] no data found - seeding demo data...")
        seed()
    else:
        detector.fit_from_db()
    yield


app = FastAPI(title="Jatayu - Behavioral Fraud Intelligence API", version="2.0", lifespan=lifespan)
app.include_router(extra_router)
app.add_middleware(CORSMiddleware, allow_origins=FRONTEND_ORIGINS, allow_methods=["*"], allow_headers=["*"])


# ------------------------------------------------------------------ schemas
class OtpRequest(BaseModel):
    phone: str


class OtpVerify(BaseModel):
    phone: str
    otp: str


class TxnIn(BaseModel):
    account_id: str
    amount: float
    txn_type: str = "TRANSFER"
    dest_account_id: Optional[str] = None
    category: Optional[str] = None
    merchant: Optional[str] = None
    country: Optional[str] = None
    device_id: Optional[str] = None
    device_type: Optional[str] = None
    ip: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    ts: Optional[str] = None
    old_balance_org: Optional[float] = None


class DecisionIn(BaseModel):
    decision: str  # approve_block | dismiss | escalate
    notes: str = ""


class ChatIn(BaseModel):
    question: str
    account_id: Optional[str] = None
    history: list = []


class SettingsIn(BaseModel):
    threshold: Optional[float] = None
    weights: Optional[dict] = None


class UserIn(BaseModel):
    phone: str
    name: str


class ReadIn(BaseModel):
    ids: list = []
    all: bool = False


# ------------------------------------------------------------------ public
@app.get("/api/health")
def health():
    return {"status": "ok", "bank": BANK_NAME, "otp_demo_mode": OTP_DEMO_MODE,
            "session_minutes": SESSION_MINUTES, "idle_minutes": auth.idle_minutes(),
            "demo_manager_phone": auth.norm_phone(__import__("app.config", fromlist=["MANAGER_PHONE"]).MANAGER_PHONE) if OTP_DEMO_MODE else None}


@app.post("/api/auth/request-otp")
def request_otp(body: OtpRequest):
    return auth.request_otp(body.phone)


@app.post("/api/auth/verify-otp")
def verify_otp(body: OtpVerify):
    return auth.verify_otp(body.phone, body.otp)


@app.post("/api/auth/logout")
def logout(user=Depends(current_user)):
    auth.logout(user)
    return {"ok": True}


@app.post("/api/auth/touch")
def touch(user=Depends(current_user)):
    """Called by the browser when the user is active, to keep the session alive."""
    return {"ok": True}


@app.get("/api/auth/me")
def me(user=Depends(current_user)):
    import time
    return {"phone": user["phone"], "name": user["name"], "role": user["role"], "bank": BANK_NAME,
            "seconds_left": max(int(user["expires_at"] - time.time()), 0), "idle_timeout": int(auth.idle_minutes() * 60)}


# ------------------------------------------------------------------ uploads (employees + manager)
@app.get("/api/upload/template")
def upload_template(user=Depends(current_user)):
    return Response(ingest.TEMPLATE_CSV, media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=jatayu_upload_template.csv"})


@app.get("/api/upload/sample")
def upload_sample(user=Depends(current_user)):
    return Response(sample_csv_bytes(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=jatayu_sample_upload.csv"})


@app.post("/api/upload")
async def upload(background: BackgroundTasks, file: UploadFile = File(...), user=Depends(current_user)):
    content = await file.read()
    if not file.filename or not file.filename.lower().endswith((".csv", ".txt")):
        raise HTTPException(400, "Please upload a .csv file")
    if len(content) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"File too large (limit {MAX_UPLOAD_MB:.0f} MB)")
    try:
        parsed = ingest.parse_csv(content, file.filename)
    except ingest.IngestError as e:
        raise HTTPException(400, str(e))
    batch_id = ingest.create_batch(user["phone"], user["name"], file.filename, parsed)
    audit(user["phone"], user["role"], "upload", batch_id, f"{file.filename}: {len(parsed.records)} rows")
    background.add_task(ingest.process_batch, batch_id, parsed, file.filename, user["name"])
    return {"batch_id": batch_id, "status": "processing", "rows_total": parsed.n_total, "rows_ok": len(parsed.records),
            "rows_rejected": parsed.n_rejected, "mapping": parsed.mapping, "unmapped_columns": parsed.unmapped[:20],
            "warnings": parsed.warnings, "rejected_examples": parsed.rejected, "has_labels": parsed.has_labels,
            "source_type": parsed.source_type,
            "diagnostics": parsed.diagnostics if user["role"] == "manager" else {
                "source_type": parsed.source_type, "rows": parsed.diagnostics.get("rows"),
                "duplicates": parsed.diagnostics.get("duplicates"), "missing_cells": parsed.diagnostics.get("missing_cells"),
                "n_columns": parsed.diagnostics.get("n_columns")}}


@app.get("/api/uploads")
def uploads(user=Depends(current_user)):
    return ingest.list_batches(None if user["role"] == "manager" else user["phone"])


@app.get("/api/uploads/{batch_id}")
def upload_status(batch_id: str, user=Depends(current_user)):
    b = ingest.get_batch(batch_id)
    if not b or (user["role"] != "manager" and b["uploader"] != user["phone"]):
        raise HTTPException(404, "Upload not found")
    return ingest.batch_view(b, manager=user["role"] == "manager")


# ------------------------------------------------------------------ manager: monitoring
@app.get("/api/system")
def system(user=Depends(require_manager)):
    return {"bank": BANK_NAME, "models": registry.status, "model_errors": registry.errors,
            "vector_store": rag.stats(), "anomaly_detector": "ready" if detector.ready else "not trained",
            "agent": f"Claude ({ANTHROPIC_MODEL}) via LangGraph" if ANTHROPIC_API_KEY else "rule-based fallback via LangGraph (no API key)",
            "otp_demo_mode": OTP_DEMO_MODE, "session_minutes": SESSION_MINUTES, "idle_minutes": auth.idle_minutes()}


@app.get("/api/stats")
def stats(user=Depends(require_manager)):
    return compute_stats()


@app.get("/api/accounts")
def accounts(user=Depends(require_manager)):
    return fetch_all("SELECT account_id, customer_name, home_country, flagged, frozen, balance FROM accounts ORDER BY account_id")


@app.get("/api/cases")
def cases(status: str = Query("open", pattern="^(open|closed|all)$"), user=Depends(require_manager)):
    return list_cases(status)


@app.get("/api/cases/{account_id}")
def case(account_id: str, user=Depends(require_manager)):
    d = case_detail(account_id)
    if not d:
        raise HTTPException(404, "Unknown account")
    return d


@app.post("/api/cases/{account_id}/investigate")
def investigate(account_id: str, user=Depends(require_manager)):
    try:
        r = agent.investigate(account_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    audit(user["phone"], user["role"], "ai_investigation", account_id, r.get("source", ""))
    return r


@app.post("/api/chat")
def chat(body: ChatIn, user=Depends(require_manager)):
    if not body.question.strip():
        raise HTTPException(400, "Ask a question")
    return agent.chat(body.account_id, body.question.strip()[:500], body.history)


@app.post("/api/cases/{account_id}/decision")
def decision(account_id: str, body: DecisionIn, user=Depends(require_manager)):
    m = {"approve_block": "confirmed", "confirmed": "confirmed", "dismiss": "dismissed", "dismissed": "dismissed",
         "escalate": "escalated", "escalated": "escalated"}
    if body.decision not in m:
        raise HTTPException(400, "decision must be approve_block, dismiss or escalate")
    try:
        r = apply_decision(account_id, m[body.decision], body.notes, actor=user["name"])
    except ValueError as e:
        raise HTTPException(400, str(e))
    audit(user["phone"], user["role"], f"decision:{m[body.decision]}", account_id, body.notes)
    return r


@app.get("/api/graph/{account_id}")
def graph(account_id: str, user=Depends(require_manager)):
    return ego_json(build_graph(), account_id)


@app.post("/api/transactions")
def new_transaction(body: TxnIn, user=Depends(require_manager)):
    try:
        return score_live(body.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/retrain")
def retrain(user=Depends(require_manager)):
    r = recombine_all()
    audit(user["phone"], user["role"], "retrain", "", str(r.get("weights")))
    return r


@app.get("/api/patterns")
def patterns(user=Depends(require_manager)):
    return {"patterns": emerging_patterns(), "outliers": outliers()}


@app.get("/api/settings")
def get_settings(user=Depends(require_manager)):
    return {"threshold": get_threshold(), "weights": get_weights()}


@app.post("/api/settings")
def update_settings(body: SettingsIn, user=Depends(require_manager)):
    if body.threshold is not None:
        set_setting("threshold", min(max(body.threshold, 0.05), 0.95))
    if body.weights:
        keys = set(get_weights())
        if set(body.weights) != keys:
            raise HTTPException(400, f"weights must contain exactly: {sorted(keys)}")
        tot = sum(max(float(v), 0.01) for v in body.weights.values())
        set_setting("weights", {k: round(max(float(v), 0.01) / tot, 4) for k, v in body.weights.items()})
    audit(user["phone"], user["role"], "settings", "", f"threshold={body.threshold} weights={body.weights}")
    return recombine_all()


@app.post("/api/seed")
def reseed(user=Depends(require_manager)):
    audit(user["phone"], user["role"], "reset_demo_data", "", "")
    return seed()


# ------------------------------------------------------------------ manager: notifications, audit, team, policies
@app.get("/api/notifications")
def notifications(limit: int = 30, user=Depends(require_manager)):
    items = fetch_all("SELECT * FROM notifications ORDER BY id DESC LIMIT ?", (min(limit, 100),))
    unread = fetch_one("SELECT COUNT(*) AS n FROM notifications WHERE read=0")["n"]
    per_acct = fetch_all("SELECT account_id, MAX(risk_score) AS r FROM transactions WHERE status IN ('open','escalated') GROUP BY account_id")
    summary = {"open": len(per_acct), "critical": sum(1 for a in per_acct if a["r"] >= 0.80),
               "high": sum(1 for a in per_acct if 0.60 <= a["r"] < 0.80)}
    return {"items": items, "unread": unread, "open_summary": summary}


@app.post("/api/notifications/read")
def notifications_read(body: ReadIn, user=Depends(require_manager)):
    if body.all:
        run("UPDATE notifications SET read=1")
    for i in body.ids:
        run("UPDATE notifications SET read=1 WHERE id=?", (int(i),))
    return {"ok": True}


@app.get("/api/audit")
def audit_log(limit: int = 100, user=Depends(require_manager)):
    return fetch_all("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (min(limit, 500),))


@app.get("/api/users")
def users(user=Depends(require_manager)):
    return fetch_all("SELECT phone, name, role, active, created_at FROM users ORDER BY role DESC, name")


@app.post("/api/users")
def add_user(body: UserIn, user=Depends(require_manager)):
    phone = auth.norm_phone(body.phone)
    if len(phone) != 10:
        raise HTTPException(400, "Enter a valid 10-digit mobile number")
    if not body.name.strip():
        raise HTTPException(400, "Enter the employee's name")
    if fetch_one("SELECT 1 AS x FROM users WHERE phone=?", (phone,)):
        run("UPDATE users SET active=1, name=? WHERE phone=? AND role='employee'", (body.name.strip(), phone))
    else:
        run("INSERT INTO users(phone,name,role,active,created_at) VALUES(?,?,?,1,?)",
            (phone, body.name.strip(), "employee", auth.now_iso()))
    audit(user["phone"], user["role"], "add_employee", phone, body.name)
    return {"ok": True}


@app.delete("/api/users/{phone}")
def disable_user(phone: str, user=Depends(require_manager)):
    phone = auth.norm_phone(phone)
    u = fetch_one("SELECT * FROM users WHERE phone=?", (phone,))
    if not u or u["role"] != "employee":
        raise HTTPException(404, "Employee not found")
    run("UPDATE users SET active=0 WHERE phone=?", (phone,))
    run("UPDATE sessions SET revoked=1 WHERE phone=?", (phone,))
    audit(user["phone"], user["role"], "disable_employee", phone, "")
    return {"ok": True}


@app.get("/api/policies")
def policies(user=Depends(require_manager)):
    files = sorted(p.name for p in POLICIES_DIR.glob("*") if p.suffix.lower() in (".md", ".txt", ".pdf")) if POLICIES_DIR.exists() else []
    return {"files": files, **rag.stats()}


@app.post("/api/policies")
async def add_policy(file: UploadFile = File(...), user=Depends(require_manager)):
    name = re.sub(r"[^A-Za-z0-9._-]", "_", file.filename or "policy.md")
    if not name.lower().endswith((".md", ".txt", ".pdf")):
        raise HTTPException(400, "Upload a .md, .txt or .pdf policy document")
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "Policy file too large (10 MB limit)")
    POLICIES_DIR.mkdir(parents=True, exist_ok=True)
    path = POLICIES_DIR / name
    path.write_bytes(data)
    try:
        n = rag.index_policy_file(path)
    except Exception as e:  # noqa: BLE001
        path.unlink(missing_ok=True)
        raise HTTPException(400, f"Could not read that document: {str(e)[:150]}")
    audit(user["phone"], user["role"], "add_policy", name, f"{n} chunks")
    return {"ok": True, "chunks": n, **rag.stats()}
