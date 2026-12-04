# Handoff: the live data stream and the agentic investigation, and how to bring both to your version

This is written for a teammate whose version of EnergyMind is ahead of ours in some parts, but whose agentic
investigation does not work and who has no live data stream. It explains how ours works, file by file. It says which
parts are the essence, and how to rebuild them in your codebase whatever its shape. It also lists every trap we fell
into, so you can skip them.

Repository: https://github.com/sahraouiadem/sypen, branch `phase2`. Every path below is relative to it.

**The one idea to keep in mind.** The stream and the agent are one system:
- The stream turns readings into **one case at a time**.
- It tells the agent **where "now" is in the data**.
- It **waits** for the agent before it opens the next case.
- The agent reads the grid **at that "now"**, never in the future.

An agent with no stream has nothing well-formed to investigate. A stream with no agent just floods a queue. Build them
together.

---

## 0. Order of work (the short version)

1. Make your detector produce **one verdict per house per step** in the format of section 2 (or adapt ours to yours).
2. Build the **stream** (section 3):
   - score one step at a time on a clock;
   - group alarms into events;
   - post one event at a time;
   - wait for the agent;
   - map data time to live time.
3. Build the **agent's intake and investigation loop** (section 4):
   - receive a verdict;
   - start an investigation in the background;
   - expose its state;
   - make the LLM call tools, one turn at a time.
4. Give the agent **evidence tools whose answers move causes only through measured rules** (section 5). Never move
   them through the LLM's text.
5. Add the **policy and the human decision** (section 6).
6. Measure: the studies that back every rule (section 7).
7. Use the debugging checklist (section 9) whenever "the agent does nothing" or "every case fails".

You can run ours side by side at any point (section 10). Comparing what your stream posts with what ours posts is
the fastest way to find the gap.

---

## 1. The picture

```
 raw readings (houses + transformer + references)
        |
        v
 [detector runtime]  services/energymind_services/detector/runtime/raw_stream.py
   scores ONE 15-min step for every house  ->  one VerdictV1 per house (normal or not)
        |
        v
 [stream driver]     services/energymind_services/detector/runtime/stream.py   (StreamDriver.clock_mode)
   - groups alarms into events (episodes per house, houses close in time = one event)
   - a queue: one event investigated at a time; later steps of the open case are counted, not re-posted
   - before posting: MOUNT the feeder so that the event's end is "now"      -> POST feeder /v1/admin/mount
   - posts the event's verdicts (oldest first) + SHAP/LIME artifacts         -> POST agent  /v1/verdicts, /v1/attributions
   - polls the investigation until it settles                               -> GET  agent  /v1/investigations/{id}
   - the clock: fast while idle, at the measured pace of an investigation while one runs
        |
        v
 [agent service]     agent/energymind_agent/service/app.py  (FastAPI, port 8000)
   POST /v1/verdicts -> validate -> open an incident -> engine.accept() (durable) -> investigate in background
        |
        v
 [engine]            agent/energymind_agent/engine/core.py  (LangGraph StateGraph, checkpointed after every node)
   validate -> plan <-> act (agent loop: ONE LLM turn per step) -> retrieve -> propose -> policy -> dispatch -> await(human)
        |                        |
        |                        +-- tools: node context, grid graph, measurements, physical laws, checks,
        |                            simulation, past cases, SHAP, note, submit_proposal
        v
 [policy]            agent/configs/policy.yaml   deny by default; per-action authority; reversible actions only automatic
 [human]             approve / reject / ask a question; inspections answered by a (simulated) inspector
 [audit]             hash-chained audit.jsonl: every turn, tool call, rule applied, decision
```

Services and ports (`agent/scripts/run_stack.py` starts them all; `--platform` also starts the stream):

| Service | Port | Code |
|---|---|---|
| agent (API + platform UI) | 8000 | `agent/energymind_agent/service/app.py` |
| feeder (measurements, checks, laws, replay mount) | 8101 | `services/energymind_services/feeder/app.py` |
| cases (case library) | 8102 | `services/energymind_services/cases/` |
| approvals | 8103 | `services/energymind_services/approvals/` |
| bench | 8105 | `services/energymind_services/bench/` |
| **replay / stream** | 8106 | `services/energymind_services/replay/app.py` |
| graph (Neo4j grid graph) | 8107 | `services/energymind_services/graph/` |
| inspection (simulated inspector) | 8108 | `services/energymind_services/inspection/app.py` |

---

## 2. What the detector must give the stream

A **plugin** with two calls, and a **source** of rows (see `detector/runtime/raw_stream.py`, classes `V3Plugin` and
`RawStreamSource`; the plugin is opened by `detector/runtime/open.py` from `services/configs/detector_runtime.yaml`):

- `source.rows(start, end, nodes)`: one row per (house, 15-min step) in `[start, end)`. Each row holds the model's
  outputs (per-type probabilities `p_<type>`, the active types `anomalies`, SHAP items) and the model's input features
  (prefixed `f::`).
  - It computes features from **raw readings with enough history before `start`**: ours needs 28 days, 2688 steps.
  - It must give **exactly** what scoring the whole year would give at those steps. We pin this in
    `services/tests/test_v4_bundle.py::test_a_window_with_28_days_of_history_equals_the_whole_year`. If your features
    are not causal (they look ahead), a live stream is impossible: fix that first.
- `plugin.score(rows) -> list[dict]`: one `VerdictV1` dict per row. A normal row still gets a small verdict
  (`label: "normal"`, `probs`, `confidence`), because the platform shows every house's score. It is never posted to
  the agent.
- `plugin.explain(rows, methods)`: SHAP/LIME artifacts (`ExplanationArtifact`) for flagged rows.

`VerdictV1` (`contracts/energymind_contracts/verdict.py`), the fields that matter:

| Field | Meaning |
|---|---|
| `incident_id`, `node_id`, `start`, `end` | one house, one step; times timezone-aware |
| `probs` | `[normal, measurement_problem, physical_event]`, sums to 1 (fold your per-type probabilities into these three families) |
| `label` | `normal`, `measurement_problem`, `physical_event` or `unresolved` (both families close) |
| `confidence` | the model's probability for its label (copied, never changed downstream) |
| `hypotheses` | the agent's cause vocabulary, e.g. `frozen_or_dropout`, `sensor_bias:v`; the map from detector types is `TYPES` in `services/energymind_services/detector/v3_verdict.py` |
| `channels` | the suspect channels (`v`, `p`, `i`, `soc`, `pv`...) |
| `top_features` | SHAP reasons |
| `window.cause_probs` | the model's probability per cause plus `normal`: the start of the agent's weighing |
| `content_hash`, `model_run_id`, `model_version` | identity; a late explanation is matched on node + run id + features hash |
| `proposed_action` | **always empty**: nothing the detector suggests may reach the policy |

`to_verdict()` in `v3_verdict.py` is the whole mapping: about 100 lines, so copy it and change `TYPES` to your types.

---

## 3. The stream (the part you do not have)

File: `services/energymind_services/detector/runtime/stream.py` (534 lines). The live platform uses **`clock_mode`**.
`events_mode` and `realtime_mode` are older modes, kept for scripts.

### 3.1 The loop, one tick = one data step

```
t = start of the live range (a random step, at least 48 h before its end)
while t < end:
    verdicts = score_range(t, t + 15 min)            # every house, this step only
    alarms   = [v for v in verdicts if v.label != "normal"]
    place(alarms)                                    # into the open case, a waiting event, or a new event in the queue
    check_current()                                  # poll the running investigation once (never block on it)
    if nothing is running and the queue is not empty:
        start_next()                                 # mount + post + remember the investigation ids
    publish a status (position, pace, every house's score, the queue, the current case)  -> the platform shows it
    sleep the rest of the tick:
        fast    (clock.quiet_step_s = 5 s)           when no case is open or waiting
        paced   (median of the last 5 investigation times, between 120 s and 600 s) while one runs
        (while sleeping, poll the running case every 2 s so the next one starts as soon as it settles)
    t += 15 min
at the end of the range: start again at a new random step (restart_at_end, restart_pause_s = 2 s)
```

All the settings are in `services/configs/detector_runtime.yaml`, under `stream:` and `clock:`.

### 3.2 Events: what becomes one case

`place()` and `group_events()` (stream.py):
- **Episode**: one house's alarm steps separated by at most `max_gap_steps` (1) normal step.
- **Event**: episodes of different houses within `event_margin_minutes` (30) of each other. One feeder incident gives
  one case, not 13.
- An alarm on a house that is part of the **open** case is **counted, not posted**. It is in the agent's future: the
  agent investigates as of the event's end.
- An alarm that continues a fault already investigated is not reopened.
- Only the newest `windows_posted_per_node` (1) window per house is posted.

**Why this matters to you:** without it, every flagged step becomes its own investigation. You get hundreds of weak
cases, the LLM quota is gone in minutes, and nothing finishes. That was our first version's problem: "I don't want weak
cases to pile up".

### 3.3 The time mount: "now" for the agent

The data is from 2018; the agent runs today. Before an event is posted, the stream calls:

```
POST feeder /v1/admin/mount   {"mount_id": "run-<token>-<k>", "data_t0": <event end, data time>, "live_t0": <now, UTC>}
```

From then on the feeder serves data time `data_t0` as live time `live_t0`
(`services/energymind_services/data/timeline.py`, `ReplayTimeline`: `offset = live_t0 - data_t0`). The verdicts are
posted with their `start`/`end` shifted by the same offset (`_shift`). So when the agent asks for "the last hour"
before its incident, it gets the hour before the event, and it can never read past the event's end.

**If you skip this**, the agent asks for live times that have no data, every tool answers "no data", and every case
ends "could not conclude". That is the most likely reason your agentic system "does not work". Check it first
(section 9).

### 3.4 Posting and waiting

`_post()`:
- POST each verdict as `{"verdict": <shifted verdict>, "source_tz": "<dataset tz>"}` to `agent /v1/verdicts`.
- The answer carries `investigation_id`, or `absorbed: true` when the agent folded it into a running episode.
- Then POST the artifacts to `/v1/attributions`.

`check_current()` polls `GET agent /v1/investigations/{id}` until `state` is one of `stream.wait.settled`:
`awaiting_approval, closed, unresolved, superseded, rejected_input`. It gives up after `wait_s` (720 s) and records
why. The clock never stops for it.

The four HTTP calls are the `Ports` dataclass (stream.py). `http_ports()` in `detector/runtime/__main__.py` wires
them, with API keys from the environment: `EMS_FEEDER_URL`, `EMS_AGENT_URL`, `EMS_DETECTOR_KEY`, `EMS_ADMIN_KEY`.
Because the driver only talks to `Ports`, you can test it with fakes (`services/tests/test_detector_runtime.py`, `test_replay_service.py`).

### 3.5 The service around it

`services/energymind_services/replay/app.py` (port 8106):
- `POST /v1/replay/start` (body `{}`: the dataset's `replay.live_range`, a random start). `run_stack.py --platform`
  calls this at startup.
- `POST /v1/replay/stop`.
- `GET /v1/replay`: state, position, pace, the strip of recent steps with every house's score, the queue and the
  current case. The platform polls this.
- `POST /v1/replay/inject`: **Try it**, a visitor's fault (section 3.6).
- `GET /v1/replay/cases/{incident}` and `GET /v1/replay/injections`: what a case covered, and what was injected.
  Only the inspection service reads these.

One run at a time, in a thread. The agent's platform UI shows it: `agent/energymind_agent/service/static/platform/js/stream.js`,
`feeder.js`, `main.js`.

### 3.6 Try it: injected faults that both the detector and the agent see

`services/energymind_services/replay/tryit.py`, `services/energymind_services/detector/injector.py`,
`services/energymind_services/data/overlay.py`:
- A fault (frozen, dropout, tampering...) is written as an **overlay**: raw rows that replace the house's readings
  over a window, starting at the stream's position.
- **Every reader of raw readings applies the overlay**: the feeder (so the agent's checks see it) and the detector
  runtime (so the model scores it). One truth, two readers.
- The overlay holds readings only. What was injected stays in the replay service, and the platform shows it only after
  the agent's proposal.
- Window, cooldown and daily cap: `try_it:` in `detector_runtime.yaml`.

### 3.7 Minimal version to build first

To get a working stream in a day, skip Try it, artifacts and the pace logic, and keep three things: the event
grouping, the mount, and the wait. Concretely: a loop over steps that calls your detector, `group_events`, then for
each event `mount` → `post_verdict`s → poll until settled → next. That is `events_mode` (stream.py, about 60 lines),
and you can copy it with your own `Ports`.

---

## 4. The agent: intake, engine, loop

### 4.1 Intake

`POST /v1/verdicts` (`agent/energymind_agent/service/app.py`):
1. `salvage_verdict` validates the contract. A bad verdict is stored as rejected, with its reason, and answered 422.
2. `coordinator.ingest_detail` turns it into an `InvestigationRequest`, or answers `absorbed`: a normal verdict, or one
   that belongs to a house's episode already open.
3. `engine.accept(req)` writes it **durably before answering**.
4. The investigation runs in a background task (`investigate_safely`), so the HTTP answer is immediate.

`GET /v1/investigations/{id}` returns the `InvestigationResource` with `state`. This is what the stream polls.

### 4.2 The engine (`engine/core.py`)

A LangGraph `StateGraph`, checkpointed synchronously after **every** node into SQLite. So a crash replays at most one
node, and the human pause is a real `interrupt()`:

```
validate -> plan <-> act -> retrieve -> propose -> policy -> dispatch -> await (interrupt) -> end
```

- `act` runs **one LLM turn** (`engine/agentic.py`, `harness/loop.py`) and routes back to itself until the LLM calls
  `submit_proposal`. Every turn is a checkpoint.
- A lease (one owner, renewed at each node) stops two workers from touching one investigation.
- Guarantees: always a proposal or a terminal state; an action runs at most once; nothing runs without a policy
  decision and an audit record; the detector's label and confidence are never changed.

### 4.3 The agent loop (`harness/`)

- `case_file.py` renders what the LLM sees each turn: the incident, the causes with their status and the evidence
  applied so far, tool results, budget left, and the model's suspect as a **lead** (never as evidence).
- `groq_client.py` + `ratelimit.py`: Groq `openai/gpt-oss-120b`.
  - Several keys (`GROQ_API_KEYS=k1,k2,...`); each call goes to a key with budget left.
  - A 429 rests that key until its retry-after.
  - Keys stay in `.env`; logs show only their last 4 characters.
- `toolset.py` + `tools.py`: tools are registered with a JSON schema. Arguments are validated, every call is scoped
  and never raises, and each call is written to the case file and the audit.
- The tools (methods `tool_<name>` in `engine/agentic.py`):
  - `get_node_context` and `explore_grid`: the grid graph, Neo4j through the graph service.
  - `get_measurements`: the feeder, at the mounted "now".
  - `evaluate_laws`: the physical-law engine, `physics/energymind_physics`.
  - `run_check`: a feeder check; budget 3.
  - `simulate_hypothesis`.
  - `search_cases`: Qdrant, reviewed past cases; hints only.
  - `get_explanation`: SHAP.
  - `note`.
  - `submit_proposal`.
- **The rule that makes it work**:
  - A cause's status (open, supported, eliminated) changes **only** when the engine applies a tool **result** through
    a rule in `agent/configs/reasoning.yaml`.
  - The LLM chooses what to look at and argues; it never sets a status.
  - Writing "ruled out" rules nothing out.
  - This is what keeps an LLM agent honest, and what a jury can check.
- On the last turn, only `submit_proposal` is offered, and forced.
- If the LLM submits while an unused check could still rule out an open cause, it is sent back **once**:
  `case/remaining.py`, "not finished yet".
- No key, or no quota: the case ends "agent could not conclude". The evidence gathered so far is kept, nothing
  pretends to be a conclusion, and an inspection is requested.

### 4.4 The proposal

- `case/claim_checker.py`: every number and id in the explanation must appear in the evidence. One repair turn is
  allowed, then the template is used.
- `case/proposal_builder.py`: which actions the evidence allows. They can only be more cautious than what the LLM asked.

---

## 5. Evidence that moves causes: checks, laws, weighing

### 5.1 Checks (`services/energymind_services/feeder/checks.py`)

Ten statistical checks: neighbours' voltage, transformer voltage, feeder power balance, neighbours' solar, load
pattern, phase balance, frozen register, replayed values, noise level, and (v4) **the second meter**.

Each check is two parts:
- a statistic (`stat_<name>`);
- a decision (`decide`) against a **threshold learned on clean data** (`feeder/calibrate.py`, 1 % false positives on
  clean windows of the training part of the year).

"Normal" is claimed only if the suspect moved enough for the check to see it (the gate). Otherwise the answer is
`unsupported`.

**Trap:** a check window must span several data steps. Ours: `check_window_steps: 6`, `data_step_minutes: 15`. A
one-step window gives "cannot be evaluated" almost every time: 157 of 165 of our cases did.

### 5.2 Physical laws (`physics/energymind_physics`)

L1–L18: meter consistency, power triangle, zone balance, branch KVL, voltage sensitivity, PV bounds, battery energy...
They are evaluated on the node's context, with tolerances learned on clean data
(`services/energymind_services/lawdata/calibrate.py`). A law that cannot fail on your data, because a channel is
computed from the others, is refused, not learned.

### 5.3 Rules that rule a cause out (`agent/configs/reasoning.yaml`)

Each check and law outcome `supports` or `eliminates` causes. The rule, enforced by
`agent/tests/test_check_eliminations.py` and called ADR-6: an outcome may **eliminate** a cause only if the study
**saw that cause at least 18 times** under that check and **never saw that outcome** under it. Everything else only
supports.

Two more rules:
- Only evidence from an **independent** meter may eliminate a cause of another family.
- An outcome seen on clean windows never rules out normal behaviour.

### 5.4 Weighing (`agent/energymind_agent/case/belief.py`)

A probability per cause:
- It starts from the detector's `window.cause_probs`.
- Each answer multiplies it by how often that answer was **measured** under each cause. These are the `observed`
  tables in `agent/configs/check_power.yaml` and `law_power.yaml`, Laplace-smoothed.
- The agent is told which check would tell it the most (value of information, `best_checks`).
- Automatic closing on the weighing is governed by `policy.yaml` `belief.close_min`, measured by
  `services/energymind_services/benchmark/belief_calibration.py`. On v4 it is 1.0: hard negatives would make about
  4 in 10 automatic closures wrong.

---

## 6. Policy, humans, inspection, learning

- `agent/configs/policy.yaml`: **deny by default**.
  - Each action has an authority (`auto` or `human`) and a minimum confidence.
  - Only reversible actions are automatic (flag a reading, quarantine a channel).
  - A model-only case can only be flagged.
  - The policy file's hash is pinned per investigation.
- A meter fault that the lead's check **confirms** closes with the reversible flag alone. A check that **contradicts**
  the model, a physical cause, or causes still open go to a person.
- People approve, reject or ask the agent a question (`/v1/investigations/{id}/questions`, `/resume`, `/outcome`).
- `services/energymind_services/inspection/app.py`, the simulated inspector:
  - It answers an approved inspection after a delay, with the truth (the Try-it injection, else the dataset label;
    v4 hard negatives are "no fault").
  - It is the only run-time reader of labels.
  - The agent never calls it. Its conclusion is audited before the ticket opens
    (`agent/tests/test_truth_never_reaches_the_agent.py`).
- Noosphere: reviewed cases become cards that other sites retrieve as **hints, never proof**.

---

## 7. Measure before you trust a rule

Every number the agent uses comes from a script on labelled data. Run them on **your** dataset before you reuse our
tables: ours describe our data.

```
cd services
$env:EMS_DATASET_CONFIG="configs/dataset_v4_clean.yaml"
python -m energymind_services.lawdata.calibrate --from 2018-01-01T00:00+01:00 --to 2018-08-07T00:00+01:00 --out data/work/calibration-v4/laws.json
python -m energymind_services.feeder.calibrate
$env:EMS_DATASET_CONFIG="configs/dataset_v4.yaml"
python -m energymind_services.benchmark.check_power --labels v3        # -> results/services/check_power_v4.json
python -m energymind_services.benchmark.injected_study --labels v3     # -> results/services/law_power_v4.json
cd ..\agent; python scripts\import_check_power.py; python scripts\import_law_power.py
python -m pytest tests\test_check_eliminations.py                       # move unbacked eliminations to `except`
cd ..\services; python -m energymind_services.benchmark.belief_calibration --limit 0.10
python -m energymind_services.benchmark.detector_eval                   # the detector on the test blocks
python -m energymind_services.benchmark.leakage_gate                    # the runtime refuses an unaudited model
```

**The clean view must really be clean.** Calibrating on data that still holds injected events inflates every
threshold. Ours declares `unclean_windows` (`services/energymind_services/data/unclean.py`) and never samples them.

---

## 8. Porting plan, if your codebase is different

Pick the cheapest of these three:

**A. Plug your detector into our system.** This is the least work if your improvement is the model or the data.
- Write a bundle folder like `detector/bundle_v4`: your feature code unchanged, plus a small `*_predict.py` exposing
  `CFG`, `LABELS`, `Detector` (`model`, `th`, `_matrix`, `predict_proba_full`) and `combine`.
- Point `services/configs/detector_runtime.yaml` at it (`dir`, `modules`).
- Write a `dataset_*.yaml`, then run section 7.
- Our v4 integration did exactly this in one day (commits `5dc8fae..9bdd97c`).

**B. Keep your system, add our stream in front of it.** Copy `stream.py` (it depends only on `Ports`, pandas and
the plugin interface), `replay/app.py` and `data/timeline.py`. Then:
- implement the plugin/source interface over your detector (section 2);
- implement the four `Ports` against your agent's API: post a verdict, read an investigation's state, and mount time
  in **your** measurement service;
- make your measurement service answer in mounted time (section 3.3).

**C. Rebuild your agent on our pattern.** If your agent's design differs, keep these invariants and nothing else:
1. One LLM turn per checkpointed step, with tools as the only way to act.
2. Cause statuses moved only by measured rules applied to tool results.
3. A case file re-rendered each turn: causes, evidence, budget, the model's lead.
4. A forced `submit_proposal` on the last turn.
5. A claim check on the explanation.
6. A deny-by-default policy deciding actions, and humans for the rest.
7. A hash-chained audit.

Our `engine/agentic.py` (385 lines) and `harness/loop.py` (117 lines) are small enough to read in an hour.

---

## 9. "The agent does not work": the checklist (all of these happened to us)

| Symptom | Cause | Fix |
|---|---|---|
| Every tool answers "no data" / every case ends "could not conclude" | no time mount: the agent reads live time, the data is 2018 | mount before posting; shift verdict times by the same offset (3.3) |
| Every case `tool_failure` / degraded | a tool 404 on evidence the detector itself minted (its SHAP id) was treated as a failure | a missing optional artifact is not a failure |
| Checks almost always "cannot be evaluated" | one-step check windows | span 6 data steps or more (5.1) |
| Hundreds of cases, quota gone, nothing finishes | every flagged step posted | event grouping + one case at a time + wait (3.2) |
| Cases never reach a verdict, the stream waits forever | investigation state never becomes a settled state | make sure every path ends in `awaiting_approval`/`closed`/`unresolved`/...; the stream gives up after `wait_s` |
| "agent unavailable" on every case | Groq 429 / daily token limit (free tier: about 200k tokens a day, about 5 investigations) | several keys, rest a key on 429, or `EM_LLM_REQUIRED=false` to run without the model |
| Approve fails with 503 | an expired short-lived scope token reused | issue a fresh token per call |
| The LLM "rules out" causes but nothing changes | by design: text never moves a cause | have it call the check whose outcome eliminates it |
| Agent never finishes, keeps exploring | no budget / no forced last turn | turn budget; offer only `submit_proposal` on the last turn |
| Every case closes alone, some wrongly | auto-close not measured | measure the threshold on held-out events **including hard negatives** (5.4) |
| The stream spins at the end of the range | restart without a pause | `restart_pause_s` |
| Detector scores differ live vs offline | non-causal features or too little history | test window == whole year (section 2) |

How to look:
- `agent/data/stack/agent/audit.jsonl` holds every turn, tool call and rule applied, with reasons.
- `GET /v1/investigations/{id}/trace` gives the same for one case.
- `GET :8106/v1/replay` (with the admin key) shows what the stream did and its errors.

---

## 10. Run ours to compare

```
powershell -ExecutionPolicy Bypass -File scripts\up.ps1 -DatasetDir <dtstfinal\data> -CleanDir <Cleandt\_baseline_measured_with_battery>
```

It needs Python 3.14 and Docker Desktop (Neo4j, Qdrant, PostgreSQL), plus a Groq key in `.env`. It opens
http://127.0.0.1:8000/platform; sign in with the `OPERATOR_KEY` line of `agent/.stack.env`.

Tests:

```
.venv\Scripts\python -m pytest services\tests physics\tests -q
cd agent; ..\.venv\Scripts\python -m pytest tests -q --ignore=tests/test_live_groq.py
```

Further reading in the repo:
- `README.md` (goals, numbers);
- `docs/report/workflow-and-escalation.md` (one alarm end to end);
- `docs/superpowers/specs/` (the designs: the trust layer that finishes, weighing the evidence);
- `docs/superpowers/plans/2026-11-30-v4-integration-HANDOFF.md` (the v4 integration);
- `contracts/` (every message between the parts).
