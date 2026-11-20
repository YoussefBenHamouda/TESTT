# sypen Phase 2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn `sypen` into the TSYP14 Phase 2 submission: the teammate's detector live on a replay, an LLM agent (Groq) that
investigates each incident by choosing real tools over a Neo4j grid graph, a Qdrant case index and the physics engine, a
deny-by-default policy, an operator interface, and scripts that measure all of it.

**Architecture:** The tested parts of `ENERGYTSYP` (contracts, physics engine, stand-in services, policy, approvals,
executor, audit, claim checker, platform UI) are carried into `sypen`. The fixed investigation chain is replaced by an
agent loop: a LangGraph node `investigate` that runs **one LLM turn per graph step** (so every turn is checkpointed) and
routes to itself until the LLM calls `submit_proposal` or the budget ends. Neo4j replaces the SimBench stand-in for node
context behind the same HTTP route; Qdrant replaces the JSON case store.

**Tech Stack:** Python 3.14, LangGraph ≥1.2, groq SDK ≥1.0 (`openai/gpt-oss-120b`), neo4j driver 6.x, qdrant-client 1.20,
fastembed 0.9 (`intfloat/multilingual-e5-small`), FastAPI, pandapower/simbench, LightGBM 4.7 + scikit-learn 1.8 (detector
pins), pytest + hypothesis, Docker Compose (neo4j 5, qdrant, postgres 16).

**Spec:** `docs/superpowers/specs/2026-11-20-sypen-design.md`

## Global Constraints

- Source of carried code: `C:\Users\sahra\OneDrive\Bureau\ENERGYTSYP` at commit `6c86921`. Copy, never move; ENERGYTSYP stays intact.
- Secrets only in `sypen/.env` (git-ignored). `.env.example` lists every variable with an empty value. No key in code, tests, logs or audit.
- `GROQ_API_KEY` from `.env`; model ids, rate limits, budgets, URLs are configuration (`agent/configs/*.yaml` or env), never literals in code. ENERGYTSYP's `test_no_scripting.py` stays and is extended to the new modules.
- Rate limits are read from Groq response headers (`x-ratelimit-remaining-tokens`, `x-ratelimit-reset-tokens`, `x-ratelimit-remaining-requests`, `x-ratelimit-reset-requests`); the configured values (8000 TPM, 1000 RPD) are only the starting assumption.
- No tool can execute an action, set a confidence, write a hypothesis status, or approve. The detector's label and confidence are copied, never recomputed.
- Hypothesis eliminations are applied only by `update_hypotheses` (study-backed, ADR-6), never by LLM text.
- LLM unavailable ⇒ incident state `agent_unavailable`, only `flag_sample` may run, UI and audit say so. No template proposal is presented as the agent's.
- Measurements reach the LLM only as summaries (stats), never raw series.
- If a dependency, key or service is missing at execution time: stop and ask the user. Do not stub it.
- One venv: `sypen/.venv` (Python 3.14). Each package installed editable.
- Every commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Groq 429 / quota exhausted mid-investigation** → the turn waits for the header's reset and retries; after the deadline the incident ends `agent_unavailable` with its evidence so far kept, never a crash and never a fake proposal. Test: `test_harness.py::test_quota_exhausted_midway_ends_agent_unavailable_with_evidence_kept` (Task 7).
2. **LLM calls a tool with bad args, an unknown tool, or a node outside its scope** → the harness returns a typed tool error to the LLM as the tool result and the loop continues; nothing is executed. Test: `test_tools.py::test_out_of_scope_node_is_a_tool_error_not_a_call` (Task 6).
3. **LLM never calls `submit_proposal`** (loops on tools until budget) → on the last turn the harness offers only `submit_proposal`; if it still does not, `agent_unavailable`. Test: `test_harness.py::test_budget_end_forces_submit_only` (Task 7).
4. **Teammate's new model bundle with changed feature columns** → the detector adapter refuses to start with a message naming the missing/extra columns instead of scoring garbage. Test: `test_detector_adapter.py::test_bundle_with_unknown_columns_refuses_with_names` (Task 10).
5. **Neo4j or Qdrant down during an investigation** → the corresponding tool returns `unavailable` to the LLM, which may continue with other tools; proposal lists the gap. Test: `test_graph_service.py::test_neo4j_down_returns_503_contract_error` (Task 4) and `test_cases_index.py::test_qdrant_down_search_is_unavailable_not_empty` (Task 9).

---

### Task 1: Bootstrap sypen from ENERGYTSYP

**Files:**
- Create (copy): `sypen/contracts/` ← `ENERGYTSYP/contracts/` (without `*.egg-info`)
- Create (copy): `sypen/physics/` ← `ENERGYTSYP/layer/physics/`
- Create (copy): `sypen/services/` ← `ENERGYTSYP/stand-ins/` (without `.venv`, `data/`)
- Create (copy): `sypen/agent/` ← `ENERGYTSYP/layer/agent/` (without `.venv`, `.hypothesis`, `data/`, `.env`, `.stack.env`)
- Create (copy): `sypen/detector/bundle/` ← `C:\Users\sahra\Downloads\energymind_detector88\energymind_detector\`
- Create: `sypen/.env` (GROQ_API_KEY = the key the user gave, `EM_LLM_ENABLED=1`), `sypen/.env.example`, `sypen/scripts/bootstrap.ps1`
- Modify: `sypen/.gitignore` (add `services/data/`, `agent/data/`, `.stack.env`, `.hypothesis/`, `*.egg-info/`, `detector/bundle/models/background_train_sample.parquet` stays tracked)
- Data: `services/data/raw/pes-test` and `services/data/work/calibration*` copied (git-ignored); `lightgbm_ready` path set via `EMS_FEATURES_PATH` / `EMS_MEASURED_PATH` in `.env`.

- [ ] **Step 1:** Copy the folders with `robocopy /E /XD .venv .hypothesis __pycache__ *.egg-info` (PowerShell). Fix every path that pointed at `layer/`, `stand-ins/`, `external/` (grep for those strings; config files `services/configs/dataset*.yaml`, `agent/scripts/run_stack.py`, `agent/configs/*.yaml`) to the new layout.
- [ ] **Step 2:** `scripts/bootstrap.ps1`: create `.venv` with `py -3.14`, `pip install -e contracts -e physics -e services -e "agent[dev,postgres]"` plus `neo4j==6.4.1 qdrant-client==1.20.0 fastembed==0.9.1` and the detector's `requirements.txt` pins. Run it.
- [ ] **Step 3:** Run the four carried suites from their folders: `..\.venv\Scripts\python -m pytest tests -q -m "not live"` in `contracts`, `physics`, `services`, `agent`.
  Expected: same pass counts as ENERGYTSYP (contracts 113, agent ≈470, services ≈87); any failure is a path fix, not a test change.
- [ ] **Step 4:** Commit `chore: carry contracts, physics, services, agent and detector bundle from ENERGYTSYP 6c86921`.

### Task 2: Docker stack (Neo4j, Qdrant, PostgreSQL)

**Files:**
- Create: `sypen/compose.yaml` (services `neo4j:5-community` ports 7474/7687 with `NEO4J_AUTH` from `.env`; `qdrant/qdrant` ports 6333/6334; `postgres:16` port 5432), named volumes, healthchecks.
- Create: `sypen/scripts/stack_check.py`
- Modify: `.env.example` (`NEO4J_URI=bolt://localhost:7687`, `NEO4J_USER=neo4j`, `NEO4J_PASSWORD=`, `QDRANT_URL=http://localhost:6333`, `POSTGRES_DSN=`)

**Interfaces:** Produces env vars `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`, `QDRANT_URL`, `POSTGRES_DSN` used by Tasks 3–9.

- [ ] **Step 1:** Ask the user to start Docker Desktop and to choose the Neo4j password (written to `.env` only). Do not proceed without it.
- [ ] **Step 2:** Write `stack_check.py`: connects to each of the three, prints `OK <service> <version>` or `FAIL <service> <reason>`, exit code 1 on any FAIL.
- [ ] **Step 3:** `docker compose up -d`, then `.venv\Scripts\python scripts\stack_check.py`. Expected: three `OK` lines.
- [ ] **Step 4:** Commit `feat(stack): compose with neo4j, qdrant, postgres and a stack check`.

### Task 3: Grid graph loader (Neo4j)

**Files:**
- Create: `knowledge/pyproject.toml` (package `energymind_knowledge`), `knowledge/energymind_knowledge/__init__.py`, `knowledge/energymind_knowledge/graph_schema.py`, `knowledge/energymind_knowledge/load_grid.py`
- Test: `knowledge/tests/test_load_grid.py` (marked `neo4j`; skipped with a clear reason when `NEO4J_URI` unset)

**Interfaces:**
- Consumes: `energymind_services.lawdata.adapters.SimbenchContextSource(data, cfg)` (`.zone: c.ZoneSubgraph`, `.context(house) -> c.NodeContext`, `.snapshot_id`), `FeederData.load(cfg)`.
- Produces: `load_grid(driver, source: SimbenchContextSource, *, wipe: bool = False) -> str` (returns the snapshot id) and CLI `python -m energymind_knowledge.load_grid --dataset <yaml>`.
- Graph model (spec §5.5, exact labels/properties): `(:Snapshot {snapshot_id, created_at})`; `(:Bus {bus_id, vn_kv, snapshot_id})`; `(:Bus)-[:BRANCH {branch_id, type, r_ohm, x_ohm, length_km, max_i_a, sn_kva, in_service}]->(:Bus)`; `(:ExternalGrid {bus_id, vm_pu})-[:AT]->(:Bus)`; `(:Asset {asset_id, asset_type, feeder_id, zone_id, equipment_class, pv_kwp, battery_kwh, latitude, longitude})-[:CONNECTED_AT {phase_connection}]->(:Bus)`; `(:Meter {meter_id, role, gateway_id, cadence_s, q_pf_usable})-[:MEASURES]->(:Asset|:Bus)`, `(:Meter)-[:ON_BRANCH]->` via property `branch_id`; `(:Meter)-[:HAS_CHANNEL]->(:Channel {channel, phase, unit, kind, net_of_pv, derived_from})`. Every node carries `snapshot_id`. Uniqueness constraints on `(snapshot_id, bus_id)`, `(snapshot_id, asset_id)`, `(snapshot_id, meter_id)`.

- [ ] **Step 1: failing tests**
```python
def test_loader_writes_every_bus_branch_house_and_meter(neo4j_driver, simbench_source):
    sid = load_grid(neo4j_driver, simbench_source, wipe=True)
    counts = count_by_label(neo4j_driver, sid)
    assert counts["Bus"] == len(simbench_source.zone.buses)
    assert counts["BRANCH"] == len(simbench_source.zone.branches)
    assert counts["Asset"] == len(simbench_source.zone.asset_buses)   # 13 houses
    assert counts["Meter"] == 14                                       # 13 customer + transformer boundary
def test_loading_twice_is_idempotent(neo4j_driver, simbench_source): ...   # same counts after a second load
def test_derived_channels_are_kept(neo4j_driver, simbench_source): ...     # Channel s has derived_from ["p","q"]
```
- [ ] **Step 2:** Run `pytest knowledge/tests/test_load_grid.py -v` → FAIL (module missing).
- [ ] **Step 3:** Implement with parameterised `UNWIND $rows MERGE ...` queries (no string-built Cypher).
- [ ] **Step 4:** Run → PASS. Run the CLI against the stack; open Neo4j Browser and check the feeder shape once by eye.
- [ ] **Step 5:** Commit `feat(knowledge): SimBench feeder loaded into Neo4j as a versioned snapshot`.

### Task 4: Graph context service (NodeContext + electrical neighbours from Neo4j)

**Files:**
- Create: `knowledge/energymind_knowledge/graph_context.py`, `knowledge/energymind_knowledge/neighbours.py`, `knowledge/energymind_knowledge/app.py` (FastAPI)
- Test: `knowledge/tests/test_graph_context.py`, `knowledge/tests/test_neighbours.py`, `knowledge/tests/test_graph_service.py`

**Interfaces:**
- Produces: `GraphContextSource(driver, snapshot_id: str | None = None)` with `.context(asset_id) -> c.NodeContext`, `.neighbours(asset_id, k: int | None) -> list[c.NodeNeighbour]`, `.explore(asset_id, relation: Literal["supply_path","zone","same_bus","meters","equipment"], depth: int) -> dict`.
- HTTP routes (same paths and auth as the stand-in feeder service, so the agent's `EMS_*_URL` swap is the only change): `GET /v1/assets/{asset_id}/node-context`, `GET /v1/assets/{asset_id}/grid-context`, new `GET /v1/assets/{asset_id}/explore?relation=&depth=` (depth 1–3, anything else 422). Neo4j unreachable → 503 with contract `ErrorBody` code `dependency_unavailable`.
- Neighbour ranking (spec §5.5): neighbours = other assets whose path to the ext grid shares a bus with the node's path below the transformer LV bus; `z_to_common_ohm` = |Σ(r + jx)| of the node's own branches from its bus up to the first shared bus; sort ascending by it, tie-break by `asset_id`. Each `NodeNeighbour` keeps the contract fields; extra ranking fields go in its `provenance` note / a `relation` value the contract already has (read `contracts/energymind_contracts/context.py:186` and use only existing fields; if a needed field is missing, add it as an optional field in a contract minor bump 2.6.0 with a contract test).
- Independence: a neighbour is independent of the node iff its `meter_id` and `gateway_id` both differ.

- [ ] **Step 1: failing tests**
```python
def test_neo4j_context_equals_the_simbench_adapter_for_every_house(graph_source, simbench_source):
    for h in simbench_source.topo.houses:
        assert canonical(graph_source.context(h)) == canonical(simbench_source.context(h))   # golden parity
def test_neighbours_are_ranked_by_impedance_to_the_common_bus(graph_source): ...
    # on the feeder: the house sharing the node's last bus comes first; z values strictly non-decreasing
def test_a_neighbour_on_the_same_meter_is_not_independent(graph_source_with_shared_meter): ...
def test_explore_depth_above_3_is_422(client): ...
def test_neo4j_down_returns_503_contract_error(client_with_dead_driver):
    r = client_with_dead_driver.get("/v1/assets/house_07/node-context", headers=auth)
    assert r.status_code == 503 and r.json()["error"]["code"] == "dependency_unavailable"
```
  `canonical` = `c.canonical_json` from `energymind_contracts.canonical` minus volatile fields (`generated_at`).
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement: one Cypher query per context (path via `shortestPath((a)-[:CONNECTED_AT|BRANCH*]-(eg:ExternalGrid))` within the snapshot), Python builds the contract model. Run the carried conformance suite `contracts/conformance/test_node_context_service.py` against this app too.
- [ ] **Step 4:** Run → PASS, including conformance. Then run `services/tests` law tests with `EMS_CONTEXT_URL` pointed at this service: law reports identical to the stand-in on 200 windows (reuse `test_http_source.py` pattern).
- [ ] **Step 5:** Commit `feat(knowledge): NodeContext and electrical neighbours served from Neo4j`.

### Task 5: Groq client with header-driven rate limiting

**Files:**
- Create: `agent/energymind_agent/harness/__init__.py`, `agent/energymind_agent/harness/groq_client.py`, `agent/energymind_agent/harness/ratelimit.py`
- Modify: `agent/configs/agent.yaml` (new block `llm: {provider: groq, model: openai/gpt-oss-120b, fallback_model: qwen/qwen3.8-27b, reasoning_effort: medium, assumed_tpm: 8000, assumed_rpd: 1000, max_wait_s: 90, temperature: 0.2}`)
- Test: `agent/tests/test_groq_client.py` (offline, fake transport), `agent/tests/test_groq_live.py` (marker `live`)

**Interfaces:**
- Produces: `class LLMTurn(BaseModel): content: str | None; reasoning: str | None; tool_calls: list[ToolCallReq]; prompt_tokens: int; completion_tokens: int; model: str; latency_ms: int`; `class ToolCallReq(BaseModel): id: str; name: str; arguments: str` (raw JSON string).
- `class GroqLLM: def __init__(self, cfg: dict, *, api_key: str, limiter: RateLimiter, transport=None)`; `def complete(self, messages: list[dict], tools: list[dict], *, tool_choice: str | dict = "auto", priority: int = 1, deadline: float) -> LLMTurn`; raises `LLMUnavailable(reason)` (reuse `energymind_agent.llm.client.LLMUnavailable`).
- `class RateLimiter: def acquire(self, est_tokens: int, priority: int, deadline: float) -> None` (blocks; raises `LLMUnavailable("deadline")`); `def observe(self, headers: Mapping[str, str], used_tokens: int) -> None`. Parses Groq durations like `"2.482s"`, `"1m26.4s"`, `"7.66ms"`.
- Uses `client.chat.completions.with_raw_response.create(...)` to read headers; on 429 waits `retry-after` (or the reset header) and retries while before `deadline`.

- [ ] **Step 1: failing tests**: `test_parse_groq_durations` (`"1m26.4s"` → 86.4, `"2.482s"` → 2.482, `"7.66ms"` → 0.00766); `test_limiter_blocks_until_reset_when_tokens_short`; `test_429_retries_after_retry_after_then_succeeds`; `test_deadline_passed_raises_llm_unavailable`; `test_higher_priority_is_served_first`; live: `test_live_tool_call_round_trip` (gpt-oss-120b calls a dummy tool with valid JSON).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run offline → PASS; run `-m live` once → PASS.
- [ ] **Step 5:** Commit `feat(harness): Groq client with header-driven rate limiting and deadlines`.

### Task 6: Tool registry and the investigation tools

**Files:**
- Create: `agent/energymind_agent/harness/tools.py` (registry), `agent/energymind_agent/harness/toolset.py` (the tools), `agent/energymind_agent/harness/summaries.py`
- Test: `agent/tests/test_tools.py`

**Interfaces:**
- Consumes: `ToolGateway` / `Ports` (`agent/energymind_agent/infra/gateway.py`), `CallContext`, the context port now backed by Task 4's service, physics `LawReport`, `c.CheckResult`, `c.EvidenceRecord`.
- Produces:
  - `@dataclass(frozen=True) class ToolSpec: name: str; description: str; args: type[BaseModel]; handler: Callable[[ToolEnv, BaseModel], ToolOutcome]; terminal: bool = False`
  - `class ToolOutcome(BaseModel): ok: bool; summary: dict; evidence: list[c.EvidenceRecord] = []; check_results: list[c.CheckResult] = []; law_report: c.LawReport | None = None; error: str | None = None`
  - `class ToolEnv`: `ports`, `gateway`, `call_ctx: CallContext`, `case: CaseFile` (Task 7), `scope_assets: set[str]` (from the node context's zone).
  - `class ToolRegistry: def schemas(self, names: list[str]) -> list[dict]` (OpenAI-style function schemas from the pydantic args, descriptions ≤ 300 chars); `def run(self, env: ToolEnv, call: ToolCallReq) -> ToolOutcome` (JSON parse → validate → scope check → handler; any error becomes `ToolOutcome(ok=False, error=...)`, never raises).
  - Tools (spec §5.3, names exact): `get_node_context`, `explore_grid`, `get_measurements`, `evaluate_laws`, `run_check`, `compare_neighbours`, `simulate_hypothesis`, `search_cases`, `get_explanation`, `note`, `submit_proposal` (terminal; its args model is `ProposalDraft`, Task 8).
  - `summaries.summarise(outcome: ToolOutcome, max_chars: int) -> str`: compact JSON text with the evidence id first; law tables as `{law: status, observed, expected}`; measurement stats as min/median/max/Δ per channel.
- Scope: any `node_id`/`node_ids` arg not in `env.scope_assets` ⇒ `ok=False, error="out_of_scope: <id>"`.

- [ ] **Step 1: failing tests**: `test_every_tool_schema_is_valid_json_schema_and_named_as_spec`; `test_bad_json_args_is_a_tool_error`; `test_unknown_tool_is_a_tool_error`; `test_out_of_scope_node_is_a_tool_error_not_a_call` (fake port asserts it was never called); `test_evaluate_laws_returns_law_report_and_evidence_id` (fake ports from `tests/doubles.py`); `test_no_tool_args_model_has_an_action_confidence_or_approval_field` (walk every args model's fields; forbidden names `confidence, action, approve, approval, authority, status`); `test_summary_never_contains_a_raw_series` (a 96-point series in → output has ≤ 6 numbers per channel).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement, each handler going through `ToolGateway` so scope tokens, audit and budgets stay as in ENERGYTSYP. **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat(harness): typed tool registry and the investigation tools`.

### Task 7: Case file, AgentSpec and the agent loop

**Files:**
- Create: `agent/energymind_agent/harness/case_file.py`, `agent/energymind_agent/harness/spec.py`, `agent/energymind_agent/harness/loop.py`, `agent/energymind_agent/llm/prompts/investigator.md`
- Create: `agent/configs/agents.yaml` (`investigator: {model_ref: llm.model, prompt: investigator.md, tools: [all except none], max_turns: 12, max_total_tokens: 60000, deadline_s: 600, per_call_token_cap: 7000}`)
- Test: `agent/tests/test_harness.py`

**Interfaces:**
- Produces:
  - `class AgentSpec(BaseModel): name: str; model: str; prompt_file: str; tools: list[str]; max_turns: int; max_total_tokens: int; deadline_s: int; per_call_token_cap: int` + `load_specs(path) -> dict[str, AgentSpec]`.
  - `class CaseFile(BaseModel)`: `incident_id, brief: dict` (verdict label/confidence copied, SHAP top features, channels, missing), `hypotheses: list[c.Hypothesis]`, `evidence: dict[str, c.EvidenceRecord]`, `law_reports: dict[str, c.LawReport]`, `notes: list[str]`, `turns: list[TurnRecord]`, `tokens_used: int`. Method `render(max_tokens: int) -> str` (brief, hypothesis table with status + evidence ids, laws so far, last notes, budget left; older tool summaries dropped first).
  - `class TurnRecord(BaseModel): n: int; reasoning: str | None; content: str | None; tool: str | None; args: dict | None; result_summary: str | None; evidence_id: str | None; ok: bool; tokens: int; latency_ms: int`.
  - `class AgentLoop: def __init__(self, spec: AgentSpec, llm: GroqLLM, registry: ToolRegistry, audit)`; `def step(self, case: CaseFile, env: ToolEnv) -> StepResult` where `StepResult(done: bool, proposal_draft: ProposalDraft | None, unavailable_reason: str | None)`.
- One `step` = build messages `[system(prompt + rules), user(case.render(...)), *last 2 exchanges verbatim]` → `llm.complete` → run each tool call through the registry → apply evidence via `update_hypotheses` / `apply_physics_evidence` (existing functions, unchanged) → append `TurnRecord` → audit entry `{"type": "agent_turn", ...}` (no secrets, args as given).
- Last turn (turns == max_turns − 1 or tokens left < per_call_token_cap): tools offered = `[submit_proposal]` only, `tool_choice` forces it.
- Prompt `investigator.md` states: role, the four families of cause, that eliminations come from evidence the harness applies, that it must name open causes and violated laws, that it can't act; it contains **no** incident-specific example and no node id.

- [ ] **Step 1: failing tests** (scripted fake LLM only in tests): `test_each_step_runs_the_tool_the_llm_chose` (fake LLM asks `evaluate_laws` then `submit_proposal`; trace shows both in order); `test_llm_text_cannot_change_a_hypothesis_status` (LLM writes "sensor_bias is ruled out" in content; status unchanged); `test_budget_end_forces_submit_only` (fake LLM that keeps calling `note`: last call's tools == [submit_proposal]); `test_quota_exhausted_midway_ends_agent_unavailable_with_evidence_kept`; `test_render_stays_under_cap_with_40_tool_results`; `test_every_turn_is_in_the_audit_chain_and_chain_verifies`; extend `test_no_scripting.py` to `energymind_agent/harness/`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat(harness): case file, agent specs and the agent loop`.

### Task 8: The LangGraph shell runs the agent loop

**Files:**
- Modify: `agent/energymind_agent/engine/common.py` (`NODES = ["validate", "context", "investigate", "propose", "policy", "dispatch"]`, `STEP_STATUS["investigate"] = "investigating"`, add terminal status `agent_unavailable` to the contract `InvestigationState` — contract minor bump 2.6.0 with test)
- Modify: `agent/energymind_agent/engine/core.py` (`_route`: `investigate` routes to itself until `StepResult.done` or unavailable)
- Create: `agent/energymind_agent/engine/agentic.py` (`class AgenticSteps` with `_n_investigate`, replacing `InvestigationSteps` in `Engine`'s bases)
- Modify: `agent/energymind_agent/engine/proposal.py` (`_n_propose` builds `c.Proposal` from the `ProposalDraft`: copies label/confidence from the verdict, attaches hypotheses from the case file, runs `check_draft` (claim checker); a failed claim check sends one repair turn back to `investigate` with the checker's list, then `agent_unavailable` if it fails again)
- Create: `ProposalDraft` in `agent/energymind_agent/harness/drafts.py`: `summary: str; explanation: str (language from config); proposed_action: Literal[<action types from c.ActionType>]; affected_assets: list[str]; evidence_ids: list[str]; open_causes: list[str]; recommended_check: str | None; escalation_reason: str | None`.
- Remove from the engine path: `llm/planner.py` `choose_check` and `case/planner.py` `plan_next` (keep files only if tests outside the engine import them; otherwise delete with their tests).
- Test: `agent/tests/test_agentic_engine.py`; carried tests that encoded the fixed chain are rewritten to the new nodes, not deleted silently (list each rewritten test in the commit message).

- [ ] **Step 1: failing tests**: `test_each_agent_turn_is_a_checkpoint` (crash after turn 2 ⇒ resume starts at turn 3, turn 2's tool not re-run); `test_policy_decides_after_the_agent_and_never_reads_llm_confidence`; `test_claim_check_failure_gets_one_repair_turn`; `test_agent_unavailable_flags_only`; carried `test_reliability.py` property tests (label/confidence copied) pass on the new engine.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run the whole agent suite `-m "not live"` → PASS. Then one live run: `scripts/run_stack.py` + one verdict from `contracts/examples/02_verdict.json` → proposal with a non-empty agent trace.
- [ ] **Step 5:** Commit `feat(engine): the investigation is an agent loop, one checkpointed turn per step`.

### Task 9: Qdrant case index and curation

**Files:**
- Create: `knowledge/energymind_knowledge/cases_index.py`, `knowledge/energymind_knowledge/embed.py`
- Modify: `services/energymind_services/cases/app.py` (backed by `CasesIndex` when `QDRANT_URL` set; same routes)
- Modify: `agent/energymind_agent/coordination/curation.py` (an approved outcome → signed card → `CasesIndex.upsert`; lineage `(:Case)-[:FROM_INCIDENT]->(:Incident)` in Neo4j)
- Test: `knowledge/tests/test_cases_index.py`

**Interfaces:**
- Produces: `class CasesIndex: def __init__(self, qdrant_url: str, embedder: Embedder, graph: GraphContextSource)`; `upsert(card: c.CaseCard) -> None`; `revoke(case_id: str) -> None` (sets payload `status="revoked"` first, then deletes); `search(text: str, signature: list[float], *, node_id: str, k: int = 5) -> list[c.CaseReference]` — filter by `status="approved"`, `equipment_class`, `feature_schema`, not expired; two named vectors `text` (384-d, e5-small, cosine) and `sig` (len = signature dims, cosine); reciprocal rank fusion (k=60); compatibility re-check: candidate's `equipment_class` equals the node's from Neo4j. Card / reference types: use the contract's existing case types (read `contracts/energymind_contracts/reference.py`); add fields only by minor bump.
- `class Embedder: def embed(self, texts: list[str]) -> list[list[float]]` (fastembed `intfloat/multilingual-e5-small`, `"query: "`/`"passage: "` prefixes).

- [ ] **Step 1: failing tests**: `test_only_approved_cards_are_returned`; `test_revoked_card_disappears_before_deletion`; `test_incompatible_equipment_is_filtered`; `test_qdrant_down_search_is_unavailable_not_empty` (raises `CasesUnavailable`, tool turns it into `ok=False`).
- [ ] **Step 2–4:** FAIL → implement → PASS (marker `qdrant`, skipped with reason without `QDRANT_URL`).
- [ ] **Step 5:** Commit `feat(knowledge): approved case cards in Qdrant with graph-checked retrieval`.

### Task 10: Detector plug-in and live replay

**Files:**
- Create: `detector/pyproject.toml` (package `energymind_detector_adapter`), `detector/energymind_detector_adapter/bundle.py`, `.../scorer.py`, `.../channels.py`
- Modify: `services/energymind_services/detector/runtime/stream.py` (use the adapter; bundle dir from `EM_DETECTOR_BUNDLE`, default `detector/bundle`)
- Test: `detector/tests/test_detector_adapter.py`

**Interfaces:**
- Produces: `class DetectorBundle: @classmethod load(dir) -> DetectorBundle` (reads `models/lgbm_3class.txt`, `models/calibrator.joblib`, `feature_columns.json`; `model_version` from the bundle, `bundle_hash` = sha256 of the three files); `score(rows: pd.DataFrame) -> list[c.VerdictV1]` reusing the bundle's own `to_verdict.py` logic by import (not copy) so the teammate's updates apply.
- `channels.channels_from_features(top_features: list[str]) -> list[str]`: maps feature-name prefixes to contract channels via `detector/channel_map.yaml` (e.g. `U_` → `v`, `P_` → `p`, `battery_` → `soc`, `E_PV`/`pv_` → `pv`); unmapped features ignored, mapping file is data.
- The adapter fills `channels`, `topology_snapshot_id` (from the graph service), `model_run_id = bundle_hash[:12]`; leaves `hypotheses`/`physics_checks` to the agent; `novel_regime` stays `None`.

- [ ] **Step 1: failing tests**: `test_scores_equal_the_bundle_sample_verdicts` (adapter on `examples/sample_inputs.csv` == `examples/sample_verdicts.json` probs/labels); `test_every_verdict_passes_the_contract_check`; `test_bundle_with_unknown_columns_refuses_with_names`; `test_channels_filled_from_top_features`; `test_swapping_the_bundle_dir_changes_model_run_id_without_code_change`.
- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5:** Commit `feat(detector): teammate bundle as a drop-in plug-in on the live replay`.

### Task 11: Operator interface — the agent's timeline and "ask the agent"

**Files:**
- Modify: `agent/energymind_agent/service/platform.py`, `agent/energymind_agent/service/static/platform/platform.js` (+ css)
- Modify: `agent/energymind_agent/service/app.py` (route `GET /v1/investigations/{id}/trace`; `POST /v1/investigations/{id}/questions` — operator question → appended to the case file as an operator note → investigation re-enters `investigate` with a new budget slice; requires operator key; audited)
- Test: `agent/tests/test_operator_trace.py`

- [ ] **Step 1: failing tests**: `test_trace_route_returns_every_turn_in_order`; `test_operator_question_reopens_the_loop_and_is_audited`; `test_question_without_operator_key_is_401`; `test_agent_unavailable_is_shown_as_such`.
- [ ] **Step 2–4:** FAIL → implement → PASS. Then open `/platform` in the browser pane on a live investigation: the timeline shows reasoning, tool, result, evidence id per turn; law table and hypotheses update.
- [ ] **Step 5:** Commit `feat(operator): agent timeline and operator questions to the agent`.

### Task 12: End-to-end run, evaluation and Phase 2 docs

**Files:**
- Create: `scripts/up.ps1` (compose up → stack_check → load_grid → services → agent → replay), `scripts/evaluate_agent.py`
- Create: `README.md`, `docs/PHASE2_REPORT.md`, `docs/ARCHITECTURE.md`, `docs/RUNBOOK.md`
- Output: `results/agent_eval_<date>.json`

**Interfaces:**
- `evaluate_agent.py --from <iso> --to <iso> [--max-incidents N]`: runs the replay through the live stack, waits for proposals, then (only then) reads labels and writes: wrong automatic repairs, true cause kept/supported/ruled out, human share, latency p50/p95, tokens and turns per investigation, tool-use histogram, claim-check pass rate, `agent_unavailable` count.

- [ ] **Step 1:** `scripts\up.ps1` from a clean clone of `sypen` (after `.env` is filled) → platform reachable, first incident investigated by the agent.
- [ ] **Step 1b (Goal 4 live):** during the replay, approve one reviewed outcome at house A in the operator UI; a later incident at a compatible house B must show that card in its `search_cases` result and in its trace (no pre-seeded card). Record the two incident ids in `results/shared_lesson.json`.
- [ ] **Step 2:** `evaluate_agent.py` on a window sized to the Groq tier (ask the user how much quota to spend before running). Commit the results JSON.
- [ ] **Step 3:** Write README (run in 5 commands, what is where, results table generated from the JSON), report sections (complete workflow, escalation logic, collective-defense design, results, limits), runbook.
- [ ] **Step 4:** Full suites green: contracts, physics, services, knowledge, detector, agent (`-m "not live"`), plus `-m live` once.
- [ ] **Step 5:** Commit `docs: Phase 2 report, runbook and measured agent results`.

### Later phase (not in this plan): approach C

Supervisor + specialists as extra `AgentSpec`s in `agents.yaml` (network analyst: graph + laws tools; retrieval: cases tool; explainer: submit only) with a `delegate(spec, question)` tool. Planned once Task 12's token measurements show the budget allows it.
