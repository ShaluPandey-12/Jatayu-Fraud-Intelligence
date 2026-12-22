"""Manager-console endpoints for the 16-page UI: dashboard, transactions, rules, datasets, features, network, models,
case workflow, reports and security settings. Everything is computed from the database; nothing is hard-coded."""
import csv
import io
import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import networkx as nx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel

from . import auth, ingest, rag
from .auth import audit, current_user, require_manager
from .config import (ANTHROPIC_API_KEY, BANK_NAME, CRITICAL_THRESHOLD, HIGH_THRESHOLD, MEDIUM_THRESHOLD,
                     MODELS_DIR, OTP_DEMO_MODE, SESSION_MINUTES)
from .db import fetch_all, fetch_one, get_threshold, get_weights, run
from .graph import build_graph
from .insights import emerging_patterns, list_cases
from .models_loader import registry
from .rules import CONDITIONS, list_rules
from .scoring import OPEN_STATES, active_signals, now_iso, score_all
from .seed import sample_csv_bytes

router = APIRouter()


# ------------------------------------------------------------------ helpers
def risk_category(r):
    r = r or 0
    return ("Critical" if r >= CRITICAL_THRESHOLD else "High" if r >= HIGH_THRESHOLD
            else "Medium" if r >= MEDIUM_THRESHOLD else "Low")


def _since(days=None, date_from=None, date_to=None):
    """Returns (start_iso, end_iso) for a dashboard range (None = open ended)."""
    if date_from or date_to:
        return (date_from or None), ((date_to + "T23:59:59") if date_to and len(date_to) == 10 else date_to)
    if days:
        return (datetime.now() - timedelta(days=int(days))).isoformat(timespec="seconds"), None
    return None, None


def _where(start, end, extra="", params=()):
    cl, p = [], list(params)
    if start:
        cl.append("t.ts >= ?")
        p.append(start)
    if end:
        cl.append("t.ts <= ?")
        p.append(end)
    if extra:
        cl.append(extra)
    return (" WHERE " + " AND ".join(cl)) if cl else "", p


def _metrics(pairs):
    tp = sum(1 for p, y in pairs if p and y)
    fp = sum(1 for p, y in pairs if p and not y)
    fn = sum(1 for p, y in pairs if not p and y)
    tn = sum(1 for p, y in pairs if not p and not y)
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    n = tp + fp + fn + tn
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": round(prec, 3), "recall": round(rec, 3),
            "f1": round(f1, 3), "accuracy": round((tp + tn) / n, 3) if n else 0.0,
            "fpr": round(fp / (fp + tn), 3) if fp + tn else 0.0, "n": n}


# ------------------------------------------------------------------ security / settings
class TimeoutIn(BaseModel):
    idle_minutes: float


@router.get("/api/security")
def security(user=Depends(require_manager)):
    mgr = fetch_one("SELECT phone, name FROM users WHERE role='manager' LIMIT 1") or {}
    emp = fetch_one("SELECT COUNT(*) AS n FROM users WHERE role='employee' AND active=1")["n"]
    live = fetch_one("SELECT COUNT(*) AS n FROM sessions WHERE revoked=0 AND expires_at>?", (__import__("time").time(),))["n"]
    return {"bank": BANK_NAME, "manager_name": mgr.get("name"), "manager_phone": mgr.get("phone"), "employees": emp,
            "active_sessions": live, "session_minutes": SESSION_MINUTES, "idle_minutes": auth.idle_minutes(),
            "otp_demo_mode": OTP_DEMO_MODE, "otp_expiry_minutes": 5, "otp_max_attempts": 5,
            "alert_threshold": get_threshold(), "weights": get_weights(),
            "policies": [
                "One bank, one authorised manager. Only the manager can see alerts, cases, models and settings.",
                "Employees can only upload data and see a receipt. They never see risk scores or alerts.",
                "Sign-in needs a registered mobile number and a one-time code (5 attempts, 5-minute expiry).",
                "Sessions end after the hard limit and after the idle timeout below.",
                "The AI never blocks anything by itself: the manager approves every block.",
                "Every sensitive action is written to the audit log."]}


@router.post("/api/auth/timeout")
def set_timeout(body: TimeoutIn, user=Depends(require_manager)):
    if not 2 <= body.idle_minutes <= 60:
        raise HTTPException(400, "Idle timeout must be between 2 and 60 minutes")
    from .db import set_setting
    set_setting("idle_minutes", body.idle_minutes)
    audit(user["phone"], user["role"], "idle_timeout", "", f"{body.idle_minutes} minutes")
    return {"idle_minutes": body.idle_minutes}


# ------------------------------------------------------------------ rules
class RuleIn(BaseModel):
    name: str
    description: str = ""
    condition_type: str
    threshold: float = 1
    severity: str = "MEDIUM"
    weight: float = 5
    enabled: bool = True


def _check_rule(b: RuleIn):
    if b.condition_type not in CONDITIONS:
        raise HTTPException(400, f"condition_type must be one of {sorted(CONDITIONS)}")
    if b.severity not in ("LOW", "MEDIUM", "HIGH", "CRITICAL"):
        raise HTTPException(400, "severity must be LOW, MEDIUM, HIGH or CRITICAL")
    if not b.name.strip():
        raise HTTPException(400, "Give the rule a name")
    if not 0 <= b.weight <= 20:
        raise HTTPException(400, "Weight is 0-20 points")


@router.get("/api/rules")
def rules(user=Depends(require_manager)):
    return {"rules": list_rules(), "conditions": {k: v[0] for k, v in CONDITIONS.items()},
            "weights": get_weights(), "threshold": get_threshold()}


@router.post("/api/rules")
def create_rule(body: RuleIn, user=Depends(require_manager)):
    _check_rule(body)
    rid = "rule_" + __import__("uuid").uuid4().hex[:8]
    run("INSERT INTO rules VALUES(?,?,?,?,?,?,?,?,?,?)", (rid, body.name.strip()[:80], body.description[:300],
        body.condition_type, body.threshold, body.severity, body.weight, int(body.enabled), user["name"], now_iso()))
    audit(user["phone"], user["role"], "rule_create", rid, body.name)
    return {"rule_id": rid, "rescore": "call POST /api/rules/apply to re-score existing data"}


@router.put("/api/rules/{rule_id}")
def update_rule(rule_id: str, body: RuleIn, user=Depends(require_manager)):
    _check_rule(body)
    if not fetch_one("SELECT 1 AS x FROM rules WHERE rule_id=?", (rule_id,)):
        raise HTTPException(404, "Rule not found")
    run("UPDATE rules SET name=?, description=?, condition_type=?, threshold=?, severity=?, weight=?, enabled=?, "
        "updated_by=?, updated_at=? WHERE rule_id=?", (body.name.strip()[:80], body.description[:300], body.condition_type,
        body.threshold, body.severity, body.weight, int(body.enabled), user["name"], now_iso(), rule_id))
    audit(user["phone"], user["role"], "rule_update", rule_id, f"{body.name} enabled={body.enabled}")
    return {"ok": True}


@router.delete("/api/rules/{rule_id}")
def delete_rule(rule_id: str, user=Depends(require_manager)):
    run("DELETE FROM rules WHERE rule_id=?", (rule_id,))
    audit(user["phone"], user["role"], "rule_delete", rule_id, "")
    return {"ok": True}


@router.post("/api/rules/apply")
def apply_rules(user=Depends(require_manager)):
    r = score_all()
    audit(user["phone"], user["role"], "rules_applied", "", f"{len(r['newly_opened'])} new alerts")
    return {"rows": r["rows"], "new_alerts": len(r["newly_opened"])}


# ------------------------------------------------------------------ transactions
SORTS = {"risk": "t.risk_score DESC", "time": "t.ts DESC", "amount": "t.amount DESC"}


def _txn_query(search, account, merchant, txn_type, risk, min_amount, max_amount, date_from, date_to, alerts_only,
               status, employee):
    cl, p = [], []
    if search:
        cl.append("(t.txn_id LIKE ? OR t.account_id LIKE ? OR a.customer_name LIKE ?)")
        p += [f"%{search}%"] * 3
    if account:
        cl.append("t.account_id LIKE ?")
        p.append(f"%{account}%")
    if merchant:
        cl.append("(t.merchant LIKE ? OR t.dest_account_id LIKE ?)")
        p += [f"%{merchant}%"] * 2
    if txn_type:
        cl.append("t.txn_type=?")
        p.append(txn_type)
    if risk:
        lo, hi = {"low": (0, MEDIUM_THRESHOLD), "medium": (MEDIUM_THRESHOLD, HIGH_THRESHOLD),
                  "high": (HIGH_THRESHOLD, CRITICAL_THRESHOLD), "critical": (CRITICAL_THRESHOLD, 1.01)}.get(risk.lower(), (0, 1.01))
        cl.append("t.risk_score>=? AND t.risk_score<?")
        p += [lo, hi]
    if min_amount is not None:
        cl.append("t.amount>=?")
        p.append(min_amount)
    if max_amount is not None:
        cl.append("t.amount<=?")
        p.append(max_amount)
    if date_from:
        cl.append("t.ts>=?")
        p.append(date_from)
    if date_to:
        cl.append("t.ts<=?")
        p.append(date_to + ("T23:59:59" if len(date_to) == 10 else ""))
    if alerts_only:
        cl.append("t.status!='none'")
    if status:
        cl.append("t.status=?")
        p.append(status)
    if employee:
        cl.append("b.uploader_name LIKE ?")
        p.append(f"%{employee}%")
    where = (" WHERE " + " AND ".join(cl)) if cl else ""
    frm = ("FROM transactions t LEFT JOIN accounts a ON a.account_id=t.account_id "
           "LEFT JOIN upload_batches b ON b.batch_id=t.batch_id")
    return frm, where, p


def _txn_item(r):
    return {"txn_id": r["txn_id"], "ts": r["ts"], "account_id": r["account_id"], "customer_name": r["customer_name"],
            "dest_account_id": r["dest_account_id"], "amount": r["amount"], "txn_type": r["txn_type"],
            "merchant": r["merchant"], "category": r["category"], "country": r["country"], "device_id": r["device_id"],
            "ip": r["ip"], "risk_score": r["risk_score"], "risk_category": risk_category(r["risk_score"]),
            "status": r["status"], "model_name": r["model_name"], "model_score": r["model_score"],
            "behavior_score": r["behavior_score"], "network_score": r["network_score"],
            "anomaly_score": r["anomaly_score"], "uploaded_by": r["uploader_name"] or "Core system (demo data)",
            "batch_id": r["batch_id"], "label": r["is_fraud_label"],
            "classification": "High risk" if r["risk_score"] >= HIGH_THRESHOLD else "Suspicious" if r["status"] != "none" else "Normal"}


@router.get("/api/transactions")
def transactions(search: str = "", account: str = "", merchant: str = "", txn_type: str = "", risk: str = "",
                 min_amount: Optional[float] = None, max_amount: Optional[float] = None, date_from: str = "",
                 date_to: str = "", alerts_only: bool = False, status: str = "", employee: str = "",
                 sort: str = "risk", page: int = 1, page_size: int = Query(25, le=200), fmt: str = "json",
                 user=Depends(require_manager)):
    frm, where, p = _txn_query(search, account, merchant, txn_type, risk, min_amount, max_amount, date_from, date_to,
                               alerts_only, status, employee)
    order = SORTS.get(sort, SORTS["risk"])
    sel = "SELECT t.*, a.customer_name, b.uploader_name " + frm + where
    if fmt == "csv":
        rows = fetch_all(sel + f" ORDER BY {order} LIMIT 20000", tuple(p))
        out = io.StringIO()
        cols = ["txn_id", "ts", "account_id", "customer_name", "dest_account_id", "amount", "txn_type", "merchant",
                "country", "device_id", "ip", "risk_score", "risk_category", "status", "uploaded_by"]
        w = csv.writer(out)
        w.writerow(cols)
        for r in rows:
            it = _txn_item(r)
            w.writerow([it[c] for c in cols])
        audit(user["phone"], user["role"], "export_transactions", "", f"{len(rows)} rows")
        return Response(out.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": "attachment; filename=jatayu_transactions.csv"})
    total = fetch_one("SELECT COUNT(*) AS n " + frm + where, tuple(p))["n"]
    page = max(page, 1)
    rows = fetch_all(sel + f" ORDER BY {order}, t.txn_id LIMIT ? OFFSET ?", tuple(p) + (page_size, (page - 1) * page_size))
    return {"items": [_txn_item(r) for r in rows], "total": total, "page": page, "page_size": page_size,
            "pages": max((total + page_size - 1) // page_size, 1)}


@router.get("/api/transactions/types")
def txn_types(user=Depends(require_manager)):
    return [r["txn_type"] for r in fetch_all("SELECT DISTINCT txn_type FROM transactions ORDER BY txn_type")]


@router.get("/api/transactions/{txn_id}")
def transaction_detail(txn_id: str, user=Depends(require_manager)):
    t = fetch_one("SELECT t.*, a.customer_name, b.uploader_name FROM transactions t LEFT JOIN accounts a "
                  "ON a.account_id=t.account_id LEFT JOIN upload_batches b ON b.batch_id=t.batch_id WHERE t.txn_id=?", (txn_id,))
    if not t:
        raise HTTPException(404, "Transaction not found")
    acct = fetch_one("SELECT * FROM accounts WHERE account_id=?", (t["account_id"],)) or {}
    hist = fetch_one("SELECT COUNT(*) AS n, AVG(amount) AS mean, MAX(amount) AS mx, MIN(amount) AS mn, MIN(ts) AS first, "
                     "SUM(CASE WHEN status!='none' THEN 1 ELSE 0 END) AS alerts FROM transactions WHERE account_id=?",
                     (t["account_id"],))
    prev = fetch_all("SELECT txn_id, ts, txn_type, amount, dest_account_id, merchant, country, risk_score, status FROM transactions "
                     "WHERE account_id=? AND ts<? ORDER BY ts DESC LIMIT 10", (t["account_id"], t["ts"]))
    related = fetch_all("SELECT txn_id, ts, amount, risk_score, status FROM transactions WHERE account_id=? AND status!='none' "
                        "AND txn_id!=? ORDER BY risk_score DESC LIMIT 10", (t["account_id"], txn_id))
    sig = json.loads(t["signals"] or "{}")
    shared = None
    if t["device_id"]:
        shared = fetch_one("SELECT COUNT(DISTINCT account_id) AS n FROM transactions WHERE device_id=?", (t["device_id"],))["n"]
    item = _txn_item(t)
    item.update({"reasons": json.loads(t["reasons"] or "[]"), "signals": sig, "ml_detail": json.loads(t["ml_detail"] or "{}"),
                 "account": acct, "history": hist, "previous": prev, "related_alerts": related,
                 "behavior": sig.get("behavior", {}), "network": sig.get("network", {}), "rules": sig.get("rules", []),
                 "shared_device_accounts": shared, "device_type": t["device_type"], "lat": t["lat"], "lon": t["lon"],
                 "agent_report": json.loads(t["agent_report"]) if t["agent_report"] else None,
                 "balances": {"old": t["old_balance_org"], "new": t["new_balance_org"]},
                 "recommended_action": {"Critical": "Hold outgoing payments and call the customer on the registered number.",
                                        "High": "Review today. Verify the transaction with the customer.",
                                        "Medium": "Monitor the account and review if more alerts follow.",
                                        "Low": "No action needed."}[item["risk_category"]]})
    return item


# ------------------------------------------------------------------ dashboard
@router.get("/api/dashboard")
def dashboard(days: Optional[int] = None, date_from: str = "", date_to: str = "", user=Depends(require_manager)):
    start, end = _since(days, date_from, date_to)
    where, p = _where(start, end)
    rows = fetch_all("SELECT t.txn_id, t.ts, t.account_id, t.amount, t.txn_type, t.merchant, t.risk_score, t.status, "
                     "t.is_fraud_label, t.reasons, a.customer_name FROM transactions t LEFT JOIN accounts a "
                     "ON a.account_id=t.account_id" + where, tuple(p))
    total = len(rows)
    flagged = [r for r in rows if r["status"] != "none"]
    daily = defaultdict(lambda: {"txns": 0, "value": 0.0, "alerts": 0, "confirmed": 0})
    types, merchants, accounts = Counter(), {}, {}
    cats = Counter()
    for r in rows:
        d = daily[r["ts"][:10]]
        d["txns"] += 1
        d["value"] += r["amount"]
        types[r["txn_type"]] += 1
        cats[risk_category(r["risk_score"])] += 1
        if r["status"] != "none":
            d["alerts"] += 1
            d["confirmed"] += int(r["status"] == "confirmed")
            if r["merchant"]:
                m = merchants.setdefault(r["merchant"], {"merchant": r["merchant"], "alerts": 0, "amount": 0.0})
                m["alerts"] += 1
                m["amount"] += r["amount"]
            a = accounts.setdefault(r["account_id"], {"account_id": r["account_id"], "customer_name": r["customer_name"],
                                                       "alerts": 0, "amount": 0.0, "max_risk": 0.0})
            a["alerts"] += 1
            a["amount"] += r["amount"]
            a["max_risk"] = max(a["max_risk"], r["risk_score"])
    cases = list_cases("all")
    keep = {r["account_id"] for r in rows if r["status"] != "none"}
    cases = [c for c in cases if c["account_id"] in keep] if (start or end) else cases
    by_status = Counter(c["status"] for c in cases)
    emp = fetch_all("SELECT b.uploader_name AS employee, b.uploader AS phone, COUNT(*) AS batches, SUM(b.rows_ok) AS rows, "
                    "SUM(b.new_alerts) AS flagged, MAX(b.ts) AS last_upload FROM upload_batches b WHERE b.status='done' "
                    "GROUP BY b.uploader ORDER BY rows DESC")
    G = build_graph()
    dev_hubs = [n for n, d in G.nodes(data=True) if d["kind"] == "device" and G.degree(n) >= 2]
    ip_hubs = [n for n, d in G.nodes(data=True) if d["kind"] == "ip" and G.degree(n) >= 2]
    pay = sum(1 for _, _, d in G.edges(data=True) if d.get("rel") == "paid")
    unusual = sum(1 for n in dev_hubs + ip_hubs if G.degree(n) >= 3)
    recent = sorted(flagged, key=lambda r: r["ts"], reverse=True)[:8]
    return {
        "range": {"from": start, "to": end, "days": days},
        "kpis": {"total_transactions": total, "suspicious": len(flagged),
                 "confirmed_fraud_cases": by_status.get("confirmed", 0),
                 "pending_investigations": by_status.get("open", 0) + by_status.get("escalated", 0),
                 "high_risk_accounts": sum(1 for a in accounts.values() if a["max_risk"] >= HIGH_THRESHOLD),
                 "total_value": round(sum(r["amount"] for r in rows), 2),
                 "flagged_value": round(sum(r["amount"] for r in flagged), 2)},
        "volume": [dict(date=k, **{kk: (round(vv, 2) if isinstance(vv, float) else vv) for kk, vv in v.items()})
                   for k, v in sorted(daily.items())],
        "risk_distribution": [{"name": k, "value": cats.get(k, 0)} for k in ("Low", "Medium", "High", "Critical")],
        "fraud_vs_legit": [{"name": "Flagged", "value": len(flagged)}, {"name": "Not flagged", "value": total - len(flagged)}],
        "type_distribution": [{"name": k, "value": v} for k, v in types.most_common()],
        "top_merchants": sorted(merchants.values(), key=lambda m: (m["alerts"], m["amount"]), reverse=True)[:6],
        "top_accounts": sorted(accounts.values(), key=lambda a: (a["max_risk"], a["alerts"]), reverse=True)[:6],
        "investigation_status": [{"name": k, "value": v} for k, v in (
            ("Open", by_status.get("open", 0)), ("Escalated", by_status.get("escalated", 0)),
            ("Confirmed fraud", by_status.get("confirmed", 0)), ("False positive", by_status.get("dismissed", 0)))],
        "recent_alerts": [{"txn_id": r["txn_id"], "ts": r["ts"], "account_id": r["account_id"], "customer": r["customer_name"],
                           "amount": r["amount"], "risk_score": r["risk_score"], "category": risk_category(r["risk_score"]),
                           "status": r["status"], "reason": (json.loads(r["reasons"] or "[]") or [""])[0]} for r in recent],
        "employee_uploads": emp,
        "relationships": {"transfer_links": pay, "shared_device_links": len(dev_hubs), "shared_ip_links": len(ip_hubs),
                          "unusual_markers": unusual},
    }


# ------------------------------------------------------------------ features (behavioural intelligence)
FEATURES = [
    ("amount", "Transaction", "Transaction amount in INR", "amount", "All sources"),
    ("hist_mean", "Behavioural", "Running mean of the customer's earlier transaction amounts", "amount (earlier rows only)", "After 1+ earlier transaction"),
    ("amount_z", "Behavioural", "(amount - running mean) / running std of the customer's earlier amounts", "amount (earlier rows only)", "After ~5 earlier transactions"),
    ("hist_n", "Behavioural", "Number of earlier transactions for the customer", "account_id, ts", "All sources"),
    ("txn_count_1h", "Transaction", "Customer's transactions in the 60 minutes before this one", "account_id, ts", "All sources"),
    ("txn_count_24h", "Transaction", "Customer's transactions in the 24 hours before this one", "account_id, ts", "All sources"),
    ("unusual_hour", "Behavioural", "Hour of day is rare for this customer (night-time share of earlier activity)", "ts", "After 1+ earlier transaction"),
    ("new_dest", "Behavioural", "Beneficiary never paid before by this customer", "dest_account_id", "Transfers only"),
    ("balance_drain", "Behavioural", "Amount / balance before the transaction, capped at 1.5", "amount, old_balance_org", "When balance is present"),
    ("new_device", "Device", "Device id never used by this customer before", "device_id", "When device id is present"),
    ("is_international", "Geographic", "Country differs from the customer's home country", "country, home_country", "When country is present"),
    ("geo_jump", "Geographic", "Distance / elapsed time implies travel faster than 900 km/h", "lat, lon, ts", "When coordinates are present"),
    ("geo_speed_kmh", "Geographic", "Great-circle distance from the previous location / hours elapsed", "lat, lon, ts", "When coordinates are present"),
    ("device_shared_accounts", "Network", "Number of distinct accounts seen on this device", "device_id", "When device id is present"),
    ("ip_shared_accounts", "Network", "Number of distinct accounts seen on this IP address", "ip", "When IP is present"),
    ("dest_flagged", "Network", "Beneficiary account is already flagged", "dest_account_id", "Transfers only"),
    ("dest_linked_to_flagged", "Network", "Beneficiary shares a device/IP with a flagged account", "dest_account_id, device_id, ip", "Transfers only"),
    ("device_linked_flagged", "Network", "Sending device is shared with a flagged account", "device_id", "When device id is present"),
    ("bad_device", "Network", "Device was used in a confirmed fraud case", "device_id, decisions", "After a confirmed case"),
]
LEAKAGE = {"Behavioural": "Computed from the customer's earlier transactions only (incremental state; the current row is added after scoring).",
           "Transaction": "Windows look backwards from this transaction only.",
           "Device": "Compares with devices the customer used earlier only.",
           "Geographic": "Compares with the customer's previous location only.",
           "Network": "Uses the bank's current relationship graph (everything known today), so it is not a historical backtest."}


@router.get("/api/features/dictionary")
def feature_dictionary(user=Depends(require_manager)):
    return [{"key": k, "category": c, "formula": f, "source": s, "availability": a, "leakage": LEAKAGE[c]}
            for k, c, f, s, a in FEATURES]


@router.get("/api/features/preview")
def feature_preview(limit: int = 30, alerts_only: bool = True, user=Depends(require_manager)):
    rows = fetch_all("SELECT txn_id, ts, account_id, amount, signals, risk_score FROM transactions "
                     + ("WHERE status!='none' " if alerts_only else "") + "ORDER BY risk_score DESC LIMIT ?", (min(limit, 100),))
    out = []
    for r in rows:
        sig = json.loads(r["signals"] or "{}")
        flat = {**sig.get("behavior", {}), **sig.get("network", {})}
        out.append({"txn_id": r["txn_id"], "ts": r["ts"], "account_id": r["account_id"], "risk_score": r["risk_score"],
                    "features": {k: flat.get(k) for k, *_ in FEATURES if k in flat}})
    dev = fetch_all("SELECT t.account_id, a.customer_name, COUNT(*) AS n, AVG(t.amount) AS mean, MAX(t.amount) AS mx, "
                    "SUM(CASE WHEN t.status!='none' THEN 1 ELSE 0 END) AS alerts FROM transactions t LEFT JOIN accounts a "
                    "ON a.account_id=t.account_id GROUP BY t.account_id HAVING alerts>0 ORDER BY alerts DESC LIMIT 12")
    return {"rows": out, "baselines": dev}


# ------------------------------------------------------------------ network
@router.get("/api/network/summary")
def network_summary(user=Depends(require_manager)):
    G = build_graph()
    risk = {r["account_id"]: r for r in fetch_all(
        "SELECT account_id, MAX(risk_score) AS max_risk, SUM(CASE WHEN status!='none' THEN amount ELSE 0 END) AS alert_amount, "
        "SUM(CASE WHEN status!='none' THEN 1 ELSE 0 END) AS alerts FROM transactions GROUP BY account_id")}
    clusters = []
    for comp in nx.connected_components(G):
        accts = [n for n in comp if G.nodes[n]["kind"] == "account"]
        hubs = [n for n in comp if G.nodes[n]["kind"] in ("device", "ip") and G.degree(n) >= 2]
        if len(accts) < 3 or not hubs and not any(G.nodes[n].get("flagged") for n in accts):
            continue
        alerted = [n for n in accts if risk.get(n[5:], {}).get("alerts")]
        flagged = [n for n in accts if G.nodes[n].get("flagged")]
        if not alerted and not flagged:
            continue
        clusters.append({
            "size": len(accts), "accounts": [{"account_id": n[5:], "name": G.nodes[n].get("name") or "", "flagged": bool(G.nodes[n].get("flagged")),
                                               "max_risk": (risk.get(n[5:]) or {}).get("max_risk") or 0} for n in sorted(accts)][:25],
            "devices": [G.nodes[n]["label"] for n in comp if G.nodes[n]["kind"] == "device" and G.degree(n) >= 2][:8],
            "ips": [G.nodes[n]["label"] for n in comp if G.nodes[n]["kind"] == "ip" and G.degree(n) >= 2][:8],
            "flagged_accounts": len(flagged), "alerted_accounts": len(alerted),
            "alert_amount": round(sum((risk.get(n[5:]) or {}).get("alert_amount") or 0 for n in accts), 2),
            "max_risk": max([(risk.get(n[5:]) or {}).get("max_risk") or 0 for n in accts] or [0]),
            "example_account": (alerted or flagged)[0][5:]})
    clusters.sort(key=lambda c: (c["flagged_accounts"], c["alerted_accounts"], c["alert_amount"]), reverse=True)
    for i, c in enumerate(clusters, 1):
        c["cluster_id"] = f"C{i:02d}"
    hubs = []
    for n, d in sorted(G.degree(), key=lambda x: x[1], reverse=True)[:60]:
        info = G.nodes[n]
        if info["kind"] == "account" and d < 4:
            continue
        accts = [m for m in G.neighbors(n) if G.nodes[m]["kind"] == "account"]
        hubs.append({"kind": info["kind"], "id": info["label"], "name": info.get("name") or "", "degree": d,
                     "linked_accounts": len(accts), "flagged": bool(info.get("flagged")) or any(G.nodes[m].get("flagged") for m in accts),
                     "example_account": (accts[0][5:] if accts else None)})
        if len(hubs) >= 15:
            break
    kinds = Counter(d["kind"] for _, d in G.nodes(data=True))
    return {"clusters": clusters[:12], "high_degree": hubs,
            "totals": {"accounts": kinds.get("account", 0), "devices": kinds.get("device", 0), "ips": kinds.get("ip", 0),
                       "edges": G.number_of_edges(), "flagged_accounts": sum(1 for _, d in G.nodes(data=True) if d.get("flagged"))}}


# ------------------------------------------------------------------ models
LABELS = {"sparkov": "Sparkov (card purchases)", "ieee": "IEEE-CIS (online / device)", "paysim": "PaySim (mobile money transfers)"}


def _model_cards():
    p = Path(MODELS_DIR) / "model_cards.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


@router.get("/api/models")
def models(user=Depends(require_manager)):
    cards = _model_cards()
    rows = fetch_all("SELECT risk_score, status, rule_flag, model_score, behavior_score, network_score, anomaly_score, "
                     "ml_detail, is_fraud_label FROM transactions")
    lab = [r for r in rows if True]
    fraud_n = sum(r["is_fraud_label"] for r in lab)
    per_model, loaded = {}, []
    for name in ("sparkov", "ieee", "paysim"):
        lm = registry.models.get(name)
        pairs = []
        for r in lab:
            d = json.loads(r["ml_detail"] or "{}").get(name)
            if d:
                pairs.append((d["probability"] >= d["threshold"], bool(r["is_fraud_label"])))
        status = registry.status.get(name)
        loaded.append({"name": name, "label": LABELS[name], "loaded": lm is not None, "status": status,
                       "error": registry.errors.get(name), "threshold": round(lm.threshold, 4) if lm else None,
                       "n_features": len(lm.columns) if lm else None, "features": list(lm.columns)[:40] if lm else [],
                       "evaluation": _metrics(pairs) if pairs else None, "card": cards.get(name)})
    sig = lambda key, th=0.5: _metrics([(r[key] >= th, bool(r["is_fraud_label"])) for r in lab])  # noqa: E731
    comparison = [
        {"name": "Static rules (amount / velocity)", "kind": "baseline", **_metrics([(bool(r["rule_flag"]), bool(r["is_fraud_label"])) for r in lab])},
        {"name": "Trained ML models (3 datasets)", "kind": "ml", **sig("model_score")},
        {"name": "Behavioural deviation", "kind": "behaviour", **sig("behavior_score")},
        {"name": "Network analysis", "kind": "network", **sig("network_score")},
        {"name": "Isolation Forest (unsupervised)", "kind": "anomaly", **sig("anomaly_score")},
        {"name": "Jatayu fused score (system)", "kind": "system", **_metrics([(r["status"] != "none", bool(r["is_fraud_label"])) for r in lab])},
    ]
    fb = fetch_all("SELECT f.txn_id, f.account_id, f.verdict, f.notes, f.actor, f.ts FROM feedback f ORDER BY f.id DESC LIMIT 40")
    from .rag import stats as rag_stats
    return {"models": loaded, "comparison": comparison, "labelled_rows": len(lab), "fraud_rows": fraud_n,
            "evaluation_note": "Metrics are computed on the labelled transactions currently in the database. The seeded demo data is synthetic "
                               "and uploaded files count only if they contain a fraud label column. This is not a held-out test set: for "
                               "official numbers use the metrics from each Kaggle notebook (shown on every model card).",
            "weights": get_weights(), "threshold": get_threshold(), "anomaly_detector": "Isolation Forest",
            "feedback": [dict(x, eligible=x["verdict"] in ("confirmed", "dismissed")) for x in fb],
            "memory": rag_stats()}


# ------------------------------------------------------------------ datasets
@router.get("/api/datasets")
def datasets(user=Depends(require_manager)):
    return ingest.list_batches(None, limit=100)


@router.delete("/api/datasets/{batch_id}")
def delete_dataset(batch_id: str, user=Depends(require_manager)):
    r = ingest.delete_batch(batch_id)
    if r is None:
        raise HTTPException(404, "Dataset import not found")
    audit(user["phone"], user["role"], "dataset_removed", batch_id, f"{r['filename']} ({r['removed_transactions']} rows)")
    return r


class SynthIn(BaseModel):
    customers: int = 12
    fraud_ring: int = 4
    seed: int = 7


@router.post("/api/synthetic/generate")
def synthetic(body: SynthIn, user=Depends(current_user)):
    if not 5 <= body.customers <= 500:
        raise HTTPException(400, "customers must be between 5 and 500")
    data = sample_csv_bytes(body.customers, body.fraud_ring, body.seed)
    audit(user["phone"], user["role"], "synthetic_generated", "", f"{body.customers} customers, ring {body.fraud_ring}")
    return Response(data, media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=jatayu_synthetic_transactions.csv"})


# ------------------------------------------------------------------ alerts + case workflow
@router.get("/api/case-board")
def case_board(user=Depends(require_manager)):
    meta = {m["account_id"]: m for m in fetch_all("SELECT * FROM case_meta")}
    notes = Counter(n["account_id"] for n in fetch_all("SELECT account_id FROM case_notes WHERE kind IN ('note','evidence')"))
    out = []
    for c in list_cases("all"):
        m = meta.get(c["account_id"], {})
        closed = c["status"] in ("confirmed", "dismissed")
        c["workflow_status"] = "Closed" if closed else (m.get("status") or "Open")
        c["assignee"] = m.get("assignee")
        c["note_count"] = notes.get(c["account_id"], 0)
        c["category"] = risk_category(c["max_risk"])
        out.append(c)
    return out


class NoteIn(BaseModel):
    text: str
    kind: str = "note"  # note | evidence


class StatusIn(BaseModel):
    status: Optional[str] = None
    assignee: Optional[str] = None


def _check_case(account_id):
    if not fetch_one("SELECT 1 AS x FROM accounts WHERE account_id=?", (account_id,)):
        raise HTTPException(404, "Account not found")


@router.get("/api/cases/{account_id}/workflow")
def case_workflow(account_id: str, user=Depends(require_manager)):
    _check_case(account_id)
    meta = fetch_one("SELECT * FROM case_meta WHERE account_id=?", (account_id,)) or {}
    notes = fetch_all("SELECT * FROM case_notes WHERE account_id=? ORDER BY id", (account_id,))
    decisions = fetch_all("SELECT verdict, notes, actor, ts FROM feedback WHERE account_id=? ORDER BY ts", (account_id,))
    first = fetch_one("SELECT MIN(ts) AS ts FROM transactions WHERE account_id=? AND status!='none'", (account_id,))
    timeline = [{"ts": first["ts"], "who": "System", "kind": "alert", "text": "First alert raised"}] if first and first["ts"] else []
    timeline += [{"ts": n["ts"], "who": n["author"], "kind": n["kind"], "text": n["text"]} for n in notes]
    timeline += [{"ts": d["ts"], "who": d["actor"], "kind": "decision", "text": f"Decision: {d['verdict']}. {d['notes'] or ''}".strip()} for d in decisions]
    timeline.sort(key=lambda x: x["ts"] or "")
    states = {r["status"] for r in fetch_all("SELECT DISTINCT status FROM transactions WHERE account_id=? AND status!='none'", (account_id,))}
    closed = bool(states) and not (states & set(OPEN_STATES))
    return {"account_id": account_id, "status": "Closed" if closed else (meta.get("status") or "Open"),
            "assignee": meta.get("assignee"), "notes": [n for n in notes if n["kind"] == "note"],
            "evidence": [n for n in notes if n["kind"] == "evidence"], "timeline": timeline}


@router.post("/api/cases/{account_id}/notes")
def add_note(account_id: str, body: NoteIn, user=Depends(require_manager)):
    _check_case(account_id)
    text = body.text.strip()
    if not text or len(text) > 1500:
        raise HTTPException(400, "Write a note of up to 1500 characters")
    kind = "evidence" if body.kind == "evidence" else "note"
    run("INSERT INTO case_notes(account_id,ts,author,kind,text) VALUES(?,?,?,?,?)", (account_id, now_iso(), user["name"], kind, text))
    audit(user["phone"], user["role"], f"case_{kind}", account_id, text[:80])
    return {"ok": True}


@router.patch("/api/cases/{account_id}/status")
def set_case_status(account_id: str, body: StatusIn, user=Depends(require_manager)):
    _check_case(account_id)
    if body.status and body.status not in ("Open", "In Progress", "Awaiting Review"):
        raise HTTPException(400, "Status must be Open, In Progress or Awaiting Review. Closing happens through a decision.")
    cur = fetch_one("SELECT * FROM case_meta WHERE account_id=?", (account_id,)) or {}
    status, assignee = body.status or cur.get("status") or "Open", (body.assignee if body.assignee is not None else cur.get("assignee"))
    run("INSERT INTO case_meta(account_id,status,assignee,updated_at) VALUES(?,?,?,?) ON CONFLICT(account_id) DO UPDATE SET "
        "status=excluded.status, assignee=excluded.assignee, updated_at=excluded.updated_at", (account_id, status, assignee, now_iso()))
    if body.status and body.status != cur.get("status"):
        run("INSERT INTO case_notes(account_id,ts,author,kind,text) VALUES(?,?,?,?,?)",
            (account_id, now_iso(), user["name"], "status", f"Status set to {status}"))
    audit(user["phone"], user["role"], "case_status", account_id, f"{status} / {assignee or '-'}")
    return {"status": status, "assignee": assignee}


# ------------------------------------------------------------------ reports
@router.get("/api/reports/summary")
def report_summary(user=Depends(require_manager)):
    k = dashboard(None, "", "", user)
    cases = list_cases("all")
    closed = [c for c in cases if c["status"] in ("confirmed", "dismissed")]
    conf = sum(1 for c in cases if c["status"] == "confirmed")
    fp = sum(1 for c in cases if c["status"] == "dismissed")
    pats = emerging_patterns(6)
    kp = k["kpis"]
    open_crit = [c for c in cases if c["status"] in ("open", "escalated") and c["max_risk"] >= CRITICAL_THRESHOLD]
    actions = []
    if open_crit:
        actions.append(f"Review the {len(open_crit)} critical open case(s) first: {', '.join(c['account_id'] for c in open_crit[:5])}.")
    novel = [p for p in pats if p["novel"]]
    if novel:
        actions.append(f"{len(novel)} alert pattern(s) are not covered by any static rule. Consider adding rules for: "
                       + "; ".join(" + ".join(s.replace('_', ' ') for s in p["signals"][:3]) for p in novel[:2]) + ".")
    hubs = k["relationships"]
    if hubs["shared_device_links"]:
        actions.append(f"{hubs['shared_device_links']} device(s) are shared by several accounts. Check the Network page for rings.")
    if k["employee_uploads"]:
        top = max(k["employee_uploads"], key=lambda e: (e["flagged"] or 0))
        if (top["flagged"] or 0) > 0:
            actions.append(f"Uploads by {top['employee']} produced the most flagged transactions ({top['flagged']}). Confirm the source of that data.")
    if fp and fp >= conf:
        actions.append("False positives are as common as confirmed fraud. Review the threshold under Rules & scoring.")
    if not actions:
        actions.append("No urgent actions. Keep monitoring new uploads.")
    facts = (f"{kp['total_transactions']} transactions monitored, {kp['suspicious']} flagged, {conf} cases confirmed as fraud, "
             f"{fp} closed as false positives, {kp['pending_investigations']} still pending, {kp['high_risk_accounts']} high-risk accounts.")
    narrative, source = facts + " " + " ".join(actions[:2]), "template"
    if ANTHROPIC_API_KEY:
        try:
            from .agent import _call_claude
            narrative = _call_claude("You write a short executive summary (max 120 words, plain English, no markdown) for a bank "
                                     "manager. Use ONLY the facts given. Do not invent numbers.",
                                     f"FACTS: {facts}\nRECOMMENDED ACTIONS: {json.dumps(actions)}", 400)
            source = "Claude"
        except Exception:  # noqa: BLE001
            pass
    return {"generated_at": now_iso(), "bank": BANK_NAME, "kpis": kp, "confirmed": conf, "false_positives": fp,
            "closure_rate": round(len(closed) / len(cases), 3) if cases else 0, "flag_rate": round(kp["suspicious"] / kp["total_transactions"], 4) if kp["total_transactions"] else 0,
            "patterns": pats, "employee_uploads": k["employee_uploads"], "high_risk": k["top_accounts"],
            "recommended_actions": actions, "narrative": narrative, "narrative_source": source,
            "relationships": hubs, "disclaimer": "Prototype analytics on uploaded or synthetic data. The AI recommends; the manager decides."}
