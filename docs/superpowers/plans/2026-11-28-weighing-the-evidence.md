# Weighing the evidence — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every case carries a measured probability per cause; a meter/data fault that reaches a calibrated threshold closes alone with the reversible flag; the agent is told which check would tell it the most.

**Architecture:** The detector adds its per-cause probabilities to each flagged verdict's free `window` dict; a pure `belief` module turns them into a prior and updates it with the measured likelihood tables of every check and law; the engine keeps the belief in the case state and audits each update; triage closes on it under a policy threshold calibrated offline on held-out labelled events; the platform shows the probabilities.

**Tech Stack:** Python 3.14, pandas, numpy, FastAPI, the existing agent engine and services; vanilla ES modules.

**Spec:** `docs/superpowers/specs/2026-11-28-weighing-the-evidence-design.md` (section 6 holds the user's decisions and the calls).

## Global Constraints

- Hard rules first: a cause a measured rule eliminated stays at 0; the belief never revives it.
- Closing alone runs only `flag_sample`; never for: label `unresolved`, a label pointing to the other family, a model/evidence disagreement, a calibration kind (sensor_drift, sensor_bias, sensor_scale) leading, falsified reporting at or above `belief.falsified_alert`, no supported answer on the case, an untabled cause leading.
- Wrong-closure limit 10 %; time box about 1.5 days; if no threshold meets it, `close_min` = 1.0 and Task 6 adds fallback A.
- Thresholds and constants in `agent/configs/policy.yaml` (`belief:` section) or `agent/configs/agent.yaml`; `agent/tests/test_no_scripting.py` must stay green.
- Labels are read only in `services/energymind_services/benchmark/` (R10); nothing at run time reads them.
- No extra LLM call; the belief is arithmetic.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`; LF line endings.
- Test commands: agent `cd agent && ../.venv/Scripts/python -m pytest -q -p no:warnings <files>`; services `cd services && ../.venv/Scripts/python -m pytest -q -p no:warnings <files>`; never the two live-Groq files.

## Review Focus

- A verdict without `cause_probs` (older producers, physics-only cases) must start from a uniform prior and never crash. → Task 2 test.
- An outcome never observed under a cause must stay possible (smoothing), and a check/law with no table must leave the belief unchanged. → Task 2 tests.
- All open causes eliminated but one, or every cause's weight at 0 after updates, must not divide by zero. → Task 2 test.
- The belief must survive a checkpoint round-trip (state is JSON) and a resume. → Task 3 test.
- A calibration run with too few held-out events must write `close_min = 1.0` with the reason, never a threshold from a handful of cases. → Task 5 test.

---

### Task 1: The detector's per-cause probabilities on the verdict

**Files:** Modify `services/energymind_services/detector/v3_verdict.py` (`to_verdict`), `services/energymind_services/detector/runtime/raw_stream.py`; Test `services/tests/test_raw_stream.py`, `services/tests/test_v3_labels.py` (or the existing v3 verdict test file).

**Interfaces:** Produces `verdict["window"]["cause_probs"]: dict[str, float]` — each of the model's class probabilities `p_<type>` added to the agent cause of `TYPES[type]` (first cause, channel suffix dropped), plus `"normal"` = the model's normal probability; values sum to 1 (±1e-6).

- [ ] **Step 1: Failing tests:** `test_a_flagged_verdict_carries_the_models_cause_probabilities` (v3 window: keys ⊆ agent causes ∪ {"normal"}, sum 1, the verdict's `hypotheses[0]` kind has the largest non-normal share); `test_cause_probs_fold_two_classes_into_one_cause` (pure: `meter_frozen` and `meter_dropout` both add to `frozen_or_dropout`).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** in `to_verdict` (it already has the row). **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(detector): the model's per-cause probabilities ride on the verdict`.

### Task 2: The belief module

**Files:** Create `agent/energymind_agent/case/belief.py`; Modify `agent/configs/agent.yaml` (`belief:` `prior_floor`, `alpha`), `agent/energymind_agent/infra/runtime_config.py`; Test `agent/tests/test_belief.py`.

**Interfaces (produces):**
- `NO_FAULT = "no_fault"` — the one combined state for the model's normal share and the clean-data causes (`REASONING.clean_data_is`).
- `load_tables() -> dict[str, dict[str, dict[str, int]]]` — `{check_or_law: {outcome: {cell: count}}}` from `check_power.yaml` and `law_power.yaml` `observed`.
- `prior(hyps: list[c.Hypothesis], cause_probs: dict | None, *, floor: float) -> dict[str, float]` — keys: open causes (by kind, clean-data kinds merged into `NO_FAULT`); a cause gets its `cause_probs` share, causes the model does not name share `floor`; `None` → uniform; normalised.
- `update(belief: dict, source: str, outcome: str, channel: str | None, *, alpha: float, tables=None) -> dict` — multiplies each state by `P(outcome | state)`; cell lookup: `"kind:channel"` when the case channel matches, else `"kind"`, `NO_FAULT` uses `none:<channel>`; Laplace smoothing; an untabled state gets the mean likelihood of the tabled states for that outcome; an unknown source returns `belief` unchanged; renormalised; if every weight is 0 returns the input unchanged.
- `drop(belief, eliminated: set[str]) -> dict` — eliminated kinds to 0, renormalised.
- `tabled(kind) -> bool` — the kind has at least one cell in any table.
- `best_checks(belief, candidates: list[str], channel, *, alpha) -> list[tuple[str, float]]` — candidates ranked by expected entropy reduction (expected over outcomes, weighted by the current belief), highest first.

- [ ] **Step 1: Failing tests** (one each): uniform prior without `cause_probs`; prior merges clean-data kinds into `NO_FAULT`; `frozen_confirmed` from `frozen_run` raises `frozen_or_dropout` above 0.9 from a 0.5 prior; an unseen outcome leaves every state > 0; unknown source unchanged; untabled state gets the mean likelihood; all-zero guard; `drop` zeros and renormalises; `best_checks` ranks `frozen_run` above `phase_balance` for a frozen-vs-no-fault belief.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** plus `tests/test_no_scripting.py` → PASS.
- [ ] **Step 5: Commit** `feat(agent): weigh the evidence with the measured tables`.

### Task 3: The engine keeps and shows the belief

**Files:** Modify `agent/energymind_agent/engine/intake.py` (prior after `hypotheses_initial`), `engine/investigation.py` (after each check result and each law result: `drop` the eliminated, `update`, audit), `harness/case_file.py` (a "## The evidence weighs" section: top causes with probabilities, and "the check expected to tell you most: X"), `engine/agentic.py` (the "not finished yet" nudge lists checks in `best_checks` order); Test `agent/tests/test_belief_engine.py`.

**Interfaces:** state `belief: dict[str, float]`; audit `{"type": "belief_updated", "incident_id", "source", "outcome", "top": [[state, p], ...]}` (top 4, rounded to 3 decimals); state `supported_answers: int` (checks with `check.supported` true plus laws verified/violated).

- [ ] **Step 1: Failing tests:** a frozen-meter Env case ends with `belief["frozen_or_dropout"]` the largest and audited updates; a physics-only case has a uniform-start belief; the belief survives the checkpoint (resume an Env case, belief equal); the case file shows the weighing section and a best check; the platform feed and the console have a sentence for `belief_updated` (`test_platform.py`, `test_console.py` stay green).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** (sentences in `trail.js` and `energymind_testbench/static/console.js`). **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(agent): every case carries the weighed evidence`.

### Task 4: Closing on the weighing

**Files:** Modify `agent/configs/policy.yaml` (`belief: {close_min: 1.0, falsified_alert: 0.05, min_supported_answers: 1, source: none}` — `close_min` stays 1.0 until Task 5 writes the measured value), `case/proposal_builder.py` (`select_actions(..., belief=None, supported_answers=0)`: the new first branch per the Global Constraints), `case/inquiry.py`, `engine/core.py` (pass them), `service/cards.py` (a weighed closure makes a card, origin `weighed`), `contracts/energymind_contracts/outcome.py` + `grid.py` (origin and source gain `weighed`; still 2.6.0, unreleased), `contracts/docs/MESSAGES.md` (regenerated, LF); Test `agent/tests/test_triage_belief.py`, `contracts/tests/test_contracts_v26.py`.

**Interfaces:** `select_actions` returns `["flag_sample"]`, status `proposed`, reason `none` on a weighed closure, and the plan carries `weighed: (cause, p, close_min)` for the explanation and the page.

- [ ] **Step 1: Failing tests:** closes at `close_min` with a supported answer; not without a supported answer; not for `unresolved`, the other family's label, a disagreement, a calibration kind, falsified at the alert level, an untabled leader; `close_min` 1.0 never closes; a weighed closure makes a `weighed` card.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** plus `test_triage.py test_builder.py test_policy.py ../contracts/tests` → PASS.
- [ ] **Step 5: Commit** `feat(triage): a case closes alone when the weighed evidence is strong enough`.

### Task 5: Calibrating the threshold on held-out events

**Files:** Create `services/energymind_services/benchmark/belief_calibration.py`, `services/tests/test_belief_calibration.py`; Output `results/agent/belief_calibration.json`; Modify `agent/configs/policy.yaml` (`belief.close_min`, `belief.source`), `agent/tests/test_config_pins.py` if pinned.

**Interfaces:** `calibrate(events: list[dict], *, limit: float, thresholds: list[float], min_closures: int) -> dict` (pure: each event `{"block", "truth", "posteriors_by_threshold_input"...}` → per threshold `{"closed": n, "wrong": n, "wrong_share": x}`, chosen `close_min`, `reason`); `main()` builds the events: v3 labelled events in the detector's val and test blocks only (`split` field), per event the detector re-run for `cause_probs`, the agent's cause list, the law screen and the two best checks by `best_checks` (Task 2), likelihood tables re-counted leaving the event's block out.

- [ ] **Step 1: Failing tests (pure `calibrate`):** picks the smallest threshold with `wrong_share ≤ limit` and at least `min_closures`; returns 1.0 with a reason when none qualifies; returns 1.0 when fewer than `min_closures` closures exist at every threshold.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement**, then run `main()` (minutes) and write the JSON. **Step 4: Run** tests → PASS; copy `close_min` and the JSON's sha256 into `policy.yaml`.
- [ ] **Step 5: Commit** `feat(benchmark): the weighing threshold, measured on held-out events`.

### Task 6: Fallback A (only if Task 5 wrote close_min = 1.0)

**Files:** `case/proposal_builder.py`; Test `agent/tests/test_triage.py`.

- [ ] **Step 1: Failing test** `test_a_confirmed_meter_fault_closes_when_only_normal_house_causes_remain`.
- [ ] **Step 2-4:** RED, implement (model_confirmed and the only other open causes are clean-data kinds → flag only), GREEN.
- [ ] **Step 5: Commit** `feat(triage): a confirmed meter fault closes beside normal-house causes only`.

### Task 7: On screen, point 2, README

**Files:** `agent/energymind_agent/service/static/platform/js/stage.js` (bars per cause with the threshold; "Closed by the agent" only when an action ran; weighed-closure sentence), `results.js` (calibration summary), `main.js` (scoreline wording "was among the causes the agent kept"), `service/scorecard.py` (count `closed_by_weighing`), `app.css`; the English conclusion (find where case `…0090` got French: `settings.language` default and/or the agent prompt; make English the default); `README.md` (section "Inspiration" with the sources from the brainstorm); Test `agent/tests/test_platform.py`, `test_scorecard.py`, a test that the default conclusion language is English.

- [ ] **Step 1: Failing tests** for the scorecard count, the English default, and the served page hooks (bars, threshold, wording).
- [ ] **Step 2-4:** RED, implement, GREEN.
- [ ] **Step 5: Commit** `feat(platform): the weighed evidence on screen; English conclusions; inspiration in the README`.

### Task 8: Suites, live check, review

- [ ] Both full suites green; restart the platform; on the live run, count closed-by-weighing cases and wrong-looking ones; final whole-branch review by a fresh reviewer; one fix pass; push `phase2`.
