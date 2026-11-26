# Jury platform Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the live platform the submission a jury judges: alive at every moment, hands-on ("Try it" injects a fault the detector and agent then handle), the four TSYP14 goals named on screen, a Noosphere page for shared learning, one team voice, business scope, and a repo that starts it all in one command.

**Architecture:** The replay service keeps streaming the dataset one investigation at a time (one model budget, one feeder clock), but scores ahead in a background thread and publishes its queue of detected alarms, which the platform shows at once. A visitor fault is written once as an overlay of raw rows that both the feeder and the detector apply when they read a house, scored like any data and put next in line. The platform gains a "Try it" panel, a status line, goal markers with a guide, a Noosphere page and a "Running it" section; a recorded demo store fills an empty stack; `scripts/up.*` start everything.

**Tech Stack:** Python 3.14, FastAPI, pandas, xgboost (the v3 bundle), vanilla ES modules and CSS (mimic-board tokens), Docker (Neo4j, Qdrant, PostgreSQL), Groq free tier.

**Spec:** `docs/superpowers/specs/2026-11-26-jury-platform-design.md`

## Global Constraints

- Free Groq tier: one investigation at a time; the stream never posts the next event before the current investigation settles (spec 5.1).
- Policy `max_evidence_age_s: 900`: every event is mounted so that its end is "now" when its investigation starts.
- Injected faults: measurement faults only — `meter_frozen`, `meter_dropout`, `meter_noise`, `voltage_sensor_fault`, `falsified_under_report`, `falsified_replay` — ported from `detector/training/scripts/inject_lib.py:212-259` with parameter ranges from `detector/training/scripts/02_inject.py:320-337`.
- The injector never posts a verdict; injected readings go through the same detector, agent and policy.
- An injected case is labelled "injected by you: <fault> on <house> at <time>"; its truth is shown only after the agent's proposal.
- One visitor injection running at a time; `cooldown_s: 120`; `daily_cap: 20`; refusals say why.
- Labels stay unreadable by services: overlay metadata (the truth) lives outside the overlay rows, readable only by the replay service.
- No screen says "teammate", "ML owner", "ML team" or "their detector"; credits go in README/report.
- Peer sites on the Noosphere page are labelled "design", never animated as live.
- Palette and type unchanged (tokens.css); every new string in plain English.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`; files written with LF line endings; the Groq key only in `sypen/.env`.

## Review Focus

1. A visitor injects while no stream is running (stopped, finished, or failed) → the injection is refused with "start the live stream first", never queued forever. Test in Task 2.
2. A visitor injects on a house whose fault window would run past the dataset's last step → the window is clipped to the data, or refused when fewer than 4 steps remain. Test in Task 2.
3. The detector does not flag an injected fault → the case still appears as "injected by you … the detector did not flag it", with the truth shown, never silently dropped. Test in Task 2.
4. Two overlays touch the same house and steps (a second injection after the first ended) → the newest wins on overlapping rows; older rows elsewhere stay. Test in Task 1.
5. The platform's Try-it panel while the replay service is down → the panel says the stream service is unreachable; the rest of the page works. Test in Task 3.

---

### Task 1: Overlays of raw rows, read by the feeder and the detector

**Files:**
- Create: `services/energymind_services/data/overlay.py`
- Modify: `services/energymind_services/data/sources.py` (`CsvPerNodeSource.raw` applies overlays), `services/energymind_services/data/feeder_data.py` (`frame` cache dropped when the overlay version changes), `services/energymind_services/detector/runtime/raw_stream.py` (`_house` cache keyed by overlay version)
- Test: `services/tests/test_overlay.py`

**Interfaces:**
- Produces: `OverlayStore(root: Path)` with `write(node: str, rows: pd.DataFrame, overlay_id: str) -> Path` (rows: a `timestamp` column + raw dataset columns), `apply(node: str, raw: pd.DataFrame) -> pd.DataFrame` (raw indexed by tz-aware time; overlay rows replace matching timestamps, newest overlay last), `version() -> str` (changes whenever an overlay is written); `overlay_store(cfg) -> OverlayStore | None` from env `EMS_OVERLAY_DIR`. Layout: `<root>/<overlay_id>/<node>.csv`; overlay ids sort by creation time (`inj-YYYYmmddTHHMMSS-<4 hex>`).

- [ ] **Step 1: Write the failing tests**

```python
def test_overlay_rows_replace_only_their_timestamps(tmp_path):
    store = OverlayStore(tmp_path)
    raw = frame(steps=8, p=1000.0)                                  # tz-aware index, P_TOT column
    store.write("house_02", rows(raw, steps=[3, 4], p=0.0), "inj-20260126T100000-aaaa")
    out = store.apply("house_02", raw)
    assert out["P_TOT"].tolist() == [1000, 1000, 1000, 0, 0, 1000, 1000, 1000]
    assert store.apply("house_01", raw).equals(raw)

def test_newest_overlay_wins_on_overlap(tmp_path):
    store = OverlayStore(tmp_path)
    raw = frame(steps=8, p=1000.0)
    store.write("house_02", rows(raw, steps=[2, 3], p=1.0), "inj-20260126T100000-aaaa")
    store.write("house_02", rows(raw, steps=[3, 4], p=2.0), "inj-20260126T110000-bbbb")
    assert store.apply("house_02", raw)["P_TOT"].tolist()[2:5] == [1.0, 2.0, 2.0]

def test_feeder_and_detector_see_a_new_overlay(tmp_path, monkeypatch):        # needs services/data/v3
    monkeypatch.setenv("EMS_OVERLAY_DIR", str(tmp_path))
    fd = FeederData.load(V3)
    before = fd.frame("house_02")["p"].copy()
    t = before.index[5000]
    OverlayStore(tmp_path).write("house_02", raw_rows_at(fd, "house_02", t, P_TOT=0.0), "inj-20260126T100000-cccc")
    assert fd.frame("house_02")["p"].loc[t] == 0.0 and before.loc[t] != 0.0
```

- [ ] **Step 2: Run** `..\.venv\Scripts\python -m pytest tests/test_overlay.py -q` (from `services/`) → FAIL (no module).
- [ ] **Step 3: Implement** `overlay.py`; `CsvPerNodeSource.raw` calls `store.apply` when `overlay_store(cfg)` is set; `FeederData.frame` remembers the version it cached under and rebuilds when `version()` changed; `RawStreamSource._house` likewise. Overlay reads pass `guard_path`.
- [ ] **Step 4: Run** the tests → PASS; then `tests/test_dataset_v3.py tests/test_raw_stream.py` → PASS.
- [ ] **Step 5: Commit** `feat(data): overlays of raw rows read by the feeder and the detector`.

### Task 2: The injector and a stream that queues visibly

**Files:**
- Create: `services/energymind_services/detector/injector.py`
- Modify: `services/energymind_services/detector/runtime/stream.py` (new `queue_mode`), `services/energymind_services/replay/app.py` (runner uses `queue_mode`; routes `POST /v1/replay/inject`, `GET /v1/replay/injections`; status carries `queue`, `current`, `position`)
- Modify: `services/configs/detector_runtime.yaml` (`try_it: {window_hours: 6, cooldown_s: 120, daily_cap: 20}`)
- Test: `services/tests/test_injector.py`, `services/tests/test_replay_service.py`, `services/tests/test_detector_runtime.py`

**Interfaces:**
- Consumes: Task 1 `OverlayStore`.
- Produces:
  - `FAULTS: dict[str, str]` (fault -> plain one-line description, the six faults of Global Constraints) and `inject(raw: pd.DataFrame, fault: str, start: int, end: int, rng: np.random.Generator) -> tuple[pd.DataFrame, dict]` (raw rows of [start, end) with the fault applied, and its params) — a port of inject_lib 212-259 (gains/noise/factors drawn from the 02_inject.py ranges; `recompute_totals` reproduced).
  - `StreamDriver.queue_mode(start, end, nodes=None, should_stop=None, on_progress=None, take_injection=None) -> list[dict]`: a background scorer thread scores day by day and appends events to a queue; the main loop takes the next event (an injection from `take_injection()` first), mounts it at "now", posts it, waits for it to settle (the existing `_wait`), and repeats; `on_progress` receives `{"phase": "queue", "queue": [...], "current": {...}, "position": iso}` whenever either changes. Queue items: `{"event": k, "nodes": [...], "labels": [...], "types": [...], "data_start", "data_end", "injected": bool}`.
  - Replay routes (admin key): `POST /v1/replay/inject {house, fault}` → `202 {"injection_id", "house", "fault", "data_start", "data_end"}` or `409` with the reason; `GET /v1/replay/injections` → `[{injection_id, house, fault, params, data_start, data_end, investigation_id, flagged: bool | None}]` (the truth; never read by services).
- Injection rules: data window = the 6 hours after the stream's current position (clipped to the data; refused under 4 steps); the overlay is written, then that house's window is scored; any non-normal steps become ONE event marked `injected` at the head of the queue; none → an `injected` queue item with `"flagged": false`, shown, not posted to the agent.

- [ ] **Step 1: Write the failing tests**

```python
def test_frozen_meter_repeats_the_last_reading():
    raw = house_rows(16)
    out, params = inject(raw, "meter_frozen", 4, 10, np.random.default_rng(1))
    assert (out.loc[:, METER_CH].iloc[0:6].nunique() == 1).all() and params == {}

def test_under_report_scales_power_and_keeps_pf():
    out, p = inject(house_rows(16), "falsified_under_report", 4, 10, np.random.default_rng(1))
    assert 0.40 <= p["factor"] <= 0.70 and out["PF_TOT"].equals(house_rows(16)["PF_TOT"].iloc[4:10])

def test_every_fault_is_described_and_injectable():
    assert set(FAULTS) == {"meter_frozen", "meter_dropout", "meter_noise", "voltage_sensor_fault",
                           "falsified_under_report", "falsified_replay"}

def test_injection_is_refused_without_a_running_stream(replay_client):          # Review Focus 1
    r = replay_client.post("/v1/replay/inject", json={"house": "house_02", "fault": "meter_frozen"}, headers=KEY)
    assert r.status_code == 409 and "start the live stream first" in r.json()["detail"]

def test_injection_near_the_end_of_the_data_is_clipped_or_refused(fake_stream_at_last_steps):   # Review Focus 2
    r = fake_stream_at_last_steps.post("/v1/replay/inject", json={"house": "house_02", "fault": "meter_noise"}, headers=KEY)
    assert r.status_code == 409 and "end of the data" in r.json()["detail"]

def test_an_unflagged_injection_is_shown_not_dropped(driver_with_silent_detector):    # Review Focus 3
    items = driver_with_silent_detector.run_one_injection("house_02", "meter_noise")
    assert items[0]["injected"] and items[0]["flagged"] is False

def test_queue_mode_posts_injections_first_and_waits_between_events(fake_ports):
    reports = StreamDriver(FakePlugin(events=3), FakeSource(), fake_ports, SETTINGS, TZ, step=STEP).queue_mode(
        START, END, take_injection=one_injection_then_none())
    assert [r["injected"] for r in reports][:2] == [True, False] and fake_ports.max_concurrent == 1
```

- [ ] **Step 2: Run** them → FAIL.
- [ ] **Step 3: Implement** `injector.py`, `queue_mode`, the replay routes and runner changes (the runner keeps the injection queue, cooldown, daily cap, and the truth file `<state>/injections.json`).
- [ ] **Step 4: Run** `tests/test_injector.py tests/test_replay_service.py tests/test_detector_runtime.py tests/test_raw_stream.py` → PASS.
- [ ] **Step 5: Commit** `feat(stream): visible detection queue and visitor fault injection`.

### Task 3: Live page — queue, status line, Try it

**Files:**
- Modify: `agent/energymind_agent/service/platform.py` (proxies: `GET /v1/platform/replay` passes `queue/current/position`; `POST /v1/platform/try` → replay inject; `GET /v1/platform/try` → injections with truth only for investigations whose proposal exists)
- Modify: `agent/energymind_agent/service/static/platform/index.html`, `js/main.js`, `js/incidents.js`, `js/stage.js`, `app.css`
- Create: `agent/energymind_agent/service/static/platform/js/tryit.js`
- Modify: `agent/scripts/run_stack.py` (`EMS_OVERLAY_DIR=<state>/overlays` for feeder and replay)
- Test: `agent/tests/test_platform.py`

**Interfaces:**
- Consumes: Task 2 routes.
- Produces: rail rows for queued detections (`phase: "detected"`, text "Detected, waiting for the agent"; injected ones "Injected by you"); a status line under the masthead: "Feeder time Feb 14, 2018 09:15 · 1 case under investigation · 3 detected, waiting" ; a Try-it panel (house select, fault select with `FAULTS` descriptions, submit, its result line); after the proposal, a "What was injected" box on the stage: fault, window, params, and "the detector flagged it as … / the agent concluded …".

- [ ] **Step 1: Write the failing tests**

```python
def test_try_forwards_to_the_stream_and_hides_the_truth_until_a_proposal(app_client, fake_replay):
    assert app_client.post("/v1/platform/try", json={"house": "house_02", "fault": "meter_frozen"}, headers=OPR).status_code == 202
    rows = app_client.get("/v1/platform/try", headers=OPR).json()
    assert rows[0]["fault"] is None and rows[0]["status"] == "waiting for the agent's proposal"

def test_try_says_when_the_stream_service_is_unreachable(app_client_without_replay):      # Review Focus 5
    r = app_client_without_replay.post("/v1/platform/try", json={"house": "house_02", "fault": "meter_frozen"}, headers=OPR)
    assert r.status_code == 503 and "unreachable" in r.json()["detail"]
```

- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** the routes, then the page pieces; the rail merges `/v1/platform/incidents` with the replay queue; the feeder drawing marks queued houses `data-state="detected"`.
- [ ] **Step 4: Run** the tests → PASS; start `run_stack.py --platform`; in the browser: an alarm appears as "detected" before its investigation starts; inject a frozen meter on house_07 from the panel; it goes next in line, is investigated, and after the proposal the stage shows what was injected.
- [ ] **Step 5: Commit** `feat(platform): live queue, status line and Try it`.

### Task 4: The four goals on screen, the guide, one voice

**Files:**
- Create: `agent/energymind_agent/service/static/platform/js/goals.js` (markers + guide)
- Modify: `js/main.js`, `js/stage.js`, `js/results.js`, `js/inside.js`, `index.html`, `app.css`
- Test: `agent/tests/test_platform.py`

**Interfaces:**
- Produces: `GOALS: {1: {title, asks, built}, 2: …, 3: …, 4: …}` (title = the brief's goal name; `asks` = one sentence from the brief; `built` = one sentence on what the platform does); `marker(n) -> string` (a small numbered button opening the card); the guide: five steps over the real page (feeder, a verdict, the agent's turns, the gate/decision, Results), first visit only (`localStorage`, try/catch), re-openable from a "Guide" link in the masthead.
- Marker placement: 1 on the stage header and Results' detector section; 2 on the detector block, the agent's explanation and the audit trail heading; 3 on the gate and the decision buttons; 4 on the Noosphere nav link.

- [ ] **Step 1: Write the failing test**

```python
def test_no_screen_names_a_teammate():
    import re
    from pathlib import Path
    static = Path(__file__).resolve().parents[1] / "energymind_agent" / "service" / "static" / "platform"
    hits = [f"{p.name}:{i}" for p in static.rglob("*") if p.suffix in (".js", ".html")
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
            if re.search(r"teammate|ML owner|ML team|their detector", line, re.I)]
    assert not hits, hits
```

- [ ] **Step 2: Run** → FAIL (results.js, stage.js comments and text).
- [ ] **Step 3: Implement** the voice changes ("our detector", "the model"), then `goals.js`, markers and guide.
- [ ] **Step 4: Run** → PASS; browser: each marker opens its card; the guide runs once and reopens from "Guide".
- [ ] **Step 5: Commit** `feat(platform): the four goals on screen, a first-visit guide, one team voice`.

### Task 5: The Noosphere page

**Files:**
- Create: `agent/energymind_agent/service/static/platform/js/noosphere.js`
- Modify: `index.html` (nav "Noosphere", section `page-noosphere`), `platform.py` (`GET /v1/platform/noosphere`), `js/inside.js` (the case library moves out), `app.css`
- Test: `agent/tests/test_platform.py`

**Interfaces:**
- Produces: `GET /v1/platform/noosphere` → `{"site": {"feeder", "houses", "snapshot"}, "shared": [{kind, what, example}], "local": [{what, why}], "cards": [...], "retrievals": [...], "peers": [{name, kind, status: "design"}]}`; shared kinds: `case_card` (cause, signature, outcome; no readings), `calibration` (law tolerances per equipment class; no house data), `detector_bundle` (model + leakage audit); local: raw readings, house identities, approvals and operator decisions.
- The page: an SVG of this site (live, solid) and three peer sites (dashed, labelled "design"), arrows labelled with what travels; a two-column "shared / stays local, and why"; the live case library and the agent's recent retrievals; the sharing protocol in five numbered lines.

- [ ] **Step 1: Write the failing test**

```python
def test_noosphere_says_what_is_shared_and_what_stays_local(app_client):
    d = app_client.get("/v1/platform/noosphere", headers=OPR).json()
    assert {s["kind"] for s in d["shared"]} == {"case_card", "calibration", "detector_bundle"}
    assert any("raw readings" in x["what"] for x in d["local"])
    assert all(p["status"] == "design" for p in d["peers"])
```

- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** route and page.
- [ ] **Step 4: Run** → PASS; browser: the page renders, a reviewed outcome's card appears in the library.
- [ ] **Step 5: Commit** `feat(platform): the Noosphere page for shared learning`.

### Task 6: Results — what the trust layer adds, and running it

**Files:**
- Create: `services/energymind_services/benchmark/running_cost.py` (reads the agent's audit: tokens per investigation; writes `results/agent/running_cost.json`)
- Modify: `agent/energymind_agent/service/platform.py` (results route carries `running`), `js/results.js`
- Test: `services/tests/test_running_cost.py`, `agent/tests/test_platform.py`

**Interfaces:**
- Produces: `cost_per_investigation(audit_rows: list[dict]) -> dict` (`{"investigations", "tokens_p50", "tokens_p95", "calls_p50"}` from `agent_turn` entries), and `running_cost.json` = that plus `{"price_per_mtok_in", "price_per_mtok_out", "per_month": {"investigations_per_day": [10, 50, 200], "usd": [...]}}` with prices declared in the file's inputs (a config block, cited with its date).
- Results gets: a top strip "What the trust layer adds" (detector alone vs detector + agent + policy: wrong repairs, true cause ruled out, decisions needing a person, latency) and a "Running it" section (cost table, deployment: one Docker stack per feeder; continuous training: new bundle → leakage gate → measured on the test blocks → served; integration: the contracts and ports).

- [ ] **Step 1: Write the failing test**

```python
def test_cost_counts_tokens_per_investigation():
    rows = [{"type": "agent_turn", "incident_id": "I1", "tokens": 3000}, {"type": "agent_turn", "incident_id": "I1", "tokens": 1000},
            {"type": "agent_turn", "incident_id": "I2", "tokens": 2000}]
    c = cost_per_investigation(rows)
    assert c["investigations"] == 2 and c["tokens_p50"] == 3000
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement**; run it on `agent/data/stack/agent/audit.jsonl`. **Step 4: Run** → PASS; browser check of both sections.
- [ ] **Step 5: Commit** `feat(results): what the trust layer adds, and what running it costs`.

### Task 7: Demo store and the one-command repo

**Files:**
- Create: `demo/README.md`, `demo/store/` (a recorded finished run: agent store, checkpoints, audit; small), `scripts/up.ps1`, `scripts/up.sh`
- Modify: `agent/scripts/run_stack.py` (`--platform`: when the agent state folder is empty, copy `demo/store` in, labelled "recorded <date>" in the footer), `README.md`, `docs/ml/README.md`, `.env.example`
- Test: `agent/tests/test_run_stack.py`

**Interfaces:**
- Produces: `seed_demo_store(state: Path, demo: Path) -> bool` (copies only into an empty folder); `scripts/up.*`: checks Docker and Python, creates `.env` from `.env.example` asking for `GROQ_API_KEY` if missing (input hidden), runs `services` setup for v3 (`v3_setup --from <path>` or the published download once decided), `docker compose up -d`, `run_stack.py --platform`, opens `http://127.0.0.1:8000/platform` and prints where the operator key is.

- [ ] **Step 1: Write the failing tests**

```python
def test_demo_store_fills_only_an_empty_state(tmp_path):
    demo = tmp_path / "demo"; (demo / "audit.jsonl").parent.mkdir(); (demo / "audit.jsonl").write_text("{}\n")
    assert seed_demo_store(tmp_path / "state", demo) is True
    assert seed_demo_store(tmp_path / "state", demo) is False
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement**; record the demo store from a warm-up live run on block 3 (5-7 finished cases + one Try-it case). **Step 4: Run** → PASS; from a fresh clone in a temp folder, `scripts/up.ps1` brings the platform up with the demo cases.
- [ ] **Step 5: Commit** `feat(repo): demo store and one-command start; README for the jury`.

### Task 8: The demo path, end to end

**Files:**
- Create: `docs/demo-script.md` (the 3-minute path: open → guide → an alarm → Try it on house_07 → the agent → approve → Results → Noosphere)
- Modify: `agent/energymind_agent/service/replay_app.py` (routes added in Tasks 3, 5, 6 answered read-only)
- Test: `agent/tests/test_replay_platform.py`

- [ ] **Step 1: Write the failing test**

```python
def test_the_replay_answers_every_new_platform_route(tmp_path):
    client = TestClient(app_for(tmp_path, FakeTime()))
    for path in ("/v1/platform/noosphere", "/v1/platform/try", "/v1/platform/replay"):
        assert client.get(path).status_code == 200, path
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement**; walk the demo script on the live stack in the browser, timing it (≤ 3 min of screen). **Step 4:** both full suites (`services/tests ../physics/tests`, `agent/tests`) → PASS.
- [ ] **Step 5: Commit** `feat(platform): the demo path, and the replay in step with the live routes`.
