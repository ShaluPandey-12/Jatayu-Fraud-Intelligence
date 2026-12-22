"""
Jatayu investigation agent, orchestrated with LangGraph.

    load_case ─┬─> ctx_baseline  (customer's normal behaviour)
               ├─> ctx_devices   (who else used these devices)
               ├─> ctx_network   (graph links, paths to flagged accounts)      } run in PARALLEL
               ├─> ctx_policies  (RAG over bank policies, ChromaDB)
               └─> ctx_memory    (similar past cases + investigator verdicts, ChromaDB)
                         └──────────────> synthesize (Claude, or rule-based fallback)
                                              └─> verify (schema + grounding guardrail) ──retry──> synthesize
                                                        └─> finalize  (report waits for human approval)

The LLM never touches the database: it only sees the context the tool nodes collected, and the verify node rejects
any report that cites identifiers which are not in that context.
"""
import json
import operator
import re
import statistics
import time
from collections import Counter
from datetime import datetime
from typing import Annotated, TypedDict

import networkx as nx
from langgraph.graph import END, START, StateGraph

from . import rag
from .config import ANTHROPIC_API_KEY, ANTHROPIC_MODEL
from .db import fetch_all, fetch_one, run
from .graph import build_graph

RISK_LEVELS = {"critical", "high", "medium", "low"}


# ====================================================================== data tools (no LLM)
def tool_get_customer_baseline(account_id):
    acct = fetch_one("SELECT account_id, customer_name, home_country, balance, flagged, frozen FROM accounts "
                     "WHERE account_id=?", (account_id,))
    if not acct:
        return {"error": "unknown account"}
    rows = fetch_all("SELECT * FROM transactions WHERE account_id=? AND status IN ('none','dismissed')", (account_id,))
    if not rows:
        return {"account": acct, "normal_txn_count": 0}
    amts = [r["amount"] for r in rows]
    hours = [int(r["ts"][11:13]) for r in rows]
    return {
        "account": acct, "normal_txn_count": len(rows),
        "avg_amount": round(statistics.mean(amts), 2), "median_amount": round(statistics.median(amts), 2),
        "max_amount": max(amts),
        "usual_devices": [d for d, _ in Counter(r["device_id"] for r in rows if r["device_id"]).most_common(3)],
        "usual_countries": sorted({r["country"] for r in rows if r["country"]}),
        "txn_types": dict(Counter(r["txn_type"] for r in rows)),
        "typical_hours": [min(hours), max(hours)],
        "usual_payees": [d for d, _ in Counter(r["dest_account_id"] for r in rows if r["dest_account_id"]).most_common(5)],
    }


def tool_get_recent_transactions(account_id, limit=15):
    return fetch_all("SELECT txn_id, ts, txn_type, amount, dest_account_id, country, device_id, ip, risk_score, status "
                     "FROM transactions WHERE account_id=? ORDER BY ts DESC LIMIT ?", (account_id, int(limit)))


def tool_get_device_history(device_id):
    rows = fetch_all("SELECT account_id, ts, country, amount FROM transactions WHERE device_id=? ORDER BY ts", (device_id,))
    if not rows:
        return {"device_id": device_id, "seen": False}
    accts = sorted({r["account_id"] for r in rows})
    flagged = [a["account_id"] for a in fetch_all(
        f"SELECT account_id FROM accounts WHERE flagged=1 AND account_id IN ({','.join('?' * len(accts))})", tuple(accts))]
    return {"device_id": device_id, "txn_count": len(rows), "first_seen": rows[0]["ts"], "last_seen": rows[-1]["ts"],
            "accounts_using_device": accts[:20], "n_accounts": len(accts), "flagged_accounts_using_device": flagged,
            "countries": sorted({r["country"] for r in rows if r["country"]})}


def tool_get_linked_accounts(account_id, G=None):
    G = G or build_graph()
    me = "acct:" + account_id
    if me not in G:
        return {"error": "unknown account"}
    out = {}
    for hub in G.neighbors(me):
        kind = G.nodes[hub]["kind"]
        if kind in ("device", "ip"):
            for other in G.neighbors(hub):
                if other != me and G.nodes[other]["kind"] == "account":
                    o = out.setdefault(G.nodes[other]["label"], {"flagged": G.nodes[other]["flagged"], "via": []})
                    o["via"].append(f"shared {kind} {G.nodes[hub]['label']}")
        elif kind == "account":
            o = out.setdefault(G.nodes[hub]["label"], {"flagged": G.nodes[hub]["flagged"], "via": []})
            o["via"].append("payment link")
    items = sorted(out.items(), key=lambda kv: (not kv[1]["flagged"], kv[0]))
    return {"account_id": account_id, "n_linked": len(items),
            "linked_accounts": [{"account_id": k, **v} for k, v in items[:20]]}


def tool_check_suspicious_connections(account_id, G=None):
    G = G or build_graph()
    me = "acct:" + account_id
    if me not in G:
        return {"error": "unknown account"}
    paths = nx.single_source_shortest_path(G, me, cutoff=4)
    hits = []
    for node, path in paths.items():
        if node != me and G.nodes[node]["kind"] == "account" and G.nodes[node]["flagged"]:
            hits.append({"flagged_account": G.nodes[node]["label"], "hops": len(path) - 1,
                         "path": " → ".join(G.nodes[p]["label"] for p in path)})
    hits.sort(key=lambda h: h["hops"])
    return {"account_id": account_id, "connections_to_flagged_accounts": hits[:8]}


# ====================================================================== LangGraph state + nodes
def _merge(a, b):
    return {**(a or {}), **(b or {})}


class AgentState(TypedDict, total=False):
    account_id: str
    alerts: list
    lead: dict
    ctx: Annotated[dict, _merge]
    trace: Annotated[list, operator.add]
    report: dict
    warnings: list
    ungrounded: list
    grounding: float
    attempts: int
    feedback: str
    llm_error: str
    used_llm: bool
    started: float


def _alerts_for(account_id):
    return fetch_all("SELECT * FROM transactions WHERE account_id=? AND status!='none' ORDER BY ts", (account_id,))


def _alert_view(t):
    return {"txn_id": t["txn_id"], "ts": t["ts"], "type": t["txn_type"], "amount": t["amount"],
            "dest": t["dest_account_id"], "country": t["country"], "device": t["device_id"], "ip": t["ip"],
            "risk": t["risk_score"], "model": t["model_score"], "behavior": t["behavior_score"],
            "network": t["network_score"], "anomaly": t["anomaly_score"],
            "reasons": json.loads(t["reasons"] or "[]")}


def n_load_case(s):
    alerts = _alerts_for(s["account_id"])
    if not alerts:
        raise ValueError("No alerts for this account")
    lead = max(alerts, key=lambda t: t["risk_score"])
    return {"alerts": alerts, "lead": lead, "trace": ["load_case"], "started": time.time()}


def n_ctx_baseline(s):
    return {"ctx": {"baseline": tool_get_customer_baseline(s["account_id"])}, "trace": ["tool:get_customer_baseline"]}


def n_ctx_devices(s):
    devs = list(dict.fromkeys(t["device_id"] for t in s["alerts"] if t["device_id"]))[:4]
    return {"ctx": {"devices": [tool_get_device_history(d) for d in devs]}, "trace": ["tool:get_device_history"]}


def n_ctx_network(s):
    G = build_graph()
    return {"ctx": {"linked": tool_get_linked_accounts(s["account_id"], G),
                    "connections": tool_check_suspicious_connections(s["account_id"], G)},
            "trace": ["tool:get_linked_accounts", "tool:check_suspicious_connections"]}


def n_ctx_policies(s):
    q = " ".join(s["lead"]["reasons"] and json.loads(s["lead"]["reasons"])[:6] or [s["lead"]["txn_type"]])
    return {"ctx": {"policies": rag.search_policies(q, 3)}, "trace": ["rag:search_policies"]}


def n_ctx_memory(s):
    reasons = json.loads(s["lead"]["reasons"] or "[]")
    return {"ctx": {"similar_cases": rag.similar_cases(reasons, 3, exclude_account=s["account_id"])},
            "trace": ["rag:similar_cases"]}


# ---------------------------------------------------------------------- synthesis
SYSTEM = """You are Jatayu, a fraud investigation agent embedded with a bank's fraud operations team.
You receive ONE case: alerts raised by a scoring engine plus context gathered by tools (customer baseline, device history,
account network, bank policy excerpts, similar past cases). Rules:
- Use ONLY the supplied context. Never invent account ids, devices, IP addresses, amounts, or policy names.
- Every evidence item must cite a concrete fact from the context (an id, amount, time, or measured deviation).
- You only RECOMMEND. A human manager approves any action.
Return ONLY one JSON object (no markdown) with keys:
risk_level ("critical"|"high"|"medium"|"low"), fraud_type (short), summary (2-3 plain sentences), evidence (array of strings),
timeline (array of {"time","event"}), recommended_action (string), confidence (0-1 number),
policy_references (array of policy titles taken from the context), customer_questions (array of 2-3 verification questions)."""


def _risk_level(r):
    return "critical" if r >= 0.80 else "high" if r >= 0.6 else "medium" if r >= 0.4 else "low"


def _classify(lead):
    sig = json.loads(lead["signals"] or "{}")
    b, n = sig.get("behavior", {}), sig.get("network", {})
    if n.get("dest_flagged") or n.get("dest_linked_to_flagged") or n.get("bad_device") or n.get("bad_ip"):
        return "Account takeover with transfers to a mule network"
    if b.get("geo_jump"):
        return "Impossible travel / possible card cloning"
    if b.get("txn_count_1h", 0) >= 2 and b.get("new_device"):
        return "Card-not-present burst from a new device"
    if b.get("amount_z", 0) >= 3:
        return "Anomalous high-value activity"
    if lead["anomaly_score"] >= 0.5:
        return "Unusual behaviour flagged by anomaly detection (new pattern candidate)"
    return "Behavioral anomaly"


QUESTIONS = {
    "Account takeover": ["Did you make these transfers just now?", "Do you recognise the new device or the beneficiary?",
                         "Have you shared any OTP, PIN or link with anyone today?"],
    "Impossible": ["Are you travelling abroad right now?", "Is your card with you at this moment?"],
    "Card-not-present": ["Did you make these online purchases?", "Did you recently shop on an unfamiliar website?"],
}


def rule_report(ctx, alerts, lead):
    base = ctx.get("baseline", {})
    conns = ctx.get("connections", {}).get("connections_to_flagged_accounts", [])
    total = sum(t["amount"] for t in alerts)
    ftype = _classify(lead)
    r = lead["risk_score"]
    evidence = json.loads(lead["reasons"] or "[]")
    for c in conns[:3]:
        evidence.append(f"Linked to flagged account {c['flagged_account']} in {c['hops']} hop(s): {c['path']}")
    for d in ctx.get("devices", [])[:2]:
        if d.get("n_accounts", 0) >= 2:
            evidence.append(f"Device {d['device_id']} was used by {d['n_accounts']} different accounts")
    avg = base.get("avg_amount")
    summary = (f"{len(alerts)} alert(s) on {lead['account_id']} totalling ₹{total:,.0f}. "
               + (f"The customer normally averages ₹{avg:,.0f} per transaction. " if avg else "")
               + f"The pattern resembles: {ftype.lower()}.")
    level = _risk_level(r)
    action = ("Put outgoing transfers on hold, contact the customer on the registered number, and review the linked accounts."
              if level in ("critical", "high") else "Verify the activity with the customer before taking any action.")
    questions = next((q for k, q in QUESTIONS.items() if ftype.startswith(k)), ["Can you confirm these transactions?"])
    return {"risk_level": level, "fraud_type": ftype, "summary": summary, "evidence": evidence,
            "timeline": [{"time": t["ts"], "event": f"{t['txn_type']} ₹{t['amount']:,.0f} → "
                          f"{t['dest_account_id'] or t['merchant'] or 'n/a'} ({t['country']}), risk {t['risk_score']:.2f}"}
                         for t in alerts[:12]],
            "recommended_action": action, "confidence": round(min(0.5 + r / 2, 0.95), 2),
            "policy_references": list(dict.fromkeys(p["title"] for p in ctx.get("policies", [])))[:3],
            "customer_questions": questions}


def _compact_ctx(s):
    c = s.get("ctx", {})
    return {
        "alerts": [_alert_view(t) for t in s["alerts"][:12]],
        "customer_baseline": c.get("baseline"),
        "devices": c.get("devices"),
        "network": {"linked": (c.get("linked") or {}).get("linked_accounts", [])[:12],
                    "paths_to_flagged": (c.get("connections") or {}).get("connections_to_flagged_accounts", [])},
        "policy_excerpts": [{"title": p["title"], "section": p["section"], "text": p["text"][:600]}
                            for p in c.get("policies", [])],
        "similar_past_cases": [{"account": x["account_id"], "verdict": x["verdict"], "notes": x["notes"], "text": x["text"][:300]}
                               for x in c.get("similar_cases", [])],
    }


def _call_claude(system, user, max_tokens=1800):
    from anthropic import Anthropic
    client = Anthropic(api_key=ANTHROPIC_API_KEY, timeout=60)
    resp = client.messages.create(model=ANTHROPIC_MODEL, max_tokens=max_tokens, system=system,
                                  messages=[{"role": "user", "content": user}])
    return "".join(b.text for b in resp.content if b.type == "text")


def _extract_json(text):
    a, b = text.find("{"), text.rfind("}")
    if a == -1 or b == -1:
        raise ValueError("model did not return JSON")
    return json.loads(text[a:b + 1])


def n_synthesize(s):
    attempts = s.get("attempts", 0) + 1
    out = {"attempts": attempts, "trace": [f"synthesize#{attempts}"]}
    if ANTHROPIC_API_KEY and not s.get("llm_error"):
        prompt = "CASE CONTEXT (JSON):\n" + json.dumps(_compact_ctx(s), default=str)
        if s.get("feedback"):
            prompt += f"\n\nYour previous answer was rejected: {s['feedback']}\nFix this and return the JSON again."
        try:
            out["report"] = _extract_json(_call_claude(SYSTEM, prompt))
            out["used_llm"] = True
            return out
        except Exception as e:  # noqa: BLE001
            out["llm_error"] = str(e)[:200]
    out["report"] = rule_report(s.get("ctx", {}), s["alerts"], s["lead"])
    out["used_llm"] = False
    return out


# ---------------------------------------------------------------------- guardrail
_ID_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9_\-]*\d[A-Za-z0-9_\-]*\b|\b\d{1,3}(?:\.\d{1,3}){3}\b")


def _identifiers(text):
    return {m.lower() for m in _ID_RE.findall(text) if len(m) >= 5 or "." in m}


def validate_report(r):
    problems = []
    for k in ("risk_level", "fraud_type", "summary", "evidence", "recommended_action", "confidence"):
        if k not in r or r[k] in (None, "", []):
            problems.append(f"missing '{k}'")
    if r.get("risk_level") not in RISK_LEVELS:
        problems.append("risk_level must be critical|high|medium|low")
    if not isinstance(r.get("evidence", []), list):
        problems.append("evidence must be a list")
    try:
        if not 0 <= float(r.get("confidence", -1)) <= 1:
            problems.append("confidence must be between 0 and 1")
    except (TypeError, ValueError):
        problems.append("confidence must be a number")
    return problems


def n_verify(s):
    r = s["report"]
    problems = validate_report(r)
    known = _identifiers(json.dumps(_compact_ctx(s), default=str, ensure_ascii=False))
    known |= _identifiers(" ".join(t["account_id"] for t in s["alerts"]))
    text = json.dumps({k: r.get(k) for k in ("summary", "evidence", "timeline", "recommended_action")}, default=str, ensure_ascii=False)
    cited = _identifiers(text)
    bad = sorted(c for c in cited if c not in known)
    grounding = 1.0 if not cited else round(1 - len(bad) / len(cited), 3)
    if bad:
        problems.append("these identifiers are not in the supplied context: " + ", ".join(bad[:8]))
    return {"warnings": problems, "ungrounded": bad, "grounding": grounding,
            "feedback": "; ".join(problems), "trace": ["verify"]}


def route_after_verify(s):
    return "retry" if (s["warnings"] and s.get("used_llm") and s.get("attempts", 0) < 2) else "done"


def build_findings(ctx, alerts, lead):
    """Deterministic, data-grounded sections for the investigation page (never written by the LLM)."""
    sig = json.loads(lead["signals"] or "{}")
    b, n = sig.get("behavior", {}), sig.get("network", {})
    base = (ctx or {}).get("baseline") or {}
    beh, dev, geo, net = [], [], [], []
    if b.get("hist_n", 0) >= 3:
        beh.append(f"Amount \u20b9{lead['amount']:,.0f} is {b.get('amount_z', 0):.1f} standard deviations from this customer's average of \u20b9{b.get('hist_mean', 0):,.0f} (based on {b['hist_n']} earlier transactions).")
    else:
        beh.append("Too little earlier history to measure a spending deviation.")
    if b.get("txn_count_1h", 0) >= 2:
        beh.append(f"{b['txn_count_1h'] + 1} transactions within an hour (velocity burst).")
    if b.get("balance_drain", 0) >= 0.5:
        beh.append(f"Moved {b['balance_drain'] * 100:.0f}% of the account balance in one transaction.")
    if b.get("new_dest"):
        beh.append("First payment to this beneficiary.")
    if b.get("unusual_hour"):
        beh.append(f"Activity at {b.get('hour', 0):02d}:00, an unusual hour for this customer.")
    if base.get("typical_hours"):
        beh.append(f"Normal activity for this customer is between {base['typical_hours'][0]:02d}:00 and {base['typical_hours'][1]:02d}:00.")
    if lead.get("device_id"):
        if b.get("new_device"):
            dev.append(f"Device {lead['device_id']} has not been used by this customer before.")
        if n.get("device_shared_accounts", 0) >= 2:
            dev.append(f"Device {lead['device_id']} is used by {n['device_shared_accounts']} different accounts.")
        if n.get("bad_device"):
            dev.append("This device was used in a previously confirmed fraud case.")
        for d in (ctx or {}).get("devices", []):
            if d.get("flagged_accounts_using_device"):
                dev.append(f"Device {d['device_id']} is also used by flagged account(s): {', '.join(d['flagged_accounts_using_device'][:4])}.")
    if not dev:
        dev.append("No device concerns found." if lead.get("device_id") else "No device information in this data.")
    home = (base.get("account") or {}).get("home_country")
    if b.get("is_international"):
        geo.append(f"Transaction country {b.get('country')} differs from home country {home or 'IN'}.")
    if b.get("geo_jump"):
        geo.append(f"Implied travel speed of {b.get('geo_speed_kmh', 0):,.0f} km/h since the previous location (impossible travel).")
    if not geo:
        geo.append("Location is consistent with the customer's usual countries.")
    link = (ctx or {}).get("linked") or {}
    for x in (link.get("linked_accounts") or [])[:5]:
        net.append(f"Linked to {x['account_id']}{' (flagged)' if x.get('flagged') else ''} via {', '.join(x['via'][:2])}.")
    for h in ((ctx or {}).get("connections") or {}).get("connections_to_flagged_accounts", [])[:3]:
        net.append(f"{h['hops']} hop(s) to flagged account {h['flagged_account']}: {h['path']}.")
    if not net:
        net.append("No suspicious account relationships found.")
    limits = ["Scores come from models trained on public benchmark datasets and may not match this bank's real customers.",
              "Network features use the relationship graph as known today, not as it was at transaction time."]
    if b.get("hist_n", 0) < 5:
        limits.append("The customer has little transaction history, so behavioural deviation is a weak signal.")
    if not lead.get("device_id"):
        limits.append("No device identifier in the source data.")
    return {"behavioral": beh, "device": dev, "geographic": geo, "network": net, "limitations": limits}


def n_finalize(s):
    r = dict(s["report"])
    s_used = bool(s.get("used_llm"))
    warnings = list(s.get("warnings", []))
    if s_used and warnings:
        # the LLM report still failed the guardrail after a retry: never show unverified output,
        # fall back to the deterministic report built straight from the tool results
        r = rule_report(s.get("ctx", {}), s["alerts"], s["lead"])
        warnings = ["Claude report rejected by the verification guardrail (" + "; ".join(warnings)[:200] + "); "
                    "showing the rule-based report built directly from the data"]
        s_used = False
    r.setdefault("policy_references", [])
    r.setdefault("customer_questions", [])
    r["risk_level"] = r.get("risk_level") if r.get("risk_level") in RISK_LEVELS else _risk_level(s["lead"]["risk_score"])
    c = s.get("ctx", {})
    r.update({
        "account_id": s["account_id"],
        "source": f"Claude ({ANTHROPIC_MODEL}) via LangGraph" if s_used else (
            "rule-based fallback via LangGraph" + (" (Claude error: " + s["llm_error"] + ")" if s.get("llm_error")
                                                     else " (set ANTHROPIC_API_KEY for the Claude agent)")),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "grounding_score": s.get("grounding", 1.0), "ungrounded_ids": s.get("ungrounded", []),
        "warnings": warnings, "attempts": s.get("attempts", 1),
        "policy_citations": [{"title": p["title"], "section": p["section"], "source": p["source"], "score": p["score"]}
                             for p in c.get("policies", [])],
        "similar_cases": [{"account_id": x["account_id"], "verdict": x["verdict"], "notes": x["notes"], "score": x["score"]}
                          for x in c.get("similar_cases", [])],
        "graph_trace": s.get("trace", []) + ["finalize"],
        "latency_ms": int((time.time() - s.get("started", time.time())) * 1000),
        "human_approval_required": True,
        "findings": build_findings(c, s["alerts"], s["lead"]),
    })
    run("UPDATE transactions SET agent_report=? WHERE txn_id=?", (json.dumps(r, default=str), s["lead"]["txn_id"]))
    return {"report": r, "trace": ["finalize"]}


def build_agent_graph():
    b = StateGraph(AgentState)
    for name, fn in [("load_case", n_load_case), ("ctx_baseline", n_ctx_baseline), ("ctx_devices", n_ctx_devices),
                     ("ctx_network", n_ctx_network), ("ctx_policies", n_ctx_policies), ("ctx_memory", n_ctx_memory),
                     ("synthesize", n_synthesize), ("verify", n_verify), ("finalize", n_finalize)]:
        b.add_node(name, fn)
    b.add_edge(START, "load_case")
    ctx_nodes = ["ctx_baseline", "ctx_devices", "ctx_network", "ctx_policies", "ctx_memory"]
    for n in ctx_nodes:
        b.add_edge("load_case", n)
    b.add_edge(ctx_nodes, "synthesize")
    b.add_edge("synthesize", "verify")
    b.add_conditional_edges("verify", route_after_verify, {"retry": "synthesize", "done": "finalize"})
    b.add_edge("finalize", END)
    return b.compile()


_GRAPH = None


def investigate(account_id):
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build_agent_graph()
    out = _GRAPH.invoke({"account_id": account_id, "attempts": 0, "ctx": {}, "trace": []})
    return out["report"]


# ====================================================================== grounded chatbot
def _case_context(account_id, question):
    alerts = _alerts_for(account_id)
    G = build_graph()
    lead = max(alerts, key=lambda t: t["risk_score"]) if alerts else None
    reasons = json.loads(lead["reasons"] or "[]") if lead else []
    return {
        "account": fetch_one("SELECT account_id, customer_name, balance, flagged, frozen FROM accounts WHERE account_id=?",
                             (account_id,)),
        "alerts": alerts, "lead": lead, "reasons": reasons,
        "baseline": tool_get_customer_baseline(account_id),
        "linked": tool_get_linked_accounts(account_id, G),
        "connections": tool_check_suspicious_connections(account_id, G),
        "policies": rag.search_policies(question + " " + " ".join(reasons[:3]), 3),
        "similar_cases": rag.similar_cases(reasons, 3, exclude_account=account_id),
    }


CHAT_SYSTEM = """You are Jatayu's investigation copilot for bank fraud investigators.
Answer ONLY from the CONTEXT JSON. Cite transaction ids, account ids, amounts and policy titles you rely on.
If the context does not contain the answer, say so plainly. Be concise (under 180 words), use short bullet points when listing."""


def _template_answer(q, c):
    ql = q.lower()
    lead, acct = c["lead"], c["account"] or {}
    name = acct.get("customer_name") or acct.get("account_id")
    if lead is None:
        return "This account has no active alerts, so there is nothing flagged to explain.", []
    sources = [f"Transaction {lead['txn_id']}"]
    if re.search(r"policy|sop|playbook|guideline|procedure|rule", ql):
        pol = c["policies"][:2]
        if not pol:
            return "I could not find a matching policy excerpt.", []
        return ("Relevant policy guidance:\n" + "\n".join(f"- **{p['title']} / {p['section']}**: {p['text'][:260]}…" for p in pol),
                [f"Policy: {p['title']} / {p['section']}" for p in pol])
    if re.search(r"similar|past|previous|before|history of", ql):
        sc = c["similar_cases"]
        if not sc:
            return "No similar past cases are stored yet. They appear here after investigators confirm or dismiss cases.", []
        return ("Similar past cases:\n" + "\n".join(f"- {x['account_id']}: **{x['verdict']}** (match {x['score']:.2f}). {x['notes'] or ''}" for x in sc),
                [f"Case memory: {x['account_id']}" for x in sc])
    if re.search(r"connect|link|network|ring|related|shared|device|\bip\b|mule|beneficiar", ql):
        lk = c["linked"].get("linked_accounts", [])
        cn = c["connections"].get("connections_to_flagged_accounts", [])
        lines = [f"**{name}** is linked to {c['linked'].get('n_linked', 0)} account(s)."]
        for x in lk[:6]:
            lines.append(f"- {x['account_id']}{' (FLAGGED)' if x['flagged'] else ''} via {', '.join(x['via'][:2])}")
        for x in cn[:3]:
            lines.append(f"- Path to flagged account {x['flagged_account']} ({x['hops']} hops): {x['path']}")
        return "\n".join(lines), [f"Account graph for {acct.get('account_id')}"]
    if re.search(r"action|recommend|next|should|block|freeze|hold|do about|handle", ql):
        rep = rule_report(c, c["alerts"], lead)
        pol = c["policies"][:1]
        txt = f"**Recommended action:** {rep['recommended_action']}"
        if pol:
            txt += f"\n\nPolicy basis: **{pol[0]['title']} / {pol[0]['section']}**: {pol[0]['text'][:220]}…"
        txt += "\n\nThe final decision is yours: approve the block, dismiss, or escalate."
        return txt, [f"Transaction {lead['txn_id']}"] + [f"Policy: {p['title']}" for p in pol]
    if re.search(r"normal|usual|typical|baseline|average|habit", ql):
        b = c["baseline"]
        return (f"**{name}'s normal behaviour** (from {b.get('normal_txn_count', 0)} regular transactions): average ₹{b.get('avg_amount', 0):,.0f}, "
                f"max ₹{b.get('max_amount', 0):,.0f}, usual countries {', '.join(b.get('usual_countries', [])) or 'n/a'}, "
                f"usual devices {', '.join(b.get('usual_devices', [])) or 'n/a'}."), [f"Baseline for {acct.get('account_id')}"]
    contrib = json.loads(lead["signals"] or "{}").get("fusion", {}).get("contributions", {})
    bullets = "\n".join(f"- {r}" for r in c["reasons"][:7])
    parts = ", ".join(f"{k} {v * 100:.0f}" for k, v in contrib.items() if v) or "n/a"
    return (f"**{name} ({acct.get('account_id')}) was flagged with risk {lead['risk_score'] * 100:.0f}/100** "
            f"(transaction {lead['txn_id']}, ₹{lead['amount']:,.0f}):\n{bullets}\n\n"
            f"Score made up of: {parts}. Try asking about the network, similar past cases, normal behaviour, or what to do next."), sources


def _portfolio_chat(q):
    from .insights import compute_stats, emerging_patterns, list_cases
    ql = q.lower()
    cases = list_cases("open")
    if re.search(r"pattern|novel|unknown|emerging|new fraud", ql):
        ps = emerging_patterns(3)
        return ("Top emerging patterns:\n" + "\n".join(
            f"- {', '.join(p['signals'][:4])} ({p['count']} txns, {p['accounts']} customers{', NEW' if p['novel'] else ''})" for p in ps)
                if ps else "No patterns yet."), ["Emerging patterns"]
    if re.search(r"top|worst|priorit|first|urgent|highest", ql):
        return ("Highest-priority open cases:\n" + "\n".join(
            f"- {c['customer_name']} ({c['account_id']}): risk {c['max_risk'] * 100:.0f}, {c['alert_count']} alerts, ₹{c['total_amount']:,.0f}"
            for c in cases[:5]) if cases else "No open cases."), ["Case queue"]
    s = compute_stats()
    crit = sum(1 for c in cases if c["max_risk"] >= 0.80)
    return (f"There are **{len(cases)} open cases** ({crit} critical) from {s['total_txns']:,} monitored transactions. "
            f"The AI engine raised {s['system']['alerts']} alerts versus {s['rules']['alerts']} from static rules. "
            "Ask about the top cases, emerging patterns, or open a case to ask why it was flagged."), ["Portfolio statistics"]


def chat(account_id, question, history=None):
    if not account_id:
        ans = _portfolio_chat(question)
        return {"answer": ans[0], "sources": ans[1], "source": "grounded templates over live data"}
    c = _case_context(account_id, question)
    if ANTHROPIC_API_KEY:
        try:
            ctx = {"account": c["account"], "alerts": [_alert_view(t) for t in c["alerts"][:10]],
                   "baseline": c["baseline"], "linked": c["linked"], "paths_to_flagged": c["connections"],
                   "policies": [{"title": p["title"], "section": p["section"], "text": p["text"][:500]} for p in c["policies"]],
                   "similar_cases": c["similar_cases"]}
            hist = "\n".join(f"{m['role']}: {m['content']}" for m in (history or [])[-4:])
            ans = _call_claude(CHAT_SYSTEM, f"CONTEXT:\n{json.dumps(ctx, default=str)}\n\nRECENT CHAT:\n{hist}\n\nQUESTION: {question}", 700)
            return {"answer": ans.strip(), "source": f"Claude ({ANTHROPIC_MODEL})",
                    "sources": [f"Transaction {t['txn_id']}" for t in c["alerts"][:3]] + [f"Policy: {p['title']}" for p in c["policies"][:2]]}
        except Exception as e:  # noqa: BLE001
            note = f"(Claude unavailable: {str(e)[:80]}. Showing a grounded answer from the data.)\n\n"
            ans = _template_answer(question, c)
            return {"answer": note + ans[0], "sources": ans[1], "source": "grounded templates over live data"}
    ans = _template_answer(question, c)
    return {"answer": ans[0], "sources": ans[1], "source": "grounded templates over live data (add ANTHROPIC_API_KEY for free-form Claude answers)"}
