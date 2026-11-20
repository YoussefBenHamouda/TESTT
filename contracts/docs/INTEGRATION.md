# Integration: what each of us runs, and the integration day

**Contract 2.3.0 · for the ML owner, the GraphRAG/backbone owner and the agent owner.** Integration is configuration plus
conformance: nobody changes code on integration day. If a step below fails, the message names the field or endpoint.

## Before the day: each owner proves their side alone

### ML owner (verdicts, SHAP/LIME)

1. Save some verdicts your model produced, exactly as you would POST them (`{"verdict": {...}}` or the bare verdict),
   one JSON file each, in a folder. Include normal ones and non-normal ones.
2. `pip install -e path\to\contracts`, then:

   ```powershell
   set EMC_VERDICT_DIR=C:\path\to\verdicts
   python -m pytest conformance\test_verdict_producer.py -q
   ```

3. Green means: every verdict meets the contract, names its `model_run_id` (a late attribution is matched on it), says
   which `channels` are suspect when it is not normal, and any `attribution` belongs to its own verdict and states its
   limits. One message: `python -m energymind_contracts.check VerdictV1 file.json`.
4. Attributions: embed them as `attribution`, or POST them later to the agent's `/v1/attributions` (detector key).

### GraphRAG / backbone owner (node context, measurements, grid context, retrieval)

1. Serve the endpoints of `NODE_CONTEXT_CONTRACT.md` and `TEAM_CONTRACTS.md` §3.D/§3.H.
2. Run the three suites against your services (variables are listed at the top of each file):

   ```powershell
   set EMC_CONTEXT_URL=...  & set EMC_MEASUREMENT_URL=...  & set EMC_GRID_URL=...  & set EMC_RETRIEVAL_URL=...
   set EMC_SCOPE_TOKEN=<a token minted with the shared secret>  & set EMC_ASSET=<asset>  & set EMC_METER=<its meter>
   set EMC_START=<window start>  & set EMC_END=<window end>
   python -m pytest conformance -q
   ```

3. Give the agent owner: one test asset, a window with data, its topology snapshot id, and the dates of a few weeks of
   CLEAN history for that zone (no known incident): the law tolerances are learned on it.

### Agent owner (us)

1. `scripts\release_check.ps1` green on our stand-ins (every suite, Docker with PostgreSQL, a short benchmark).
2. Prepare `.stack.env` with the URLs below; agree the shared scope secret and one key per service with both owners
   (`RUNBOOK.md` §Keys).

## What we configure

| Variable | Points to |
|---|---|
| `EM_NODE_CONTEXT_URL`, `EM_GRID_URL` | the graph service (context, grid context) |
| `EM_CASES_URL` | retrieval |
| `EMS_MEASUREMENTS_URL`, `EMS_NODE_CONTEXT_URL` (our physics/check service) | the measurement store, the graph service |
| `EM_PHYSICS_URL` | our physics/check service |
| `EM_HMAC_SECRET` / `EMS_SCOPE_SECRET` | the shared scope secret (same value everywhere) |

## The day

1. Both owners' conformance suites green on their own services (above).
2. We set the URLs and keys and start the stack (`docker compose up -d`).
3. Learn the law tolerances on their topology from the clean history:

   ```powershell
   python -m energymind_services.lawdata.calibrate --context-url <graph> --measurements-url <store> --assets <zone assets> --from <start> --to <end> --scope-token <token>
   ```

   Until this has run, the network laws answer "tolerance not learned" (safe: nothing is ruled out on them).
4. Smoke test, one asset and window through every service:

   ```powershell
   .venv\Scripts\python scripts\integration_smoke.py --asset <asset> --start <start> --end <end>
   ```

   Every line must be PASS; the last line says GREEN or RED.
5. Post one real verdict from the ML owner and follow it on the operator page (`/operator`) to a decision; replay it
   (`python -m energymind_agent.infra.replay <incident> --checkpoint-target <postgres DSN>`).
6. Write down what failed and why in the plan document.

## Reading failures

| Symptom | Usually |
|---|---|
| Smoke step 1 FAIL 401/403 | the scope secret differs between teams |
| Smoke step 2 FAIL "no measured value" | the window has no data, or the store marks values other than `measured` |
| Laws all "tolerance not learned" | step 3 not run, or run on another snapshot (the snapshot changed since) |
| Agent step: proposal with many `missing` | the context lacks parts: each item names what the law needs (`NODE_CONTEXT_CONTRACT.md` §2) |
| Verdict rejected (422) | run the ML conformance suite on that verdict: it names the field |
