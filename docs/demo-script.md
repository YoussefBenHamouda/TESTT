# The 3-minute demo

For the live pitch and the demo video. Everything shown is the live platform (`scripts\up.ps1`). Each Groq free key
allows about 5 investigations a day; with several keys in `GROQ_API_KEYS` the agent rotates between them. Record in
one sitting on a day the keys are untouched.

**The story:** the model proposes, the evidence confirms, people decide what matters.

**How time moves on the screen.** Every house is scored by our detector at every step of the feeder clock, and its
verdict shows on the house (normal 99 %, frozen or dropout 99 %...). While nothing is investigated, a 15-minute step of
data passes every few seconds; when the detector flags a house, the agent investigates it at "now" and the clock slows
to the agent's own pace. Times on screen are your clock; the simulated feeder's 2018 data time is on hover. Each run
starts somewhere different in the data, and the feeder never ends.

**Before you start (10 min ahead)**
- `scripts\up.ps1` running; signed in; the browser at 1440 px wide or more.
- The stream started at least 5 minutes earlier, so the scoreline has numbers and one case has been settled.
- Pick the house for Try it (house_07: a grid-only house) and leave "meter frozen" selected.
- Have one case "waiting for you" ready (a physical cause, or a disagreement).

| Time | Screen | What to say |
|---|---|---|
| 0:00-0:20 | Live, top: the feeder with a verdict on every house, the status line, the scoreline | "A smart-metered feeder in Tunisia, 13 houses, drawn from our grid graph. Our XGBoost detector scores every house at every step from the raw readings: here is its answer for each house, live. Under it: what the agent handled alone, and what waits for a person." |
| 0:20-0:55 | Click a case the agent closed alone: "How it was settled" | "The detector suspected a frozen meter at 99 %. The agent does not take its word: it ran the check that tests exactly that, and the check confirmed it, which rules out an outage or a falsified reading. Only a reversible flag was needed, so the case closed without anyone. That is our answer to over-trust and under-trust: the model's answer is tested first, never believed alone." Point at markers 1, 2, 3. |
| 0:55-1:25 | Try it: house_07, meter frozen, Inject | "Now let's break a meter ourselves. The fault is written into that house's readings just ahead of the clock. Nobody tells the detector: watch the house's verdict change at the next step." The verdict turns red; the case appears tagged "injected by you". |
| 1:25-2:05 | The case waiting for you: the policy gate, Approve the inspection | "This one the agent could not settle alone: a physical cause needs an inspector, and a person sends one. The versioned policy decides, never the model." Approve. "The inspector (simulated, from the dataset's answer key, which never reaches the agent) reports back in a minute and closes the case: it says whether the agent was right." |
| 2:05-2:35 | The same case a minute later: "Inspection (simulated): the inspector found ..."; then Noosphere | "Confirmed, or not: the platform shows both. A confirmed case becomes a card other sites can retrieve as a hint, once a reviewer publishes it, marked with where it came from. No house and no time leave this site." Publish the card. Marker 4. |
| 2:35-3:00 | Results: the live scorecard | "Everything is scored in the open: how often the agent closed a case alone and was right, how often it escalated and why, how often the inspection confirmed it, and our detector on data it never trained on: 98 % of its alarms are real." |

**If something goes wrong**
- The keys run out: the case says "the agent could not conclude", readings flagged and an inspection requested. Say
  so: it is the safe minimum, and the policy still decides.
- The detector does not flag an injected fault: the row says "not flagged by the detector". Say so: the detector is a
  real model and misses some faults, which is why the agent and the physics exist.
- No case closed alone yet: the policy's guards send any data repair to a person when the model is very confident on a
  single source or the regime is unknown; only the reversible flag runs alone. Say so: that is the line we chose.
- A page opened before a restart may be out of date: reload it.
- In the recorded replay (`--replay`), the pages are the same but read-only: nothing is decided, recorded or published.
