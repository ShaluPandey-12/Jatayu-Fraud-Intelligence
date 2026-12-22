"""Tests for the 16-page console endpoints (dashboard, transactions, rules, datasets, network, models, cases, reports)."""
import io
import time


def _wait(client, h, bid):
    for _ in range(150):
        b = client.get(f"/api/uploads/{bid}", headers=h).json()
        if b["status"] != "processing":
            return b
        time.sleep(0.2)
    raise AssertionError("upload did not finish")


def test_employee_blocked_from_console_endpoints(client):
    from conftest import login
    from app.db import run
    run("DELETE FROM otps")
    emp = login(client, "9000000002")
    for path in ("/api/dashboard", "/api/transactions", "/api/rules", "/api/models", "/api/network/summary",
                 "/api/features/dictionary", "/api/reports/summary", "/api/security", "/api/case-board", "/api/datasets"):
        assert client.get(path, headers=emp).status_code == 403, path
    assert client.get("/api/dashboard").status_code == 401


def test_dashboard_numbers_and_filters(client, mgr):
    d = client.get("/api/dashboard", headers=mgr).json()
    k = d["kpis"]
    assert k["total_transactions"] > 2000 and k["suspicious"] > 20 and k["total_value"] > 0
    assert len(d["risk_distribution"]) == 4 and sum(x["value"] for x in d["risk_distribution"]) == k["total_transactions"]
    assert d["volume"] and d["type_distribution"] and d["top_accounts"] and d["recent_alerts"]
    assert set(d["relationships"]) == {"transfer_links", "shared_device_links", "shared_ip_links", "unusual_markers"}
    week = client.get("/api/dashboard?days=7", headers=mgr).json()["kpis"]["total_transactions"]
    assert 0 < week < k["total_transactions"]
    none = client.get("/api/dashboard?date_from=2001-01-01&date_to=2001-01-02", headers=mgr).json()
    assert none["kpis"]["total_transactions"] == 0


def test_transactions_list_filters_detail_export(client, mgr):
    r = client.get("/api/transactions?alerts_only=true&sort=risk&page_size=10", headers=mgr).json()
    assert r["total"] > 10 and len(r["items"]) == 10 and r["pages"] >= 2
    risks = [i["risk_score"] for i in r["items"]]
    assert risks == sorted(risks, reverse=True)
    crit = client.get("/api/transactions?risk=critical&page_size=50", headers=mgr).json()
    assert crit["total"] > 0 and all(i["risk_category"] == "Critical" for i in crit["items"])
    low = client.get("/api/transactions?risk=low&page_size=5", headers=mgr).json()
    assert all(i["risk_category"] == "Low" for i in low["items"])
    big = client.get("/api/transactions?min_amount=100000", headers=mgr).json()
    assert all(i["amount"] >= 100000 for i in big["items"])
    one = r["items"][0]
    s = client.get(f"/api/transactions?search={one['txn_id']}", headers=mgr).json()
    assert s["total"] == 1
    d = client.get(f"/api/transactions/{one['txn_id']}", headers=mgr).json()
    assert d["txn_id"] == one["txn_id"] and d["history"]["n"] > 0 and "behavior" in d and d["reasons"]
    assert d["recommended_action"] and "account" in d and isinstance(d["previous"], list)
    assert client.get("/api/transactions/NOPE", headers=mgr).status_code == 404
    csv = client.get("/api/transactions?alerts_only=true&fmt=csv", headers=mgr)
    assert csv.headers["content-type"].startswith("text/csv") and csv.text.splitlines()[0].startswith("txn_id,")
    assert len(csv.text.splitlines()) == r["total"] + 1
    assert client.get("/api/transactions/types", headers=mgr).json()


def test_rules_crud_and_effect(client, mgr):
    r = client.get("/api/rules", headers=mgr).json()
    assert len(r["rules"]) >= 8 and "HIGH_AMOUNT" in r["conditions"]
    bad = {"name": "x", "condition_type": "NOPE", "threshold": 1}
    assert client.post("/api/rules", headers=mgr, json=bad).status_code == 400
    assert client.post("/api/rules", headers=mgr, json={"name": " ", "condition_type": "HIGH_AMOUNT"}).status_code == 400
    new = client.post("/api/rules", headers=mgr, json={"name": "Test: any payment over 10k", "condition_type": "HIGH_AMOUNT",
                                                       "threshold": 10000, "severity": "HIGH", "weight": 10}).json()
    rid = new["rule_id"]
    assert client.post("/api/rules/apply", headers=mgr).status_code == 200
    hit = client.get("/api/transactions?min_amount=10000&page_size=200&alerts_only=true", headers=mgr).json()["items"]
    assert hit
    det = client.get(f"/api/transactions/{hit[0]['txn_id']}", headers=mgr).json()
    assert any(x["id"] == rid for x in det["rules"]) and any("Test: any payment over 10k" in x for x in det["reasons"])
    assert det["signals"]["fusion"]["contributions"].get("rules", 0) > 0
    upd = {"name": "Test: any payment over 10k", "condition_type": "HIGH_AMOUNT", "threshold": 10000, "severity": "HIGH",
           "weight": 10, "enabled": False}
    assert client.put(f"/api/rules/{rid}", headers=mgr, json=upd).status_code == 200
    assert client.delete(f"/api/rules/{rid}", headers=mgr).status_code == 200
    client.post("/api/rules/apply", headers=mgr)
    assert all(x["rule_id"] != rid for x in client.get("/api/rules", headers=mgr).json()["rules"])
    assert client.put("/api/rules/missing", headers=mgr, json=upd).status_code == 404


def test_features_network_models(client, mgr):
    dic = client.get("/api/features/dictionary", headers=mgr).json()
    assert len(dic) >= 15 and all(x["formula"] and x["leakage"] for x in dic)
    pv = client.get("/api/features/preview?limit=10", headers=mgr).json()
    assert pv["rows"] and "amount_z" in pv["rows"][0]["features"] and pv["baselines"]
    net = client.get("/api/network/summary", headers=mgr).json()
    assert net["clusters"] and net["high_degree"] and net["totals"]["accounts"] > 50
    assert net["clusters"][0]["size"] >= 3 and net["clusters"][0]["example_account"]
    m = client.get("/api/models", headers=mgr).json()
    assert {x["name"] for x in m["models"]} == {"sparkov", "ieee", "paysim"} and all(x["loaded"] for x in m["models"])
    cmp = {c["kind"]: c for c in m["comparison"]}
    assert cmp["system"]["recall"] > cmp["baseline"]["recall"] * 3
    assert m["labelled_rows"] > 2000 and "not a held-out" in m["evaluation_note"]


def test_dataset_lab_upload_diagnostics_delete(client, mgr):
    before = client.get("/api/dashboard", headers=mgr).json()["kpis"]["total_transactions"]
    gen = client.post("/api/synthetic/generate", headers=mgr, json={"customers": 8, "fraud_ring": 2, "seed": 99})
    assert gen.status_code == 200 and gen.text.count("\n") > 100
    assert client.post("/api/synthetic/generate", headers=mgr, json={"customers": 2}).status_code == 400
    r = client.post("/api/upload", headers=mgr, files={"file": ("lab_test.csv", io.BytesIO(gen.content), "text/csv")}).json()
    d = r["diagnostics"]
    assert r["source_type"] == "CUSTOM_SYNTHETIC" and d["rows"] > 100 and d["preview"] and d["columns"]
    assert d["fraud_count"] > 0 and d["genuine_count"] > 0 and "duplicates" in d and "missing_cells" in d
    assert _wait(client, mgr, r["batch_id"])["status"] == "done"
    assert client.get("/api/dashboard", headers=mgr).json()["kpis"]["total_transactions"] > before
    ds = client.get("/api/datasets", headers=mgr).json()
    assert any(x["batch_id"] == r["batch_id"] and x["summary"]["source_type"] for x in ds)
    rem = client.delete(f"/api/datasets/{r['batch_id']}", headers=mgr).json()
    assert rem["removed_transactions"] > 100
    assert client.get("/api/dashboard", headers=mgr).json()["kpis"]["total_transactions"] == before
    assert client.delete(f"/api/datasets/{r['batch_id']}", headers=mgr).status_code == 404


def test_ieee_and_paysim_raw_formats_detected(client, mgr):
    rows = ["TransactionID,isFraud,TransactionDT,TransactionAmt,ProductCD,card1,addr1,DeviceType,DeviceInfo"]
    for i in range(30):
        rows.append(f"{3000000 + i},{int(i == 29)},{86400 + i * 3600},{50 + i},W,{1111 + i % 3},300,mobile,SM-G960F")
    ieee = client.post("/api/upload", headers=mgr, files={"file": ("train_transaction.csv", io.BytesIO("\n".join(rows).encode()), "text/csv")}).json()
    assert ieee["source_type"] == "IEEE_CIS" and ieee["rows_ok"] == 30 and ieee["has_labels"]
    _wait(client, mgr, ieee["batch_id"])
    client.delete(f"/api/datasets/{ieee['batch_id']}", headers=mgr)
    ps = ["step,type,amount,nameOrig,oldbalanceOrg,newbalanceOrig,nameDest,oldbalanceDest,newbalanceDest,isFraud,isFlaggedFraud"]
    for i in range(20):
        ps.append(f"{i + 1},TRANSFER,{900 + i},C{100 + i % 4},5000,4000,M{900 + i},0,0,0,0")
    p = client.post("/api/upload", headers=mgr, files={"file": ("PS_log.csv", io.BytesIO("\n".join(ps).encode()), "text/csv")}).json()
    assert p["source_type"] == "PAYSIM"
    _wait(client, mgr, p["batch_id"])
    client.delete(f"/api/datasets/{p['batch_id']}", headers=mgr)


def test_case_workflow_board_and_closing(client, mgr):
    board = client.get("/api/case-board", headers=mgr).json()
    opn = next(c for c in board if c["status"] == "open")
    acct = opn["account_id"]
    assert opn["workflow_status"] == "Open" and opn["category"] in ("Critical", "High", "Medium", "Low")
    assert client.post(f"/api/cases/{acct}/notes", headers=mgr, json={"text": "Called customer, no answer"}).status_code == 200
    assert client.post(f"/api/cases/{acct}/notes", headers=mgr, json={"text": "Device log DL-77", "kind": "evidence"}).status_code == 200
    assert client.post(f"/api/cases/{acct}/notes", headers=mgr, json={"text": "  "}).status_code == 400
    s = client.patch(f"/api/cases/{acct}/status", headers=mgr, json={"status": "In Progress", "assignee": "Asha"}).json()
    assert s["status"] == "In Progress"
    assert client.patch(f"/api/cases/{acct}/status", headers=mgr, json={"status": "Closed"}).status_code == 400
    wf = client.get(f"/api/cases/{acct}/workflow", headers=mgr).json()
    assert wf["status"] == "In Progress" and wf["assignee"] == "Asha" and len(wf["notes"]) == 1 and len(wf["evidence"]) == 1
    kinds = [t["kind"] for t in wf["timeline"]]
    assert "alert" in kinds and "note" in kinds and "evidence" in kinds and "status" in kinds
    assert client.post(f"/api/cases/{acct}/decision", headers=mgr, json={"decision": "dismiss", "notes": "ok"}).status_code == 200
    assert client.get(f"/api/cases/{acct}/workflow", headers=mgr).json()["status"] == "Closed"
    assert any(t["kind"] == "decision" for t in client.get(f"/api/cases/{acct}/workflow", headers=mgr).json()["timeline"])
    assert client.get("/api/cases/NOPE/workflow", headers=mgr).status_code == 404


def test_agent_findings_sections(client, mgr):
    acct = next(c for c in client.get("/api/case-board", headers=mgr).json() if c["status"] == "open")["account_id"]
    rep = client.post(f"/api/cases/{acct}/investigate", headers=mgr).json()
    rep = rep.get("report", rep)
    f = rep["findings"]
    assert set(f) == {"behavioral", "device", "geographic", "network", "limitations"} and all(f[k] for k in f)


def test_reports_and_security(client, mgr):
    r = client.get("/api/reports/summary", headers=mgr).json()
    assert r["recommended_actions"] and r["narrative"] and r["kpis"]["total_transactions"] > 0 and r["patterns"]
    sec = client.get("/api/security", headers=mgr).json()
    assert sec["policies"] and sec["bank"] and sec["manager_phone"] == "9000000001"
    assert client.post("/api/auth/timeout", headers=mgr, json={"idle_minutes": 1}).status_code == 400
    assert client.post("/api/auth/timeout", headers=mgr, json={"idle_minutes": 30}).json()["idle_minutes"] == 30
    assert client.get("/api/auth/me", headers=mgr).json()["idle_timeout"] == 1800
    client.post("/api/auth/timeout", headers=mgr, json={"idle_minutes": 15})
