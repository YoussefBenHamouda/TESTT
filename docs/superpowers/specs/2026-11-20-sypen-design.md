# sypen: EnergyMind Tunisia Phase 2 submission (design)

Date: 2026-11-20 · Deadline: 2026-12-12 (TSYP14 Phase 2) · Status: draft for approval

## 1. Intent

`sypen` is the repository the team submits for Phase 2: full solution code, trained models, application files,
the full report and what the demo video runs. It must cover the four challenge goals with a working single node
and a documented (and partly working) multi-node design.

The user owns the agentic layer. The bar: **the agent really reasons.** An LLM (Groq) decides what to look at next,
calls real tools against real stores (Neo4j grid graph, Qdrant case index, measurement store, physics engine) and
writes the proposal from what it found. Nothing in the reasoning path is canned: no hand-written expected outputs,
no "LLM off" rules path presented as the agent, no hardcoded node ids, thresholds or answers in code.

The ML teammate is still improving the detector; it must plug in behind a stable contract so new model files drop
in without code changes.

## 2. Goals, non-goals, anti-goals

Goals
- G1 Detection: teammate's LightGBM detector runs live on a replay of the injected dataset and emits `VerdictV1`.
- G2 Explainability: calibrated confidence (copied from the detector), SHAP/LIME (teammate), physics-law table,
  grounded plain-language explanation checked claim by claim, hash-chained audit log.
- G3 Governance: deny-by-default policy (never a model) decides what runs automatically; operator interface to
  approve / reject / override / ask for more evidence; approvals bound to action hash and incident version.
- G4 Shared learning: reviewed outcomes become signed case cards indexed in Qdrant + lineage in Neo4j; another
  house retrieves them as hints. Multi-node sharing working between two simulated nodes; federation documented.
- Every contract input and output of the agent is produced or consumed for real (no empty required fields that the
  agent is supposed to fill: `channels`, `hypotheses`, `physics_checks`, `evidence_ids`, `topology_snapshot_id`).
- One command brings the whole stack up; one replay drives the demo.

Non-goals (this phase)
- Multi-agent supervisor (approach C) — planned for the last phase; the harness is built so it is a config change.
- Real STEG field data, real operator study, control of real equipment.
- Federated model training (documented only).

Anti-goals (a failure even if it "works")
- An agent whose steps are fixed in code and the LLM only fills text.
- Demo scenarios with pre-written results, or numbers in the explanation not present in the evidence.
- Silent fallback to templates/rules presented as the agent. Degraded modes exist only for resilience and are
  labelled as such in the UI and the audit log.
- The LLM granting itself authority (any action, confidence or approval field reachable from model output).
- Secrets committed to the repo.

## 3. Constraints (measured 2026-11-20)

- Groq key (provided, stored only in `sypen/.env`, git-ignored). Tool calling verified on `openai/gpt-oss-120b`.
  Free tier: **8 000 tokens/minute, 1 000 requests/day** on every available model (gpt-oss-120b, gpt-oss-20b,
  qwen3.8-27b). This is the binding constraint on the harness (§5.4).
- Docker 29.9 installed; daemon not running at time of check. Neo4j and Qdrant run in Docker Compose.
- Python 3.14 on the machine. The detector's `calibrator.joblib` pins scikit-learn/LightGBM versions; the
  detector may need its own venv (to be checked first in the plan).
- Prior art to reuse: `ENERGYTSYP` (contracts 2.5.0, physics law engine L1–L18 with learned tolerances,
  policy-1.4, approvals, executor + quality ledger, hash-chained audit, claim checker, operator platform,
  ~470 tests); teammate detector `energymind_detector88`; dataset `lightgbm_ready`.

## 4. Approaches considered

- **A. Own tool-calling harness inside a durable LangGraph shell — chosen.** LLM chooses every investigative step;
  LangGraph keeps checkpoints, crash recovery, `interrupt()` for human approval. Full control over budget,
  rate limiting, compaction and trace.
- B. LangGraph prebuilt ReAct agent — faster but weak control over budget/compaction/trace and Groq rate limits.
- C. Supervisor + specialist agents — most "agentic" but 3–4× tokens; on 8k TPM it would stall. **Planned for the
  last phase** once A is measured; A's design makes each specialist an `AgentSpec` (prompt + tool subset + budget).

## 5. Design

### 5.1 Repository layout

```
sypen/
  README.md                 how to run, what is where, results
  compose.yaml              neo4j, qdrant, postgres (checkpoints + ledger)
  .env.example              every variable, no secrets; .env is git-ignored
  contracts/                energymind_contracts (carried from ENERGYTSYP, version bumped to 3.0 where changed)
  detector/                 adapter around the teammate's model bundle (model dir is config, not code)
    bundle/                 teammate's files, dropped in as-is (lgbm_3class.txt, calibrator.joblib, ...)
  physics/                  energymind_physics law engine + learned tolerances
  knowledge/                Neo4j grid graph loader + graph tools; Qdrant case index; embeddings
  agent/                    harness, tools, LangGraph shell, policy, executor, audit, curation
  services/                 measurement store, replay (feeder clock), approvals
  app/                      operator interface (web), incident timeline, agent trace viewer
  data/                     dataset manifest + download/build scripts (Kaggle link), not raw data
  docs/                     Phase 2 report, design, ADRs, runbook
  tests/
```

Carried over from ENERGYTSYP (reviewed, not blindly copied): contracts, physics engine, policy + approvals,
executor + quality ledger, audit chain, claim checker, operator platform pieces. Rewritten: the investigation core
(agent loop), graph context (Neo4j instead of the SimBench stand-in), case retrieval (Qdrant instead of JSON).

### 5.2 Data flow

```
replay clock ─► measurement store ─► feature builder ─► detector (teammate bundle) ─► VerdictV1
                                                                                      │
   physics watch (laws on every window) ─► leads ──────────────► incident coordinator ◄┘
                                                                     │ InvestigationRequest
                                                                     ▼
                                       ┌──────────── agent (LangGraph shell) ─────────────┐
                                       │ intake → AGENT LOOP (LLM + tools) → proposal      │
                                       │        → policy gate → dispatch → await human     │
                                       └───────────────────────────────────────────────────┘
                                              │ tools                         │
               Neo4j (grid, assets, incidents, lineage) · Qdrant (cases) · physics · store · simulation
```

### 5.3 The agent loop (the core)

One investigation = one LangGraph thread. Nodes: `intake` (validate + salvage the verdict, open the case file),
`investigate` (the agent loop, checkpointed after every tool call), `propose` (the LLM submits a structured
proposal through a `submit_proposal` tool; it is validated, claim-checked, completed with the copied confidence),
`policy` (deterministic), `dispatch`, `await_human` (`interrupt()`), `close` (outcome → curation).

Inside `investigate` the LLM sees: the incident brief (verdict, SHAP top features, what is missing), the case file
so far (hypotheses with status and evidence ids, laws evaluated, tool results summarised), its remaining budget,
and the tool list. It decides the next tool call or calls `submit_proposal`. The harness, not the LLM, maintains
the hypothesis ledger: every tool result is turned into typed evidence and applied by the existing
`update_hypotheses` rules (eliminations only where the power study allows — ADR-6). The LLM can *argue*, request,
and choose; it cannot mark a cause ruled out by assertion.

Tools (typed, JSON-schema generated from the contracts; each call audited, scoped, idempotent):

| Tool | Backed by | Returns |
|---|---|---|
| `get_node_context(node_id)` | Neo4j | NodeContext summary (meters, supply path, neighbours ranked, ratings) |
| `explore_grid(node_id, relation, depth)` | Neo4j, whitelisted relation types and depth ≤ 3 | subgraph summary |
| `get_measurements(node_ids, channels, window)` | measurement store | compact stats (not raw series) |
| `evaluate_laws(node_id, window, laws?)` | physics engine with Neo4j NodeContext | law table: verified / violated / not applicable + what is missing |
| `run_check(check_id, node_id, window)` | feeder checks | CheckResult with lineage |
| `compare_neighbours(node_id, channel, window)` | store + Neo4j neighbours | how electrical neighbours moved |
| `simulate_hypothesis(hypothesis, node_id, window)` | pandapower on the Neo4j zone subgraph | expected signature vs observed |
| `search_cases(query, filters)` | Qdrant (hybrid: text + numeric signature), scope filter from Neo4j | reviewed case hints |
| `get_explanation(incident_id)` | teammate explainer (SHAP/LIME artifact) | attributions + fidelity/stability |
| `note(text)` | case file | working memory entry |
| `submit_proposal(...)` | proposal schema | ends the loop |

There is no tool that executes an action, sets a confidence, or approves.

### 5.4 Harness

- **Groq client** with a shared token-bucket limiter (8k TPM, 1k RPD read from response headers, not hardcoded),
  `retry-after` handling, priority queue (operator-requested > new incident > background).
- **Context management**: system prompt + tool schemas kept compact (target ≤ 2.5k tokens); tool results are
  stored in full in the case file and given to the LLM as short summaries with an evidence id; older turns are
  compacted into the case-file view; every LLM call budgeted to fit under the per-minute cap.
- **Budgets** (config, pinned per investigation): max steps, max tokens, wall-clock deadline. On exhaustion the
  harness asks the LLM for a final `submit_proposal` with what it has; if the LLM is unreachable the incident is
  marked `agent_unavailable`, readings are only flagged (the policy's safe minimum), and the UI says so — no
  template pretending to be the agent.
- **Trace**: every LLM turn (reasoning summary, tool call, args, result id, tokens, latency) recorded to the audit
  chain and shown in the operator UI as the agent's timeline.
- **Guardrails**: tool-arg validation against schemas; scope check (the node and its authorised zone from Neo4j);
  untrusted text from cases/verdicts fenced as data; claim checker on the final text (every number, id and cause
  must exist in the evidence).
- **AgentSpec** (prompt, tool subset, budget, model) so approach C later = several specs + a supervisor spec.
- **Model**: `openai/gpt-oss-120b` primary; `qwen/qwen3.8-27b` as a configured second (both measured).

### 5.5 Neighbour context for the physics laws (decided: Claude's call)

Neighbours are **electrical, not geographic**, and come from Neo4j:

- Graph model: `(:ExternalGrid)-[:FEEDS]->(:Transformer)-[:FEEDS]->(:Bus)`, `(:Bus)-[:LINE {r_ohm,x_ohm,length_km,max_i_a}]->(:Bus)`,
  `(:House)-[:CONNECTED_AT {phase}]->(:Bus)`, `(:Meter {role,gateway_id,cadence_s})-[:MEASURES]->(:House|:Transformer|:Bus)`,
  `(:Meter)-[:HAS_CHANNEL]->(:Channel {name,phase,unit,derived_from})`, `(:House)-[:HAS]->(:PV|:Battery)`;
  plus `(:Incident)`, `(:Evidence)`, `(:Case)` nodes for lineage, and a `(:Snapshot)` node versioning the topology.
- A node's neighbour set = houses whose supply path shares a bus with the node's path below the transformer,
  ranked by **electrical distance** (impedance of the path to the common bus), each tagged with
  `same_feeder`, `same_phase`, `common_bus`, `z_to_common_ohm`, its meters and `independent` (different meter and
  gateway). The zone = everything behind the nearest boundary meter (transformer meter on this feeder).
- `get_node_context` builds the existing `NodeContext` contract from one parameterised Cypher query; the law engine
  consumes it unchanged (L4/L5 Kirchhoff on the zone, L6 cable drop along the path, L7 LinDistFlow sensitivity
  with every zone member, L17 PV neighbours). The snapshot id is pinned into every law result and approval.
- The LLM sees a compact version (top-k neighbours with distance and independence); the engine gets the full one.
- Loaded from the SimBench network of the published dataset by `knowledge/load_grid.py`; a different topology =
  a different load, no code change.

### 5.6 Case retrieval (Qdrant)

Collection of approved case cards only: text vector (multilingual-e5-small via fastembed, local), numeric
signature vector (standardised anomaly signature), payload (equipment class, feature schema, scope, review
status, expiry). Retrieval: Neo4j resolves the authorised scope and compatible equipment → Qdrant filtered search
on both vectors → rank fusion → compatibility re-check in the graph → `CaseReference` hints. Revocation removes
from retrieval first. Seeded by the agent's own reviewed outcomes during the replay (not hand-written cards).

### 5.7 Detector plug-in

`detector/` wraps the teammate's bundle: model dir from config, feature columns read from the bundle's
`feature_columns.json`, output validated against `VerdictV1`. The agent fills what the detector leaves empty
(`channels` from the SHAP features' channel mapping, `topology_snapshot_id` from Neo4j, `evidence_ids`). A new
bundle from the teammate = replace the folder, rerun the conformance test.

Features (Claude's call): the teammate computes the 86 features upstream and has not shared that code. The replay
therefore serves rows of their feature table (`features_all_houses.parquet`) at the replay clock, next to the
measured series the physics engine reads. When the teammate shares the feature code it becomes
`detector/features.py` and the replay switches to computing features live; the interface does not change.

### 5.8 Operator interface

Reuse and extend the ENERGYTSYP platform: live feeder view, incident queue (unresolved first), case file with the
**agent's timeline** (each thought, tool call, result), law table, hypotheses with evidence, SHAP/LIME, proposal,
policy decision, approve / reject / override / request more evidence (which re-opens the agent loop with the
operator's question as input), audit chain verification.

### 5.9 Evaluation (for the report)

Detection P/R, FA/day (teammate's numbers + live replay); agent: wrong automatic repairs, true cause kept open /
supported / ruled out, human share, latency p50/p95, tokens per investigation, steps per investigation, claim-check
pass rate, behaviour with the LLM down. All produced by scripts; nothing typed by hand.

## 6. Decided by the user

- Approach A now, migrate to C in the last phases.
- LLM provider: Groq; key provided.
- Neighbour-context design delegated to Claude (§5.5).
- Ask the user for every key/service; never hardcode or substitute rules for the LLM.

## 7. Claude's calls (check while reading)

- Reuse ENERGYTSYP's tested parts; rewrite only the investigation core, graph context and case retrieval.
- Neo4j + Qdrant + PostgreSQL in Docker Compose (needs Docker Desktop running).
- `gpt-oss-120b` primary model; embeddings local (fastembed), no second API key needed.
- The hypothesis ledger stays rule-applied (study-backed eliminations); the LLM drives the investigation and the
  argument, not the eliminations. This is what keeps it safe and still non-scripted.
- Measurements reach the LLM as summaries, never raw series (tokens + privacy).
- Operator UI evolves from the existing web platform rather than Streamlit.

## 8. Open for the user

1. Groq free tier (8k tokens/min) makes one investigation take roughly 1–3 minutes and a 13-house burst queue for
   tens of minutes. Is upgrading to Groq's paid Developer tier possible before the demo? (Design works either way;
   the limiter reads the real limits.)
2. Start Docker Desktop (needed for Neo4j/Qdrant/PostgreSQL).

## 9. Left to the builder

Exact prompt wording, summary formats, Cypher queries, Qdrant vector sizes, UI layout details, test structure.
