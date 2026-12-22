"""The Claude code path, exercised with a mocked Claude client (no API key or network needed)."""
import json

import pytest


@pytest.fixture()
def acct(client, mgr):
    return client.get("/api/cases", headers=mgr).json()[0]["account_id"]


def good(acct):
    return json.dumps({"risk_level": "critical", "fraud_type": "Account takeover", "summary": f"Account {acct} shows a takeover pattern.",
                       "evidence": [f"Transfers from {acct} went to flagged accounts"], "timeline": [], "recommended_action": "Hold transfers",
                       "confidence": 0.9, "policy_references": [], "customer_questions": ["Did you make these transfers?"]})


def bad(acct):
    return good(acct).replace("flagged accounts", "ACC99999999 via device FAKE-DEV-4242")


def test_claude_report_used_when_valid(monkeypatch, acct):
    from app import agent
    monkeypatch.setattr(agent, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(agent, "_call_claude", lambda *a, **k: "Here you go:\n" + good(acct))
    rep = agent.investigate(acct)
    assert rep["source"].startswith("Claude") and rep["attempts"] == 1 and rep["grounding_score"] == 1.0
    assert rep["human_approval_required"] and rep["policy_citations"]


def test_hallucination_triggers_retry_then_passes(monkeypatch, acct):
    from app import agent
    calls = []

    def fake(system, user, max_tokens=1800):
        calls.append(user)
        return bad(acct) if len(calls) == 1 else good(acct)
    monkeypatch.setattr(agent, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(agent, "_call_claude", fake)
    rep = agent.investigate(acct)
    assert rep["attempts"] == 2 and rep["source"].startswith("Claude")
    assert "rejected" in calls[1] and "acc99999999" in calls[1].lower()
    assert not rep["ungrounded_ids"]


def test_persistent_hallucination_falls_back_to_safe_report(monkeypatch, acct):
    from app import agent
    monkeypatch.setattr(agent, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(agent, "_call_claude", lambda *a, **k: bad(acct))
    rep = agent.investigate(acct)
    assert rep["source"].startswith("rule-based") and rep["warnings"] and "guardrail" in rep["warnings"][0]
    assert "ACC99999999" not in json.dumps(rep["evidence"])


def test_claude_error_falls_back(monkeypatch, acct):
    from app import agent

    def boom(*a, **k):
        raise RuntimeError("503 overloaded")
    monkeypatch.setattr(agent, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(agent, "_call_claude", boom)
    rep = agent.investigate(acct)
    assert rep["source"].startswith("rule-based") and "503" in rep["source"]


def test_chat_uses_claude_with_context(monkeypatch, client, mgr, acct):
    from app import agent
    seen = {}

    def fake(system, user, max_tokens=700):
        seen["user"] = user
        return "It was flagged for the new device."
    monkeypatch.setattr(agent, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(agent, "_call_claude", fake)
    r = client.post("/api/chat", headers=mgr, json={"account_id": acct, "question": "why flagged?"}).json()
    assert r["answer"].startswith("It was flagged") and r["source"].startswith("Claude")
    assert acct in seen["user"] and "CONTEXT" in seen["user"]
