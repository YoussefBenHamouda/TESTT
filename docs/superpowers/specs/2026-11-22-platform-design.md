# The EnergyMind platform for the judges (design)

Date: 2026-11-22 · Status: draft for approval · Approach: **B, a story-first control room**

## 1. Intent

The TSYP judges evaluate the hackathon through the platform; they do not read the backend. In a 3-minute demo (and
when they click around afterwards) the platform must make our added value obvious, in the order it happens:

1. **Detect**: the ML teammate's detector, run unchanged, streams verdicts onto the real feeder.
2. **Investigate**: an LLM agent reasons for itself: it reads the grid graph, evaluates physical laws, runs checks,
   compares neighbours' measurements, consults reviewed cases, and says what it concluded and why.
3. **Decide**: a claim checker verifies every number it wrote; a versioned policy (never a model) decides per action.
4. **A person stays in control**: approve, reject, override, or ask the agent a question.
5. **Learn**: a reviewed outcome becomes a shared case another house can retrieve.
6. **Proof**: measured results against the Phase 1 rule, honest about limits.

Anti-goals: anything that looks templated ("vibe coded"), canned, or hardcoded; any number on screen not produced by
the running system; a replay presented in the platform.

## 2. Two stacks

- **Live stack** (what the platform is): `run_stack.py` + Docker (Neo4j, Qdrant, PostgreSQL) + Groq. Real streaming:
  the agent's audit trail is **pushed** to the browser the moment each event is appended (server-sent events), so a
  judge watches each agent turn appear as the model produces it. The detector source keeps streaming the injected
  dataset onto today's clock.
- **Replay stack** (for recording the demo video only, never linked from the platform): `scripts/replay_platform.py`
  serves the same platform from a recorded live run's state folder and pushes its audit events with their recorded
  timing (optionally faster). Same UI, same routes, read-only (no decisions sent). Claude's call (veto if you
  disagree): the footer shows the run's real id and date in small type, because a recorded run presented as live
  to judges would be misleading if asked; it is not a banner and nothing else differs.

## 3. Audience and job

TSYP judges (IEEE PES/IES engineers and students), on a projector or a screen share, plus a laptop when they explore.
Job: in under 3 minutes, see that an AI investigated a grid anomaly with physics and evidence, that its authority
comes from a policy, and that a person decides.

## 4. Visual direction (frontend-design plan)

Subject vernacular: the **one-line diagram and the control-room mimic board** of a distribution utility (STEG):
conductors, busbars, a transformer symbol, breakers, state colours with fixed meanings. Light ground, because
projectors wash out dark UIs, and because a mimic board is drawn, not glowing.

Palette (each colour carries one meaning everywhere):

| Token | Hex | Meaning |
|---|---|---|
| `--vellum` | `#EDF0EA` | ground (cool grey-green drawing paper) |
| `--ink` | `#16232D` | text and drawn conductors |
| `--cable` | `#2F6690` | the grid: lines, buses, the graph |
| `--probe` | `#C98A00` | the agent is looking here / investigating |
| `--fault` | `#C0392B` | violated law, alarm, ruled-out cause |
| `--held` | `#2E7D4F` | verified law, supported cause, approved |
| `--human` | `#6A4C93` | a person decides |

Type: **Archivo** (a grotesque with real widths: condensed for the diagram's labels, normal for UI, expanded for the
few headlines), tabular figures for every number. The agent's own reasoning is set in **Source Serif 4**: the only
serif on screen, so the machine's thinking reads like a field engineer's notebook and is never confused with UI
chrome. No all-caps labels, no monospace data labels, no emoji logo, no arrow-suffixed buttons. Fonts served from
the platform itself (no dependency on the venue's internet).

Layout (desktop/projector; stacks vertically below 1100 px):

```
┌───────────────────────────────────────────────────────────────────────────────────────────────┐
│ EnergyMind  Feeder FDR-1 · Tunis       live ●   agent ready   Groq 5.8k of 8k tokens this min  │
├────────────┬───────────────────────────────────────────────────┬─────────────────────────────┤
│ Incidents  │  The feeder (from the Neo4j graph)                │  The investigation          │
│            │                                                   │  house_11 · physical event  │
│ ● house_11 │   TR ━━┳━━ b3 ━━┳━━ house_01                       │  detector 0.97              │
│   agent    │        ┃        ┗━━ house_02                      │                             │
│   turn 4   │        ┣━━ b7 ━━━━━ house_11  ◉ (probe)            │  Turn 1  read the grid…     │
│ ○ house_04 │        ┗━━ …                                       │  Turn 2  laws: L7 violated  │
│   a person │   houses coloured by state; the neighbours the    │  Turn 3  neighbours moved   │
│   decides  │   agent queried and the supply path light up      │  (serif reasoning, live)    │
│            ├───────────────────────────────────────────────────┤                             │
│            │  Causes   grid │ meter │ equipment │ benign        │  Gate                       │
│            │  outage ●supp  sensor_bias ✕ruled out …           │  claim check passed         │
│            │  (each cause moves when evidence arrives)          │  policy: flag allow,        │
│            │                                                   │  inspection: a person       │
│            │                                                   │  [Approve] [Reject] [Ask]   │
└────────────┴───────────────────────────────────────────────────┴─────────────────────────────┘
```

Pages (top navigation, three only): **Live** (the stage above), **Results** (measured: agent vs the Phase 1 rule,
by anomaly type, concluded vs fallback, latency and tokens; every case opens its recorded trail), **Inside** (the
grid graph explorer on Neo4j, the shared case library on Qdrant with the latest retrievals, the LLM budget and the
policy table, the integration map).

Motion: one orchestrated moment only, when an agent turn lands: the turn slides into the investigation column, the
houses it touched pulse once on the diagram, and the causes it moved animate to their new column. Nothing moves on
its own otherwise. `prefers-reduced-motion` turns it into a fade.

Principles: the diagram is the hero and is drawn from the real graph; every pixel of state comes from a pushed
event; the agent's words are shown verbatim (its reasoning summary, its tool, its evidence id); the human moment
is the largest control on screen.

## 5. Backend additions

- `GET /v1/platform/stream` (SSE): audit events pushed on append (in-process fan-out from the audit writer), plus a
  `budget` event (limiter state) every few seconds and on change. Auth: the same key, passed as a query token
  scoped to reading (EventSource cannot set headers).
- `GET /v1/platform/feeder`: unchanged contract, now fed by the Neo4j graph service (already wired); plus houses'
  PV/battery from the context, for the diagram's symbols.
- `GET /v1/platform/agent`: model, spec, limiter state (tokens/requests remaining, reset), investigations in flight.
- `GET /v1/platform/cases`: the shared case library's approved cards and recent retrievals (via the cases service).
- Results page reads `results/agent/ml_impact_agent.json` (the LLM agent's run) with the concluded/fallback split.

## 6. Decided

- Approach B; judges first; live is the platform; replay is a separate stack for the video only.

## 7. Claude's calls

- Plain HTML/CSS/JS, no build step, no framework (nothing to install before the demo); the old platform files are
  replaced, the routes kept so tests and the operator flow stay valid.
- Light mimic-board theme with the palette above; Archivo + Source Serif 4, self-hosted.
- The replay footer shows the recorded run's id and date (see §2).
- "Send a verdict yourself" stays, moved to Inside (useful for a judge's own test, not the stage).

## 8. Left to the builder

Exact diagram layout algorithm (tree from the transformer bus, depth on x), spacing scale, component markup,
the SSE fan-out mechanism, keyboard shortcuts (A approve, R reject, Q ask).
