# Architecture

```mermaid
flowchart LR
  E[Employee uploads CSV] --> API
  M[Manager console - React] <--> API[FastAPI + JWT sessions]
  API --> ING[Ingest: column mapper, validation]
  ING --> SC[Scoring pipeline]
  SC --> ML[ML adapters: PaySim, Sparkov, IEEE-CIS]
  SC --> BH[Behaviour baseline per customer]
  SC --> NW[Network graph: shared devices/IPs/mules]
  SC --> IF[Isolation Forest: unknown patterns]
  ML & BH & NW & IF --> FU[Risk fusion + explanation]
  FU --> DB[(SQLite)]
  FU --> NT[Notifications to manager]
  M --> AG[LangGraph investigation agent]
  AG --> RAG[(ChromaDB: policies + case memory)]
  AG --> LLM[Claude or rule-based fallback]
  M -->|approve / dismiss / escalate| FB[Feedback: weights, mule flags, vector memory]
  FB --> SC
```

## Pipeline
1. **Ingest**: flexible column aliases (PaySim, Sparkov, generic), row validation, duplicate skipping, background scoring.
2. **Four signals** per transaction: ML model probability (each model re-centred on its own tuned threshold, routed by
   transaction type), behavioural deviation from the customer's own baseline, network proximity to flagged accounts/devices,
   and an unsupervised anomaly score.
3. **Fusion**: weighted sum (0.30 / 0.30 / 0.25 / 0.15) plus a +0.10 bonus when at least two core signals agree. Alert at 0.40, critical at 0.75. Weights are tunable and learned from decisions.
4. **Explainability**: fusion breakdown, per-model occlusion attribution, plain-language reasons.

## Agent (LangGraph)
`load_case` -> parallel context nodes (baseline, devices, network, policy RAG, similar cases) -> `synthesize` -> `verify`
(schema and grounding; one retry) -> `finalize`. Output schema includes risk level, fraud type, evidence, timeline,
recommended action, customer questions, policy citations, grounding score. `human_approval_required` is always true.

## Learning loop (active learning + vector memory)
Investigator decisions update signal weights, flag mule beneficiaries and devices, freeze confirmed accounts, and store the
case in ChromaDB so similar future cases retrieve it. "Label me" marks near-threshold cases that teach the most.

## Security
Phone + OTP (hashed, 5 attempts, 5 min expiry), JWT tied to a server-side session, 60 min hard limit and 15 min idle
timeout, manager/employee roles enforced on the server, audit log of sensitive actions. Demo mode shows the OTP on screen.

## Deployment
Two containers: `backend` (FastAPI, models, SQLite + Chroma on a volume) and `frontend` (nginx serving the React build and proxying `/api`).

## Update: light UI, rules and dataset lab
- UI is a light glassmorphism theme with 16 pages (see README). Risk bands: Low <30, Medium 30-59, High 60-79, Critical 80+.
- `rules.py`: analyst-editable rules add a capped boost (max 0.10) to the fused score and appear in the explanation.
- `ingest.py`: `detect_source()` recognises raw PaySim, Sparkov, IEEE-CIS and generic CSVs, with quality diagnostics.
- `routes_extra.py`: dashboard, transactions, case workflow, models, datasets, reports and security endpoints (manager only).
