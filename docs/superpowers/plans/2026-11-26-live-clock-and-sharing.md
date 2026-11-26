# Live clock and sharing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The live stream runs a feeder clock (fast when all is normal, at investigation pace when a case is open or waiting), our detector scores each step as the clock passes it and a flagged step starts the investigation; and the sharing goal is stored and visible (record the true cause, publish cards, this site's shareable package).

**Architecture:** A new `StreamDriver.clock_mode` owns a data-time cursor: each tick scores one step, publishes a step summary, posts or queues alarms, and checks the running investigation without blocking; the pace comes from the investigation times it measures itself. Try it writes its overlay ahead of the clock and tags the alarms the clock then finds. The platform shows the clock, per-house power and a strip of steps; a "Record the true cause" step and a reviewer's publish step complete the existing outcome → card → library chain; the Noosphere page reads this site's calibration and detector files.

**Tech Stack:** Python 3.14, FastAPI, pandas; vanilla ES modules and CSS; the existing case library service (reviewer keys).

**Spec:** `docs/superpowers/specs/2026-11-26-live-clock-and-sharing-design.md`

## Global Constraints

- One investigation at a time; separate alarms while one runs wait their turn (oldest first); Try it goes next in line.
- Quiet pace `quiet_step_s: 5`; investigation pace = median of the last 5 measured investigation times (post to settle), clamped to `[120, 600]` s, default `400` s before any is measured.
- Every event is mounted so its end is "now" when it is posted (policy `max_evidence_age_s: 900`).
- A normal step is never posted as a verdict; the step summary reports it.
- A card appears in the library only after a reviewer publishes it; the audit records who recorded and who published.
- The shareable package is read from real files (calibration directory, detector bundle); it is labelled "stored here, ready to share".
- LF line endings; commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`; no key ever printed.

## Review Focus

1. Scoring a step takes longer than its slot (a slow laptop) → the clock waits and the status says "catching up", never skips a step. Test in Task 1.
2. The running investigation never settles (agent down) → after `wait.wait_s` the stream records the error, frees the agent slot and continues; the clock never freezes. Test in Task 1.
3. A Try it fault whose window the clock never flags → its row says "not flagged by the detector" once the clock passes the window end. Test in Task 2.
4. Recording a cause on a case with no proposal yet → refused with "the agent has not proposed yet". Test in Task 4.
5. The case library down when publishing → the Noosphere page says the library is unreachable; the candidate stays waiting. Test in Task 5.

---

### Task 1: The clock in the stream

**Files:**
- Modify: `services/energymind_services/detector/runtime/stream.py` (new `clock_mode`)
- Modify: `services/configs/detector_runtime.yaml` (`clock: {quiet_step_s: 5, pace_floor_s: 120, pace_ceiling_s: 600, pace_default_s: 400, pace_window: 5, strip_steps: 24}`)
- Test: `services/tests/test_detector_runtime.py`

**Interfaces:**
- Produces: `StreamDriver.clock_mode(start, end, nodes=None, should_stop=None, on_progress=None, injections=None) -> list[dict]`. Each tick: score `[t, t+step)`; publish `{"phase": "clock", "position": iso, "pace": "fast"|"investigation"|"catching up", "step_s": float, "summary": {"time": iso, "power_kw": {house: float}, "flagged": [house], "injected": [house]}, "queue": [...], "current": {...} | None}`; alarms of the open event (same nodes or within `event_margin_minutes`) are posted at once (the coordinator absorbs them); other alarms form events in the queue; when no investigation runs, the head of the queue is mounted at "now" and posted; the running investigation is polled once per tick; its settle time joins the pace window; an investigation unsettled after `wait.wait_s` is recorded as an error and released. `injections` (optional) is an object with `tag(house, t) -> str | None` and `passed(t)` (Task 2).
- `power_kw` comes from the scored rows' `f::P_TOT` when present (raw_stream), else omitted.

- [ ] **Step 1: Write the failing tests** (fake plugin/source/ports from this file; a fake clock whose `sleep` advances time)

```python
def test_quiet_steps_tick_at_the_quiet_pace_and_are_published():
    d, fp = driver({})
    seen = []
    d.clock_mode(D0, D0 + 4 * STEP, on_progress=seen.append)
    ticks = [p for p in seen if p["phase"] == "clock"]
    assert len(ticks) == 4 and all(p["pace"] == "fast" for p in ticks) and fp.verdicts == []
    assert sum(fp.sleeps) == pytest.approx(4 * 5, abs=1)

def test_a_flagged_step_is_posted_at_once_and_the_pace_slows():
    d, fp = driver({("house_01", 1): "measurement_problem"}, states={"INV-house_01": "investigating"})
    seen = []
    d.clock_mode(D0, D0 + 3 * STEP, on_progress=seen.append)
    assert [b["verdict"]["node_id"] for b in fp.verdicts] == ["house_01"] and len(fp.mounts) == 1
    assert [p["pace"] for p in seen if p["phase"] == "clock"][1:] == ["investigation", "investigation"]

def test_a_separate_alarm_waits_until_the_running_case_settles():
    d, fp = driver({("house_01", 1): "measurement_problem", ("house_03", 10): "physical_event"},
                   states={"INV-house_01": "investigating"})
    fp.settle_after = {"INV-house_01": 3}                       # settles on its third poll
    d.clock_mode(D0, D0 + 14 * STEP)
    assert [b["verdict"]["node_id"] for b in fp.verdicts] == ["house_01", "house_03"]
    assert fp.mounts[1]["data_t0"] > fp.mounts[0]["data_t0"]

def test_a_slow_step_makes_the_clock_wait_and_say_so():               # Review Focus 1
    d, fp = driver({})
    d.plugin.delay_s = 9                                        # scoring takes longer than the 5 s slot
    seen = []
    d.clock_mode(D0, D0 + 2 * STEP, on_progress=seen.append)
    assert "catching up" in [p["pace"] for p in seen if p["phase"] == "clock"]

def test_an_investigation_that_never_settles_is_released():          # Review Focus 2
    d, fp = driver({("house_01", 1): "measurement_problem", ("house_03", 30): "physical_event"},
                   states={"INV-house_01": "investigating", "INV-house_03": "investigating"})
    reports = d.clock_mode(D0, D0 + 34 * STEP)
    assert any("gave up waiting" in e for r in reports for e in r["errors"])
    assert [b["verdict"]["node_id"] for b in fp.verdicts] == ["house_01", "house_03"]
```

- [ ] **Step 2: Run** `..\.venv\Scripts\python -m pytest tests/test_detector_runtime.py -q -k clock` (from `services/`) → FAIL.
- [ ] **Step 3: Implement** `clock_mode` (one loop, no threads; extend the test fakes with `settle_after` and `delay_s`).
- [ ] **Step 4: Run** the file → PASS (queue/events/realtime tests still pass).
- [ ] **Step 5: Commit** `feat(stream): a feeder clock - fast when normal, investigation pace when a case runs`.

### Task 2: The replay service on the clock; Try it ahead of the clock

**Files:**
- Modify: `services/energymind_services/replay/app.py` (runner uses `clock_mode`; status carries `pace`, `step_s`, `summary`, `strip` = last `strip_steps` summaries)
- Modify: `services/energymind_services/replay/tryit.py` (`TryIt` writes the overlay ahead of the clock; `tag(house, t)`, `passed(t)`)
- Test: `services/tests/test_replay_service.py`, `services/tests/test_injector.py`

**Interfaces:**
- Consumes: Task 1 `clock_mode(..., injections=)`.
- Produces: `TryIt.prepare(driver_source) -> None` writes the overlay of the pending injection (window = the 6 h, or the fault's own hours, after the clock's position) and marks it `"waiting for the clock"`; `tag(house, t)` returns the injection id when `t` is in an injection window of `house` (status → `investigating`, `flagged: true`); `passed(t)` marks injections whose window ended untagged as `"not flagged by the detector"`. The driver calls `prepare` once per tick before scoring.

- [ ] **Step 1: Write the failing tests**

```python
def test_an_injection_is_written_ahead_of_the_clock_and_tagged_when_reached(tmp_path, monkeypatch):
    t, row = _clock_tryit(tmp_path, monkeypatch, position="2018-02-14T09:00:00")
    t.prepare(_Source(house_rows(800)))
    assert t.list()[0]["status"] == "waiting for the clock"
    assert t.tag("house_02", pd.Timestamp("2018-02-14T10:00")) == row["injection_id"]
    assert t.list()[0]["flagged"] is True

def test_an_injection_the_clock_passed_untagged_is_not_flagged(tmp_path, monkeypatch):     # Review Focus 3
    t, row = _clock_tryit(tmp_path, monkeypatch, position="2018-02-14T09:00:00")
    t.prepare(_Source(house_rows(800)))
    t.passed(pd.Timestamp("2018-02-14T16:00"))
    assert t.list()[0]["status"] == "not flagged by the detector"

def test_the_status_carries_the_clock_and_the_strip(monkeypatch):
    c = running(monkeypatch, ClockDriver(steps=3))
    s = c.get("/v1/replay", headers=KEY).json()
    assert s["pace"] in ("fast", "investigation") and len(s["strip"]) <= 24 and s["summary"]["time"]
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** `tests/test_replay_service.py tests/test_injector.py` → PASS.
- [ ] **Step 5: Commit** `feat(replay): the platform stream runs on the clock; Try it writes ahead of it`.

### Task 3: The live page shows the clock

**Files:**
- Modify: `agent/energymind_agent/service/static/platform/js/main.js` (status line with pace; strip; per-house power), `js/feeder.js` (`setPower(house, kw)`), `index.html` (strip element under the drawing), `app.css`
- Test: `agent/tests/test_platform.py` (the replay proxy passes `summary`, `strip`, `pace`)

**Interfaces:**
- Produces: status line "Feeder time 14 Feb 2018 09:15 · fast: 13 houses scored, all normal" / "· investigation pace: 1 case, 2 waiting"; a strip of `strip_steps` marks (green normal, red flagged, purple injected) with the time under the first and last; each house box shows `x.x kW` under it from `summary.power_kw`.

- [ ] **Step 1: Write the failing test** (the platform's replay proxy returns the service's `strip` and `summary` unchanged, with a faked httpx as in the Try it tests).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** route pass-through (if any) and the page pieces.
- [ ] **Step 4: Run** → PASS; restart the stack; in the browser: steps tick about every 5 s with all normal, house powers change each step, an alarm turns a house red and the status says investigation pace, the strip fills.
- [ ] **Step 5: Commit** `feat(platform): the feeder clock on screen - pace, power per house, a strip of steps`.

### Task 4: Record the true cause

**Files:**
- Modify: `agent/energymind_agent/service/app.py` (the outcome logic becomes a function `record_outcome(investigation_id, body)` used by the existing route), `agent/energymind_agent/service/platform.py` (`POST /v1/platform/incidents/{id}/outcome`, operator key), `js/stage.js` (the "Record the true cause" form after a decision), `app.css`
- Test: `agent/tests/test_platform.py`

**Interfaces:**
- Produces: `POST /v1/platform/incidents/{id}/outcome {verified_cause, source}` → `{"candidate": {...}, "library": {...}}`; the platform fills `outcome_id`, `incident_id`, `incident_version`, `evidence_ids` (the proposal's), `reviewer_id` = `operator`, `decided_at` = now; refused 409 "the agent has not proposed yet" when there is no proposal.

- [ ] **Step 1: Write the failing tests**

```python
def test_recording_the_true_cause_makes_a_candidate_card(app_client_with_a_proposal):
    c, inv = app_client_with_a_proposal
    r = c.post(f"/v1/platform/incidents/{inv}/outcome", json={"verified_cause": "sensor_bias", "source": "operator"}, headers=OPR)
    assert r.status_code == 200 and r.json()["candidate"]["verified_cause"] == "sensor_bias"

def test_recording_before_a_proposal_is_refused(app_client):                     # Review Focus 4
    r = app_client.post("/v1/platform/incidents/INV-none-1/outcome", json={"verified_cause": "sensor_bias",
                        "source": "operator"}, headers=OPR)
    assert r.status_code == 409 and "has not proposed yet" in r.json()["detail"]
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(platform): record the true cause of a decided case (a candidate card)`.

### Task 5: Publish cards, and this site's shareable package

**Files:**
- Modify: `agent/energymind_agent/infra/config.py` (`cases_reviewer_key`, `calibration_dir`), `agent/scripts/run_stack.py` (`EM_CASES_REVIEWER_KEY`, `EM_CALIBRATION_DIR`), `agent/energymind_agent/service/platform.py` (`GET /v1/platform/noosphere/candidates`, `POST /v1/platform/noosphere/candidates/{id}` `{decision, scope, reason}`, `package` in the noosphere route), `js/noosphere.js`
- Test: `agent/tests/test_platform.py`

**Interfaces:**
- Produces: candidates listed from the library's reviewer route; a decision proxied with the reviewer key (the audit records `card_reviewed` with the operator as reviewer); `package` = `{"laws": [{law, center, half_width, n, learned_from, learned_to}], "checks": {check: threshold}, "detector": {model, features, suspect, expected, ran_at}}` read from `EM_CALIBRATION_DIR` (`laws.json`, `current.json`) and the bundle audit; the page shows "Waiting for review" (Publish / Decline), the library with scope and expiry, and "This site's shareable package".

- [ ] **Step 1: Write the failing tests**

```python
def test_the_noosphere_shows_this_sites_shareable_package(app_client_with_calibration):
    pkg = app_client_with_calibration.get("/v1/platform/noosphere", headers=OPR).json()["package"]
    assert pkg["laws"][0]["law"] and pkg["checks"] and pkg["detector"]["suspect"] == 0

def test_publishing_when_the_library_is_down_says_so(tmp_path):                  # Review Focus 5
    c = _library_client(tmp_path, "http://127.0.0.1:9")
    r = c.post("/v1/platform/noosphere/candidates/K-1", json={"decision": "approve", "scope": "equipment:smart-3ph"}, headers=OPR)
    assert r.status_code == 503 and "unreachable" in r.json()["detail"]
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS; browser: record a cause on a decided case, publish it on the Noosphere page, the card appears in the library; the package lists the laws, checks and detector.
- [ ] **Step 5: Commit** `feat(noosphere): publish reviewed cards; this site's shareable package`.

### Task 6: Replay, demo and checks

**Files:**
- Modify: `agent/energymind_agent/service/replay_app.py` (new routes read-only), `docs/demo-script.md` (the clock and the sharing steps)
- Test: `agent/tests/test_replay_platform.py`

- [ ] **Step 1: Write the failing test** (the replay answers `/v1/platform/noosphere/candidates` with `[]` and refuses the outcome and publish POSTs with 409).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4:** both full suites → PASS; walk the demo script in the browser (a quiet minute, an alarm, Try it, record and publish a cause).
- [ ] **Step 5: Commit** `feat(platform): replay in step with the clock and sharing; demo script updated`.
