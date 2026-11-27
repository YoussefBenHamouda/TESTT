# A trust layer you can watch working — design

Date: 2026-11-27. Branch `phase2`. Supersedes nothing; builds on the live clock and sharing design (2026-11-26).

## 1. Intent

Today the platform looks like a recording that ends by handing every case to a person:

- every run starts at 12 February 2018, 00:00, so the same alarms return in the same order, with 2018 on screen;
- the detector is invisible unless it flags something: the scores of the other houses are computed and thrown away;
- the agent never finishes. Across 163 investigations, 301 hypothesis updates ruled out a cause twice. The median case
  ends after 7 agent turns and every case ends "waiting for a person";
- approving an inspection opens a ticket and nothing ever comes back.

The new platform is a trust layer you can watch working: **the model predicts on every house at every step; the agent
tests what the model says and finishes its cases; a person decides only what needs a person, and that decision has
visible consequences; everything is scored in the open, including when the model or the agent is wrong.**

The story for the jury: *the model proposes, the evidence confirms, people decide what matters.* It answers the
brief's goal 3 (over-trust and under-trust) directly: the model is never believed without a check (no over-trust),
and its answer is tested first instead of thrown away (no under-trust).

Why now: the TSYP14 Phase 2 submission (12 Dec 2026) is judged on the demo video, the live pitch and the repository.
The person who asked felt the platform was "a movie replay" and that the agent "adds nothing": a jury would feel it too.

## 2. Goals, non-goals, anti-goals

Goals
- G1 The model's verdict for every house at every step is on screen, moving with the clock.
- G2 The clock shows today's time and each run starts somewhere different; the feeder never stops.
- G3 The agent tests the model's suspected fault first and may not stop while a check it has could still rule out an
  open cause.
- G4 Confirmed, reversible meter or data faults close without a person; only cases that need a person reach one.
- G5 An approved inspection comes back with a (simulated, labelled) finding and closes the case.
- G6 A live scorecard measures the model, the agent and the escalations against what the inspections found.

Non-goals
- No change to the detector's weights, features or classes; no retraining.
- No change to the dataset; no live data source; no live simulator.
- Peer sites stay a documented design (the brief allows it).
- No change to the policy's principle: reversible data actions are automatic, inspections and asset changes need a
  person.

Anti-goals (a failure even if it works)
- **The truth reaching the investigation.** If the dataset's labels or a visitor's injection can influence what the
  agent concludes, the platform is scripted. The truth is read only by the simulated inspector, only after the agent
  has concluded and a person approved.
- Losing anything the agent has today (see section 5.3).
- A platform that is always right: disagreements between the model, the agent and the inspection must be shown.
- Loosening the measured check rules to make eliminations happen.

## 3. Constraints

- Project rules: the LLM is never replaced by rules; behaviour thresholds live in `agent/configs/` and
  `services/configs/` (enforced by
  `agent/tests/test_no_scripting.py`); API keys are never printed or committed; human decisions stay with a person.
- The brief: simulation is expected and must be documented; a single working node is required.
- Groq free tier: about 33k tokens per investigation, 200k tokens a day per key, several keys rotate.
- The audit log stays hash-chained; every new step writes to it.
- Rule R10 of the v3 integration (`benchmark/v3_labels.py`): the dataset's labels are opened only outside the services
  that score. The stream service, which hosts the detector runtime, never reads them (see 5.5).

## 4. Approaches considered

For how the agent should use the model's answer:

- **A. The model proposes, the evidence confirms (chosen).** The model's fault class is the leading suspect; the check
  that tests it runs first; its measured rules rule out rivals when it confirms. The model is never evidence on its
  own. Keeps every existing safeguard and adds a path to finishing.
- B. Trust the model above a confidence threshold. Simple, but it is exactly the over-trust the brief warns against,
  and the agent would add nothing.
- C. Keep the agent blind to the model and only add more checks. Honest, but wastes the model's best output; cases
  would still rarely finish.

For where an inspection's finding comes from:

- **Simulated from the dataset's fault label, or the visitor's injection for Try it, labelled as simulated (chosen).**
  Closes the loop on stage and lets the platform measure itself.
- The operator records what the inspector found (today's flow). Honest but slow on stage, and nothing confirms the
  agent unless a person does.

## 5. The design, level by level

### 5.1 The ML model: visible and listened to

- The stream publishes, at every clock step, the verdict of **every** house: label, top probability, suspected fault
  class and channel; for a flagged house also its top SHAP features. Today it publishes only which houses were
  flagged (`clock` progress `summary.flagged`), and normal verdicts from the runtime adapter carry only the label.
  The adapter (`services/energymind_services/detector/runtime/`) keeps the model's probabilities for normal steps too.
  The model itself is untouched.
- **The lost SHAP/LIME records.** The stream posts each flagged house's explanation record to the agent's
  `POST /v1/attributions`, which answers 404 "this attribution explains no verdict held here": the match on house,
  model run id and content hash fails (`coordinator.attach_attribution`). Visible cause (builder check): the artifact's
  `input_hash` hashes the feature vector while the verdict's `content_hash` hashes the probabilities (`raw_stream.py`
  vs `v3_verdict.py`), and `RunIdentity.apply` may replace `model_run_id` on verdicts only. Fix it at the source, with
  a test that a posted artifact attaches to its incident.

### 5.2 The feeder clock: feels live, never stops

- **Time shown as today.** Each case is already mounted so that its event ends "now" for the agent. On screen, every
  scored step and every case is labelled with the wall-clock time it happened (when it was scored, when the case
  opened), never with the 2018 data time; the data time stays available on hover. A small permanent note says
  "readings from the simulated feeder (v3 dataset, 2018 weather)". *(Call made: there is no single data offset in
  clock mode, so the wall clock is the honest "now".)*
- **Each run starts somewhere different.** The stream starts at a random step inside the declared live range, leaving
  enough of the range for a demo (configurable minimum, e.g. 2 days). The 28-day history the detector needs is
  before the live range already.
- **Never stops.** The clock never waits for a person. Combined with 5.4, only cases that need a person wait for one,
  so they do not pile up. When the stream reaches the end of the live range it starts again at a new random point;
  open cases and inspection tickets carry on, and the scorecard keeps a running total since the platform started.
  *(Call made.)*

### 5.3 The agent: it finishes its investigations (additions only)

Stays exactly as it is: the LLM choosing its tools turn by turn; Graph RAG (the Neo4j grid graph for context and
exploration, the Qdrant case library for published cards); the physical laws (law screen, `evaluate_laws`, this
feeder's calibrated tolerances); the checks and their measured rules, including the cautious "supports only" ones of
the v3 study; rival families (`ensure_rival_families`); claim checking (text cannot change a cause).

Added:

1. **The model's suspect as a lead.** The agent's first message names the model's suspected fault class (the verdict's
   `hypotheses`, e.g. `frozen_or_dropout`), its confidence, and the check that tests it, from a configured map
   (`frozen_or_dropout → frozen_run`, `delay_or_replay → replay_match`, `sensor_noise → noise_level`, …; causes with no
   testing check are listed as such). The agent remains free to choose its path; the lead is information, never
   evidence, and the detector's label still eliminates nothing (rule 0 stays).
2. **"Not finished yet."** When the agent submits its proposal while open causes remain that a check it has (and has
   not run on this window) could rule out, the submission is returned to it once with the list of those checks; it
   continues within its existing budget (checks, turns, deadline). If the budget is spent, it concludes as today and
   the stop reason says so. The guard lives where `submit_proposal` is handled in the agent loop.
3. **New rules from physics, beside the existing ones.** Only physically certain consequences, written in
   `configs/reasoning.yaml` next to the existing effects, each with its reason, e.g.: power still measured while the
   house's voltage reads zero on all phases rules out an outage of that house; the zone's power balance holding with
   the suspect included rules out a dead supply. Each new rule gets a test on a v3 case where it must and must not
   fire. Existing effects are not loosened.
4. **Model and evidence disagree.** When the check that tests the model's suspect contradicts it (e.g. `not_frozen` on
   a `frozen_or_dropout` suspicion), the case records a disagreement; it goes to a person (5.4).

### 5.4 Triage: the line between the agent and a person

- **Closes automatically:** one family of causes remains, it is a meter or data fault, it was confirmed by a check
  (not by the model alone), and the actions are reversible (flag the readings, quarantine the channel, advisory
  estimate: all `authority: auto` in `policy.yaml`). The proposal carries no inspection; the case closes; it counts as
  "handled by the agent" with its reasons visible.
- **Goes to a person:** a physical cause remains (outage, overload, a grid or asset family), which needs an inspector;
  the model and the evidence disagree; or every available check has been run and causes are still open.
- Where it changes: the proposal builder (`agent/energymind_agent/case/proposal_builder.py`) already sends a single
  measurement family to automatic actions and anything ambiguous to `flag + inspect`. What is new is that cases now
  reach a single family (5.3), plus the disagreement route. The thresholds stay in `policy.yaml`; any new one goes there.
- **The evidence basis (call made).** Today a case the detector alone suspects, with no law broken, has the lead basis
  `model_only`, and policy-1.4 caps it at `flag_sample` (`flag_only_bases`, `coordination/policy.py`). A passing check
  that tests the model's suspect gives the case a new basis, `model_confirmed`, which is not in `flag_only_bases`, so
  the reversible automatic actions may run. The policy's principle is unchanged; the policy file gains the new basis
  and a new version.
- **Escalations that stay (call made):** falsified reporting goes to a person (possible fraud), although it is a
  measurement-family cause; `recalibrate_meter` changes the asset and still needs a person (drift, bias, scale); the
  "unresolved" label and the repeated-low-confidence rule stay as under-trust safeguards; the detector-confidence
  gates for quarantine (0.90) and advisory estimate (0.70) stay, and below them the case closes with `flag_sample`.

### 5.5 Human decisions have consequences: the simulated inspection

- When an approved `request_inspection` executes, the executor opens an inspection ticket, as today
  (`store.inspection_open`).
- A **simulated inspector** (a small worker in the stack, its own key, never a tool of the agent) picks up open tickets
  and, after a configured delay (e.g. two clock steps), looks up the truth for that house and window: the visitor's
  injection for a Try it case, else the v3 dataset's fault label (`2_labels`) for that house and window, else "nothing
  found".
- **Where the truth lives (call made, R10):** a separate small **inspection service** opens the labels; the stream
  service does not. It serves the truth only on the inspector's key, to the simulated inspector and to the
  after-the-fact scoring (5.6). The injections stay in the replay service's state; the inspection service reads them
  through the replay service's existing admin route. A test guards that the agent's tool registry and the stream
  service never reach either.
- It posts an **inspection report** to the agent (new route, inspector role): the finding, in the agent's cause
  vocabulary (configured map from v3 fault names), and "simulated". The agent records it as a `ReviewedOutcome`
  (`source: inspection`, reviewer `simulated-inspector`), which becomes a candidate card (5.7), and closes the case
  with the finding: confirmed (the finding is among what the agent kept) or contradicted.
- Shown everywhere as "Inspection (simulated): the inspector found …". It never changes the agent's conclusion, which
  is frozen in the audit before the ticket opens.
- Rejecting or overriding an inspection closes the case with the person's reason, as today.
- **Lifecycle (call made):** the investigation stays `closed` once the ticket opens, as today (the stream's settled
  states are unchanged). The ticket carries the progress (inspector on the way → finding) and the screens show it.

### 5.6 Scored in the open

A live scorecard, computed from the audit log and the inspection reports of the current run:

- agent confirmed by inspection / contradicted;
- cases handled by the agent / escalated to a person, and why;
- for cases handled by the agent, correctness **evaluated after they closed** against the dataset's labels, shown as
  "evaluation, after the fact" (never available during the case; read from the inspection service);
- the model's precision on this run (its suspected fault vs the check or inspection that settled the case);
- time from alarm to decision.

Shown on the Live page (compact) and on Results (full, beside the model's held-out test scores already there).

### 5.7 Shared learning (Noosphere)

- A case confirmed by a check (closed by the agent) or by an inspection becomes a candidate card automatically, with
  no house and no time in it (the existing curation). A reviewer still publishes, declines or revokes it.
- **Cards from a simulated inspection are allowed, marked "from a simulated inspection"** on the card, in the library
  and wherever the agent's retrieval is shown (decided by the person who asked). They remain hints, never evidence:
  the agent must still confirm with a check. Because the live range repeats faults across runs, the README states that
  such cards come from the dataset's answer key.
- What is shared and what stays local, the protocol and the peer sites as a design: unchanged.

### 5.8 The platform's screens

- **Live page:** each house on the feeder drawing shows the model's current verdict (a small score bar or ring: label
  colour, top probability), updating every step; a strip shows recent steps per house; a clear split "handled by the
  agent" / "waiting for you"; the compact scorecard; the clock shows today.
- **Case page, told in order:** what the model suspected and why (SHAP) → the check that tested it and its result →
  what was ruled out, by which evidence → how it ended: closed by the agent (with its reasons) or decided by a person
  (with the simulated inspection's finding and whether it confirmed the agent).
- **Results:** the full live scorecard beside the held-out test scores.
- The layout is tidied to tell that story; the existing look (tokens, type, mimic-board style) is kept.

### 5.9 Deliverables

- `docs/demo-script.md` rewritten for the new flow (an alarm the agent closes alone; one that reaches a person; the
  inspection coming back; the scorecard).
- README updated (what the platform does, how the inspection is simulated and why it cannot leak into the
  investigation).
- A report section: the complete workflow and the escalation logic, with the scorecard's numbers from a recorded run.

## 6. Calls made in writing (for review)

The time shown on screen (5.2); restarting at the range end and the running scorecard (5.2); the `model_confirmed`
basis and the escalations that stay (5.4); the separate inspection service (5.5); the lifecycle after an inspection
(5.5).

## 7. What is left to the builder

- The exact layout of the per-house score on the feeder drawing and of the case page, within the existing style.
- The random start's minimum remaining range and the inspector's delay (in config).
- The map from the model's fault classes to their testing checks, and from v3 fault names to the agent's causes, in
  config, built from `detector/bundle/labels.json` and `configs/reasoning.yaml`.
- Which physics rules qualify as "physically certain", each justified in a comment and covered by a test.
- How the "not finished yet" message is worded to the agent.
