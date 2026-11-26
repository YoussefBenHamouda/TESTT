# The 3-minute demo

For the live pitch and the demo video. Everything shown is the live platform (`scripts\up.ps1`). Each Groq free key
allows about 5 investigations a day; with several keys in `GROQ_API_KEYS` the agent rotates between them. Record in
one sitting on a day the keys are untouched.

**How time moves on the screen.** The feeder is replayed on a clock. While nothing is being investigated, a
15-minute step of data passes every few seconds, so the houses and their power keep moving. When the detector flags a
house, the agent investigates it at "now", and the clock slows to the agent's own pace (the median of its recent
investigation times): one step of data for one investigation. Alarms that arrive meanwhile wait their turn in the
queue. The status line under the header always says which pace it is at.

**Before you start (10 min ahead)**
- `scripts\up.ps1` running; signed in; the browser at 1440 px wide or more.
- The stream started at least 5 minutes earlier, so the queue holds detections and one case is under investigation.
  If the keys are low, start with `EM_STACK_AUTOSTART=0` and use the recorded cases plus one Try it.
- Pick the house for Try it (house_07 works well: a grid-only house, so the fault is plain to see) and leave "meter
  frozen" selected.
- Have one finished case ready to decide (state "awaiting approval"), ideally an earlier Try it whose truth you know.

| Time | Screen | What to say |
|---|---|---|
| 0:00-0:20 | Live, top: the status line, the feeder and the strip of steps | "A smart-metered feeder in Tunisia, 13 houses, four with solar and batteries, drawn from our grid graph. The data runs on a clock: fast while the feeder is quiet, at the agent's pace when it investigates. Our detector scores every house at every 15-minute step from the raw meter readings; red is what it just flagged." |
| 0:20-0:50 | Click the case under investigation | "A verdict from our detector, and why, by its SHAP attribution. The agent investigates it at 'now': each step is a tool it chose, the grid around the house, its readings, the physical laws, a check. It cannot change a cause by writing text, only by evidence." Point at the goal markers 1 and 2. |
| 0:50-1:20 | Try it: house_07, meter frozen, Inject | "Now let's break a meter ourselves. The fault is written into that house's readings just ahead of the clock, the same way the dataset was built. Nobody tells the detector: it scores the readings like any data." The row says "waiting for the clock", then the case appears in the queue tagged "injected by you". |
| 1:20-1:55 | The policy gate on the finished case | "The model never decides what happens. A versioned policy does: flagging the readings is reversible, so it ran alone; sending an inspector waits for a person." Approve the inspection. Point at marker 3. On a Try it case, show "What was injected": the truth, revealed only now. |
| 1:55-2:20 | "Record the true cause" on the same case | "The inspector reports back. I record what the cause really was: it becomes a candidate card, with no house and no time in it." Pick the cause, "an inspection", Record. |
| 2:20-2:45 | Noosphere: Waiting for review, the case library, the shareable package | "A reviewer publishes it, and the agent will retrieve it as a hint on the next similar case, here or at another site. A wrong card is revoked with a reason. What this site shares: reviewed cards, the law tolerances it learned, its detector with its leakage audit. The raw readings never leave." Publish. Point at marker 4. |
| 2:45-3:00 | Results: the strip at the top | "On the same verdicts, the Phase 1 rule automatically repaired readings that were real events or false alarms; our layer, never. And our detector, on blocks it never trained on: 98 % of its alarms are real." |

**If something goes wrong**
- The keys run out: the case says "the agent could not conclude", readings flagged and an inspection requested. Say
  so: it is the safe minimum, and the policy still decides.
- The detector does not flag an injected fault: the row says "not flagged by the detector". Say so: tampering is the
  detector's weakest type (47 % of its steps), which is why the agent and the physics exist.
- A decision or a record shows an error: reload the page (a page opened before a restart may be out of date).
- In the recorded replay (`--replay`), the pages are the same but read-only: nothing is decided, recorded or published.
