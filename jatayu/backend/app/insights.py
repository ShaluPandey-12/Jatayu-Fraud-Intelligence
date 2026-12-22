"""Manager-facing views: prioritized cases, dashboard stats, emerging patterns, unsupervised outliers."""
import json
from collections import Counter

from .db import fetch_all, fetch_one, get_threshold, get_weights
from .models_loader import registry
from .scoring import CORE_SIGNALS, OPEN_STATES, active_signals


def _case_priority(max_risk, total, count):
    return round(max_risk * 0.7 + min(total / 100000.0, 1) * 0.2 + min(count / 5.0, 1) * 0.1, 4)


def list_cases(status="open"):
    rows = fetch_all("SELECT t.*, a.customer_name, a.frozen FROM transactions t LEFT JOIN accounts a "
                     "ON a.account_id=t.account_id WHERE t.status!='none'")
    groups = {}
    for t in rows:
        groups.setdefault(t["account_id"], []).append(t)
    cases = []
    for acct, ts in groups.items():
        states = {t["status"] for t in ts}
        is_open = bool(states & set(OPEN_STATES))
        if (status == "open" and not is_open) or (status == "closed" and is_open):
            continue
        lead = max(ts, key=lambda t: t["risk_score"])
        reasons = Counter(r for t in ts for r in json.loads(t["reasons"] or "[]"))
        total = sum(t["amount"] for t in ts)
        if "open" in states:
            st = "open"
        elif "escalated" in states:
            st = "escalated"
        else:
            st = "confirmed" if "confirmed" in states else "dismissed"
        cases.append({
            "account_id": acct, "customer_name": lead["customer_name"], "alert_count": len(ts),
            "max_risk": lead["risk_score"], "total_amount": round(total, 2),
            "first_ts": min(t["ts"] for t in ts), "last_ts": max(t["ts"] for t in ts),
            "top_reasons": [r for r, _ in reasons.most_common(4)], "lead_txn_id": lead["txn_id"],
            "status": st, "frozen": bool(lead["frozen"]), "caught_by_rules": any(t["rule_flag"] for t in ts),
            "uncertain": is_open and 0.40 <= lead["risk_score"] < 0.60,  # best candidates for labelling (active learning)
            "priority": _case_priority(lead["risk_score"], total, len(ts)),
        })
    cases.sort(key=lambda c: c["priority"], reverse=True)
    return cases


def case_detail(account_id):
    acct = fetch_one("SELECT * FROM accounts WHERE account_id=?", (account_id,))
    if not acct:
        return None
    alerts = fetch_all("SELECT * FROM transactions WHERE account_id=? AND status!='none' ORDER BY ts", (account_id,))
    for t in alerts:
        t["reasons"] = json.loads(t["reasons"] or "[]")
        t["signals"] = json.loads(t["signals"] or "{}")
        t["ml_detail"] = json.loads(t["ml_detail"] or "{}")
        t.pop("agent_report", None)
    recent = fetch_all("SELECT txn_id, ts, txn_type, amount, dest_account_id, merchant, country, device_id, "
                       "risk_score, status FROM transactions WHERE account_id=? ORDER BY ts DESC LIMIT 25", (account_id,))
    reports = [json.loads(t["agent_report"]) for t in fetch_all(
        "SELECT agent_report FROM transactions WHERE account_id=? AND agent_report IS NOT NULL", (account_id,))]
    report = max(reports, key=lambda r: r.get("generated_at", "")) if reports else None
    lead = max(alerts, key=lambda t: t["risk_score"]) if alerts else None
    explain = None
    if lead is not None and registry.models:
        try:
            explain = registry.explain(lead, acct)
        except Exception as e:  # noqa: BLE001
            explain = {"error": str(e)[:150]}
    history = fetch_all("SELECT verdict, notes, actor, ts FROM feedback WHERE account_id=? ORDER BY ts DESC LIMIT 10", (account_id,))
    return {"account": acct, "alerts": alerts, "recent": recent, "report": report, "lead": lead,
            "is_open": any(t["status"] in OPEN_STATES for t in alerts), "ml_explain": explain, "decisions": history}


def compute_stats():
    thr = get_threshold()
    rows = fetch_all("SELECT account_id, is_fraud_label, rule_flag, risk_score, status, ts FROM transactions")
    total = len(rows)
    fraud = sum(r["is_fraud_label"] for r in rows)
    rule = [r for r in rows if r["rule_flag"]]
    sysa = [r for r in rows if r["status"] != "none"]
    rule_tp = sum(r["is_fraud_label"] for r in rule)
    sys_tp = sum(r["is_fraud_label"] for r in sysa)
    bins = [{"bucket": f"{i / 10:.1f}-{(i + 1) / 10:.1f}", "legit": 0, "fraud": 0} for i in range(10)]
    daily = {}
    for r in rows:
        i = min(int(r["risk_score"] * 10), 9)
        bins[i]["fraud" if r["is_fraud_label"] else "legit"] += 1
        d = daily.setdefault(r["ts"][:10], {"date": r["ts"][5:10], "txns": 0, "alerts": 0})
        d["txns"] += 1
        d["alerts"] += int(r["status"] != "none")
    cases = list_cases("all")
    open_cases = [c for c in cases if c["status"] in ("open", "escalated")]
    sev = {"critical": 0, "high": 0, "medium": 0}
    for c in open_cases:
        sev["critical" if c["max_risk"] >= 0.80 else "high" if c["max_risk"] >= 0.60 else "medium"] += 1
    uploads = fetch_all("SELECT uploader_name, COUNT(*) AS files, SUM(rows_ok) AS rows, SUM(new_alerts) AS alerts "
                        "FROM upload_batches WHERE status='done' GROUP BY uploader_name ORDER BY rows DESC")
    return {
        "total_txns": total, "fraud_txns": fraud, "threshold": thr, "weights": get_weights(),
        "rules": {"alerts": len(rule), "caught": rule_tp, "precision": round(rule_tp / len(rule), 3) if rule else 0,
                  "recall": round(rule_tp / fraud, 3) if fraud else 0},
        "system": {"alerts": len(sysa), "caught": sys_tp, "precision": round(sys_tp / len(sysa), 3) if sysa else 0,
                   "recall": round(sys_tp / fraud, 3) if fraud else 0, "cases": len(cases)},
        "open_cases": len(open_cases), "severity": sev,
        "confirmed_cases": sum(1 for c in cases if c["status"] == "confirmed"),
        "dismissed_cases": sum(1 for c in cases if c["status"] == "dismissed"),
        "escalated_cases": sum(1 for c in cases if c["status"] == "escalated"),
        "flagged_accounts": fetch_one("SELECT COUNT(*) AS n FROM accounts WHERE flagged=1")["n"],
        "frozen_accounts": fetch_one("SELECT COUNT(*) AS n FROM accounts WHERE frozen=1")["n"],
        "histogram": bins, "daily": [daily[k] for k in sorted(daily)][-14:], "uploads_by_employee": uploads,
    }


def emerging_patterns(limit=8):
    rows = fetch_all("SELECT * FROM transactions WHERE status IN ('open','confirmed','escalated')")
    groups = {}
    for t in rows:
        sig = json.loads(t["signals"] or "{}")
        key = tuple(sorted(s for s in active_signals(sig) if s in CORE_SIGNALS))
        if len(key) < 2:
            continue
        g = groups.setdefault(key, {"signals": list(key), "count": 0, "accounts": set(), "total_amount": 0.0,
                                    "caught_by_rules": 0, "confirmed": 0, "risk_sum": 0.0, "example_account": t["account_id"]})
        g["count"] += 1
        g["accounts"].add(t["account_id"])
        g["total_amount"] += t["amount"]
        g["caught_by_rules"] += t["rule_flag"]
        g["confirmed"] += int(t["status"] == "confirmed")
        g["risk_sum"] += t["risk_score"]
    out = [{"signals": g["signals"], "count": g["count"], "accounts": len(g["accounts"]),
            "total_amount": round(g["total_amount"], 2), "caught_by_rules": g["caught_by_rules"],
            "confirmed": g["confirmed"], "avg_risk": round(g["risk_sum"] / g["count"], 3),
            "novel": g["caught_by_rules"] == 0, "example_account": g["example_account"]} for g in groups.values()]
    out.sort(key=lambda p: (p["count"], p["avg_risk"]), reverse=True)
    return out[:limit]


def outliers(limit=15):
    """Transactions the Isolation Forest finds unusual that few known signals explain: candidates for NEW fraud patterns."""
    rows = fetch_all("SELECT * FROM transactions WHERE anomaly_score>=0.5 ORDER BY anomaly_score DESC, risk_score DESC LIMIT 300")
    out = []
    for t in rows:
        known = active_signals(json.loads(t["signals"] or "{}"))
        out.append({"txn_id": t["txn_id"], "account_id": t["account_id"], "ts": t["ts"], "amount": t["amount"],
                    "txn_type": t["txn_type"], "anomaly": t["anomaly_score"], "risk": t["risk_score"],
                    "known_signals": known, "novel": len(known) <= 1, "status": t["status"]})
    out.sort(key=lambda o: (not o["novel"], -o["anomaly"]))
    return out[:limit]
