# A live clock on the feeder, and sharing you can see (design)

Date: 2026-11-26 · Status: draft for approval · Approach: **A, a running clock with each case at "now"**

## 1. Intent

The user wants the live platform to stream like a real feeder: the feeder's time keeps moving, our detector scores
each 15-minute step as the clock passes it, a flagged step opens an investigation then and there, and the screen is
never stale. Today the stream scores ahead and jumps from event to event (a queue), which reads as a list, not as a
feeder living in time. The user also expects the sharing goal (challenge goal 4) to be visible: what we said sites
share must actually be stored, and today nothing is (the API exists, no screen records an outcome or publishes a card).

## 2. Goals, non-goals, anti-goals

Goals
- C1 A running clock: feeder time advances continuously; every step is scored when the clock passes it.
- C2 Two speeds: **quiet** (no case open, nothing waiting) one step about every 5 s; **investigating** (a case open or
  waiting) 15 data-minutes take about as long as an average investigation, measured from the agent's audit and kept
  up to date (6-7 min today).
- C3 Detection triggers investigation: a flagged step starts an investigation at once when the agent is free; a
  separate alarm while it is busy shows at once and waits its turn (the user's choice A); an alarm on the same house or
  within the event margin joins the open case (existing coordinator).
- C4 Never stale: each step changes the screen (status line, per-house power under each house box, a strip of step
  marks green/red); the agent's turns land as they come during investigation pace.
- C5 Sharing stored and seen: after a decision the operator records the true cause on the stage (a candidate card); a
  reviewer publishes it on the Noosphere page; published cards are in this site's library and the agent can retrieve
  them. The Noosphere page also shows this site's real shareable package: the learned law tolerances and check
  thresholds (summary of the calibration files) and the detector bundle with its leakage audit.

Non-goals: parallel investigations (the user does not want them); compressing the feeder's own time for the agent
(approach B); multi-site exchange beyond this site (stays a documented design).

Anti-goals
- a step marked "normal" that was not scored; a clock that moves while scoring has fallen behind without saying so;
- the agent reading readings whose spacing is not the dataset's 15 minutes;
- evidence older than the policy allows because a case was mounted late (each case is mounted at "now");
- anything shown as shared that is not stored (a card appears in the library only once published);
- breaking Try it, the demo store, the replay, or the existing suites.

## 3. Constraints

- Free Groq tier per key, 8 keys rotating (64k tokens/min pooled); one investigation at a time.
- Scoring 13 houses for one step: ~2 s (measured 2026-11-25); the quiet pace (5 s per step) leaves room.
- Policy `max_evidence_age_s: 900`; the feeder maps data time to live time with one offset (`ReplayTimeline`), changed
  by a mount; each investigation needs the feeder mounted so that its event ends "now".
- The outcome API exists (`POST /v1/investigations/{id}/outcome`, approvals key) and the case library's reviewer
  routes exist (`/v1/cases/candidates`, `/review`, reviewer keys `EMS_REVIEWER_KEYS`); the platform signs in with the
  operator key.

## 4. Approaches considered

- **A. A running clock, each case at "now" (chosen).** The clock is the stream's own data-time cursor; the feeder is
  mounted per investigation at its event's end, so physics keeps 15-minute spacing and evidence stays fresh.
- B. Speed up the feeder's own clock: every reading stamped in compressed time; risks wrong energy integrals and stale
  evidence for cases that waited.
- C. Real time (1x): simple, but 15 real minutes per step: a still screen.

## 5. Design

### 5.1 The clock (C1, C2)
- A new stream mode (`clock_mode`) in the StreamDriver: a data-time cursor starts at the live range's start and advances
  one step at a time; after scoring a step it waits until the step's turn on the clock: `quiet_step_s` (5 s) when no
  case is open or waiting, else `investigation_step_s` (the measured average investigation time; the builder reads it
  from the audit's investigation timing records, a floor and a ceiling in config).
- If scoring a step takes longer than its slot, the clock waits for it and the status line says "catching up".
- The clock pauses when the stream is stopped; it ends at the live range's end.

### 5.2 Detection triggers investigation (C3)
- Non-normal steps are grouped as today (a house's consecutive steps, houses within the event margin); a group opens an
  event when its first step is scored.
- If no investigation is running, the event is mounted at "now" and posted at once; later steps of the same event join
  it as the coordinator does today (absorbed into the open incident).
- If one is running, a separate event goes into the visible line (Detected, waiting for the agent) and is mounted and
  posted when its turn comes, oldest first; Try it injections still go next in line.

### 5.3 Never stale (C4)
- Status line: "Feeder time 14 Feb 2018 09:15 · fast: 13 houses scored, all normal" / "· investigation pace: 1 case,
  2 waiting".
- Each house box shows its latest active power (kW) under the box, from the step just scored.
- A strip under the drawing: one mark per scored step for the last few hours (green normal, red flagged, purple Try it).
- These come from the replay service's status (per-step summary: time, per-house power, flagged houses), polled as today.

### 5.4 Sharing stored and seen (C5)
- Stage: once an action is decided (approved or rejected) the operator sees "Record the true cause": a cause chooser
  (the investigation's causes first) and a source (inspection, operator judgement); it calls the outcome API through the
  platform; the stage then says "candidate card submitted".
- Noosphere: "Waiting for review" lists candidate cards; a reviewer publishes or declines each (the platform proxies the
  case library's reviewer routes with a reviewer key the stack configures); published cards appear in "This site's
  case library" with their scope and expiry, and the agent's searches of it.
- Noosphere: "This site's shareable package" from real files: per law the learned tolerance (centre, width, the dates
  it was learned on), the check thresholds, and the detector bundle (model, features, leakage audit result), each with
  what a peer would do with it. Labelled "stored here, ready to share; exchange with peers is the design".

## 6. Decided by the user
- Approach A; alarms during a case wait their turn (A); two speeds as described (quiet ~5 s per step; investigation
  pace = average investigation time); sharing must be stored and visible.

## 7. Claude's calls (check while reading)
- The quiet pace is 5 s per step, configurable; the investigation pace has a floor of 2 min and a ceiling of 10 min per
  step so one slow case cannot freeze the clock.
- The platform's operator may record outcomes and also publish cards (one person plays both roles in the demo); the
  review is still a separate, named step, and the audit records who did each.
- The detector still never posts a verdict for a normal step; only the status summary reports normal steps.

## 8. Left to the builder
Exact stream code and config keys, the status summary's shape, the strip's look, how the average investigation time is
measured, the reviewer-key wiring, tests.
