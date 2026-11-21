# EnergyMind Tunisia: the trust layer (TSYP14 Phase 2)

A trust layer between a smart-metered low-voltage feeder and any automated action on it. The ML teammate's detector
flags a reading; an **LLM agent** (Groq, `openai/gpt-oss-120b`) investigates it by choosing tools over the grid
graph, the measurements, the physical-law engine and reviewed past cases; a **deny-by-default policy** (never a model)
decides what may run; an **operator** approves, rejects, overrides or asks the agent a question. Every step is in a
hash-chained audit log.

Design: [docs/superpowers/specs/2026-11-20-sypen-design.md](docs/superpowers/specs/2026-11-20-sypen-design.md) ·
plan: [docs/superpowers/plans/2026-11-20-sypen-phase2.md](docs/superpowers/plans/2026-11-20-sypen-phase2.md).

## What is where

| Folder | What it is |
|---|---|
| `agent/` | The agent: `energymind_agent/harness/` (Groq client and rate limiter, tool registry, case file, agent loop, specs), `engine/` (LangGraph shell: one checkpointed agent turn per step, policy, approvals, executor), `service/` (HTTP API and the operator platform), `configs/` (`agent.yaml`, `agents.yaml`, `policy.yaml`, `reasoning.yaml`) |
| `physics/` | The physical-law engine (L1-L18) on any node context |
| `knowledge/` | Knowledge stores: the Qdrant case index (`cases_index.py`); the Neo4j grid graph (pending Docker) |
| `services/` | Feeder/measurement services, checks, case library, approvals, the detector runtime (the teammate's bundle as a plugin) |
| `contracts/` | The typed messages every part speaks (`energymind_contracts`) |
| `detector/bundle/` | The ML teammate's detector, run unchanged. A new delivery = replace this folder (or point `EMS_DETECTOR_DIR` at it) |
| `data/` | The injected dataset (git-ignored; Kaggle: https://www.kaggle.com/datasets/azertyqsdfghqsdfgh/pes-test) |
| `results/` | Measured results (`results/agent/live_trace.json`: a live investigation by the real model) |
| `compose.yaml` | Neo4j, Qdrant, PostgreSQL (`docker compose --env-file .env up -d`) |

## Run

```powershell
powershell -ExecutionPolicy Bypass -File scripts\bootstrap.ps1     # venv + every package; creates .env from .env.example
```

Fill `.env` (`GROQ_API_KEY`, database passwords). Then, from each package folder:

```powershell
..\.venv\Scripts\python -m pytest tests -q -m "not live"           # contracts, physics, knowledge, services, agent
```

```powershell
..\.venv\Scripts\python -m pytest tests/test_agent_live.py -m live -s   # agent/: the real model investigates once
```

```powershell
.venv\Scripts\python agent\scripts\run_stack.py --platform          # the whole layer without Docker; http://127.0.0.1:8000/platform
```

## How the agent works

1. A verdict (or a broken physical law) opens an incident; the engine validates it and reads the node's context.
2. **Investigate**: each graph step is one LLM turn. The model reads the case file (incident, causes with the evidence
   applied so far, tool results, budget) and calls a tool: `get_node_context`, `explore_grid`, `get_measurements`,
   `evaluate_laws`, `run_check`, `simulate_hypothesis`, `search_cases`, `get_explanation`, `note`, or
   `submit_proposal`. Tool results move causes only through the study-backed rules; text never does.
3. **Propose**: the model's explanation must pass the claim checker (every number and id from the evidence, every open
   cause and violated law named); one repair turn, else the template. Its recommended action is kept only if the
   evidence allows it, and may only make the outcome more cautious.
4. **Policy** decides per action; **a person** decides the rest, or asks the agent a question (a new incident version).
5. No LLM key → every case ends "agent unavailable": readings flagged, inspection requested, the reason shown.

## Status (2026-11-21)

Done: carried layer (contracts, physics, services, policy, approvals, audit); Groq harness; agent loop in the engine;
Qdrant case index; detector bundle swap; operator timeline and questions. Pending: Docker stack, the Neo4j grid
graph and graph explorer, the end-to-end evaluation on the dataset, the Phase 2 report. Multi-agent (supervisor and
specialists) is planned for the last phase.
