# Weighing the evidence — design

Date: 2026-11-28. Branch `phase2`. Builds on `2026-11-27-trust-layer-that-finishes-design.md`.

## 1. Intent

The agent now investigates for real, but on the live platform no case closes alone (28 Nov 2026, 06:15-06:25 UTC:
5 cases, 0 closed by the agent; 9 of 12 checks answered "cannot tell"; 1 of 16 hypothesis updates ruled a cause out).
The reason: evidence is used only as yes/no rules. A cause is open until a check *rules it out*, and on 15-minute data
most checks honestly cannot. Even a confirmed frozen register cannot strictly rule out a genuinely flat, normal house.

Diagnosis systems elsewhere do not wait for certainty: they keep a probability per cause, update it with every test
result, choose the next test by its expected information, and stop when one cause is likely enough; utilities route
smart-meter anomalies above a confidence threshold to automatic action and the rest to a person (sources in the
README, section "Inspiration"). We already hold what that needs: for every check and every law, measured counts of
each outcome under each true cause, clean data and "cannot tell" included (`agent/configs/check_power.yaml`,
`law_power.yaml`, from the studies on the v3 dataset's labelled events).

**The change: weigh the evidence.** Every case carries a probability per cause, starting from the detector's own
per-cause probabilities and updated by every check and law answer with the measured tables. When one meter or data
fault is likely enough and only the reversible flag is involved, the case closes alone; otherwise a person decides,
seeing the probabilities. It also answers the brief's goal 2 (confidence scores) per cause, not only per verdict.

Also in scope (the user's point 2): the agent's conclusion in English, and two wordings on the platform. Not in scope:
the demo recording and the report.

## 2. Goals, non-goals, anti-goals

Goals
- G1 A probability per open cause on every case, from the detector's per-cause probabilities and every check/law answer.
- G2 A case closes alone when its leading cause is a meter/data fault at or above a threshold, with only the
  reversible flag; the threshold is measured so that wrong automatic closures stay rare on labelled events.
- G3 The case file names the check expected to tell the agent the most (value of information); the agent stays free.
- G4 The case page and the scorecard show the probabilities and the threshold, labelled as estimates.
- G5 Conclusions in English; the two wordings fixed; the README lists the inspiration sources for the pitch.

Non-goals
- No change to the detector's weights; no retraining; no new checks or laws.
- No change to the policy's principle: automatic data repairs beyond the flag still face the over-trust and
  novel-regime guards; inspections and asset changes still need a person.

Anti-goals
- **Probability overriding hard evidence.** A cause a measured rule eliminated stays at zero; a probability never
  revives it. Hard rules first, weighing second.
- **Closing on the model alone.** The detector's probabilities are the starting point only; a case may close alone only
  if at least one check or law answered (not "unsupported" by error) on it.
- **Truth leaking.** Calibration reads labels only in the benchmark (rule R10), offline; nothing at run time reads them.
- **Overclaiming.** The numbers are estimates from small measured cells; they are shown and logged as such.

## 3. Constraints

- Thresholds live in configs (`agent/tests/test_no_scripting.py`); the closing threshold lives in `policy.yaml`
  (it decides what runs without a person) with the calibration file it came from.
- The likelihood tables are generated files (`check_power.yaml`, `law_power.yaml`); they are read, not edited.
- Free Groq tier: no extra LLM calls for the weighing (it is arithmetic in the engine).
- Every update is audited (`belief_updated`); contract changes, if any, are additive.

## 4. Approaches considered

- A. Close a check-confirmed meter fault when only "normal house" causes remain. Tiny, but only helps frozen-like cases
  and is still all-or-nothing.
- **B. Weigh the evidence with the measured tables (chosen by the user).** General, measured, explainable; the most work.
- C. Sharper checks for 15-minute data (e.g. a whole register frozen, voltage included). Narrow.

## 5. The design

### 5.1 The detector's starting point (prior)

The raw-stream runtime adds to each flagged verdict's `window` (a free dict in the contract, no change) a
`cause_probs` map: the model's 15 class probabilities folded into the agent's causes with the existing table
`detector/v3_verdict.TYPES` (each class to its first cause), plus `normal` from the model's normal probability. The
agent's prior over the case's causes: each cause gets its share of `cause_probs`; causes the detector does not name
(rival families the agent adds) share a small floor (config) so they are never impossible a priori; `normal` is spread
over the causes `reasoning.yaml` declares as clean data (`clean_data_is`). Normalised. A verdict without `cause_probs`
(older producers, physics-only cases) starts from a uniform prior over its open causes.

### 5.2 The measured likelihoods

For each check and law, `P(outcome | cause)` from the `observed` counts of `check_power.yaml` / `law_power.yaml`:
a cell `kind` or `kind:channel` maps to the agent's cause (channel-specific cells used when the case's channel
matches), `none:*` cells to the clean-data causes. Laplace smoothing (alpha in config) so an outcome never seen under a
cause is unlikely, not impossible. "unsupported" is an outcome like any other (it is informative: it happens more under
some causes). A check or law with no table, or a cause with no cell for it, leaves that cause's weight unchanged
(likelihood 1). A result obtained through a fallback, or a law `not_applicable`, does not update.

### 5.3 The weighing (posterior)

A pure module (`agent/energymind_agent/case/belief.py`):
`prior(hyps, cause_probs, cfg) -> dict[cause, p]`, `update(belief, check_or_law_id, outcome, channel) -> dict`.
The engine keeps `state["belief"]`, applies `update` after each check result and each law result (where it already
applies `update_hypotheses`), sets eliminated causes to 0 and renormalises, and audits
`{"type": "belief_updated", "source", "outcome", "top": [[cause, p], ...]}`. Hard rules first: elimination happens as
today, then the weighing.

### 5.4 Closing alone

The proposal builder gets the belief. New branch, before the measurement-family table: if the leading cause is a
meter/data cause (family `measurement`, not `falsified_reporting`), its probability is at or above
`policy.yaml belief.close_min`, at least one check or law answered on the case, and the model and the evidence do not
disagree, the actions are the flag only and the case closes; the escalation reason stays `none`, the proposal carries
the probabilities. A candidate card is made as for a check-confirmed case (origin `check_confirmed` is reused with the
leading cause; or a new origin `weighed` — builder's call, contract additive). Otherwise today's table applies, and a
person sees the probabilities. Physical causes, falsified reporting, recalibration and disagreements still go to a
person whatever the probability.

### 5.5 Which check next (value of information)

`belief.py` also ranks the unused supported checks by expected reduction of uncertainty (expected entropy after the
check, from the same tables). The case file gains a line "the check expected to tell you most: X (and why in one
phrase)"; the "not finished yet" guard names the best one first. The agent remains free to choose.

### 5.6 Calibrating the threshold

A benchmark script (`services/energymind_services/benchmark/belief_calibration.py`, reads labels: R10-compliant)
replays the study's labelled events: for each event, the detector's `cause_probs` for its window, the check and law
outcomes the study recorded, the posterior (likelihoods estimated leaving that event's block out, so an event never
weighs itself). Output `results/agent/belief_calibration.json`: for thresholds 0.80-0.99, the share of events that would
close alone and the share of those whose leading cause is wrong. `close_min` is the smallest threshold whose wrong
share is at most the target (config, e.g. 5 %), written into `policy.yaml` with the file's hash; if no threshold meets
the target, `close_min` is 1.0 (nothing closes on weighing) and the report says so.

### 5.7 On screen

- Case page, "How it was settled": a small bar per open cause (probability, estimate), the threshold marked; when the
  case closed alone on weighing, "Closed by the agent: frozen or dropout at 97 % (threshold 95 %, estimates from
  measured checks)".
- Scorecard: "closed by weighing" counted beside "confirmed by a check"; Results shows the calibration curve's summary
  (threshold, expected wrong-closure share).

### 5.8 Point 2

- The agent's conclusion is written in English (the agent's prompt and/or `settings.language` default; builder finds
  where the French came from on case `…0090`).
- "Closed by the agent" is shown only when an action actually ran; "confirmed the agent" becomes "was among the causes
  the agent kept".
- README: a section "Inspiration" listing the sources of this design (for the pitch).

## 6. Decisions from the review (2026-11-28)

Decided by the person who asked:
- **The wrong-closure limit is 1 in 10** (10 %): closing alone only ever runs the reversible flag (raw values kept,
  undone with a click), so a wrong closure costs little; the limit is stated wherever a weighed closure is shown.
- **Time box: about 1.5 days.** If the calibration finds no threshold meeting the limit, `close_min` is 1.0 (nothing
  closes on weighing, said openly) and **approach A is added as the fallback**: a check-confirmed meter fault closes with
  the flag when only clean-data ("normal house") causes stay open beside it.

Calls made in writing (from the builder check):
1. **Order of the rules.** The weighing branch comes first in `select_actions` (it is what compares families). It never
   closes when: the detector's label is `unresolved`; the label points to the other family; the model and the evidence
   disagree; the leading cause is a calibration kind (drift, bias, scale: the remedy is recalibration, a person).
   Falsified reporting, always open on power cases, blocks a closure only when its own probability reaches
   `belief.falsified_alert` (config), not merely by being open.
2. **What the calibration replays.** Only events the detector never trained on (its val and test blocks, by the split
   calendar); "block" means the split-calendar block (leave-one-block-out likelihoods). Per event: the detector re-run on
   its 28-day history for `cause_probs`; the agent's real cause list (`ensure_rival_families` plus the rules that rule
   causes out); the evidence the agent really gets within its budget (the law screen and the two checks ranked best by
   value of information), not every check.
3. **Causes with no measured cell** get the average likelihood over the measured causes for that outcome (neutral), and
   can never be the cause a case closes on.
4. **"Cannot tell" is weighed** with its measured likelihood, but closing alone needs at least one check or law that
   gave a supported outcome (`check.supported` true, or a law verified/violated).
5. **"No fault" is one state:** the model's normal probability and the clean-data causes are compared as one combined
   state; a meter fault must reach `close_min` over all states, "no fault" included.

## 7. What is left to the builder

- The prior floor, the smoothing alpha, the wrong-closure target (all in config).
- The exact cell-to-cause mapping for channel-specific cells, within the rule above.
- Whether the card reuses `check_confirmed` or adds `weighed`.
- How the VOI line is worded; the bar layout within the existing style.
