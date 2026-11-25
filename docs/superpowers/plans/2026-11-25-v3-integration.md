# v3 integration ("one world") Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move the whole platform (measurement store, physics, graph, detector, agent evidence rules, Results) onto the ML teammate's v3 dataset and v3 XGBoost detector, streaming detection live from raw readings, without breaking the existing suites.

**Architecture:** A new declared source `dataset_v3.yaml` (houses as csv_per_node + the measured transformer meter as a boundary file). The teammate's `detector_xgboost/` becomes `detector/bundle/` unchanged; a new runtime kind `raw_stream` builds their features from our measured source over a ≥ 28-day history and an adapter of ours turns their output into `VerdictV1`. The existing `StreamDriver`, replay service, coordinator and agent are reused as they are. Labels are opened only in `benchmark/` (rule R10), by a v3 label reader used by the power studies, the detector evaluation and the agent evaluation.

**Tech Stack:** Python 3.14, pandas, xgboost 3.4.1 (model saved with 3.2.0, JSON), FastAPI, Neo4j, pytest; vanilla ES modules on the platform.

**Spec:** `docs/superpowers/specs/2026-11-25-v3-integration-design.md`

## Global Constraints

- Sources: teammate repo `C:\Users\sahra\OneDrive\Bureau\PES-energymindv3_teammate` (commit `ed34ccd`), dataset `C:\Users\sahra\OneDrive\Bureau\data\energymind_v3_dataset`.
- The teammate's code runs unchanged (`detector/bundle/` is a byte copy of `detector_xgboost/`; we wrap, never edit).
- v3 timestamps are naive local time, timezone `Africa/Tunis`; step 15 min; `MIN_HISTORY_STEPS = 2688`.
- PV/battery: house_02 5 kWp / 10.24 kWh, house_04 3 / 5.12, house_09 4 / 10.24, house_11 3 / 5.12; buses from the existing inventory (same SimBench feeder `1-LV-rural1--0-no_sw`).
- `app_*` columns: never served, never passed to the detector (`unused_prefixes: [app_]`).
- Labels (`2_labels/`) are opened only inside `services/energymind_services/benchmark/` and the leakage-gate command; the feeder, laws, runtime and agent never open them (`never_read` covers `**/2_labels/**`).
- The detector's `agent_action` / `needs_human` are display-only: carried in `verdict.window.detector`, never in `proposed_action`, never read by the policy.
- Leakage gate refuses a bundle with any `SUSPECT` row by default (`leakage_gate: refuse | warn`).
- Live stream starts at v3 test block 3: `2018-02-12T00:00` → `2018-02-26T00:00`.
- Free Groq tier: the agent evaluation on v3 is small and says how many events it covers.
- Old datasets (pes-test, lightgbm_ready) and the old LightGBM bundle stay only as test fixtures.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. The Groq key stays in `sypen/.env` only.

## Review Focus

1. A house with fewer than 2688 rows of history before the scored range (start of the year) → the runtime scores nothing for it and says so in the report (`errors`: "history shorter than 28 days"), never a verdict on incomplete features. Test in Task 4.
2. A grid-only house (no `P_PV_W` column) → its battery/PV features are NaN as the teammate's code expects, and no `soc`/`pv` channel appears in its verdict. Test in Task 3.
3. Two active types from different families on one step (e.g. `meter_frozen|localized_grid_outage`) → verdict `unresolved`, both hypotheses listed. Test in Task 3.
4. A bundle replaced after its leakage audit (model.json hash differs from the audit file) → the runtime refuses to start with a message naming the stale audit. Test in Task 5.
5. The transformer file missing a step present in a house file (or vice versa) → the source aligns on the house's timestamps and the missing transformer values are NaN, never shifted rows. Test in Task 4.

---

### Task 1: The v3 measurement source

**Files:**
- Create: `services/energymind_services/data/v3_setup.py` (copies the dataset into `services/data/v3/`, builds `house_inventory.csv`)
- Create: `services/configs/dataset_v3.yaml`, `services/configs/dataset_v3_clean.yaml`
- Modify: `services/energymind_services/data/sources.py:66-84` (`CsvPerNodeSource` boundary file)
- Test: `services/tests/test_dataset_v3.py`

**Interfaces:**
- Produces: `python -m energymind_services.data.v3_setup --from <dataset dir>`; config names `dataset_v3.yaml` (name `dataset-v3`) and `dataset_v3_clean.yaml` (name `dataset-v3-clean`, the tolerance-learning view); `CsvPerNodeSource.boundary_raw() -> pd.DataFrame | None` reading `layout.boundary_file`.

Config decisions (`dataset_v3.yaml`, `extends: dataset.yaml`):
- `source`: no Kaggle fields (published dataset is an open question; `url: null`).
- `layout`: `root: data/v3`, `measured_dir: 1_data_with_anomalies/houses`, `ground_truth_dir: 3_clean_data_without_anomalies/houses`, `inventory: house_inventory.csv`, `boundary_file: 1_data_with_anomalies/transformer.csv`, `bus_voltage: null`, `transformer: null`, `meter_calibration: null`.
- `boundary`: `simulated: []`; `map`: `v: {column: transformer_U_pu, channel: v, phase: total, unit: V, scale: 230}`, `p: {column: transformer_P_kw, channel: p, phase: total, unit: W, scale: 1000}`, `q: {column: transformer_Q_kvar, channel: q, phase: total, unit: var, scale: 1000}`, `loading: {column: transformer_loading_percent, …, unit: "1", scale: 0.01}`.
- `channels.map` adds the battery/PV entries of `dataset_injected.yaml` except `transfer_switch` and `inverter_status` (v3 stores them as text: `GRID`/`BATTERY`, `inverting`…); add `inverter_out: {column: inverter_ac_output_w, channel: inverter_out, phase: total, unit: W}`.
- `never_read` adds `"**/2_labels/**"`, `"*anomaly_events*"`, `"*split_calendar*"`.
- `replay`: `anchor: "2018-02-12T00:00:00+01:00"`, `live_range: {from: "2018-02-12T00:00", to: "2018-02-26T00:00"}` (test block 3).
- `calibration.dir: data/work/calibration-v3`, `trim_mad_k: null`.
- `ground_truth` (new, benchmark only): `{p_load: P_TOT, q: Q_TOT, pv: P_PV_W, p_net_of_pv: true}`.
- `dataset_v3_clean.yaml` extends `dataset_v3.yaml`: `measured_dir: 3_clean_data_without_anomalies/houses`, `boundary_file: 3_clean_data_without_anomalies/transformer.csv`.

Inventory: old `services/data/raw/pes-test/output/clean/house_inventory.csv` rows, `has_pv`/`pv_kwp` replaced by the Global Constraints sizes (`has_pv=False, pv_kwp=0` elsewhere), new column `battery_kwh` (0 elsewhere). `.gitignore` already ignores `services/data/`.

- [ ] **Step 1: Write the failing tests** (skip the module with `pytest.importorskip`-style guard when `services/data/v3` is absent)

```python
def test_v3_source_serves_13_houses_and_the_measured_transformer():
    fd = FeederData.load(load_dataset_config("configs/dataset_v3.yaml"))
    assert fd.nodes == [f"house_{i:02d}" for i in range(1, 14)]
    assert fd.house("house_02")["pv_kwp"] == 5.0 and fd.house("house_04")["battery_kwh"] == 5.12
    v = fd.boundary("v")
    assert len(v) == 35040 and 200 < v.median() < 260          # transformer_U_pu * 230
    assert fd.boundary("p").median() > 1000                       # kW -> W

def test_v3_source_never_serves_appliances_or_text_columns():
    f = FeederData.load(load_dataset_config("configs/dataset_v3.yaml")).frame("house_02")
    assert not [c for c in f.columns if c.startswith("app_")]
    assert "soc" in f.columns and "transfer_switch" not in f.columns

def test_v3_labels_are_refused():
    cfg = load_dataset_config("configs/dataset_v3.yaml")
    with pytest.raises(GroundTruthRefused):
        guard_path(Path(cfg["layout"]["root_abs"]) / "2_labels" / "anomaly_events.csv", cfg)
```

- [ ] **Step 2: Run** `.venv\Scripts\python -m pytest services/tests/test_dataset_v3.py -v` → FAIL (no config).
- [ ] **Step 3: Implement** `v3_setup.py` (copy with `shutil.copytree(dirs_exist_ok=True)`, skip the PDF; write inventory), both configs, and the boundary file in `CsvPerNodeSource` (read with `read_timed_csv`; `boundary_columns` no longer raises when `layout.boundary_file` is set). Make `FeederData` skip `bus_voltage`/`transformer`/`meter_calibration` when null.
- [ ] **Step 4: Run** `python -m energymind_services.data.v3_setup --from "C:\Users\sahra\OneDrive\Bureau\data\energymind_v3_dataset"`, then the tests → PASS; then the full services suite `.venv\Scripts\python -m pytest services/tests -q` → no new failure.
- [ ] **Step 5: Commit** `feat(data): the v3 dataset as a declared source (houses + measured transformer meter)`.

### Task 2: The teammate's work in sypen, and the streaming measurement

**Files:**
- Move: `detector/bundle/` → `services/tests/fixtures/detector_lgbm/` (`git mv`; update every test path that points at it: `git grep -n "detector/bundle\|detector\\\\bundle"`)
- Create: `detector/bundle/` = copy of `detector_xgboost/` (without `sample_data/` large files over 5 MB); `detector/training/` = copy of `training_code/`; `docs/ml/` = `reports/*` + `EnergyMind_anomaly_injection_method.pdf` + the dataset `README.md` as `docs/ml/dataset_v3_README.md`
- Modify: `services/pyproject.toml` (or requirements) add `xgboost>=3.2.0`
- Create: `services/scripts/measure_v3_stream.py`
- Test: `services/tests/test_v3_bundle.py`

**Interfaces:**
- Produces: `detector/bundle/predict.py: Detector` with `detect(house, trafo, house_id, pv_kwp, explain)` and `detect_latest(...)` (theirs, unchanged); the measured numbers in `.superpowers/sdd/2026-11-25-v3/progress.md`.

- [ ] **Step 1: Write the failing tests**

```python
def test_bundle_is_the_teammates_copy():
    for f in ("predict.py", "energymind_features.py", "explain.py", "labels.json", "model/model.json"):
        assert sha256(BUNDLE / f) == sha256(TEAMMATE / "detector_xgboost" / f)   # skipped if TEAMMATE absent

def test_model_features_hold_no_simulator_truth_and_no_appliance():
    from energymind_features import SIMULATOR_TRUTH_FEATURES
    feats = json.loads((BUNDLE / "model/model_config.json").read_text())["features"]
    assert not set(feats) & set(SIMULATOR_TRUTH_FEATURES)
    assert not [f for f in feats if f.startswith("app_")]

def test_batch_over_history_equals_detect_latest():
    # house_02, 3 steps inside test block 3, appliance columns dropped
    batch = det.detect(house[:end], trafo[:end], "house_02", 5.0).iloc[-3:]
    stream = [det.detect_latest(house[:end - k], trafo[:end - k], "house_02", 5.0).iloc[0] for k in (2, 1, 0)]
    assert [r.anomalies for r in stream] == list(batch.anomalies)
    assert np.allclose([r.p_meter_frozen for r in stream], batch.p_meter_frozen, atol=1e-6)
```

- [ ] **Step 2: Run** → FAIL (bundle is the old one; xgboost missing).
- [ ] **Step 3:** `.venv\Scripts\python -m pip install xgboost==3.4.1`; move the old bundle, copy the new folders, add the dependency.
- [ ] **Step 4: Run** the tests → PASS. If `test_batch_over_history_equals_detect_latest` fails, the features are not causal: stop and record it (Task 4 then calls `detect_latest` per step).
- [ ] **Step 5: Measure** `measure_v3_stream.py`: wall time of (a) `detect_latest` for 13 houses on one step with a 2688-row buffer, (b) `detect` for 13 houses over one day + 28 days of history. Record both in the ledger with the decision: replay chunk = 1 day if (b) < 60 s, else 6 h.
- [ ] **Step 6: Commit** `feat(detector): the teammate's v3 detector, training code and reports in sypen`.

### Task 3: The v3 → VerdictV1 adapter

**Files:**
- Create: `services/energymind_services/detector/v3_verdict.py`
- Test: `services/tests/test_v3_verdict.py`

**Interfaces:**
- Consumes: one row of the teammate's output frame (`timestamp, house_id, anomalies, primary_anomaly, confidence, category, agent_action, needs_human, shap_top, p_<type>…`) plus the `shap` items list (`top_shap` dicts).
- Produces: `to_verdict(row: pd.Series, *, tz: ZoneInfo, model_version: str, run_id: str, shap: list[dict], margin: float) -> dict` (a valid `VerdictV1` dict) and `TYPES: dict[str, tuple[str, list[str], list[str]]]` = type → (family, hypotheses, channels).

Decisions:
- `TYPES` from the spec table. Families: `physical` for localized_grid_outage, sustained_undervoltage, transformer_overload, battery_*, pv_partial_shading; `measurement` for the rest. Hypotheses: `outage`, `grid_voltage_event`, `transformer_overload`, `battery_charge_failure`, `battery_discharge_failure`, `pv_underperformance`, `frozen_or_dropout`, `sensor_drift:p`, `sensor_noise:p`, `sensor_bias:i`, `sensor_bias:v`+`sensor_scale:v`, `falsified_reporting`, `delay_or_replay`. Channels as the spec table (`soc`, `pv` only for PV houses).
- `probs = [p_normal, Σ p_measurement types, Σ p_physical types]` with `p_normal = 1 − Σ p_types`, rounded to 6 dp and renormalised to sum 1 (the model's own probabilities, not rescaled).
- `label`: the family of the active types (`anomalies` split on `|`); `unresolved` when active types span both families, or when `|probs[1] − probs[2]| < margin` with both > 0; `margin` from `detector_runtime.yaml` `adapter.unresolved_margin: 0.15` (the old bundle's rule). `confidence = probs[label]` (or `max(probs)` when unresolved) — the contract's rule.
- `top_features` = SHAP items as `{feature, contribution: shap}`; `explanation` = `shap_top` text.
- `window.detector` = `{"types": [...], "category": …, "suggests": agent_action, "human": needs_human, "teammate_confidence": confidence}`; `proposed_action` stays `""`.
- ids as the old bundle (`I-<house>-<YYYYmmddTHHMM>`, `W-…`), `content_hash` = sha256 of the row's `p_*` values, `novel_regime: None`.

- [ ] **Step 1: Write the failing tests**

```python
def test_frozen_meter_becomes_a_measurement_verdict():
    v = VerdictV1.model_validate(to_verdict(row(anomalies="meter_frozen", p_meter_frozen=0.6), **KW))
    assert v.label == "measurement_problem" and v.hypotheses == ["frozen_or_dropout"] and "p" in v.channels
    assert v.proposed_action == "" and v.window["detector"]["suggests"]

def test_outage_is_physical_with_voltage_channel():
    v = VerdictV1.model_validate(to_verdict(row(anomalies="localized_grid_outage", p_localized_grid_outage=0.9), **KW))
    assert v.label == "physical_event" and v.hypotheses == ["outage"] and v.channels == ["v"]
    assert abs(v.confidence - v.probs[2]) < 1e-6

def test_two_families_on_one_step_is_unresolved():
    v = VerdictV1.model_validate(to_verdict(row(anomalies="meter_frozen|localized_grid_outage",
                                                p_meter_frozen=0.4, p_localized_grid_outage=0.45), **KW))
    assert v.label == "unresolved" and set(v.hypotheses) == {"frozen_or_dropout", "outage"}

def test_voltage_sensor_fault_names_bias_and_scale():
    v = to_verdict(row(anomalies="voltage_sensor_fault", p_voltage_sensor_fault=0.7), **KW)
    assert v["hypotheses"] == ["sensor_bias:v", "sensor_scale:v"]

def test_grid_only_house_has_no_battery_channel():
    v = to_verdict(row(house_id="house_01", anomalies="battery_charge_failure", p_battery_charge_failure=0.5), **KW)
    assert "soc" not in v["channels"]

def test_every_v3_type_is_mapped():
    labels = json.loads((BUNDLE / "model/model_config.json").read_text())["labels"]
    assert set(TYPES) == set(labels)
```

- [ ] **Step 2: Run** → FAIL (module missing).
- [ ] **Step 3: Implement** `to_verdict` and `TYPES`; PV houses come from a `pv_houses: set[str]` keyword (from the inventory), add it to `KW`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(detector): v3 output -> VerdictV1 (families, hypotheses, display-only suggestion)`.

### Task 4: The `raw_stream` runtime

**Files:**
- Create: `services/energymind_services/detector/runtime/raw_stream.py`
- Create: `services/energymind_services/detector/runtime/open.py`
- Modify: `services/configs/detector_runtime.yaml`, `services/energymind_services/detector/runtime/__main__.py:84-88`, `services/energymind_services/replay/app.py:31-44`
- Test: `services/tests/test_raw_stream.py`

**Interfaces:**
- Consumes: Task 1 source, Task 2 `Detector`, Task 3 `to_verdict`.
- Produces: `RawStreamSource(measured: FeederData, detector, history_steps: int, pv_kwp: dict[str, float])` with `nodes()`, `span()`, `rows(start, end, nodes=None) -> pd.DataFrame` (the teammate's output rows in `[start, end)`, plus `shap_items` and the feature columns kept for LIME) and `report: list[str]` (houses skipped and why); `V3Plugin(manifest, tz, folder)` with `score(rows) -> list[dict]`, `explain(rows, methods) -> list[dict]` (ExplanationArtifact dicts: `shap` with `fidelity` = 1.0 when |Σ contributions + bias − margin| < 1e-4, else None; `lime` via their `LimeExplainer`, fidelity = its local R²), `constant_run_id`, `feature_columns = []`, `folder`; `open_runtime(rt: dict, dcfg: dict) -> tuple[plugin, source]` used by the CLI and the replay service.

Decisions:
- `detector_runtime.yaml`: `plugin.kind: raw_stream`, `plugin.dir: ../detector/bundle`, `plugin.history_steps: 2688`, `plugin.model_version` read from `model_config.json` (`xgb-v3-<framework_version>`), `adapter.unresolved_margin: 0.15`, `plugin.leakage_gate: refuse`; `features.kind: raw_stream`; `stream.chunk` = the value Task 2 recorded; `stream.explain.methods: [shap]`. The old keys stay valid for `kind: table` (fixtures).
- The source reads the raw house CSV through `read_timed_csv` (guarded), drops `app_*`, and the boundary file; strips tz back to naive for the teammate's code; aligns the transformer on the house index (`reindex`, NaN where missing).
- A house with < `history_steps` rows before `start` is skipped for that call with `report` entry `"house_01: history shorter than 28 days before 2018-01-10"`.
- The bundle folder is put on `sys.path` only inside `V3Plugin` (their modules import each other by bare name).

- [ ] **Step 1: Write the failing tests**

```python
def test_rows_cover_only_the_asked_range_with_full_history(v3):
    rows = v3.source.rows(pd.Timestamp("2018-02-12"), pd.Timestamp("2018-02-12 06:00"), nodes=["house_02"])
    assert len(rows) == 24 and rows.timestamp.min() == pd.Timestamp("2018-02-12")

def test_short_history_is_skipped_and_reported(v3):
    rows = v3.source.rows(pd.Timestamp("2018-01-05"), pd.Timestamp("2018-01-06"), nodes=["house_01"])
    assert rows.empty and "history shorter than 28 days" in v3.source.report[-1]

def test_missing_transformer_step_is_nan_not_shifted(tmp_v3_with_a_hole):
    rows = tmp_v3_with_a_hole.source.rows(HOLE - STEP, HOLE + 2 * STEP, nodes=["house_02"])
    assert list(rows.timestamp) == [HOLE - STEP, HOLE, HOLE + STEP]

def test_dry_run_over_one_test_day_posts_valid_verdicts(tmp_path):
    main(["--from", "2018-02-12T00:00", "--to", "2018-02-13T00:00", "--dry-run", str(tmp_path)])
    sent = json.loads((tmp_path / "verdicts.json").read_text())
    assert sent and all(VerdictV1.model_validate(b["verdict"]) for b in sent)
    assert all(b["verdict"]["label"] != "normal" for b in sent)
```

- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** `raw_stream.py`, `open.py` (`kind: table` → the existing `DetectorPlugin` + `open_feature_source`; `kind: raw_stream` → the new pair, after the leakage gate of Task 5 once it exists), switch `__main__` and `replay/app.default_driver` to `open_runtime`.
- [ ] **Step 4: Run** the tests and `services/tests/test_detector_runtime.py services/tests/test_replay_service.py` → PASS.
- [ ] **Step 5: Commit** `feat(detector): raw_stream runtime - v3 detector scored live from raw readings`.

### Task 5: The leakage gate

**Files:**
- Create: `services/energymind_services/benchmark/leakage_gate.py` (command; opens validation labels, so it lives in `benchmark/`)
- Modify: `services/energymind_services/detector/runtime/open.py` (refuse/warn on load)
- Modify: `agent/energymind_agent/service/platform.py` integrations route + `agent/energymind_agent/service/static/platform/js/inside.js` (show the audit)
- Test: `services/tests/test_leakage_gate.py`, `agent/tests/test_platform.py`

**Interfaces:**
- Produces: `python -m energymind_services.benchmark.leakage_gate` → `detector/bundle/leakage_audit.json` = `{"model_sha256", "features_sha256", "rows", "pairs": [{label, feature, auc, positives_covered, verdict}], "suspect": int, "ran_at"}`; `check_gate(folder: Path, mode: str) -> dict` raising `PluginError` when the file is missing, stale (hash ≠ `model.json`/`model_config.json`) or `suspect > 0` under `refuse`; `GET /v1/platform/integrations` gains `detector: {model, gate: {suspect, pairs_expected, ran_at, stale}}` read from the path in env `EM_DETECTOR_AUDIT` (set by `run_stack`).

Decisions: sample = every validation-block row of the 13 houses (blocks 6, 12, 19, 24 from `labels_validation.csv`), features from `build_single_house_features` over the whole year then filtered; their `leakage_lib.audit(X, Y, features, labels)` with its defaults (threshold 0.99, min_positives 20).

- [ ] **Step 1: Write the failing tests**

```python
def test_gate_refuses_a_suspect_bundle(tmp_bundle):
    write_audit(tmp_bundle, suspect=1)
    with pytest.raises(PluginError, match="SUSPECT"):
        check_gate(tmp_bundle, "refuse")

def test_gate_refuses_a_stale_audit(tmp_bundle):
    write_audit(tmp_bundle, suspect=0); (tmp_bundle / "model/model.json").write_text("{}")
    with pytest.raises(PluginError, match="stale"):
        check_gate(tmp_bundle, "refuse")

def test_gate_warns_when_configured(tmp_bundle):
    write_audit(tmp_bundle, suspect=2)
    assert check_gate(tmp_bundle, "warn")["suspect"] == 2

def test_integrations_show_the_detector_gate(app_client_with_audit):
    d = app_client_with_audit.get("/v1/platform/integrations", headers=OPR).json()["detector"]
    assert d["gate"]["suspect"] == 0 and d["gate"]["stale"] is False
```

- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement**; Inside renders one line under the detector port: "Leakage audit: 0 suspect features (N expected pairs), run <date>" or the refusal in `--fault`.
- [ ] **Step 4: Run** the command on the real bundle → `suspect: 0` (the teammate's report says 0; a non-zero result stops the plan and goes to the user). Then the tests → PASS.
- [ ] **Step 5: Commit** `feat(detector): leakage gate on bundle load, shown on Inside`.

### Task 6: Physics and graph on v3

**Files:**
- Modify: `services/energymind_services/benchmark/truth.py` (columns from `cfg["ground_truth"]`, defaults = today's names)
- Modify (only if needed): `services/energymind_services/graph/load.py` (PV/battery from the inventory's `pv_kwp`/`battery_kwh`)
- Test: `services/tests/test_dataset_v3.py` (append)

**Interfaces:**
- Produces: `data/work/calibration-v3/laws.json` (learned from `dataset_v3_clean.yaml` on the first 60 % of 2018: `2018-01-01T00:00+01:00` → `2018-08-07T00:00+01:00`), a Neo4j snapshot id for v3 recorded in the ledger; `TruthData.loads_at` returns `P_TOT + P_PV_W` as load when `p_net_of_pv`.

- [ ] **Step 1: Write the failing tests**

```python
def test_truth_load_adds_pv_back_on_v3():
    t = TruthData(load_dataset_config("configs/dataset_v3.yaml"))
    p, q, pv = t.loads_at(pd.Timestamp("2018-06-01 12:00", tz="Africa/Tunis"), ["house_02", "house_01"])
    assert pv["house_01"] == 0.0 and p["house_02"] >= 0

def test_v3_graph_has_four_pv_battery_houses(neo4j):            # skipped when Neo4j is down
    assert sorted(neo4j_pv_houses()) == ["house_02", "house_04", "house_09", "house_11"]
```

- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** the truth columns; reload the graph with `EMS_DATASET_CONFIG=configs/dataset_v3.yaml` through the existing loader; run `EMS_DATASET_CONFIG=configs/dataset_v3_clean.yaml python -m energymind_services.lawdata.calibrate --from 2018-01-01T00:00+01:00 --to 2018-08-07T00:00+01:00 --out data/work/calibration-v3/laws.json`.
- [ ] **Step 4: Run** the tests → PASS; record the snapshot id and the tolerance file's hash in the ledger.
- [ ] **Step 5: Commit** `feat(physics): law tolerances and grid graph on v3`.

### Task 7: The power studies on v3

**Files:**
- Create: `services/energymind_services/benchmark/v3_labels.py`
- Modify: `services/energymind_services/benchmark/injected_study.py` (`--labels v3`, output `law_power_v3.json`), `services/energymind_services/benchmark/ml_impact.py:234-240` (label reader chosen by the dataset config)
- Modify: `agent/scripts/import_law_power.py:21` (`SOURCES` = `law_power_v3.json` + the generator study re-run on v3), `agent/configs/reasoning.yaml` (rules the v3 study no longer backs → supports only)
- Test: `services/tests/test_v3_labels.py`, existing `agent/tests/test_check_eliminations.py`

**Interfaces:**
- Produces: `read_v3_labels(cfg) -> pd.DataFrame` in the long format `ml_impact`/`injected_study` already use (`timestamp, house_id, is_anomaly, anomaly_type, event_id`; one row per (step, house, type), `is_anomaly=1` rows only plus nothing else needed); `v3_events(cfg, after) -> list[dict]` from `anomaly_events.csv` (one row per event and house, tz-aware start/end); `CELLS` extended with `meter_noise → (sensor_noise, "p")`, `meter_bias_current → (sensor_bias, "i")`, `voltage_sensor_fault → (sensor_bias, "v")`, `falsified_under_report → (falsified_reporting, None)`, `falsified_replay → (delay_or_replay, None)`.

- [ ] **Step 1: Write the failing tests**

```python
def test_v3_events_match_the_published_count():
    ev = v3_events(load_dataset_config("configs/dataset_v3.yaml"), after=None)
    assert len({e["event_id"] for e in ev}) == 492

def test_v3_labels_long_format():
    lab = read_v3_labels(load_dataset_config("configs/dataset_v3.yaml"))
    assert set(lab.columns) >= {"timestamp", "house_id", "is_anomaly", "anomaly_type"}
    assert lab.anomaly_type.isin(CELLS).all()

def test_every_v3_type_has_a_study_cell():
    assert set(TYPES) <= set(CELLS)                               # TYPES from Task 3
```

- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** the reader; run `EMS_DATASET_CONFIG=configs/dataset_v3.yaml python -m energymind_services.benchmark.injected_study --labels v3 --clean-windows 200`, the generator studies (`law_power`, `check_power`) with the same config, then `import_law_power.py` and `import_check_power.py`.
- [ ] **Step 4: Run** `.venv\Scripts\python -m pytest agent/tests/test_check_eliminations.py -v`. Each failing rule is downgraded to "supports only" in `reasoning.yaml` (ADR-6) with a comment naming the v3 cell; list them in the ledger. Re-run → PASS, then the whole agent suite.
- [ ] **Step 5: Commit** `feat(evidence): law and check power studies re-run on v3; eliminations audited`.

### Task 8: The detector's measured results

**Files:**
- Create: `services/energymind_services/benchmark/detector_eval.py`
- Modify: `agent/energymind_agent/service/platform.py:265-275` (results route adds `detector` from `results/detector/v3_test.json`), `agent/energymind_agent/service/static/platform/js/results.js` (Detector section above the agent section)
- Test: `services/tests/test_detector_eval.py`, `agent/tests/test_platform.py`

**Interfaces:**
- Consumes: Task 4 `open_runtime`, Task 7 `read_v3_labels`.
- Produces: `python -m energymind_services.benchmark.detector_eval` → `results/detector/v3_test.json` = `{"dataset", "blocks": [3, 9, 16, 22], "houses": 13, "steps", "per_type": {type: {precision, recall, f1, events, events_found}}, "macro_f1", "detect": {precision, recall, f1}, "event_recall_macro", "event_precision_macro", "false_alarms_per_house_day", "teammate": <their test_scores>, "note"}`; `score_steps(pred: pd.DataFrame, truth: pd.DataFrame) -> dict` (pure, tested).

Decisions: predictions come from the runtime source (`RawStreamSource.rows` per block, history included) before any label is read; per-step multi-label scoring on the 14 types; an event is found when ≥ 1 of its steps on its house has its type active; a false alarm = a maximal run of non-normal steps on a house with no labelled row; disabled labels are reported as `"disabled by the model"`, not scored as 0.

- [ ] **Step 1: Write the failing tests**

```python
def test_score_steps_counts_events_and_false_alarms():
    s = score_steps(PRED, TRUTH)          # 2 houses x 1 day; 1 event found, 1 missed, 1 false-alarm run
    assert s["per_type"]["meter_frozen"]["events_found"] == 1 and s["per_type"]["meter_frozen"]["events"] == 2
    assert s["false_alarms_per_house_day"] == 0.5

def test_results_route_carries_the_detector_section(app_client_with_results):
    d = app_client_with_results.get("/v1/platform/results", headers=OPR).json()
    assert d["detector"]["macro_f1"] is not None and d["detector"]["teammate"]["macro_f1"] == 0.7296
```

- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement**; run the command over the 4 test blocks; write the file. The page shows our numbers next to the teammate's, per type, with the disabled ones named.
- [ ] **Step 4: Run** the tests → PASS; record our vs their macro F1 in the ledger (a gap above 0.05 is investigated before going on).
- [ ] **Step 5: Commit** `feat(results): the v3 detector measured on the test blocks`.

### Task 9: The platform on v3, live

**Files:**
- Modify: `agent/scripts/run_stack.py:210` (`--platform` default `configs/dataset_v3.yaml`; set `EM_DETECTOR_AUDIT`), `agent/energymind_agent/service/platform.py:328-331` (an empty start body uses the dataset's `replay.live_range`, read from the replay service's status)
- Modify: `services/energymind_services/replay/app.py` (`/v1/replay` status includes `live_range` from the dataset config)
- Modify: `agent/scripts/ml_impact_e2e.py` (v3 test blocks; `--limit` small)
- Test: `agent/tests/test_platform.py`, `services/tests/test_replay_service.py`

**Interfaces:**
- Produces: `POST /v1/platform/replay/start {}` → starts `2018-02-12T00:00`→`2018-02-26T00:00`; `results/agent/ml_impact_agent.json` re-written on v3 (dataset `dataset-v3`, `note` says how many events).

- [ ] **Step 1: Write the failing tests**

```python
def test_empty_start_uses_the_declared_live_range(fake_replay):
    app_client.post("/v1/platform/replay/start", json={}, headers=OPR)
    assert fake_replay.last_body == {"from": "2018-02-12T00:00", "to": "2018-02-26T00:00"}

def test_replay_status_names_the_live_range():
    assert TestClient(create_app(fake_factory)).get("/v1/replay", headers=ADM).json()["live_range"]["from"] == "2018-02-12T00:00"
```

- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement**; start `run_stack.py --platform` (docker up), open `http://127.0.0.1:8000/platform` in the browser pane, start the live stream, and check: the feeder drawing shows PV/Batt. on H02/H04/H09/H11, a v3 verdict reaches the stage with SHAP reasons and "the detector suggests" line, an investigation runs to a proposal, Inside shows the leakage audit, Results shows the Detector section.
- [ ] **Step 4:** run `ml_impact_e2e.py` on v3 test block 3 within the day's Groq quota; the note states the event count.
- [ ] **Step 5: Run** both suites in full (`services/tests`, `agent/tests`) → no failure. **Commit** `feat(platform): the live platform runs on v3 end to end`.

### Task 10: Documentation

**Files:**
- Modify: `README.md` (dataset v3, detector v3, how to set up `services/data/v3`, commands), `services/data/v3/README` is the dataset's own; `docs/ml/README.md` (index of the teammate's reports and what each shows)
- Test: none (docs); `git grep -n "pes-test" -- README.md` shows only the "old fixture" mention.

- [ ] **Step 1:** Write the README sections; the published-dataset link stays a marked open item until the user answers.
- [ ] **Step 2: Commit** `docs: v3 dataset and detector in the README`.
