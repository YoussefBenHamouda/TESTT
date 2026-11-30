# The complete workflow and the escalation logic

Report section (TSYP14 Phase 2: "complete workflow, escalation logic"). Design: `docs/superpowers/specs/2026-11-27-trust-layer-that-finishes-design.md`.

## The principle

*The model proposes, the evidence confirms, people decide what matters.* The detector's answer is neither ignored
(under-trust) nor believed alone (over-trust): it is the first thing the agent tests.

## The workflow, one alarm from start to finish

1. **Readings.** The feeder service serves the v4 dataset (13 houses, 15-minute raw meter and transformer readings,
   a second meter on every house and a roof sensor on the PV houses; simulated faults and hard negatives, normal
   events made to look like faults, injected and labelled by the ML teammate) on a clock: fast while nothing is investigated, at the
   agent's measured pace while a case runs. Each run starts at a random step of a test block the detector never
   trained on. Times on screen are the wall clock; the data time is on hover.
2. **Detection.** At every step our XGBoost detector (148 leakage-audited causal features, 15 classes, frozen weights,
   per-type thresholds and a review band near them) scores
   every house. Its verdict for every house is shown on the feeder. A flagged house becomes an incident, with the
   model's probability, its suspected fault and the SHAP reasons; a late SHAP/LIME record attaches to it.
3. **Investigation.** An LLM agent (Groq `openai/gpt-oss-120b`) investigates at "now". Its case file names the model's
   suspect and the check that tests it (frozen or dropout → `frozen_run`, delay or replay → `replay_match`, noise →
   `noise_level`, phase imbalance → `phase_balance`); every house's second meter is compared with its main meter by
   `check_meter_agreement`. It chooses its tools turn by turn: the grid graph (Neo4j), the
   readings, the feeder's physical laws, the checks, reviewed past cases (Qdrant). Causes move only through rules
   measured on the dataset's labelled events; the label and the agent's text never move one. If it submits while a
   check it has could still rule out an open cause, it is sent back once.
4. **Proposal.** The agent's explanation must pass the claim checker (every number and identifier from the evidence).
   The proposal carries the causes kept and ruled out, with their evidence, and the actions.
5. **Policy.** A versioned, deny-by-default policy decides each action (section below).
6. **Person.** What the policy sends to review waits for an operator: approve, reject (with a reason), override, or ask
   the agent a question.
7. **Inspection (simulated).** An approved inspection is answered after a delay by the inspection service, which plays
   the inspector with the truth (the visitor's injection for Try it, else the dataset's label). The finding closes the
   case and says whether it confirms what the agent kept. The truth is read only by that service; the agent never calls
   it; its conclusion is in the audit before the ticket opens.
8. **Learning.** A case confirmed by a check, or by an inspection, becomes a candidate card (no house, no time) marked
   with its origin; a reviewer publishes, declines or revokes it; published cards are retrieved by later
   investigations as hints, never as evidence.
9. **Audit.** Every step above is a line in a hash-chained audit log; the scorecard is computed from it.

## The escalation logic

| Situation | What happens | Who decides |
|---|---|---|
| One family of meter/data causes left, **confirmed by the check that tests the model's suspect** | The reversible flag (raw value kept) runs; the case closes; a candidate card is made | The agent, within the policy |
| The check **contradicts** the model's suspect | Flag + inspection request, reason `model_disagrees` | A person |
| A physical cause remains (outage, overload, grid voltage event, equipment) | Flag + inspection request | A person |
| Falsified reporting suspected | Flag + inspection request | A person |
| Recalibrating a meter (changes the asset) | Proposed with a quarantine; recalibration needs approval | A person |
| Several families still open after the checks available | Flag + inspection request, reason `ambiguous_hypotheses` | A person |
| Over-trust guard: very confident on a single source | Any data repair beyond the flag goes to review | A person |
| Novel or unknown regime | Any data repair beyond the flag goes to review | A person |
| Under-trust guard: repeated low-confidence detections of a house | An inspection is added | A person |
| No model, quota spent, deadline | The safe minimum: flag + inspection request, the reason shown | A person |

The thresholds (confidence gates, evidence sources, repeat count, expiry of each action) live in
`agent/configs/policy.yaml`; the policy version is pinned per case, so a case paused before a policy change is
superseded on resume.

## Measured on a live run

Live platform, 28 November 2026, 06:15-06:25 UTC, after the fixes of that morning (free Groq tier, test block 3 of
the v3 dataset, random start; recorded before the platform moved to v4 on 30 November):

| Measure | Value |
|---|---|
| Cases settled | 5 |
| Median time from alarm to the agent's decision | 30 s |
| Closed by the agent alone | 0 |
| Sent to a person | 5: 3 several families still open (`ambiguous_hypotheses`), 2 diagnostics budget spent with a check refused |
| Checks the agent ran | 12: 1 with an outcome, 9 "cannot tell on this data", 2 refused (budget) |
| Hypothesis updates that ruled a cause out | 1 of 16 |

Earlier the same morning, case `INC-FDR-1.run-e689a14653-8-0127`: the detector suspected a frozen meter, the agent ran
`frozen_run`, and it **confirmed** it; the case still went to a person, because a confirmed frozen register does not
rule out a genuinely flat, normal house (measured on the v3 study), so a benign family stayed open beside the meter
fault.

**What this says.** The agent investigates for real and fast, and it never acts beyond the evidence: on this data the
checks' measured limits ("cannot tell": natural variability hides a sensor fault of the design size, the house's own
deviation is below what the neighbour check can see) mean most cases end with a person, flagged and explained. Three
defects found on this walk were fixed before these numbers: checks asked over a single 15-minute step (157 of 165
"could not be evaluated"), the detector's own evidence reported as a tool failure on every case, and a scorecard that
counted refused cases as handled.
