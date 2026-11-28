# EnergyMind Tunisia: the trust layer (TSYP14 Phase 2)

An AI that stands between a smart-metered low-voltage feeder and any automated action on it. **Our detector** flags a
reading from the raw meter data; an **LLM agent** (Groq, `openai/gpt-oss-120b`) investigates it by choosing tools over
the grid graph, the readings, the physical laws of the feeder and reviewed past cases; a **versioned policy**, never the
model, decides what may run; an **operator** approves, rejects or questions the agent. Every step is in a hash-chained
audit log.

## Start it

```powershell
powershell -ExecutionPolicy Bypass -File scripts\up.ps1 -DatasetDir C:\path\to\energymind_v3_dataset
```

Needs Python 3.14 and Docker Desktop. It asks once for your Groq API key (https://console.groq.com/keys; stored in
`.env`, never printed), installs the packages, sets up the dataset, learns this site's calibration (about 10 minutes,
first run only), starts the stores and the platform, and opens **http://127.0.0.1:8000/platform**. Sign in with the
`OPERATOR_KEY` line of `agent/.stack.env`. On Linux or macOS: `scripts/up.sh <dataset folder>`.

More model capacity: list several Groq keys in `.env` as `GROQ_API_KEYS=key1,key2,...` (one per account you are
allowed to pool). The agent gives each call to a key with budget left; a key Groq reports as spent rests until its
retry-after while the call moves on. The budget bar shows the pooled budget; its tooltip lists each key by its last
four characters.

A fresh clone is never empty: finished investigations recorded on this platform (`demo/store`, 26 November 2026) are
copied in the first time, and the footer says so. The live stream then starts on a test block of the dataset (data the
detector never trained on), and **Try it** lets you break a meter yourself and watch the detector and the agent handle it.

## The four challenge goals, and where the platform answers them

| Goal | What we built | Where to see it |
|---|---|---|
| 1. Anomaly and bias detection | XGBoost on 111 leakage-audited features from raw meter and transformer readings, 14 anomaly types, scored live every 15 minutes; the agent tells a real grid event from a measurement problem with the feeder's physics (18 laws, 9 checks) | Live: the feeder and the detected queue; Results: the detector on held-out blocks |
| 2. Confidence and explainability | The model's probability and SHAP reasons on every verdict; the agent's explanation checked claim by claim against the evidence; a hash-chained audit trail | Live: the verdict, the agent's turns, the audit trail |
| 3. Human-AI escalation | The model proposes, the evidence confirms, people decide what matters: a meter fault confirmed by a check closes alone with a reversible flag; a physical cause, a disagreement between the model and the evidence, or causes still open go to a person, whose approved inspection comes back (simulated) and closes the case. A deny-by-default policy decides every action | Live: the scoreline, "How it was settled", "You decide"; Results: the live scorecard |
| 4. Shared learning | Reviewed cases become cards other sites retrieve as hints, never proof; raw readings never leave the house | Noosphere page |

Numbered markers on the platform open each goal's card; **Guide** walks through the page in five steps.

## Measured

- **Detector**, on the dataset's four test blocks (13 houses, 69,888 steps, labels opened after scoring): alarm
  precision 0.98, step recall 0.52, macro F1 0.73 over the 14 types (0.93 over the 11 it detects), 0.14 false alarms
  per house-day. Leakage audit: 0 suspect features. `results/detector/v3_test.json`
- **Agent with policy vs the Phase 1 rule**, same verdicts (5 events, free model tier): wrong automatic repairs 0 vs 1,
  true cause never ruled out, kept open in every event, backed by evidence in 67 %. `results/agent/ml_impact_agent.json`
- **Cost**: about 33k model tokens and 8 calls per investigation; the free tier (200k tokens a day) allows about
  5 investigations a day. `results/agent/running_cost.json`

## What is where

| Folder | What it is |
|---|---|
| `agent/` | The agent: `harness/` (Groq client and rate limiter, tools, case file, agent loop), `engine/` (one checkpointed agent turn per step, policy, approvals, executor), `service/` (HTTP API and the platform), `configs/` (`agent.yaml`, `policy.yaml`, `reasoning.yaml`, the measured `law_power.yaml` / `check_power.yaml`) |
| `physics/` | The physical-law engine (L1-L18) on any node context |
| `knowledge/` | The Neo4j grid graph and the Qdrant case index (multilingual-e5) |
| `services/` | Measurement store, checks, case library, approvals, the detector runtime (`raw_stream`), Try it (`replay/tryit.py`, `detector/injector.py`), benchmarks |
| `contracts/` | The typed messages every part speaks |
| `detector/bundle/` | Our detector: model, feature code, SHAP/LIME, leakage audit |
| `detector/training/` | How the detector was trained and how the anomalies were injected (`scripts/02_inject.py`, `inject_lib.py`) |
| `docs/ml/` | Reports: injection method, injection validation, benchmark, explainability, leakage audit |
| `demo/store/` | Finished investigations recorded on this platform, copied into an empty stack |
| `results/` | Every measured number the platform shows |
| `compose.yaml` | Neo4j, Qdrant, PostgreSQL |

The dataset (13 houses of a SimBench rural feeder adapted to Tunisia, 2018 at 15 minutes, 492 injected events,
train/validation/test by 14-day blocks) is git-ignored; `scripts/up.ps1` copies it into `services/data/v3`.

## How the agent works

Every house is scored by the detector at every step of the feeder clock; its verdict shows on the house, live.

1. A verdict (or a broken physical law) opens an incident; the engine validates it and reads the node's context.
   The detector's suspected fault (e.g. a frozen meter) is given to the agent as a **lead**, with the check that tests
   it (`frozen_run`, `replay_match`, `noise_level`, `phase_balance`). A lead is never evidence: the label rules
   nothing out.
2. **Investigate**: each step is one model turn. The model reads the case file (incident, causes with the evidence
   applied so far, tool results, budget) and calls a tool: `get_node_context`, `explore_grid`, `get_measurements`,
   `evaluate_laws`, `run_check`, `simulate_hypothesis`, `search_cases`, `get_explanation`, `note`, or
   `submit_proposal`. Tool results move causes only through study-backed rules (each measured on the dataset's
   labelled events); text never does.
   If the agent submits while a check it has could still rule out an open cause, it is sent back once to run it.
3. **Propose**: the explanation must pass the claim checker (every number and id from the evidence); one repair turn,
   else the template. A recommended action is kept only if the evidence allows it, and may only be more cautious.
4. **Policy** decides per action; **a person** decides the rest, or asks the agent a question. A meter fault the
   lead's check **confirmed** closes with the reversible flag alone and becomes a candidate card; a check that
   **contradicts** the model sends the case to a person.
5. **Inspection (simulated)**: an approved inspection is answered after a short delay by the inspection service, which
   plays the inspector: it finds what is really wrong with that house in that case's window (the visitor's injection
   for Try it, else the dataset's fault label). The finding closes the case, says whether it confirms the agent, and
   becomes a card marked "from a simulated inspection". **It can never reach the investigation**: the labels are read
   only by that service, the agent never calls it, the agent's conclusion is in the audit before the ticket opens, and
   a test (`agent/tests/test_truth_never_reaches_the_agent.py`) guards it. Because the live range replays the same two
   weeks, a published simulated-inspection card comes from the dataset's answer key; cards are hints, never evidence.
6. No model key, or the quota spent: the case ends "agent could not conclude", readings flagged and an inspection
   requested, the reason shown.

## Weighing the evidence, and where the idea comes from

Every case carries a probability per cause (shown on the case page as estimates): it starts from the detector's own
per-cause probabilities and is updated by every check and law answer with how often that answer was measured under
each cause in our studies on the dataset's labelled events (`agent/configs/check_power.yaml`, `law_power.yaml`). The
agent is told which check would tell it the most. A frozen or dropped-out meter, or replayed data, closes alone with
the reversible flag when the weighed evidence reaches the measured threshold and the check/law answers raised it above
the detector's own start; everything else goes to a person. The threshold (0.99) and those two causes were measured on
events the detector never trained on: 21 of 191 held-out event rows would close alone and none names the wrong cause
(a true wrong-closure rate below about 14 % at 95 % confidence); `results/agent/belief_calibration.json`.

### Inspiration (for the pitch)

- Sequential diagnosis by value of information: Kalagnanam and Henrion, *A Comparison of Decision Analysis and Expert
  Rules for Sequential Diagnosis*, https://arxiv.org/pdf/1304.2362
- Information-value fault diagnosis of a train door system, https://www.ncbi.nlm.nih.gov/pmc/articles/PMC7412218/
- Multistage decision optimisation for aircraft preflight dispatch (test sequencing and stopping),
  https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/7209814
- Dayanik, Goulding and Poor, *Bayesian sequential change diagnosis*, https://arxiv.org/pdf/0710.4847
- Wahl and Sheppard, extracting decision trees from diagnostic Bayesian networks (stopping criteria),
  https://www.cs.montana.edu/sheppard/pubs/phm-2010.pdf
- Diagnosing root causes of anomalous AMI (smart-meter) information, routing by likelihood to automation or review,
  https://patents.google.com/patent/US11067618
- Analysis of smart meter data based on frequency content (confidence-gated human review),
  https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/10690512
- Actionable alerting and diagnostics for water metering (human-in-the-loop learning),
  https://patents.google.com/patent/US11803778
- A review of smart meter data analytics, https://arxiv.org/pdf/1802.04117

## Tests

```powershell
.venv\Scripts\python -m pytest services\tests physics\tests -q
```

```powershell
cd agent; ..\.venv\Scripts\python -m pytest tests -q --ignore=tests/test_live_groq.py
```

## Credits

The detector, its training and injection code, the reports in `docs/ml` and the dataset were built by our ML
teammate (`detector/TEAMMATE_README.md`); the platform runs them unchanged and measures them with its own scripts.
