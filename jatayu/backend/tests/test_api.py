import io
import time

from conftest import login


# ---------------------------------------------------------------- security
def test_requires_auth(client):
    for path in ("/api/stats", "/api/cases", "/api/notifications", "/api/audit"):
        assert client.get(path).status_code == 401


def test_unknown_phone_rejected(client):
    assert client.post("/api/auth/request-otp", json={"phone": "9111111111"}).status_code == 403


def test_wrong_otp_and_lockout(client):
    time.sleep(0.1)
    r = client.post("/api/auth/request-otp", json={"phone": "9000000003"})
    assert r.status_code == 200
    for _ in range(5):
        assert client.post("/api/auth/verify-otp", json={"phone": "9000000003", "otp": "000000"}).status_code in (400, 429)
    # even the right code is refused after too many attempts
    assert client.post("/api/auth/verify-otp", json={"phone": "9000000003", "otp": r.json()["demo_otp"]}).status_code == 429


def test_employee_cannot_see_manager_pages(client, emp):
    for path in ("/api/stats", "/api/cases", "/api/audit", "/api/notifications", "/api/users"):
        assert client.get(path, headers=emp).status_code == 403


def test_idle_timeout_and_logout(client):
    from app.db import run
    h = login(client, "9000000002")
    assert client.get("/api/auth/me", headers=h).status_code == 200
    run("UPDATE sessions SET last_seen=last_seen-100000 WHERE phone='9000000002'")
    r = client.get("/api/auth/me", headers=h)
    assert r.status_code == 401 and "inactivity" in r.json()["detail"]
    h2 = login(client, "9000000002") if False else None  # noqa
    # explicit logout revokes the session
    time.sleep(0.1)


def test_logout_revokes(client):
    from app.db import run
    run("DELETE FROM otps")
    h = login(client, "9000000002")
    assert client.post("/api/auth/logout", headers=h).status_code == 200
    assert client.get("/api/auth/me", headers=h).status_code == 401


# ---------------------------------------------------------------- models
def test_models_loaded_from_notebook_format(client, mgr):
    s = client.get("/api/system", headers=mgr).json()
    for name in ("sparkov", "ieee", "paysim"):
        assert s["models"][name].startswith("loaded"), s["models"]
    assert not s["model_errors"], s["model_errors"]
    assert s["vector_store"]["backend"] == "chromadb"
    assert s["anomaly_detector"] == "ready"


def test_ml_models_actually_score(client, mgr):
    from app.db import fetch_all
    names = {r["model_name"] for r in fetch_all("SELECT DISTINCT model_name FROM transactions")}
    assert "paysim" in names and "sparkov" in names and any("ieee" in n for n in names), names
    assert "heuristic" not in names


# ---------------------------------------------------------------- dashboard + detection quality
def test_ai_beats_static_rules(client, mgr):
    s = client.get("/api/stats", headers=mgr).json()
    assert s["system"]["recall"] > s["rules"]["recall"] * 5
    assert s["system"]["precision"] >= 0.7
    assert s["open_cases"] >= 5


def test_cases_and_detail_with_explainability(client, mgr):
    cases = client.get("/api/cases", headers=mgr).json()
    assert cases and cases[0]["priority"] >= cases[-1]["priority"]
    d = client.get(f"/api/cases/{cases[0]['account_id']}", headers=mgr).json()
    assert d["alerts"] and d["lead"]["reasons"]
    assert set(d["lead"]["signals"]["fusion"]["contributions"]) >= {"model", "behavior", "network", "anomaly"}
    assert d["ml_explain"] and d["ml_explain"]["features"], d["ml_explain"]


def test_graph_and_patterns(client, mgr):
    acct = client.get("/api/cases", headers=mgr).json()[0]["account_id"]
    g = client.get(f"/api/graph/{acct}", headers=mgr).json()
    assert g["nodes"] and g["links"]
    p = client.get("/api/patterns", headers=mgr).json()
    assert p["patterns"], "no emerging patterns"
    assert any(x["novel"] for x in p["patterns"]), "expected a pattern missed by all static rules"
    assert isinstance(p["outliers"], list)


# ---------------------------------------------------------------- LangGraph agent + chatbot
def test_agent_report_langgraph(client, mgr):
    acct = client.get("/api/cases", headers=mgr).json()[0]["account_id"]
    r = client.post(f"/api/cases/{acct}/investigate", headers=mgr)
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["risk_level"] in ("critical", "high", "medium", "low")
    assert rep["human_approval_required"] is True
    assert rep["evidence"] and rep["timeline"]
    assert rep["policy_citations"], "RAG returned no policy citations"
    assert rep["grounding_score"] == 1.0 and not rep["ungrounded_ids"]
    for step in ("load_case", "tool:get_customer_baseline", "tool:get_linked_accounts", "rag:search_policies",
                 "rag:similar_cases", "synthesize", "verify", "finalize"):
        assert step in " ".join(rep["graph_trace"]), rep["graph_trace"]


def test_guardrail_catches_invented_identifiers(client, mgr):
    from app import agent
    acct = client.get("/api/cases", headers=mgr).json()[0]["account_id"]
    s = {"account_id": acct, "alerts": agent._alerts_for(acct), "ctx": {}}
    s["lead"] = s["alerts"][0]
    s["report"] = {"risk_level": "high", "fraud_type": "x", "summary": "Money went to ACC99999999 via device FAKE-DEV-4242",
                   "evidence": ["seen on 203.0.113.77"], "recommended_action": "hold", "confidence": 0.9, "timeline": []}
    out = agent.n_verify(s)
    assert out["grounding"] < 1 and "acc99999999" in out["ungrounded"]
    assert agent.route_after_verify({**s, **out, "used_llm": True, "attempts": 1}) == "retry"
    assert agent.route_after_verify({**s, **out, "used_llm": True, "attempts": 2}) == "done"


def test_chat_is_grounded(client, mgr):
    acct = client.get("/api/cases", headers=mgr).json()[0]["account_id"]
    a = client.post("/api/chat", headers=mgr, json={"account_id": acct, "question": "Why was this flagged?"}).json()
    assert acct in a["answer"] and "flagged" in a["answer"].lower() and a["sources"]
    n = client.post("/api/chat", headers=mgr, json={"account_id": acct, "question": "who is connected to this account?"}).json()
    assert "linked" in n["answer"].lower()
    p = client.post("/api/chat", headers=mgr, json={"account_id": acct, "question": "what does the policy say about escalation?"}).json()
    assert "Policy" in " ".join(p["sources"]) or "policy" in p["answer"].lower()
    top = client.post("/api/chat", headers=mgr, json={"question": "what are the top priority cases?"}).json()
    assert "risk" in top["answer"].lower()


# ---------------------------------------------------------------- upload -> alerts -> manager notification
def _wait_batch(client, h, batch_id):
    for _ in range(100):
        b = client.get(f"/api/uploads/{batch_id}", headers=h).json()
        if b["status"] != "processing":
            return b
        time.sleep(0.2)
    raise AssertionError("upload did not finish")


def test_employee_upload_creates_manager_alerts(client, mgr):
    h = login(client, "9000000003") if False else None  # noqa
    from app.db import run
    run("DELETE FROM otps")
    emp = login(client, "9000000002")
    before = client.get("/api/notifications", headers=mgr).json()["unread"]
    sample = client.get("/api/upload/sample", headers=emp)
    assert sample.status_code == 200
    r = client.post("/api/upload", headers=emp, files={"file": ("sample.csv", io.BytesIO(sample.content), "text/csv")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rows_ok"] > 200 and body["mapping"]["account_id"] == "account_id"
    b = _wait_batch(client, emp, body["batch_id"])
    assert b["status"] == "done", b
    assert b["new_alerts"] is None and b["accounts_alerted"] is None  # employees get a receipt, not risk information
    assert "top_accounts" not in b["summary"] and "diagnostics" not in b["summary"]
    mb = client.get(f"/api/uploads/{body['batch_id']}", headers=mgr).json()
    assert mb["new_alerts"] >= 6 and mb["accounts_alerted"] >= 3 and mb["summary"]["source_type"] == "CUSTOM_SYNTHETIC"
    after = client.get("/api/notifications", headers=mgr).json()
    assert after["unread"] > before
    assert any(n["level"] in ("critical", "high") for n in after["items"])
    assert client.get("/api/uploads", headers=mgr).json()[0]["uploader_name"]
    assert any(a["action"] == "upload" for a in client.get("/api/audit", headers=mgr).json())


def test_upload_validation(client):
    emp = login(client, "9000000002") if False else None  # noqa
    from app.db import run
    run("DELETE FROM otps")
    emp = login(client, "9000000002")
    bad = client.post("/api/upload", headers=emp, files={"file": ("x.csv", io.BytesIO(b"foo,bar\n1,2\n"), "text/csv")})
    assert bad.status_code == 400 and "account_id" in bad.json()["detail"]
    notcsv = client.post("/api/upload", headers=emp, files={"file": ("x.pdf", io.BytesIO(b"x"), "application/pdf")})
    assert notcsv.status_code == 400


def test_paysim_and_sparkov_raw_formats_upload(client, mgr):
    from app.db import run
    run("DELETE FROM otps")
    emp = login(client, "9000000002")
    paysim = ("step,type,amount,nameOrig,oldbalanceOrg,newbalanceOrig,nameDest,oldbalanceDest,newbalanceDest,isFraud,isFlaggedFraud\n"
              + "\n".join(f"{i % 20 + 1},{'TRANSFER' if i % 2 else 'PAYMENT'},{100 + i},C{9000 + i % 30},50000,{49000 - i},M{i % 7},0,0,0,0" for i in range(80)))
    r = client.post("/api/upload", headers=emp, files={"file": ("paysim.csv", io.BytesIO(paysim.encode()), "text/csv")})
    assert r.status_code == 200, r.text
    assert r.json()["mapping"]["account_id"] == "nameOrig" and any("step" in w for w in r.json()["warnings"])
    assert _wait_batch(client, emp, r.json()["batch_id"])["status"] == "done"
    sp = ("trans_date_trans_time,cc_num,merchant,category,amt,first,last,gender,lat,long,city_pop,job,dob,merch_lat,merch_long,is_fraud\n"
          + "\n".join(f"2026-12-{(i % 20) + 1:02d} 1{i % 10}:15:00,40000{i % 9},fraud_Kirlin,shopping_net,{20 + i},Ann,Lee,F,36.0,-81.1,3495,Engineer,1988-03-19,36.{i % 9},-81.2,0" for i in range(60)))
    r2 = client.post("/api/upload", headers=emp, files={"file": ("sparkov.csv", io.BytesIO(sp.encode()), "text/csv")})
    assert r2.status_code == 200, r2.text
    assert r2.json()["mapping"]["account_id"] == "cc_num"
    assert _wait_batch(client, emp, r2.json()["batch_id"])["status"] == "done"


# ---------------------------------------------------------------- human approval + learning loop
def test_decision_flow_updates_weights_memory_and_freezes(client, mgr):
    from app import rag
    from app.db import fetch_one
    cases = client.get("/api/cases", headers=mgr).json()
    c = next(x for x in cases if x["status"] == "open" and x["max_risk"] >= 0.75)
    w0 = client.get("/api/settings", headers=mgr).json()["weights"]
    mem0 = rag.stats()["case_memories"]
    r = client.post(f"/api/cases/{c['account_id']}/decision", headers=mgr, json={"decision": "approve_block", "notes": "customer denied"})
    assert r.status_code == 200, r.text
    assert r.json()["frozen"] is True and r.json()["closed"] >= 1
    assert r.json()["weights"] != w0
    assert rag.stats()["case_memories"] == mem0 + 1
    assert fetch_one("SELECT frozen FROM accounts WHERE account_id=?", (c["account_id"],))["frozen"] == 1
    # frozen account: a live outgoing transaction is put on hold
    live = client.post("/api/transactions", headers=mgr, json={"account_id": c["account_id"], "amount": 500, "txn_type": "TRANSFER"}).json()
    assert live["decision"] == "HOLD"
    assert any(a["action"] == "decision:confirmed" for a in client.get("/api/audit", headers=mgr).json())
    # second decision on a closed case is refused
    assert client.post(f"/api/cases/{c['account_id']}/decision", headers=mgr, json={"decision": "dismiss"}).status_code == 400


def test_escalate_and_dismiss(client, mgr):
    cases = [x for x in client.get("/api/cases", headers=mgr).json() if x["status"] == "open"]
    a, b = cases[0], cases[1]
    assert client.post(f"/api/cases/{a['account_id']}/decision", headers=mgr, json={"decision": "escalate", "notes": "need senior"}).json()["verdict"] == "escalated"
    esc = [x for x in client.get("/api/cases", headers=mgr).json() if x["account_id"] == a["account_id"]][0]
    assert esc["status"] == "escalated"
    assert client.post(f"/api/cases/{b['account_id']}/decision", headers=mgr, json={"decision": "dismiss", "notes": "ok"}).json()["verdict"] == "dismissed"


def test_retrain_and_settings(client, mgr):
    r = client.post("/api/retrain", headers=mgr)
    assert r.status_code == 200 and "weights" in r.json()
    s = client.post("/api/settings", headers=mgr, json={"threshold": 0.5})
    assert s.status_code == 200
    assert client.get("/api/settings", headers=mgr).json()["threshold"] == 0.5
    assert client.post("/api/settings", headers=mgr, json={"weights": {"model": 1}}).status_code == 400
    client.post("/api/settings", headers=mgr, json={"threshold": 0.4})


def test_live_scoring_normal_vs_fraud(client, mgr):
    accts = [a for a in client.get("/api/accounts", headers=mgr).json() if a["account_id"].startswith("ACC") and not a["frozen"]]
    a = accts[3]["account_id"]
    ok = client.post("/api/transactions", headers=mgr, json={"account_id": a, "amount": 700, "txn_type": "CARD_PURCHASE", "category": "grocery_pos"}).json()
    assert ok["decision"] == "ALLOW" and ok["risk_score"] < 0.4
    bad = client.post("/api/transactions", headers=mgr, json={"account_id": a, "amount": 60000, "txn_type": "TRANSFER", "dest_account_id": "MULE003",
                                                                "country": "AE", "device_id": "ATT-DEV-77", "ip": "103.77.21.9"}).json()
    assert bad["decision"] in ("HOLD", "REVIEW") and bad["risk_score"] > ok["risk_score"] + 0.3
    assert bad["contributions"] and bad["reasons"]


def test_team_and_policies(client, mgr):
    assert client.post("/api/users", headers=mgr, json={"phone": "98765 43210", "name": "Meena (Employee)"}).status_code == 200
    assert any(u["phone"] == "9876543210" for u in client.get("/api/users", headers=mgr).json())
    assert client.delete("/api/users/9876543210", headers=mgr).status_code == 200
    r = client.post("/api/policies", headers=mgr, files={"file": ("extra.md", io.BytesIO(b"# Extra Policy\n\n## Wire holds\nHold wires above the limit until the manager signs off."), "text/markdown")})
    assert r.status_code == 200 and r.json()["chunks"] >= 1


def test_background_polling_does_not_extend_session(client):
    from app.db import fetch_one, run
    run("DELETE FROM otps")
    h = login(client, "9000000002")
    run("UPDATE sessions SET last_seen=last_seen-600 WHERE phone='9000000002' AND revoked=0")
    before = fetch_one("SELECT MAX(last_seen) AS t FROM sessions WHERE phone='9000000002' AND revoked=0")["t"]
    assert client.get("/api/auth/me", headers={**h, "X-Background": "1"}).status_code == 200
    assert fetch_one("SELECT MAX(last_seen) AS t FROM sessions WHERE phone='9000000002' AND revoked=0")["t"] == before
    assert client.post("/api/auth/touch", headers=h).status_code == 200
    assert fetch_one("SELECT MAX(last_seen) AS t FROM sessions WHERE phone='9000000002' AND revoked=0")["t"] > before
