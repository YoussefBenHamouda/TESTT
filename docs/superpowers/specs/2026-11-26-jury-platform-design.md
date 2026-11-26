# The platform for the jury: alive, hands-on, the four goals on screen (design)

Date: 2026-11-26 · Status: draft for approval · Approach: **A, live console + "Try it"**

## 1. Intent

The platform is the product we submit and demo. A jury must, in minutes and without help, see that it answers the
four goals of the TSYP14 brief (detection; confidence and explanation; human-AI escalation; shared learning across
the noosphere), try it themselves, and understand what our work adds. Today the core is strong (a real LLM agent with
tools, physics laws, policy gates, an audit trail, a measured detector) but the platform hides it:

- it looks stuck: the detector stream posts one event, waits for its whole investigation (7-8 min on the free Groq
  tier), then the next; the first alarm comes only after ~5 min of scoring;
- nothing to do: a judge can approve or ask a question, but cannot make anything happen;
- the four goals are never named; goal 4 (shared learning) is barely visible; nothing shows business scope;
- it speaks of "the ML teammate" instead of one team.

Users (decided by the user): the presenter (3-minute live demo, and the recorded demo video), and judges who meet the
platform through that **video** and the **GitHub repo** (no hosted instance). So every screen must explain itself on
video without a narrator, and the repo must start the whole platform in one step for a judge who tries it.
Model budget (decided by the user): **the free Groq tier** (8k tokens/min, ~1000 requests/day).

Brief scoring this targets: Technical approach (20), Prototype functionality and features (10), Quality and clarity
of deliverables (10), Live presentation (5), bonus "business scope" (1). Evaluation the brief names: detection
precision/recall, false-positive rate, explanation quality, response latency.

## 2. Goals, non-goals, anti-goals

Goals
- J1 **Never idle.** At any moment a visitor sees cases: finished ones with their full story, and live ones moving.
- J2 **Hands-on.** "Try it": pick a house and a fault, the platform injects it into that house's readings, the
  detector catches it, the agent investigates, a person decides. Works for the presenter and for a judge alone.
- J3 **The four goals on screen.** Each goal is named where the platform answers it, and a first-visit guide walks
  through them in under a minute.
- J4 **Goal 4 visible.** A Noosphere page: what is shared between sites, what stays local, and why; the case library
  working live on this site; peer sites as a documented design.
- J5 **Our value, said plainly.** What the trust layer adds over detection alone, with our measured numbers.
- J6 **One team voice** everywhere on the platform.
- J7 **Business scope** (bonus point): cost of running, deployment, continuous training, integration.
- J8 **The repo runs in one step.** A judge with Docker and their own Groq key starts everything with one command and
  lands on a warmed-up platform; the README opens with what it is, a screenshot strip and that command.

Non-goals: a paid model tier; real multi-site federation (a documented design is enough per the brief); new
detector training; a new visual identity (the mimic-board palette and type stay).

Anti-goals
- anything fake presented as live: injected faults are labelled as injected by the visitor, finished cases show when
  they were investigated, peer sites are labelled as a design;
- a fault the detector "detects" because it was told: the injected readings go through the same detector, the same
  agent and the same policy as any other data; the injector never posts a verdict itself;
- hiding the free tier's pace: queued cases say they wait for the model, never a spinner with no reason;
- breaking the measured results, the audit trail or the existing suites.

## 3. Constraints

- Free Groq tier: an investigation takes minutes; at most a few run at once; the rate limiter (earliest deadline
  first) already shares the budget between investigations.
- The detector needs 28 days of history per house (2688 steps); scoring one day for 13 houses takes ~21 s, one step
  for 13 houses ~2 s (measured 2026-11-25).
- The feeder already serves an alternative set of house readings through its `mount` (`set_dir`); the replay
  service and the feeder are separate processes, so an injected fault must reach both from one place.
- The teammate's injection code (detector/training/scripts/inject_lib.py) is the documented "how anomalies were
  generated"; measurement faults only edit what the meter reports, physical faults need a power flow.

## 4. Approaches considered

- **A. Live console + "Try it" (chosen).** Faster live stream with several investigations at once, finished cases
  kept, an injector, a guide, a Noosphere page, business scope.
- B. Guided story only: a scripted walk through recorded cases; polished but not live, loses the functionality points.
- C. Speed only: accelerated stream and parallel cases; fixes "stuck", not "interactive" nor "added value".

## 5. Design

### 5.1 Never idle (J1)
- **Detection shows at once, the agent works through it.** Scoring runs ahead in the background, day by day, so the
  first alarm arrives within a minute. Every alarm the detector raises appears at once on the feeder and in the
  incident list as "detected, waiting for the agent" (the detector's verdict, its types and SHAP reasons visible);
  the agent investigates them one at a time, its turns appearing as they land.
  Why not parallel investigations (revised during planning, 2026-11-26): on the free tier every investigation shares
  the same 8k tokens/min, so parallel cases each run slower with no gain in throughput; and the feeder maps data time
  onto the live clock with one offset while the policy refuses evidence older than 15 min, so each case is mounted at
  "now" when it starts, which parallel cases would move under each other.
- **Finished cases stay.** The live stack keeps its store between restarts (it already does; the demo stack must
  not start from a wiped folder). Before a demo, a warm-up run fills it. The incident list shows finished cases with
  their time ("investigated 26 Nov, 14:02"), newest first, so a visitor always has complete stories to open.
- **The top bar says what is happening now**: cases running, queued, the model budget (exists), the stream position
  in data time ("Feb 14, 2018, 09:15 on the feeder").

### 5.2 Try it (J2)
- A "Try it" panel (on Live, and the presenter's demo path): choose a house (on the feeder drawing or a list) and a
  fault from the teammate's catalogue, each with a one-line plain description: frozen meter, meter dropout, voltage
  sensor fault, falsified under-report (tampering), falsified replay, meter noise; local outage if its power flow
  runs fast enough (the builder measures; under ~30 s it is in).
- On submit: the injector applies the fault to that house's readings over the next hours of the stream's data time
  with the teammate's own injection functions, writes the result as an overlay that both the feeder and the
  detector read (one place, two readers), and the stream scores it like any data. The visitor's case goes
  next in line, after the investigation running now.
- The case is labelled "injected by you: frozen meter on house_07 at 14:05" everywhere it appears, and after the
  decision the page shows whether the detector and the agent named it right (the injector knows the truth; it is
  revealed only after the agent's proposal, as for the measured results).
- Limits: one visitor injection running at a time, a cool-down, and a daily cap that leaves quota for the live
  stream; refusals say why ("the model is busy with 3 cases, try in ~2 min").

### 5.3 The four goals on screen (J3, J5)
- Each goal gets a small numbered marker where the platform answers it: (1) detection on the stage header and
  Results' detector section, (2) confidence and explanation on the verdict, the SHAP reasons, the agent's checked
  explanation and the audit trail, (3) escalation on the policy gate and the operator decision, (4) shared learning
  on the Noosphere page. Clicking a marker opens a two-sentence card: what the brief asks, what we built.
- A first-visit guide (skippable, re-openable from the top bar): five steps over the real page, under a minute.
- A short "what the trust layer adds" strip on Results: detection alone vs detection + agent + policy, with our
  measured numbers (wrong repairs 0 vs the Phase 1 rule, true cause never ruled out, detector P/R, latency).

### 5.4 Noosphere page (J4)
- A drawing of sites (this feeder live; two or three peer sites drawn as the documented design) and what travels
  between them: anomaly patterns as reviewed case cards (cause, signature, outcome; no raw readings), calibration
  insights (learned tolerances per equipment class, no house data), detector updates (model bundle + leakage audit).
  What stays local: raw readings, house identities, approvals. Why: privacy and the brief's own question.
- The live part: this site's case library (reviewed cards, the agent's recent retrievals, exists on Inside) moves
  here; a reviewed outcome from a "Try it" case becomes a card a judge can see appear.
- The sharing protocol (what a card contains, who reviews it, how a peer uses it as a hint, never as proof) in plain
  words, linked to the design document.

### 5.6 The repo (J8)
- One command (`scripts/up.ps1` and `scripts/up.sh`): checks Docker and Python, creates `.env` from `.env.example`
  asking for the Groq key if missing (never printed, never committed), sets up the v3 dataset (download or local
  path), starts the containers and the stack with the platform, opens the browser. A judge without a Groq key still
  gets the platform with the finished cases and Results; live investigations then say the model is not configured.
- A demo store: a recorded, finished set of investigations on test block 3 shipped with the repo (small), loaded when
  the local store is empty, so a fresh clone is never empty (J1). Labelled as recorded with its date.
- README: what it is in three lines, the four goals with where each is answered, the one command, a screenshot
  strip, the measured results, links to the report, the detector's training and injection method, and credits.

### 5.5 One voice (J6) and business scope (J7)
- Every "teammate", "ML owner", "their detector" on the platform becomes the team's voice ("our detector", "the
  model"); credits live in the README and report, not on screens.
- A "Running it" section (Results or its own small page): cost per site and month on the free and paid model tiers
  (measured tokens per investigation x price), deployment (Docker, one stack per feeder), continuous training (new
  bundle -> leakage gate -> measured on the test blocks -> served), integration (the contracts and ports).

## 6. Decided by the user
- Approach A; the free Groq tier; the jury sees the demo video, the live pitch and the GitHub repo (no hosting).

## 7. Claude's calls (check while reading)
- One investigation at a time (see 5.1 for why); detections queue visibly; a visitor injection goes next in line;
  one visitor injection at a time.
- Injected faults use the teammate's own injection functions (credited in the report, not on screen).
- The truth of an injected case is shown only after the agent's proposal.
- Peer sites are drawn and labelled as a design, never animated as if live.
- The video is recorded on the live stack (with the replay stack as fallback for pacing); the replay keeps its routes
  in step with any new route.
- No judge sign-in or hosting work (judges do not use a hosted instance).

## 8. Open for the builder
Exact stream mechanics and queue, overlay format, which physical faults fit the time budget, guide wording, the
markers' placement, the cost table's numbers (measured), test structure.
