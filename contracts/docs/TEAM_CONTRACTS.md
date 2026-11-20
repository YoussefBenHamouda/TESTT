# EnergyMind: integration contracts for the team (v2.3.0)

**Who owns what (team decision, 2026-11-10).** Three people: the **ML owner** (the model on each node: sections A and B,
including SHAP/LIME attributions of that model); the **GraphRAG/backbone owner** (Neo4j node context and `GridContext`,
Qdrant retrieval, the measurement store, ingestion and events: sections D and H); the **agent owner** (investigation,
all physical checks and laws, simulation, explanation, policy, approvals, executor, audit, curation, operator interface:
sections C, E, F, G). Letters below are kept for reference. **Graph/backbone owner: read
[NODE_CONTEXT_CONTRACT.md](NODE_CONTEXT_CONTRACT.md) first.**

Two documents, used together:

* **This file** says *who does what*: the rules for everyone (§1), the endpoints (§2), and what each owner produces and
  must respect (§3).
* **[MESSAGES.md](MESSAGES.md)** gives the *exact structure of every message*: each field with its type, whether it is
  required, its limits, the cross-field rules the schema cannot show, and a complete example JSON. It is generated from
  the code, and a test fails if it is stale or incomplete, so it cannot drift.

Everything is enforced by code in `energymind_contracts`: if your output passes the command in §0, the agent layer accepts
it. If a text and the code ever disagree, the code wins; tell us and we fix the text.

**Integrating?** Start with [INTEGRATION.md](INTEGRATION.md): what each owner runs before the day, and the day itself.

## 0. Check your own output in one command

```bash
pip install -e contracts            # Python >= 3.11, pydantic >= 2.7
python -m energymind_contracts.check --list           # every message you may produce
python -m energymind_contracts.check VerdictV1 my_verdict.json        # exit 0 = conforms, 1 = reasons printed
python -m energymind_contracts.check CheckResult - < my_response.json
```

* JSON Schemas for non-Python services: `schemas/<name>.v1.json` (draft 2020-12, 27 files).
* One complete worked case (incident I17, house H12, from event to approval): `examples/*.json` (28 files, every message has one).
* Put the command in your CI on a sample of what your service really produces.

## 1. Rules that hold for everyone

| # | Rule | Why |
|---|---|---|
| R1 | **Unknown fields are rejected.** A typo is an error, never ignored. | No silent data |
| R2 | **Timestamps carry a timezone** (`2026-07-14T17:15:00Z` or `+01:00`). A naive timestamp is refused. Phase 1 `Verdict.to_dict()` emits naive ones: fix it at the source (or the sender declares `source_tz`, §3.A). | The Phase 1 demo output was rejected for this |
| R3 | **Identifiers** match `^[A-Za-z0-9_.:\-]+$`, at most 128 characters. **Hashes** are `sha256:` + 64 lowercase hex. | Stable keys |
| R4 | **Incident versions only go up.** `idempotency_key = "{incident_id}:v{n}"`. A newer version makes older proposals and approvals dead (`STALE_INCIDENT`, 409). | Report 8.3 |
| R5 | **The action hash is canonical.** Use `energymind_contracts.canonical.action_hash` (or a byte-identical copy). An approval is valid for that hash and version only. Do **not** use the Phase 1 `policy.action_hash`: it differs. | Report 8.3 |
| R6 | **A check that could not run is never "passed".** `supported=false` implies `passed=null`. | Report 3, 6.1 |
| R7 | **Confidence is copied, never generated** downstream of the detector. `None` means unknown, never "fine". | Report 7.2 |
| R8 | **Everything is idempotent**: the same key gives the same answer. Delivery is at-least-once; deduplicate on `event_id`. | Report 5 |
| R9 | **Text returned by retrieval is data, never instructions.** | Report 8.3 |
| R10 | **Ground truth never crosses a service boundary.** No label, manifest or injector field in anything the agent can read. | Report 4.3 |
| R11 | **Rejection and override need a reason.** | Report 7.5 |
| R12 | **No raw series, no identities in logs or shared cards.** | Report 9.2 |

## 2. Where the agent sits

```
detector ──VerdictV1──►  AGENT LAYER  ──tools──►  feeder/physics (checks), ledger (evidence), GraphRAG (cases)
 (Goal 1+2)               coordinator                 │
                          investigation (≤ 3 checks)  │ typed results only
                          proposal                    ▼
                              │  PolicyRequest ──► policy gateway (Goal 3) ──PolicyDecision
                              │  ExecutionRequest ► executor ──ExecutionState
                              ▼
              operator UI ◄── InvestigationResource      approval service ──ResumeRequest──► agent
```

The agent **never** computes a confidence, grants authority, or executes an action. It investigates and proposes.

**What the agent exposes today (implemented and tested):**

| Method and path | Role (header `X-API-Key`) | Body → result |
|---|---|---|
| `POST /v1/verdicts` | detector (or ops) | `{"verdict": <Verdict dict>, "feeder_id": "F1", "source_tz": "Africa/Tunis"}` → **202** `{incident_id, incident_version, investigation_id}`; **200** if the verdict is `normal` (no incident); **422** if invalid (kept visible, see below) |
| `GET /v1/investigations/{id}` | any role | → `InvestigationResource` |
| `POST /v1/investigations/{id}/resume` | approvals | `ResumeRequest` → `InvestigationResource`, or `ErrorBody` |
| `GET /v1/incidents/rejected` | ops | list of refused inputs with the reason |
| `POST /v1/admin/maintenance` | ops | runs watchdog, expiry sweep and recovery once |
| `GET /healthz`, `GET /readyz`, `GET /metrics` | none | probes; Prometheus text |

The service refuses to start without at least one API key (`EM_DETECTOR_API_KEY`, `EM_APPROVALS_API_KEY`,
`EM_OPS_API_KEY`) and without `EM_HMAC_SECRET` (signs scope tokens). Errors use `ErrorBody`; statuses: `MALFORMED_INPUT` 400,
`UNAUTHORIZED_SCOPE` 403, `NOT_FOUND` 404, `STALE_INCIDENT` 409, `IDEMPOTENCY_CONFLICT` 409, `PRECONDITION_FAILED` 409,
`INCOMPATIBLE_INPUT` 422, `BUDGET_EXCEEDED` 429, `DEPENDENCY_UNAVAILABLE` 503.

**What the agent calls (agreed shapes; the agent-side HTTP adapters are written once you confirm your endpoint):**
until then the agent reaches your service through a Python interface (`energymind_agent/infra/ports.py`) with in-repo test
doubles. Please implement the paths below with exactly the contract messages.

## 3. Per owner

### A. Detection and calibration (Goal 1, and the numbers of Goal 2)

**Your messages (exact structure in MESSAGES.md §A):** produce `VerdictV1`. Nothing else crosses to the agent.

**You produce:** `VerdictV1`, one per house and window, sent to `POST /v1/verdicts`. Phase 1 `energymind/schemas.py::Verdict`
is the source; `VerdictV1.from_dataclass(v)` checks it.

| Field | Must be |
|---|---|
| `start`, `end` | timezone-aware, `end > start` (R2). If you cannot fix the source, send `source_tz` (`UTC`, `Africa/Tunis`, or `+01:00`) and the agent declares it |
| `probs` | `[p_normal, p_measurement, p_physical]`, **calibrated**, sum to 1 (±1e-3) |
| `label` | `normal`, `measurement_problem`, `physical_event`, or `unresolved` (abstention: below 0.55, or top-2 margin below 0.15) |
| `confidence` | **exactly** `probs[label]`; for `unresolved`, exactly `max(probs)` (rejected otherwise) |
| `channels` | affected channels: `v i p q s pf e`, and per phase `v_l1 … p_l3` |
| `physics_checks[]` | `PhysicsCheckV1`; a check on a **derived** channel (computed by the loader from others, e.g. `s`, `pf`, `e` on ECO) must be `supported=false, passed=null`, never passed (report 4.1) |
| `hypotheses[]` | `"kind"` or `"kind:channel"`, `kind` from §4. Optional: the agent adds the rival families itself (the detector's label never rules a cause out) |
| `missing[]` | observations that would separate the hypotheses (e.g. `neighbour_voltage`) |
| `evidence_ids` | ids of the evidence behind the verdict; if empty the agent mints a deterministic one |
| `window_id`, `content_hash`, `model_run_id`, `model_version`, `topology_snapshot_id` | lineage (report 8.4); fill them |
| `novel_regime` | `true` / `false` / `null` (= unknown, **treated as true** by the policy). Set it from your distribution-shift test |
| `confidence_components` | `{surprise, cause, localisation, inputs}` each a probability or `null` (report Table 12). Never fill with 1.0 to mean "fine" |

You must **not** put ground truth, an injector label, or the proposed action in the verdict as authority (`proposed_action`
is informational only).

### B. Explanation worker (Goal 2: SHAP, LIME, physics rules)

**Your messages (MESSAGES.md §B):** produce `ExplanationArtifact`.

**You produce:** `ExplanationArtifact` (new in v2.0.0), asynchronously, after the verdict. Detection never waits for it.
`method` ∈ `shap`, `lime`, `physics_rules`, `integrated_gradients`, `graph_explainer`; `background` is what the attribution is
relative to; `fidelity` and `stability` are probabilities or `null`; `limits` is **mandatory** (what the explanation does not
show); `input_hash` is the hash of the features used. An explanation never carries a confidence. Put physics rules first
(report 7.3): an attribution is not proof of a physical cause. Announce it with event `explanation.ready.v1`.

**How it reaches the agent (2.3.0).** Either embed it in the verdict as `VerdictV1.attribution` when it is ready at
detection time (same `node_id` and `incident_id`), or, if it comes later, `POST /v1/attributions` to the agent with the
`ExplanationArtifact` (detector key). The agent shows the strongest contributions in its explanation and on the operator
page, always labelled as model behaviour, never as a cause, and they never move a hypothesis or an action. Without it the
agent shows `top_features` (method not stated) or nothing.

### C. Feeder, physics and check service (pandapower, SimBench, measurement frames)

**Your messages (MESSAGES.md §C):** receive `AssetContextRequest`, `EvidenceRequest`, `CheckRequest`, `SimulationRequest`;
return `AssetContext`, `EvidenceRecord` (list), `CheckResult`, `SimulationResult`; errors as `ErrorBody`.

**You implement** (paths proposed, messages fixed):

| Path | Request → response |
|---|---|
| `GET /v1/assets/{id}/context` | `AssetContextRequest` fields as query → `AssetContext` |
| `GET /v1/evidence?ids=E1,E2` | `EvidenceRequest` → `list[EvidenceRecord]` |
| `POST /v1/checks` | `CheckRequest` → `CheckResult` |
| `POST /v1/scenarios/evaluate` | `SimulationRequest` → `SimulationResult` (sandbox, approved templates only, never free code) |

**`AssetContext.supported_checks`** must list only checks the instrumentation can really run (house without neighbours or
upstream meter ⇒ no network checks listed). **Check ids and outcome strings are fixed**: the agent's reasoning keys on them.

| `check_id` | Lineage | Applies to | Outcomes (exact strings) and what the agent concludes |
|---|---|---|---|
| `neighbour_voltage_consistency` | independent | `v` | `neighbours_moved` → supports `grid_voltage_event`, `outage`; rules out voltage-sensor causes. `neighbours_normal` → rules out `grid_voltage_event` only (a local outage leaves neighbours normal: measured 4/12) |
| `upstream_voltage_consistency` | independent | `v` | `upstream_moved` / `upstream_normal` (same logic, `grid_voltage_event` only) |
| `feeder_power_balance` | independent | `p i q s` | `balance_broken` → supports `falsified_reporting`, `sensor_scale`, `sensor_bias`; rules out `demand_change`, benign causes. `balance_ok` → supports `demand_change`, benign; **rules nothing out** (measured: `balance_ok` on 15 of 48 power-sensor faults) |
| `neighbour_pv_consistency` | independent | `p i q s` | `pv_ramp_shared` → supports `benign_pv_ramp`. `pv_not_shared` → rules it out |
| `load_context` | local, needs `balance_ok` first | `p i q s` | `within_known_pattern` → supports `benign_new_load`; `outside_known_pattern` → supports `demand_change`; **rules nothing out** (measured accuracy 58 %) |
| `phase_balance` | local | any | `phase_balanced` / `phase_unbalanced` (`phase_imbalance`) |
| `frozen_run` | local | any | `frozen_confirmed` / `not_frozen` (`frozen_or_dropout`) |
| `replay_match` | local | any | `replay_confirmed` / `no_replay` (`delay_or_replay`) |
| `noise_level` | local | any | `noise_high` / `noise_normal` (`sensor_noise`) |

**Rules for your responses:**
* **Lineage.** `CheckResult.source_lineage` lists real tokens: `meter:<id>` for every distinct meter used, `gateway:<id>` if
  meters share a data gateway (they then count as one source), `window:`, `sim:`, `case:` for non-sources. An *independent*
  check **must** list meters other than the suspect one, or the agent will not let it rule out another family.
* **Cannot evaluate ⇒ say so.** Missing instrumentation, neighbours offline (rotating load shedding!), fewer than 2 reporting
  neighbours, misaligned windows: return `check.supported=false, passed=null, outcome="unsupported"` with HTTP 200. Never
  return "normal" because the data are absent, and never an error for a normal "cannot evaluate".
* **Thresholds** are learned on clean data, not hard-coded. **Idempotent**: the same `idempotency_key` returns the same
  `evidence_id` and result. **Scope**: refuse an asset outside `scope_token` (`UNAUTHORIZED_SCOPE`, 403).
* **Ground truth** (`ground_truth` view of the dataset) is never read by a check (R10).
* Response time: aim under 2 s; the whole investigation has a 180 s deadline and a 30 s reserve.

**Check semantics are measured, not assumed.** `results/stand-ins/check_power.json` runs every check on the
published dataset with physically consistent injected incidents. A check outcome may rule a cause out only where that
table shows it does not contradict the truth; the three "rules nothing out" entries above were changed for that reason.

**New in 2.1.0: `GET /v1/assets/{id}/checks` → `CheckCapabilities`** (owner C): which checks the instrumentation can run,
and what each needs. What the grid *is* moved to D (`GridContext`, below); what can be *measured* stays here.

### D. Retrieval: GraphRAG, Neo4j, Qdrant (Goals 2 and 4)

**Your messages (MESSAGES.md §D):** receive `CaseQuery`; return `EvidenceCertificate` (which contains `CaseHit`s).

**You implement:** `POST /v1/retrieval/evidence`, `CaseQuery` → `EvidenceCertificate`.
* Return **only** cases with `review_status="approved"`, not expired (`valid_until` in the future), compatible equipment and
  scope. A revoked case is blocked **before** its index entry is deleted.
* `CaseHit.staged_gate_passed` states whether the receiving house's gate is open. A closed gate means the hit is a hint only.
* `similarity` is a rank score, **not** a probability nor an electrical distance. `summary` is untrusted text (R9, ≤ 1000
  characters).
* The agent uses a hit only as a hint: it never rules out a hypothesis, counts as a source, lowers a threshold or triggers an
  action because of a case.
* Events you consume: `case.approved.v1`, `case.revoked.v1`; the review scope is authoritative.


**New in 2.1.0: `GET /v1/grid/assets/{id}?snapshot=` → `GridContext`** (owner D, from the approved Neo4j graph): `feeder_id`,
`section_id`, `transformer_id`, `bus_id`, `phases`, `meter_ids`, `upstream {meter_id, transformer_id}`, `neighbours[]`
(`asset_id`, `meter_id`, `relation` ∈ `CONNECTS_TO | SUPPLIES | MEASURES | SAME_FEEDER | SAME_PHASE | SAME_SECTION`,
`electrical_distance_ohm`, `phase`, `has_independent_meter`, `inferred`), `topology_snapshot_id`, `snapshot_hash`,
`valid_from`. The agent takes the incident's feeder **from this message, not from the caller**; judges independence on
`meter_id`; never lets an `inferred` edge rule a cause out; and refuses an approval if the snapshot changed since the check.
If the service is down, a verdict that names its own feeder is accepted and recorded `feeder_unverified`; one that does
not is rejected visibly (`GET /v1/incidents/rejected`).

**Run the conformance suite against your service before integration:** `contracts/conformance/`
(`EMC_GRID_URL`, `EMC_RETRIEVAL_URL`, `EMC_SCOPE_TOKEN`, `EMC_ASSET`; 9 tests). Our stand-ins pass it; swapping a stand-in
for your service is one URL in the agent's environment.

**New in 2.2.0: `GET /v1/nodes/{asset_id}/context` → `NodeContext`** (and `POST /v1/measurements:query` in §3.H). The
context the physical laws need: the node's meters and channels, boundary meter and zone, supply path with impedances,
neighbours with shared impedances, ratings, zone subgraph. Only the identity is required; send what the graph knows,
never an invented value. Full guide, priority order and conformance: [NODE_CONTEXT_CONTRACT.md](NODE_CONTEXT_CONTRACT.md)
(`conformance/test_node_context_service.py`, `test_measurement_service.py`).

### E. Governance: policy gateway (OPA), approval service, executor (Goal 3)

**Your messages (MESSAGES.md §E):** policy gateway receives `PolicyRequest`, returns `PolicyDecision`; approval service
writes `ApprovalRecord` and sends `ResumeRequest` to the agent; executor receives `ExecutionRequest`, returns `ExecutionState`.

**Policy** — `POST /v1/policy/evaluate`, `PolicyRequest` (one per action) → `PolicyDecision`. Deny by default. The agent's
`energymind_agent/coordination/policy.py::evaluate_action` with `configs/policy.yaml` (policy-1.1) is the **reference**: your OPA policy must
return the same `outcome` on this table, in this order of evaluation (action not in table → deny; evidence older than 900 s →
deny; mutating or human-only → review; confidence below the action's minimum → deny; `flag_sample` → allow; label not
`measurement_problem` → review; `novel_regime` true or unknown → review; confidence ≥ 0.90 with fewer than 2 independent
sources → review; ≥ 3 repeated detections at ≤ 0.70 → review; else allow):

| action | label | conf | sources | novel | outcome |
|---|---|---|---|---|---|
| flag_sample | unresolved | .45 | 1 | false | allow |
| flag_sample | physical_event | .93 | 2 | false | allow |
| advisory_estimate | measurement_problem | .70 | 1 | false | allow |
| advisory_estimate | measurement_problem | .69 | 2 | false | deny |
| quarantine_channel | measurement_problem | .95 | 2 | false | allow |
| quarantine_channel | measurement_problem | .95 | 1 | false | review |
| quarantine_channel | measurement_problem | .95 | 2 | true / unknown | review |
| quarantine_channel | measurement_problem | .89 | 2 | false | deny |
| quarantine_channel | physical_event | .95 | 2 | false | review |
| request_inspection | unresolved | .45 | 1 | false | review |
| recalibrate_meter / isolate_load | any | .99 | 3 | false | review |
| any other action | any | any | any | any | deny |

The reply carries `policy_version`; the agent treats a version different from the one in the request as a deny. A missing
`independent_evidence_sources` must **never** default to "many" (the Phase 1 `route()` defaults to 99: fix it).

**Approval service** — authenticates the operator, writes an `ApprovalRecord` (`approved`, `rejected`, `overridden`,
`more_evidence`; reason mandatory for rejected/overridden; `override_action` mandatory for overridden), then calls
`POST /v1/investigations/{id}/resume` **with the approvals key**. The UI never calls the agent directly to decide. The agent
reads the record back (`GET /v1/approvals/{approval_id}`) and refuses a resume without a matching record, with a stale
incident version, an expired approval, or a changed hash.

**Executor** — `ExecutionRequest` → `ExecutionState` (`succeeded`, `failed`, `unknown`, `rejected_stale`,
`rejected_expired`); `GET /v1/executions/{idempotency_key}` returns the state of an earlier request. Idempotent on
`idempotency_key`; **recheck at execution time** the incident version and the action expiry; mutating actions
(`recalibrate_meter`, `isolate_load`) stay in a sandbox in the prototype; a result of `unknown` is never retried by the agent.

### F. Operator interface (Streamlit now)

**Your messages (MESSAGES.md §F):** read `InvestigationResource` (which contains the `Proposal`); handle `ErrorBody`;
send decisions to the approval service (§E), never to the agent.

**You read:** `GET /v1/investigations/{id}` → `InvestigationResource` (state, `proposal`, `pending_approval_action_hashes`,
`error`). Show: the verdict and the competing `hypotheses` with their evidence ids; `checks_run`; `contradiction_ids`;
the four confidence components (**`null` is shown as "unknown", never as a value**); `explanation.text` and, if
`generator="llm"`, that it was machine-written and verified; each `proposed_action` with scope, expiry and rollback; and
unsupported checks as "not evaluated", never as passed. The unresolved items come first. **You decide nothing:** the four
controls (approve, reject, override, request more evidence) go to the approval service. A reject or override without a reason
is not sent. If a screen is older than the current incident version, disable the controls. The agent keeps incidents
visible even when its investigation fails: an investigation in `unresolved` with an `error` must be listed, not hidden.

### G. Shared learning (Goal 4)

**Your messages (MESSAGES.md §G):** `ReviewedOutcome`, then `CaseCandidate`. The sharing card format itself (signature,
HMAC, scope) stays your own design; the contract only fixes what the agent may rely on.

**You produce:** `ReviewedOutcome` (a cause verified by a person, `source` = `inspection` or `operator`; `simulated_ground_truth`
only in evaluation and labelled so) and, from it, `CaseCandidate` (no house id, no timestamp, no raw series; equipment class,
verified cause, supported checks, scope, expiry). **A detector verdict alone never creates a case.** Cards are signed, reviewed,
scoped and expire; k-anonymity and asymmetric signatures are your Phase 2 items (report 9, Table 18). Events:
`outcome.reviewed.v1`, `case.approved.v1`, `case.revoked.v1`. The agent consumes cases only through D.

### H. Data, ingestion, ledger, events (report 5, Table 9)

**Your messages (MESSAGES.md §H):** `EventEnvelope` around every payload; `InvestigationRequest` if you run the incident
coordinator instead of the agent's built-in one. The payload type of each event is listed at the end of MESSAGES.md; two
payloads that were missing in 2.0.0 now exist: `WindowManifest` (`measurement.window.ready.v1`) and `CaseReference`
(`case.approved/revoked.v1`), since 2.1.0. **New in 2.2.0:** the measurement store serves
`POST /v1/measurements:query` (`MeasurementQuery` → `MeasurementBatch`): every value carries its quality, a missing value
is `null`, never 0 (see [NODE_CONTEXT_CONTRACT.md](NODE_CONTEXT_CONTRACT.md) §3).

Wrap every event in `EventEnvelope`: `content_hash = sha256_of(payload)` (verified on receipt), `event_id` unique,
`entity_version` monotonic, `correlation_id` the same end to end for one incident. Event types:

| Event | Producer → consumer |
|---|---|
| `measurement.window.ready.v1` | ingestion → local analysis (no labels in it) |
| `local.evidence.ready.v1` | detection → feeder service, graph projection |
| `feeder.evidence.ready.v1` | feeder service → coordinator |
| `incident.updated.v1` | coordinator → **agent** (payload `InvestigationRequest`) |
| `explanation.ready.v1` | explanation worker → UI |
| `investigation.updated.v1` | **agent** → UI, audit (payload `InvestigationResource`) |
| `decision.recorded.v1` | policy → UI, executor, audit |
| `execution.completed.v1` | executor → audit |
| `outcome.reviewed.v1`, `case.approved.v1`, `case.revoked.v1` | sharing, curation, indexers |

Late data creates a **new evidence version**, never an edit of a decision's inputs. The agent today receives verdicts over
HTTP (`POST /v1/verdicts`); consuming `incident.updated.v1` from a queue is an adapter to add once the queue exists.

## 4. Closed vocabularies (the only accepted values)

* **Actions:** `flag_sample`, `advisory_estimate`, `quarantine_channel`, `request_inspection`, `recalibrate_meter`,
  `isolate_load`. Mutating: `recalibrate_meter`, `isolate_load`. Data-repair: `advisory_estimate`, `quarantine_channel`.
  `configs/policy.yaml` is the source of truth; adding an action is a new contract version.
* **Hypotheses by family.** grid: `grid_voltage_event`, `outage`, `demand_change`, `service_connection_fault`,
  `phase_imbalance`. measurement: `sensor_bias`, `sensor_drift`, `sensor_scale`, `sensor_noise`, `frozen_or_dropout`,
  `delay_or_replay`, `falsified_reporting`. benign: `benign_new_load`, `benign_pv_ramp`. model: `model_mismatch`.
  The 16 injected subtypes map to these (`SUBTYPE_TO_KIND`; `noise` → `sensor_noise`).
* **Escalation reasons:** `none`, `ambiguous_hypotheses`, `low_confidence`, `human_only_action`, `single_source_evidence`,
  `budget_exhausted`, `deadline`, `tool_failure`, `llm_failure`, `novel_regime`, `repeated_low_confidence`.
* **Investigation states:** `evidence_received`, `investigating`, `retrieving`, `proposing`, `policy_evaluated`,
  `awaiting_approval`, `executed`, `closed`, `unresolved`, `rejected_input`, `superseded`.

## 5. The safety rules you can rely on (and must not break)

1. A **real grid event is never "repaired"**: `quarantine_channel` and `advisory_estimate` are refused by the contract while any
   grid-family hypothesis is open, even if the detector is confident and wrong.
2. **Mutating actions** are never proposed while several hypotheses are open.
3. **"Do nothing"** is a valid proposal only for a `normal` verdict or one supported benign cause.
4. A hypothesis is ruled out only by **independent evidence** (another meter) or a **violated physical relation**. Five
   residuals from one meter are one source. A failed or unsupported check rules out nothing.
5. **No accusation:** a suspected falsification always goes to a human; no text says "fraud" or "theft".
6. Bounds: at most 3 checks, 5 failed tool attempts, 8 LLM calls, 180 s deadline (30 s reserve).

## 6. Change process

A new **optional** field is a minor version (2.1.0), compatible. A change of meaning, type or enum is a major version
(3.0.0) announced before merge. After any change: `python scripts/build_examples.py && python scripts/export_schemas.py`
then `pytest`. Never copy a schema into your repo: depend on the package.

**2.1.0 (2026-11-08), additive:** `GridContext`, `GridNeighbour`, `Relation`, `UpstreamRef`, `CheckCapabilities`,
`CheckCapability`, `WindowManifest`, `EstimateRequest`, `EstimateResult`, `CaseReference`; `CaseCandidate.signature` (reduced
keys only, validated). Semantics of `neighbours_normal`, `balance_ok`, `load_context` narrowed (table §3.C) after
measurement. No field removed, no type changed.

**2.2.0 (2026-11-10), additive:** `NodeContext` and its parts (`NodeAsset`, `NodeMeter`, `MeasuredChannel`,
`MeterLocation`, `MeterClass`, `Boundary`, `Branch`, `NodeNeighbour`, `ZoneSubgraph`, `BusRef`, `ExternalGrid`,
`LoadModel`, `Provenance` and enums `AssetType`, `PhaseConnection`, `Phase`, `Unit`, `ChannelKind`);
`MeasurementQuery`, `MeasurementSeries`, `MeasurementBatch`, `MeasurementQuality`; `LawRequest`, `LawResult`,
`LawReport`, `LawStatus`; tool name `evaluate_laws`; optional `unit` on `PhysicsCheckV1`; helper
`shared_path_impedance`, `path_to_source`; `MeasuredChannel.derived_from` (a law on a channel computed from its own
sources is not evidence); optional `PolicyRequest.consequence_grade` (`none` | `overload`, from the thermal law L12;
policy-1.2 sends data repairs to a person during an overload); `evaluate_laws` in the default allowed tools. No field
removed, no type changed; a 2.1.0 message is still valid.

**2.3.0 (2026-11-10), additive:** optional `VerdictV1.attribution` (`ExplanationArtifact`, same node and incident);
the agent also accepts a late artifact at `POST /v1/attributions`. A 2.2.0 verdict is still valid.
`law_requirements` (helper, no message change): L7 is checkable with the zone model alone (boundary voltage, zone
impedances, the members' flows), without neighbours; the neighbour count only gates its fallback. A small zone (a
junction meter and one neighbour) now gets L7.

## 7. Decisions the team must settle before integration

| # | Question | Our recommendation |
|---|---|---|
| 1 | May `flag_sample` run automatically on a **physical event**? Report Table 15 says yes; the Phase 1 `GOVERNANCE.md` says no | Follow the report (a flag is reversible and keeps the raw value) |
| 2 | Time step of detection on the published dataset (15 min) versus 1-minute windows | A dedicated 8-step model, reported separately |
| 3 | Scope tokens are signed by the agent with `EM_HMAC_SECRET`. A service that wants to verify them needs the secret or a verify endpoint | Share the secret through your secret store; or call the agent |
| 4 | Real executor and approval service replace the agent's in-repo sandbox executor and test doubles | Governance owner |
| 5 | Replace Phase 1 `policy.route` / `action_hash` by the per-action evaluation and the canonical hash | Governance owner, with §3.E as the acceptance table |
| 6 | Queue transport for events (today: HTTP) | Postgres outbox, as in the plan |
| 7 | Who serves the grid context? The report (7.4) makes Neo4j authoritative, the 2.0.0 contract gave `/context` to C | D serves `GridContext`; C serves `CheckCapabilities`; `AssetContext` kept for compatibility (built from both) |
| 8 | LLM tier: the Groq free tier (200 000 tokens/day) is exhausted by ~25 investigations with the LLM | Paid tier or a local model for the pilot; the layer falls back to templates and the rules order when the quota is gone (measured 2026-11-08) |
| 9 | Who produces SHAP/LIME attributions, and who builds the operator interface? | Decided 2026-11-10: SHAP/LIME = ML owner (as `ExplanationArtifact`); operator interface = agent owner |
| 10 | Physical laws need the node context and measurements: who serves them? | Decided 2026-11-10: GraphRAG/backbone owner serves `NodeContext` and the measurement store; the agent owner evaluates the laws |
