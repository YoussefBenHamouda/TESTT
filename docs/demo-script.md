# The 3-minute demo

For the live pitch and the demo video. Everything shown is the live platform (`scripts\up.ps1`), on a day the Groq
free quota is untouched (it allows about 5 investigations a day: record in one sitting).

**Before you start (10 min ahead)**
- `scripts\up.ps1` running; signed in; the browser at 1440 px wide or more.
- The live stream started at least 5 minutes earlier, so the queue holds detections and one case is under
  investigation. If the quota is low, start with `EM_STACK_AUTOSTART=0` and use the recorded cases plus one Try it.
- Pick the house for Try it (house_07 works well: a grid-only house, so the fault is plain to see) and leave "meter frozen" selected.

| Time | Screen | What to say |
|---|---|---|
| 0:00-0:20 | Live, top: the status line and the feeder | "This is a smart-metered feeder in Tunisia, 13 houses, four with solar and batteries, drawn from our grid graph. Our detector scores every house every 15 minutes from the raw meter readings; red houses are what it just flagged." |
| 0:20-0:50 | Click the case under investigation | "A verdict from our detector: a measurement problem at 99 %, and why, by its SHAP attribution. The agent now investigates: each step is a tool it chose, the grid around the house, its readings, the physical laws, a check. It cannot change a cause by writing text, only by evidence." Point at the goal markers 1 and 2. |
| 0:50-1:30 | Try it: house_07, meter frozen, Inject | "Now let's break a meter ourselves. The fault is written into that house's readings, the same way the dataset was built. Nobody tells the detector: it scores the readings like any data." The case appears in the queue, then on the stage tagged "injected by you". |
| 1:30-2:10 | The policy gate on a finished case | "The model never decides what happens. A versioned policy does: flagging the readings is reversible, so it runs alone; sending an inspector waits for a person. I can approve, reject, or ask the agent a question." Point at marker 3. If the injected case has proposed, show "What was injected": the truth, revealed only now. |
| 2:10-2:40 | Results: the strip at the top | "On the same verdicts, the Phase 1 rule automatically repaired a reading that was a real event or a false alarm; our layer, never. The true cause is never ruled out. And our detector, on data it never trained on: 98 % of its alarms are real." |
| 2:40-3:00 | Noosphere | "Sites learn from each other without sharing anyone's readings: reviewed cases travel as hints, raw readings stay in the house. This site is live; the others show the design." |

**If something goes wrong**
- The model's quota runs out: the case says "the agent could not conclude", readings flagged and an inspection
  requested. Say so: it is the safe minimum, and the policy still decides.
- The detector does not flag an injected fault: the panel says so. Say so: tampering is the detector's weakest type
  (47 % of its steps), which is why the agent and the physics exist.
