# A trust layer you can watch working — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The detector visibly predicts on every house at every step, the agent tests the model's suspect and finishes its cases, a person decides only what needs a person, approved inspections come back (simulated, labelled), and a live scorecard measures it all.

**Architecture:** Additions to the existing services. The stream (replay service) publishes every house's verdict and runs on the wall clock; the agent gets the model's suspect as a lead, a "not finished yet" guard and new physics rules; a new basis `model_confirmed` lets confirmed meter faults close automatically; a new inspection service holds the truth (R10) and plays the inspector; the platform shows scores, the triage split and the scorecard.

**Tech Stack:** Python 3.14, FastAPI, pydantic, pandas, XGBoost (unchanged), Groq LLM agent, SQLite stores, vanilla ES modules.

**Spec:** `docs/superpowers/specs/2026-11-27-trust-layer-that-finishes-design.md`

## Global Constraints

- Nothing the agent has today is removed: LLM tool choice, Graph RAG (Neo4j context and explorer, Qdrant case retrieval), laws, checks and their measured rules, rival families, claim checking.
- The truth (v3 labels, visitor injections) is read only by the inspection service; the agent package and the stream service never import `benchmark/v3_labels.py` and never receive per-case truth.
- Existing check effects are never loosened; new rules are added beside them.
- Behaviour thresholds live in `agent/configs/` or `services/configs/` (`agent/tests/test_no_scripting.py`).
- The policy principle is unchanged: reversible data actions automatic, `request_inspection` and asset changes human.
- Every new step writes to the hash-chained audit; API keys are never printed or committed.
- Contract changes are additive and bump `CONTRACT_VERSION` (2.5.0 → 2.6.0).
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`; files are written with LF endings.
- Test commands: agent `cd agent && ../.venv/Scripts/python -m pytest -q -p no:warnings <files>`; services `cd services && ../.venv/Scripts/python -m pytest -q -p no:warnings <files>`. Never run `tests/test_live_groq.py` or `tests/test_agent_live.py` as part of a task.

## Review Focus

- A case with no model suspect (physics-only, or a verdict without `hypotheses`) must investigate exactly as today: no lead section, no guard loop. → Task 4 and Task 5 tests.
- The "not finished yet" guard fires at most once per investigation and never on the forced last turn or with no check budget left. → Task 5 tests.
- A visitor's Try it case whose injection is on a house that also has a v3 label in the window: the inspection reports the injection, not the label. → Task 9 test.
- The stream restarting at the end of the range must not re-open Try it rows or clear overlays of a run still in progress, and the random start must leave at least the configured remaining range. → Task 3 tests.
- The scorecard on an empty run (no cases) answers zeros, not an error, and never exposes per-case truth. → Task 10 tests.

---

### Task 1: The detector's explanations attach to their verdicts

**Files:**
- Modify: `services/energymind_services/detector/runtime/raw_stream.py` (`_artifact`)
- Test: `services/tests/test_raw_stream.py`, `agent/tests/test_attribution.py` (create if absent)

**Interfaces:**
- Produces: every artifact from `RawStreamPlugin.explain` has `input_hash == ` the `content_hash` of the verdict it explains, and the same `model_run_id` after `RunIdentity.apply`.

- [ ] **Step 1: Write the failing tests**
  - services `test_an_artifact_names_the_verdict_it_explains`: score a flagged row, explain it; assert `artifact["input_hash"] == verdict["content_hash"]` and `artifact["model_run_id"] == verdict["model_run_id"]`.
  - services `test_a_minted_run_id_reaches_verdict_and_artifact_alike`: `RunIdentity(...).apply` on both gives equal `model_run_id`.
  - agent `test_a_streamed_artifact_attaches_to_its_incident`: ingest a verdict through `/v1/verdicts`, post its artifact (input_hash = content_hash) to `/v1/attributions`; assert 202 and the incident's `attributions[node]` is set.
- [ ] **Step 2: Run** → the first test fails (hashes differ).
- [ ] **Step 3: Implement**: `_artifact` sets `input_hash` to `v["content_hash"]` (the verdict's identity; the feature-vector digest moves to an `input_digest` field only if the contract allows extra fields — otherwise dropped). Keep `model_run_id` from `v`.
- [ ] **Step 4: Run** both suites' files → PASS.
- [ ] **Step 5: Commit** `fix(detector): explanation records name the verdict they explain (no more 404)`.

### Task 2: Every house's verdict, every step

**Files:**
- Modify: `services/energymind_services/detector/runtime/raw_stream.py` (`_verdict` for normal rows), `services/energymind_services/detector/runtime/stream.py` (`clock_mode` progress), `services/energymind_services/replay/app.py` (`_progress` keeps `scores` and `strip`)
- Test: `services/tests/test_detector_runtime.py`, `services/tests/test_replay_service.py`

**Interfaces:**
- Produces: normal verdicts also carry `probs` and `confidence` (top probability). Each `clock` progress event carries `scores: {house_id: {"label": str, "p": float, "fault": str | None, "top": [{"feature", "contribution"}] (flagged only, up to 3)}}` and `scored_at` (wall clock ISO). Replay status exposes `scores` and each strip entry keeps `scores`.

- [ ] **Step 1: Failing tests**: `test_every_house_is_published_at_every_step` (3 fake houses, one flagged → `scores` has 3 entries, the flagged one with `fault` and `top`); `test_normal_verdicts_keep_their_probability` (raw stream normal verdict has `probs` summing to 1 and `confidence`); replay `test_status_exposes_the_latest_scores`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** `fault` is the verdict's first `hypotheses` entry. **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(stream): every house's verdict at every step, on the status`.

### Task 3: The clock on the wall clock, a random start, restart at the end

**Files:**
- Modify: `services/energymind_services/replay/app.py` (`Runner.start`, `Runner._run`), `services/configs/detector_runtime.yaml` (`clock.min_remaining_hours: 48`, `clock.restart_at_end: true`)
- Test: `services/tests/test_replay_service.py`

**Interfaces:**
- Produces: `Runner.start` without `from` picks a random step in `[live_range.from, live_range.to - min_remaining_hours]` (seedable via `random.Random`, injected for tests); status `range.from` shows it. When `clock_mode` returns with the range done and not stopped and `restart_at_end`, `_run` starts again at a new random point without calling `tryit.new_stream()` (only a user-started stream clears overlays) and keeps `state["runs"]` += 1.

- [ ] **Step 1: Failing tests**: `test_a_stream_starts_at_a_random_point_leaving_enough_range`, `test_two_starts_differ`, `test_the_stream_restarts_at_the_end_of_the_range`, `test_a_restart_keeps_try_it_rows_and_overlays`, `test_a_stopped_stream_does_not_restart`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(clock): each run starts somewhere different and the feeder never ends`.

### Task 4: The model's suspect as a lead; `model_confirmed`; disagreements

**Files:**
- Modify: `agent/configs/reasoning.yaml` (new `model_leads:` section), `agent/energymind_agent/case/catalog.py` (load it), `agent/energymind_agent/harness/case_file.py` (`render`: a "## The model's suspect" section), `agent/energymind_agent/engine/investigation.py` (after a check result), `agent/configs/policy.yaml` (`version: policy-1.5`; `model_confirmed` not in `flag_only_bases`)
- Test: `agent/tests/test_model_lead.py`

**Interfaces:**
- Produces: `REASONING.model_leads: dict[str, ModelLead]`, `ModelLead(check: str, confirms: str, contradicts: str)`; initial entries `frozen_or_dropout → frozen_run (frozen_confirmed / not_frozen)`, `delay_or_replay → replay_match (replay_confirmed / no_replay)`, `sensor_noise → noise_level (noise_high / noise_normal)`, `phase_imbalance → phase_balance (phase_unbalanced / phase_balanced)`.
- Produces: state keys `model_suspect: str | None` (verdict `hypotheses[0]`), `lead_basis` may become `"model_confirmed"`, `model_disagrees: bool`; audit entries `{"type": "model_lead_tested", "suspect", "check", "outcome", "result": "confirmed" | "contradicted"}`.

- [ ] **Step 1: Failing tests**:
  - `test_the_case_file_names_the_models_suspect_and_its_check` (render contains the suspect, its confidence and `frozen_run`);
  - `test_no_lead_section_without_a_suspect` (physics-only case renders as today);
  - `test_a_confirming_check_lifts_model_only_to_model_confirmed` (Env with `frozen_or_dropout` verdict, check outcome `frozen_confirmed` → `lead_basis == "model_confirmed"`, audit `model_lead_tested` confirmed);
  - `test_a_contradicting_check_records_a_disagreement` (`not_frozen` → `model_disagrees` True, basis stays `model_only`);
  - `test_the_label_still_eliminates_nothing` (rule 0: initial hypotheses unchanged by the lead);
  - `test_policy_lets_model_confirmed_run_reversible_actions` (`evaluate_action` with `lead_basis="model_confirmed"`, `quarantine_channel`, conf 0.95 → not "review" for the basis reason).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** The lead is information in the case file only; it never touches hypothesis status. **Step 4: Run** the new file plus `tests/test_no_scripting.py tests/test_policy*.py` → PASS.
- [ ] **Step 5: Commit** `feat(agent): the model's suspect is tested first; a confirming check is a new evidence basis`.

### Task 5: "Not finished yet"

**Files:**
- Create: `agent/energymind_agent/case/remaining.py`
- Modify: `agent/energymind_agent/harness/loop.py` (`AgentLoop.step`, where `terminal_payload` returns), `agent/configs/agent.yaml` (`investigation.unfinished_nudges: 1`)
- Test: `agent/tests/test_unfinished.py`

**Interfaces:**
- Produces: `checks_that_could_rule_out(state: dict) -> list[str]`: checks in `state["supported_checks"]`, not in `state["used_checks"]`, with an effect whose `eliminates` (groups expanded) contains an open hypothesis kind; sorted for determinism.
- Produces: `CaseFile.unfinished_nudges: int`; audit `{"type": "agent_not_finished", "checks": [...]}`.

- [ ] **Step 1: Failing tests**: `test_a_submission_with_a_useful_check_left_is_returned_once` (fake LLM submits on turn 1; loop returns `done=False` with a nudge naming `frozen_run`; second submission accepted); `test_no_nudge_when_no_check_could_rule_anything_out`; `test_no_nudge_on_the_forced_last_turn`; `test_no_nudge_when_the_check_budget_is_spent`; `test_checks_that_could_rule_out_expands_groups`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** The nudge text lists the checks and the open causes they could rule out, and says it may still submit if it judges them irrelevant. **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(agent): a submission with a useful check left is returned once`.

### Task 6: New rules from certain physics

**Files:**
- Modify: `agent/configs/reasoning.yaml` (`laws:` effects, beside the existing ones, each with a comment giving the physical reason)
- Test: `agent/tests/test_physics_rules.py`

**Interfaces:**
- Produces: law effects consumed by the existing `update_hypotheses` / `apply_physics_evidence`; no code change unless a rule needs an outcome the law engine does not report (then stop and report).

- [ ] **Step 1: Failing tests**, one pair per rule added (fires / must not fire), on law reports shaped like case `INC-FDR-1.run-bf5cc90c2a-2-0090` (house voltage zero on all phases, `L4_zone_balance_p verified`, `L6_branch_kvl violated`, `L7_voltage_sensitivity violated`): at least `test_zero_voltage_with_power_still_drawn_rules_out_an_outage_of_that_house` and its negative `test_zero_voltage_and_zero_power_keeps_outage_open`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** only rules that are physically certain (the spec's bar); existing effects untouched (`git diff` of `reasoning.yaml` shows additions only). **Step 4: Run** the new file plus `tests/test_hypotheses*.py` → PASS.
- [ ] **Step 5: Commit** `feat(reasoning): rules from certain physics, beside the measured ones`.

### Task 7: Triage — the agent closes what is confirmed, a person gets the rest (after Task 8)

**Files:**
- Modify: `agent/energymind_agent/case/proposal_builder.py` (`select_actions`), `agent/energymind_agent/engine/core.py` (pass `model_disagrees`), `agent/energymind_agent/service/app.py` (after an investigation closes on `model_confirmed` with no human action, call `record_outcome` with `source="check_confirmed"`, `reviewer_id="agent"`, the confirmed cause: the candidate card of spec 5.7)
- Test: `agent/tests/test_triage.py`

**Interfaces:**
- Consumes: `lead_basis`, `model_disagrees` (Task 4).
- Produces: `select_actions(..., model_disagrees: bool = False)`; reason code `"model_disagrees"` (add to the contract's escalation reasons in Task 8 if it is an enum there; else a plain string).

- [ ] **Step 1: Failing tests**: `test_a_confirmed_frozen_meter_closes_without_a_person` (single measurement family, `model_confirmed`, conf 0.99 → actions all `authority: auto`, no `request_inspection`); `test_a_disagreement_goes_to_a_person`; `test_falsified_reporting_still_goes_to_a_person`; `test_recalibration_still_needs_a_person`; `test_below_the_quarantine_gate_it_closes_with_a_flag`; `test_ambiguous_families_still_go_to_a_person`; `test_a_case_the_agent_closes_on_a_check_makes_a_candidate_card` (needs Task 8's `check_confirmed`: run Task 8 first if executing out of order).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** the new file plus `tests/test_proposal*.py tests/test_policy*.py` → PASS.
- [ ] **Step 5: Commit** `feat(triage): confirmed reversible meter faults close alone; disagreements reach a person`.

### Task 8: Contract 2.6.0 — simulated inspections and the card's origin

**Files:**
- Modify: `contracts/energymind_contracts/common.py` (`CONTRACT_VERSION = "2.6.0"`), `contracts/energymind_contracts/outcome.py` (`ReviewedOutcome.source` gains `"simulated_inspection"` and `"check_confirmed"`; `CaseCandidate.origin: Literal["reviewed", "simulated_inspection", "check_confirmed"] = "reviewed"`), `agent/energymind_agent/coordination/curation.py` (accepts both, sets `origin`), `services/energymind_services/cases/app.py` (stores `origin` on the case; `_reference` and `/v1/cases/events` carry it)
- Test: `contracts/tests/`, `agent/tests/test_quality_and_curation.py`, `services/tests/test_approvals_cases.py`

**Interfaces:**
- Produces: `curate(outcome with source="simulated_inspection")` → `CaseCandidate(origin="simulated_inspection")`; published cards and events carry `origin`.

- [ ] **Step 1: Failing tests**: contract round-trip of the new values; `test_a_simulated_inspection_makes_a_marked_candidate`; `test_a_check_confirmed_case_makes_a_marked_candidate`; `test_the_library_keeps_the_origin_on_the_published_card`; `test_simulated_ground_truth_is_still_refused_outside_the_benchmark`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** contracts, agent and services files → PASS.
- [ ] **Step 5: Commit** `feat(contracts): 2.6.0 - simulated inspections and the card's origin`.

### Task 9: The inspection service and the simulated inspector

**Files:**
- Create: `services/energymind_services/inspection/__init__.py`, `services/energymind_services/inspection/app.py`, `services/configs/inspection.yaml` (`delay_s`, `poll_s`, `fault_to_cause` map from v3 fault names to `HypothesisKind`, `nothing_found` wording)
- Modify: `agent/energymind_agent/infra/config.py` (`inspector_api_key`), `agent/energymind_agent/service/app.py` (role `inspector`; `GET /v1/inspections?status=open`, `POST /v1/inspections/{ticket_id}/report`), `agent/energymind_agent/infra/store.py` (`inspection_report(ticket_id, finding: dict)`), `agent/scripts/run_stack.py` (start the service on base+8, keys `INSPECTOR_KEY`, env for the replay admin URL), `services/energymind_services/benchmark/v3_labels.py` (docstring: the inspection service is the one service allowed, the agent never calls it)
- Test: `services/tests/test_inspection.py`, `agent/tests/test_inspection_report.py`, `agent/tests/test_truth_never_reaches_the_agent.py`

**Interfaces:**
- Produces (inspection service): `truth(house: str, start: datetime, end: datetime) -> {"finding": HypothesisKind | None, "source": "injection" | "dataset", "detail": str}` (injection first, via `GET {replay}/v1/replay/injections` with the admin key; else `v3_events`); a worker loop every `poll_s` that reports tickets older than `delay_s`; `GET /v1/evaluation` (inspector key) → aggregates `{"closed_by_agent": n, "correct": n, "wrong": n, "unknown": n}` computed from the agent's events (read key), never per-case truth.
- Produces (agent): the report route writes audit `{"type": "inspection_reported", "ticket_id", "incident_id", "finding", "simulated": true, "confirmed": bool}` (`confirmed` = finding among the case's non-eliminated causes), marks the ticket `reported`, and when `finding` is a cause calls `record_outcome` with `ReviewedOutcome(source="simulated_inspection", reviewer_id="simulated-inspector", verified_cause=finding)` on the investigation from `store.threads_of(incident_id)[-1]`.

- [ ] **Step 1: Failing tests**: `test_truth_prefers_the_visitors_injection`; `test_truth_from_the_dataset_label`; `test_nothing_found_when_no_label`; `test_the_worker_reports_only_after_the_delay`; `test_evaluation_returns_aggregates_only`; agent `test_a_report_closes_the_ticket_and_makes_a_marked_candidate`; `test_a_report_needs_the_inspector_key`; `test_truth_never_reaches_the_agent` (no module under `agent/energymind_agent` imports `v3_labels` or the inspection service; no agent tool name contains `truth` or `inspection_report`; the stream service package does not import `v3_labels`).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** the three files plus `agent/tests/test_run_stack.py` → PASS.
- [ ] **Step 5: Commit** `feat(inspection): the simulated inspector closes the loop; the truth stays out of the investigation`.

### Task 10: The scorecard

**Files:**
- Create: `agent/energymind_agent/service/scorecard.py`
- Modify: `agent/energymind_agent/service/platform.py` (`GET /v1/platform/scorecard`), `agent/energymind_agent/service/replay_app.py` (read-only answer from the recorded audit)
- Test: `agent/tests/test_scorecard.py`

**Interfaces:**
- Produces: `scorecard(audit_rows: list[dict], evaluation: dict | None) -> dict` with `{"cases", "closed_by_agent", "to_a_person": {"total", "by_reason": {...}}, "inspections": {"confirmed", "contradicted", "pending"}, "model": {"tested", "confirmed", "contradicted"}, "seconds_to_decision": {"median", "n"}, "evaluation": evaluation}`; the route fetches `evaluation` from the inspection service (`EM_INSPECTION_URL`, inspector key) and degrades to `None` with a reason.

- [ ] **Step 1: Failing tests**: `test_an_empty_run_scores_zeros`; `test_counts_from_a_recorded_trail` (a hand-built audit with one auto-closed case, one escalated, one inspection confirmed); `test_the_route_survives_the_inspection_service_down`; `test_the_replay_answers_the_scorecard`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(platform): the scorecard, measured in the open`.

### Task 11: The screens

**Files:**
- Modify: `agent/energymind_agent/service/static/platform/js/feeder.js` (a verdict ring per house: label colour, top probability; pulse on change), `main.js` (status line in wall-clock time with the "simulated feeder" note; strip from `scores`; the "handled by the agent / waiting for you" split; compact scorecard), `stage.js` (case story in order: the model's suspect and SHAP → the check that tested it → ruled out by what → how it ended, with "Inspection (simulated)" and confirmed/contradicted), `results.js` (full scorecard beside the held-out scores), `noosphere.js` (the "from a simulated inspection" mark on candidates and cards), `index.html`, `app.css`
- Test: `agent/tests/test_platform.py` (served assets contain the new hooks), manual check in the browser pane

**Interfaces:**
- Consumes: replay status `scores`, `scored_at` (Task 2/3); `/v1/platform/scorecard` (Task 10); trace types `model_lead_tested`, `agent_not_finished`, `inspection_reported` (Tasks 4, 5, 9); card `origin` (Task 8).

- [ ] **Step 1: Failing test**: `test_the_platform_page_carries_the_new_panels` (index/JS contain the scorecard and split hooks).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** in the existing style (tokens, type, mimic board); no 2018 time on screen except on hover. **Step 4: Run** → PASS; open the platform in the browser pane at 1440 px and 375 px: rings move every step, the split and scorecard show, a case page tells the story in order.
- [ ] **Step 5: Commit** `feat(platform): the model on every house, the triage split, the case story, the scorecard`.

### Task 12: Deliverables, both suites, a live walk

**Files:**
- Modify: `docs/demo-script.md`, `README.md`; Create: `docs/report/workflow-and-escalation.md`
- Test: both full suites

- [ ] **Step 1:** Rewrite the demo script for the new flow (an alarm the agent closes alone; one that reaches a person; the inspection coming back; the scorecard; Try it), README (what the platform does; the simulated inspection and why it cannot leak; simulated cards come from the dataset's answer key), report section (complete workflow, escalation logic, scorecard numbers from a recorded run).
- [ ] **Step 2:** Run both full suites (agent without the two live-model files; services with physics) → PASS.
- [ ] **Step 3:** Restart the stack; in the browser pane watch: every house's ring moving, one case closed by the agent, one escalated, approve its inspection, see the simulated finding close it, the scorecard update, a marked card under review.
- [ ] **Step 4: Commit** `docs: the demo, README and report for the trust layer that finishes`.
