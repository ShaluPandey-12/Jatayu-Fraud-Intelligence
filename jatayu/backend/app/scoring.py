"""Fuses 4 signals into one explainable risk score:
   trained ML models (Sparkov / IEEE-CIS / PaySim)  +  behavioral deviation  +  network risk  +  Isolation Forest outlier score
and turns investigator decisions into learning (weight updates, flagged mules, vector memory)."""
import json
import threading
import uuid
from datetime import datetime

from .anomaly import detector
from .config import (COUNTRY_COORDS, CRITICAL_THRESHOLD, RULE_AMOUNT_THRESHOLD, RULE_VELOCITY_THRESHOLD)
from .db import fetch_all, fetch_one, get_threshold, get_weights, run, run_many, set_setting
from .features import AccountState, anomaly_vector, behavior_features, behavior_score
from .graph import build_graph, network_features, network_score
from .models_loader import registry
from .rules import active_rules, evaluate as eval_rules

LOCK = threading.RLock()
WEIGHT_KEYS = ["model", "behavior", "network", "anomaly"]
OPEN_STATES = ("open", "escalated")
OUTGOING = ("TRANSFER", "CASH_OUT", "PAYMENT", "ONLINE_PURCHASE", "CARD_PURCHASE")

CORE_SIGNALS = [
    "international", "new_device", "velocity_burst", "impossible_travel", "balance_drain",
    "high_amount_vs_history", "dest_linked_to_flagged", "dest_flagged_account", "shared_device",
    "confirmed_fraud_device", "sender_linked_to_flagged", "new_payee",
]


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


def active_signals(sig):
    b, n = sig.get("behavior", {}), sig.get("network", {})
    out = []
    if b.get("amount_z", 0) >= 3:
        out.append("high_amount_vs_history")
    if b.get("txn_count_1h", 0) >= 2:
        out.append("velocity_burst")
    if b.get("new_device"):
        out.append("new_device")
    if b.get("is_international"):
        out.append("international")
    if b.get("geo_jump"):
        out.append("impossible_travel")
    if b.get("new_dest"):
        out.append("new_payee")
    if b.get("balance_drain", 0) >= 0.5:
        out.append("balance_drain")
    if b.get("unusual_hour"):
        out.append("unusual_hour")
    if n.get("dest_flagged"):
        out.append("dest_flagged_account")
    if n.get("dest_linked_to_flagged"):
        out.append("dest_linked_to_flagged")
    if n.get("device_linked_flagged") or n.get("ip_linked_flagged"):
        out.append("sender_linked_to_flagged")
    if n.get("device_shared_accounts", 0) >= 3:
        out.append("shared_device")
    if n.get("bad_device") or n.get("bad_ip"):
        out.append("confirmed_fraud_device")
    return out


def explain(sig, ml_detail, anomaly):
    b, n = sig.get("behavior", {}), sig.get("network", {})
    r = []
    if b.get("amount_z", 0) >= 3:
        r.append(f"Amount ₹{b['amount']:,.0f} is {b['amount_z']:.1f}σ above this customer's normal spend "
                 f"(avg ₹{b.get('hist_mean', 0):,.0f})")
    if b.get("txn_count_1h", 0) >= 2:
        r.append(f"Velocity burst: {b['txn_count_1h'] + 1} transactions within one hour")
    if b.get("new_device"):
        r.append("Transaction from a device this customer has not used before")
    if b.get("is_international"):
        r.append(f"International activity (origin: {b.get('country')})")
    if b.get("geo_jump"):
        r.append(f"Impossible travel: {b['geo_speed_kmh']:,.0f} km/h from the previous location")
    if b.get("new_dest"):
        r.append("First payment to this beneficiary")
    if b.get("balance_drain", 0) >= 0.5:
        r.append(f"Moves {b['balance_drain'] * 100:.0f}% of the account balance in one go")
    if b.get("unusual_hour"):
        r.append("Activity at an unusual hour for this customer")
    if n.get("dest_flagged"):
        r.append("Beneficiary account is already flagged as suspicious")
    if n.get("dest_linked_to_flagged"):
        r.append("Beneficiary shares a device/IP or payment link with a flagged account")
    if n.get("device_linked_flagged") or n.get("ip_linked_flagged"):
        r.append("Sending device/IP is shared with a flagged account")
    if n.get("device_shared_accounts", 0) >= 3:
        r.append(f"Device is shared by {n['device_shared_accounts']} different accounts")
    if n.get("bad_device") or n.get("bad_ip"):
        r.append("Device/IP matches previously confirmed fraud")
    for name, d in (ml_detail or {}).items():
        if d["probability"] >= d["threshold"]:
            r.append(f"{name.capitalize()} ML model flags this (fraud probability {d['probability'] * 100:.0f}% "
                     f"≥ its tuned threshold {d['threshold'] * 100:.0f}%)")
    if anomaly >= 0.5:
        r.append(f"Statistical outlier versus the bank's normal behaviour (Isolation Forest score {anomaly:.2f})")
    return r


def fuse(m, b, n, a, w):
    parts = {"model": w["model"] * m, "behavior": w["behavior"] * b, "network": w["network"] * n,
             "anomaly": w["anomaly"] * a}
    r = sum(parts.values())
    bonus = 0.10 if sum(1 for x in (m, b, n) if x >= 0.6) >= 2 else 0.0
    parts["consensus_bonus"] = bonus
    return round(min(r + bonus, 1.0), 4), {k: round(v, 4) for k, v in parts.items()}


def rule_flag(txn, f):
    return txn["amount"] >= RULE_AMOUNT_THRESHOLD or f["txn_count_1h"] + 1 >= RULE_VELOCITY_THRESHOLD


def _status_for(current, risk, thr):
    if current in ("confirmed", "dismissed", "escalated"):
        return current
    return "open" if risk >= thr else "none"


def _score_rows(rows, accts, G, weights, fit=False):
    """Score transactions given in time order. `fit=True` (re)trains the Isolation Forest on them."""
    states, items, comps = {}, [], []
    rules = active_rules()
    for t in rows:
        acct = accts.get(t["account_id"], {})
        st = states.setdefault(t["account_id"], AccountState())
        f = behavior_features(t, acct, st)
        nf = network_features(t, G)
        hit, boost = eval_rules(rules, t, f, nf)
        comps.append({"f": f, "nf": nf, "b": behavior_score(f), "n": network_score(nf), "rules": hit, "boost": boost})
        st.update(t)
        items.append((t, acct, f))
    ml = registry.predict_batch(items)
    vecs = [anomaly_vector(c["f"]) for c in comps]
    if fit:
        detector.fit(vecs)
    anom = detector.score(vecs)
    out = []
    for t, c, m, a in zip(rows, comps, ml, anom):
        a = float(a)
        risk, contrib = fuse(m["score"], c["b"], c["n"], a, weights)
        if c["boost"]:
            risk = round(min(risk + c["boost"], 1.0), 4)
            contrib["rules"] = c["boost"]
        sig = {"behavior": c["f"], "network": c["nf"], "fusion": {"weights": weights, "contributions": contrib},
               "rules": [{"id": r["rule_id"], "name": r["name"], "severity": r["severity"]} for r in c["rules"]]}
        out.append({"txn": t, "model_name": m["name"], "model_score": round(m["score"], 4),
                    "behavior_score": round(c["b"], 4), "network_score": round(c["n"], 4),
                    "anomaly_score": round(a, 4), "risk_score": risk, "rule_flag": int(rule_flag(t, c["f"])),
                    "signals": sig, "ml_detail": m["detail"],
                    "reasons": explain(sig, m["detail"], a) + [f"Rule triggered: {r['name']} ({r['severity'].lower()})" for r in c["rules"]]})
    return out


UPDATE_SQL = ("UPDATE transactions SET model_name=?, model_score=?, behavior_score=?, network_score=?, "
              "anomaly_score=?, risk_score=?, rule_flag=?, status=?, reasons=?, signals=?, ml_detail=? WHERE txn_id=?")


def _row_params(r, status):
    return (r["model_name"], r["model_score"], r["behavior_score"], r["network_score"], r["anomaly_score"],
            r["risk_score"], r["rule_flag"], status, json.dumps(r["reasons"]), json.dumps(r["signals"]),
            json.dumps(r["ml_detail"]), r["txn"]["txn_id"])


def score_all(notify_source=None):
    """Re-score every stored transaction in time order (each only sees its own past).
    Returns the ids that newly became open alerts. Investigator decisions are preserved."""
    with LOCK:
        G, weights, thr = build_graph(), get_weights(), get_threshold()
        accts = {a["account_id"]: a for a in fetch_all("SELECT * FROM accounts")}
        rows = fetch_all("SELECT * FROM transactions ORDER BY ts, txn_id")
        results = _score_rows(rows, accts, G, weights, fit=True)
        params, newly = [], []
        for r in results:
            t = r["txn"]
            status = _status_for(t["status"], r["risk_score"], thr)
            if status == "open" and t["status"] != "open":
                newly.append(t["txn_id"])
            params.append(_row_params(r, status))
        run_many(UPDATE_SQL, params)
        if notify_source:
            notify_new_alerts(newly, notify_source)
        return {"rows": len(rows), "newly_opened": newly}


def notify(level, title, body, account_id=None, txn_id=None):
    run("INSERT INTO notifications(ts,level,title,body,account_id,txn_id,read) VALUES(?,?,?,?,?,?,0)",
        (now_iso(), level, title, body[:600], account_id, txn_id))


def notify_new_alerts(txn_ids, source, cap=40):
    """One notification per account with new alerts, so the manager sees them in the dashboard."""
    if not txn_ids:
        return 0
    q = ",".join("?" * len(txn_ids))
    rows = fetch_all(f"SELECT * FROM transactions WHERE txn_id IN ({q})", tuple(txn_ids))
    by_acct = {}
    for t in rows:
        by_acct.setdefault(t["account_id"], []).append(t)
    ranked = sorted(by_acct.items(), key=lambda kv: max(x["risk_score"] for x in kv[1]), reverse=True)
    for acct, ts in ranked[:cap]:
        top = max(ts, key=lambda x: x["risk_score"])
        level = "critical" if top["risk_score"] >= CRITICAL_THRESHOLD else "high" if top["risk_score"] >= 0.60 else "medium"
        reasons = json.loads(top["reasons"] or "[]")
        total = sum(x["amount"] for x in ts)
        notify(level, f"{level.upper()} alert: {len(ts)} suspicious transaction(s) on {acct}",
               f"{source}. Total ₹{total:,.0f}. Risk {top['risk_score'] * 100:.0f}. "
               + (reasons[0] if reasons else ""), acct, top["txn_id"])
    if len(ranked) > cap:
        notify("medium", f"{len(ranked) - cap} more accounts alerted", f"{source}. Open the Alerts queue to review.")
    return len(ranked)


def score_live(p):
    """Score a brand-new transaction submitted through the API, store it, and return an explainable decision."""
    with LOCK:
        acct = fetch_one("SELECT * FROM accounts WHERE account_id=?", (p["account_id"],))
        if not acct:
            raise ValueError(f"Unknown account_id {p['account_id']}")
        ts = p.get("ts") or datetime.now().isoformat(timespec="seconds")
        country = p.get("country") or acct["home_country"]
        lat, lon = p.get("lat"), p.get("lon")
        if lat is None or lon is None:
            if country == acct["home_country"] and acct["home_lat"] is not None:
                lat, lon = acct["home_lat"], acct["home_lon"]
            else:
                lat, lon = COUNTRY_COORDS.get(country, (acct["home_lat"], acct["home_lon"]))
        old_bal = p.get("old_balance_org") or acct["balance"]
        is_debit = p["txn_type"] in ("TRANSFER", "CASH_OUT", "PAYMENT")
        new_bal = p.get("new_balance_org") if p.get("new_balance_org") is not None else (
            max(old_bal - p["amount"], 0) if is_debit else old_bal)
        txn = {
            "txn_id": "LIVE" + uuid.uuid4().hex[:8].upper(), "ts": ts, "account_id": p["account_id"],
            "dest_account_id": p.get("dest_account_id") or None, "amount": float(p["amount"]),
            "txn_type": p["txn_type"], "category": p.get("category"), "merchant": p.get("merchant"),
            "country": country, "lat": lat, "lon": lon, "device_id": p.get("device_id") or None,
            "device_type": p.get("device_type"), "ip": p.get("ip") or None, "old_balance_org": old_bal,
            "new_balance_org": new_bal, "old_balance_dest": 0,
            "new_balance_dest": p["amount"] if p.get("dest_account_id") else 0,
            "is_fraud_label": 0, "status": "none", "batch_id": "live",
        }
        cols = list(txn.keys())
        run(f"INSERT INTO transactions({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
            tuple(txn[c] for c in cols))
        G, weights, thr = build_graph(), get_weights(), get_threshold()
        history = fetch_all("SELECT * FROM transactions WHERE account_id=? AND ts<? ORDER BY ts", (p["account_id"], ts))
        # replay the account's past through the same engine, then score the new transaction last
        res = _score_rows(history + [txn], {p["account_id"]: acct}, G, weights, fit=False)[-1]
        risk = res["risk_score"]
        reasons = list(res["reasons"])
        hold = bool(acct.get("frozen")) and txn["txn_type"] in OUTGOING
        if hold:
            reasons.insert(0, "Outgoing transactions are ON HOLD for this account pending investigator review")
        status = _status_for("none", risk, thr)
        res["reasons"] = reasons
        run(UPDATE_SQL, _row_params(res, status))
        decision = "HOLD" if (hold or risk >= CRITICAL_THRESHOLD) else "REVIEW" if status == "open" else "ALLOW"
        if status == "open":
            notify_new_alerts([txn["txn_id"]], "Live transaction scored")
        return {"txn_id": txn["txn_id"], "status": status, "decision": decision, "model_name": res["model_name"],
                "model_score": res["model_score"], "behavior_score": res["behavior_score"],
                "network_score": res["network_score"], "anomaly_score": res["anomaly_score"],
                "risk_score": risk, "rule_flag": res["rule_flag"], "reasons": reasons,
                "contributions": res["signals"]["fusion"]["contributions"], "ml_detail": res["ml_detail"],
                "threshold": thr, "weights": weights}


def recombine_all():
    """The 'retrain from feedback' step: rebuild the graph (confirmed fraud now flags mules/devices) and re-fuse."""
    with LOCK:
        G, weights, thr = build_graph(), get_weights(), get_threshold()
        rows, newly, cleared = [], 0, 0
        for t in fetch_all("SELECT * FROM transactions"):
            sig = json.loads(t["signals"] or "{}")
            nf = network_features(t, G)
            n = network_score(nf)
            sig["network"] = nf
            risk, contrib = fuse(t["model_score"], t["behavior_score"], n, t["anomaly_score"], weights)
            boost = (sig.get("fusion", {}).get("contributions") or {}).get("rules", 0)
            if boost:
                risk = round(min(risk + boost, 1.0), 4)
                contrib["rules"] = boost
            sig["fusion"] = {"weights": weights, "contributions": contrib}
            status = _status_for(t["status"], risk, thr)
            newly += int(status == "open" and t["status"] != "open")
            cleared += int(t["status"] == "open" and status != "open")
            ml = json.loads(t["ml_detail"] or "{}")
            rows.append((t["model_name"], t["model_score"], t["behavior_score"], n, t["anomaly_score"], risk,
                         t["rule_flag"], status, json.dumps(explain(sig, ml, t["anomaly_score"]) + [
                             f"Rule triggered: {r['name']} ({r['severity'].lower()})" for r in sig.get("rules", [])]),
                         json.dumps(sig), json.dumps(ml), t["txn_id"]))
        run_many(UPDATE_SQL, rows)
        return {"newly_alerted": newly, "cleared": cleared, "weights": weights, "threshold": thr}


def apply_decision(account_id, verdict, notes="", actor="manager"):
    """Human-in-the-loop decision. confirmed = approve block, dismissed = false positive, escalated = needs senior review.
    Confirmed/dismissed also teach the system (weights, flagged mules, vector memory)."""
    with LOCK:
        rows = fetch_all("SELECT * FROM transactions WHERE account_id=? AND status IN ('open','escalated')", (account_id,))
        if not rows:
            raise ValueError("No open alerts for this account")
        now = now_iso()
        if verdict == "escalated":
            for t in rows:
                run("UPDATE transactions SET status='escalated' WHERE txn_id=?", (t["txn_id"],))
                run("INSERT INTO feedback(txn_id,account_id,verdict,notes,actor,ts) VALUES(?,?,?,?,?,?)",
                    (t["txn_id"], account_id, verdict, notes, actor, now))
            return {"closed": 0, "verdict": verdict, "weights": get_weights(), "flagged_accounts": [], "frozen": False}

        y = 1.0 if verdict == "confirmed" else 0.0
        w = dict(get_weights())
        grad = {k: 0.0 for k in WEIGHT_KEYS}
        for t in rows:
            s = dict(zip(WEIGHT_KEYS, [t["model_score"], t["behavior_score"], t["network_score"], t["anomaly_score"]]))
            err = y - sum(w[k] * s[k] for k in WEIGHT_KEYS)
            for k in WEIGHT_KEYS:
                grad[k] += err * s[k] / len(rows)
        for k in WEIGHT_KEYS:
            w[k] = min(max(w[k] + 0.15 * grad[k], 0.05), 0.60)
        tot = sum(w.values())
        w = {k: round(v / tot, 4) for k, v in w.items()}
        set_setting("weights", w)

        flagged = []
        for t in rows:
            run("UPDATE transactions SET status=? WHERE txn_id=?", (verdict, t["txn_id"]))
            run("INSERT INTO feedback(txn_id,account_id,verdict,notes,actor,ts) VALUES(?,?,?,?,?,?)",
                (t["txn_id"], account_id, verdict, notes, actor, now))
            if verdict == "confirmed" and t["dest_account_id"] and t["dest_account_id"] not in flagged:
                run("UPDATE accounts SET flagged=1 WHERE account_id=?", (t["dest_account_id"],))
                flagged.append(t["dest_account_id"])
        if verdict == "confirmed":
            run("UPDATE accounts SET frozen=1 WHERE account_id=?", (account_id,))
        lead = max(rows, key=lambda t: t["risk_score"])
        try:  # vector memory: so future investigations can recall how similar cases were resolved
            from . import rag
            rag.remember_case(account_id, verdict, json.loads(lead["reasons"] or "[]"), notes, lead["risk_score"])
        except Exception as e:  # noqa: BLE001
            print(f"[memory] could not store case memory: {e}")
        return {"closed": len(rows), "verdict": verdict, "weights": w, "flagged_accounts": flagged,
                "frozen": verdict == "confirmed"}
