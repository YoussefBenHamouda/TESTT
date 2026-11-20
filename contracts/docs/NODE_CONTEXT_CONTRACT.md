# Node context and measurements: what the agent needs from the graph and the store

**Contract 2.2.0 · for the GraphRAG/backbone owner · from the agent layer**

The agent investigates every verdict from the ML model. For each one it asks the graph for the **context of the node**
and the store for the **measurements of the meters in that context**, then checks which physical laws hold (Ohm, the
power triangle, Kirchhoff's current and voltage laws, voltage sensitivity, energy registers, PV and device limits). Those
results decide whether the anomaly is a real grid event or a data problem.

**Send what you have.** Only the node's identity is required. Every other part is optional: the agent checks the laws
the parts present allow and says which were not checkable and why. It never needs a value you would have to invent.
What it needs is that the values you send are **true**.

Everything below is defined in the `energymind-contracts` package (folder `contracts/`) (Python, pydantic) and as JSON Schemas in
`schemas/`. Do not copy the models; depend on the package. Full field tables: `docs/MESSAGES.md` (§D `NodeContext`,
§H `MeasurementQuery`, `MeasurementBatch`).

## 1. Endpoints you serve

| Endpoint | Request | Response |
|---|---|---|
| `GET /v1/nodes/{asset_id}/context?scope_token=…&snapshot=…` | `snapshot` optional (default: the active one) | `NodeContext` |
| `POST /v1/measurements:query` | `MeasurementQuery` | `MeasurementBatch` |
| `GET /v1/grid/assets/{asset_id}?scope_token=…` | (already agreed, 2.1.0) | `GridContext` |
| `POST /v1/retrieval/evidence` | (already agreed) `CaseQuery` | `EvidenceCertificate` |

Errors use `ErrorBody`: 403 `UNAUTHORIZED_SCOPE` for a bad or foreign scope token, 404 for an unknown asset (or 403;
never an invented context), 503 when Neo4j or the store is down. The scope token is checked as for `GridContext`.

## 2. `NodeContext`: what to put in it, in priority order

Deliver from the top down: each level unlocks more of the investigation.

| Priority | Part | What it unlocks in the agent | If absent |
|---|---|---|---|
| 1 (required) | `asset`: `asset_id`, `asset_type` | The investigation runs | Request refused |
| 2 | `meters` (the node's own meter: channels with phase, **unit**, kind; cadence) | Laws on the node's own meter: S = V·I, power triangle, energy register, device limits | Those laws "not applicable"; the agent relies on the ML verdict and asks for an inspection |
| 3 | `neighbours` with `meter_id`, `relation`, `phase`, `same_zone`, `has_independent_meter`, `gateway_id`, `inferred` | Neighbour comparison; counting independent sources (a gateway shared by several meters counts once) | Falls back to `GridContext` neighbours; without any, no automatic data repair is possible (needs 2 independent sources) |
| 4 | `boundary` (nearest upstream meter: junction, feeder head or transformer), `zone_members`, `fully_metered` | Kirchhoff's current law on the zone (active and reactive): a lying meter breaks the balance | Zone balance "not applicable" |
| 5 | `supply_path` with `r_ohm`, `x_ohm` (node → boundary → transformer); neighbours' `r_common_ohm`, `x_common_ohm` | Expected voltage drop on the cable (KVL) and **predicted** voltage change at each neighbour (LinDistFlow) | Neighbour check falls back to "moved together", which may support a cause but never rules one out |
| 6 | Ratings: `contracted_kw`, `breaker_a`, `pv_kwp`, `inverter_kva`, line `max_i_a`, transformer `sn_kva` (at least on the boundary meter's own branch: `location.branch_id`); `load_model`; coordinates | Device limits, PV bounds (night generation, above the rating), **thermal loading** (an overload sends data repairs to a person), load–voltage coupling | Those laws "not applicable" |
| 7 | `zone` subgraph (buses, branches, external grids, asset buses) | Bounded what-if power flow ("would a sag at the transformer explain what the other meters saw?") and a check of your `r/x_common` | No simulation |
| always, if known | `topology_snapshot_id`, `snapshot_hash`, `valid_from`; `provenance` on elements | Approvals are refused if the snapshot changes between the check and the decision | No snapshot pinning |

**Rules for what you send**

- **Never invent.** Unknown impedance, rating, phase or meter: leave the field out (`null`). A guessed value produces a
  wrong physics verdict; a missing one only reduces what the agent checks.
- **Inferred edges.** A connection you did not verify gets `provenance: {source: "inferred", inferred: true}` and
  `inferred: true` on the neighbour. Evidence that rests on it never rules a cause out.
- **Units.** Impedances in ohm at the node's voltage level; each measured channel declares its `unit`
  (`V`, `A`, `W`, `var`, `VA`, `Hz`, `Wh`, `varh`, `1`) and `kind` (`instantaneous`, `mean`, `min`, `max`, `register`).
  An hourly maximum is not a mean.
- **Computed channels.** If a meter COMPUTES a channel from others (for example apparent power S from P and Q, or
  current from S and V), say so in `derived_from` on that channel. A law between a channel and its own sources can never
  fail, so the agent does not count it as evidence. This matters: on the published dataset we measured S = sqrt(P² + Q²)
  to 1e-7 and S = V·I to 1e-5 while its meter noise is 1e-3, i.e. S and I are computed, and a "violated" S = V·I there only
  reflected how a fault had been injected. If you do not know, leave `derived_from` empty; never guess.
- **Phase "total".** For powers and currents it is the three-phase sum; for voltage, frequency and power factor the mean.
- **Shared impedance.** `r_common_ohm`/`x_common_ohm` = impedance of the supply path the node and the neighbour share,
  counted from the source (external grid). The package function `energymind_contracts.shared_path_impedance(ctx, other)`
  computes it from the `zone` you send; the conformance suite checks your numbers against it (1 %).
- **Neighbour order.** Same zone and same phase first, then the rest of the feeder.
- **Snapshots are immutable.** The same `topology_snapshot_id` always returns the same content and hash; any change to
  the grid is a new snapshot id.
- The node never lists itself as a neighbour; meter ids are unique; the boundary meter is described in `meters`;
  consecutive `supply_path` branches share a bus.

Examples: `examples/26_node_context.json` (a house behind a junction meter, with a PV neighbour and an inferred edge),
and the minimal context inside `examples/29_law_request.json` (identity and the node's own meter only: also valid).

## 3. Measurements: `POST /v1/measurements:query`

- Query: `meter_ids` (≤ 200), `channels` (empty = every declared channel), `start`, `end`, `scope_token`, `max_points`.
- Response: one `MeasurementSeries` per meter × channel × phase, with `unit`, `kind`, `cadence_s`, `timestamps`,
  `values` and one `quality` per value: `measured`, `interpolated`, `estimated`, `missing`, `late`.
- **A missing value is `null` with quality `missing`, never 0.** Interpolated or estimated values are flagged: the agent
  never counts them as independent evidence.
- Timestamps timezone-aware, strictly increasing, inside `[start, end)`.
- A meter or channel that does not exist goes in `unavailable` (`"meter:H11/q"`); the request still succeeds.

Example: `examples/27_measurement_query.json`, `examples/28_measurement_batch.json`.

## 4. Check your service before integration

```powershell
pip install -e path\to\contracts
python -m energymind_contracts.check NodeContext my_context.json          # one message
set EMC_CONTEXT_URL=http://localhost:9000
set EMC_MEASUREMENT_URL=http://localhost:9001
set EMC_SCOPE_TOKEN=<token>  &  set EMC_ASSET=H12  &  set EMC_METER=meter:H12
set EMC_START=2026-07-14T17:00:00+00:00  &  set EMC_END=2026-07-14T18:00:00+00:00
python -m pytest conformance -q
```

The suites never fail because a part is absent; they fail when a part that is present is wrong (impedances that do not
match the zone sent, a changing snapshot, a referenced meter that is not described, a missing value sent as a number,
an unknown channel that raises an error instead of being listed).

## 5. What does not change

`GridContext` and retrieval (`CaseQuery` → `EvidenceCertificate`) stay as agreed in 2.1.0. Contract 2.2.0 only adds
messages and one optional field (`unit` on physics checks); every 2.1.0 message is unchanged.
