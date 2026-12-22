# Jatayu: Behavioral Fraud Intelligence

**Virtusa Jatayu Season 6, Use Case 2 (Forward Deployed Engineering).**

A bank-manager console that detects abnormal activity in uploaded transactions, explains it, investigates it with an AI agent, and lets a human make the final call.

## Live Demo

[**Visit Jatayu – Behavioral Fraud Intelligence**](https://jatayu-fraud-intelligence.vercel.app/)

```text
backend/    FastAPI, SQLite, scikit-learn models, LangGraph agent, ChromaDB RAG   -> :8000 (API docs at /docs)
frontend/   React + Vite, light glassmorphism UI (16 pages)                        -> :5173 (dev) or :8080 (Docker)
docs/       ARCHITECTURE.md (diagrams, data flow, security)
```

## Run locally (VS Code)

```bash
# 1. backend
cd backend
python -m venv venv && venv\Scripts\activate          # Mac/Linux: source venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                                 # Mac/Linux: cp .env.example .env
uvicorn app.main:app --reload --port 8000

# 2. frontend (second terminal)
cd frontend
npm install
npm run dev                                            # open http://localhost:5173
```

## Run with Docker (two containers)

```bash
cp backend/.env.example backend/.env      # then edit (API key, JWT_SECRET)
docker compose up --build                 # open http://localhost:8080
```

## Sign in (demo mode)

| Role | Phone | Can do |
|---|---|---|
| Manager | 9000000001 | everything |
| Employee | 9000000002 / 9000000003 | upload data only |

Enter the phone, the OTP appears on screen (demo mode, no SMS provider). Sessions end after 60 minutes, or 15 minutes of inactivity. For real SMS set `OTP_DEMO_MODE=false` and the `TWILIO_*` values in `.env` (that path is untested).

## Pages (manager)

Home, Dashboard (date filter, KPIs, rules-vs-AI), Transactions (filters, detail drawer, CSV export), Fraud alerts, Behavioral intelligence (feature vectors, baselines, new patterns, feature dictionary), Network analysis, AI investigation, Case management (board, notes, workflow), Live scoring, Reports (PDF export), Model performance, Dataset lab (PaySim / Sparkov / IEEE-CIS auto-detect, quality diagnostics, synthetic generator, delete imports), Rules and scoring (editable rules, thresholds, weights), Administration (team, policies, audit log, session timeout).

Employees see only Upload (receipt only, no analysis).

**Risk bands:** Low <30, Medium 30-59, High 60-79, Critical 80+.

## Demo script (5 minutes)

1. Sign in as **employee** (9000000002) in a private window, Upload, "Download sample data", submit.
2. Sign in as **manager**. The banner and bell show new critical cases; Dashboard shows the totals.
3. Open a case in **AI investigation**: findings, policies, similar past cases, graph, "Why was this flagged".
4. Ask the copilot "Which accounts are connected to it?".
5. **Confirmed fraud: approve block**: account frozen, weights shift. Live scoring now returns HOLD.
6. Behavioral intelligence > New patterns: unknown-pattern discovery. Rules page: add a rule and apply it.
7. Dataset lab: upload a raw PaySim/IEEE-CIS/Sparkov CSV and read the diagnostics.

## Plugging in your trained models

Put files in `backend/models/` (see `backend/models/README.txt`):

| File | Source |
|---|---|
| `sparkov_model.pkl` (or `fraud_detection_model.pkl`) | Sparkov notebook, already saves a dict with model, threshold, feature_columns |
| `ieee_model.pkl` | IEEE-CIS notebook **does not save a model yet**. Add a last cell: `joblib.dump({"model": model, "threshold": 0.5, "feature_columns": X_train.columns.tolist()}, "/kaggle/working/ieee_model.pkl", compress=3)` |
| `paysim_model.pkl` | PaySim notebook (or train one: `python scripts/train_paysim.py --csv PS_log.csv`, or `--demo`) |

Check what loaded: Admin > System. Missing models fall back to a heuristic so the app always runs. Use the same scikit-learn version as Kaggle where possible (`python scripts/inspect_model.py backend/models/x.pkl`).

## AI agent

Set `ANTHROPIC_API_KEY` in `.env` to use Claude inside the LangGraph agent and chatbot. Without a key a rule-based writer is used. Either way a guardrail checks every account id and figure in the report against the data, and the final decision is always human.

## Tests

```bash
cd backend && python tests/make_replica_models.py && pytest -q
```

---

**Jatayu – Behavioral Fraud Intelligence | Virtusa Jatayu Season 6**
