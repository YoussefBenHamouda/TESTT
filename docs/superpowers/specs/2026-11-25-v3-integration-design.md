# Integrating the ML teammate's v3 work: one platform on one dataset (design)

Date: 2026-11-25 · Status: draft for approval · Approach: **A, one world**

## 1. Intent

The final platform must contain and run everything: data, detection, investigation, decisions, results. The ML
teammate delivered v3: a single-house XGBoost detector that reads raw meter and transformer readings (14 anomaly
types, SHAP and LIME, leakage-audited features), its training and injection code and reports, and the dataset it
was trained on (13 houses and the transformer, 2018, 15 min, 492 events, train/validation/test by 14-day blocks,
plus the same data before injection). Today the platform runs on an older dataset and an older detector. The goal is
to move the whole platform onto v3 so every screen tells one story on one dataset, without breaking what works.

Sources: teammate repo `C:\Users\sahra\OneDrive\Bureau\PES-energymindv3_teammate` (commit `ed34ccd`), dataset
`C:\Users\sahra\OneDrive\Bureau\data\energymind_v3_dataset`.

## 2. Goals, non-goals, anti-goals

Goals
- G1 The measurement store, the feeder/physics services, the grid graph and the law tolerances all run on the v3
  dataset (houses + the measured transformer meter).
- G2 Detection streams live from raw readings: the v3 detector keeps a 28-day buffer per house and scores each new
  15-min step as the replay clock advances; non-normal steps become `VerdictV1` verdicts with SHAP (and LIME on
  demand) for the agent.
- G3 The agent's evidence rules rest on v3: the law and check power studies are re-run on v3's labelled events, and
  every elimination is audited against them (the existing test does this).
- G4 Measured results on v3: the detector's scores computed by our scripts on v3's test split (event-level and
  per-step, false alarms per house-day), shown on the Results page next to the agent's; the agent's evaluation re-run
  on v3's test split as far as the model quota allows.
- G5 Every new detector bundle passes the leakage audit (their `leakage_lib`) before it serves; the result is shown.
- G6 The teammate's training and injection code and reports live in sypen, so the challenge's "how anomalies were
  generated" and "trained models" are in the submission.

Non-goals: re-training the model ourselves (the teammate owns it; we re-measure it), changing their features, a new
topology.

Anti-goals: the detector's suggested action or "needs human" acting as authority (the policy decides; they are
shown as the detector's suggestion); the platform scoring precomputed rows and calling it live; elimination rules
carried from the old dataset without a study on v3; breaking the existing suites (the old datasets stay as test
fixtures where tests need them).

## 3. Constraints

- Python 3.14; `xgboost` 3.4.1 wheel available (teammate pins ≥3.2.0, model saved with 3.2.0, native JSON format).
- Free Groq tier: a handful of agent investigations per day (evaluation of the agent stays small and says so).
- v3 timestamps are naive local time (Africa/Tunis, as the dataset config already declares).
- v3 has no inventory file: PV/battery sizes come from the teammate's `tunisia_config.json` (house_02 5 kWp/10.24 kWh,
  house_04 3/5.12, house_09 4/10.24, house_11 3/5.12), buses from the existing inventory (same SimBench feeder).
- Appliance columns (`app_*`) are simulation-only: never served, never a feature (already the rule: `unused_prefixes`).

## 4. Approaches considered

- **A. One world (chosen).** Whole platform on v3; streaming detection from raw readings; studies re-run on v3.
- B. Swap only the detector: incoherent (agent checks laws on other data than the detector saw).
- C. One world with batch scoring replayed: not live from raw readings.

## 5. Design

### 5.1 Data: the v3 source
- `services/configs/dataset_v3.yaml` extends `dataset.yaml`: root = the v3 folder (copied into `data/v3/`, git-ignored,
  path overridable by `EMS_DATA_ROOT`), measured = `1_data_with_anomalies/houses/house_XX.csv` (csv_per_node),
  ground truth = `3_clean_data_without_anomalies` (benchmark/tolerance learning only), boundary = the real
  transformer meter (`transformer_U_pu` → v, `transformer_P_kw` → p, `transformer_Q_kvar` → q, loading), channel map
  for the battery/inverter columns (as `dataset_injected.yaml` already does), labels never read by services (only the
  benchmark, as today).
- `data/v3/house_inventory.csv` built once by a script from the old inventory + v3 PV/battery sizes.
- The platform's stack (`run_stack.py`) defaults to `dataset_v3.yaml`.

### 5.2 Physics on v3
- Law tolerances re-learned on v3 clean data (first 60 % of the year, the existing calibrate command, new
  `data/work/calibration-v3`), grid tolerances tied to the v3 snapshot (existing rule).
- Neo4j reloaded from the v3 contexts (same loader): new snapshot id; PV/battery on the 4 houses.

### 5.3 Detection: the v3 detector as a streaming plug-in
- `detector/bundle/` = the teammate's `detector_xgboost/` unchanged (model, feature code, explain, labels).
- `detector_runtime.yaml` gains a `kind: raw_stream` plug-in: per house, a rolling buffer (≥ 2688 rows) of raw house
  readings + transformer readings from the measurement store; each replay step calls `Detector.detect_latest`.
- Adapter v3 → `VerdictV1`: probabilities folded into [normal, measurement_problem, physical_event] by category
  (real grid / equipment event → physical; sensor problem / data manipulation → measurement); label from the
  detector's own thresholds (its `anomalies` column; `normal` otherwise), abstention rule unchanged
  (`unresolved` when the folded top-2 are close); hypotheses from the active types (mapping table below); channels
  from the type; SHAP top as `attribution` (LIME when asked); the detector's `agent_action`/`needs_human` kept in the
  verdict's notes and shown as "the detector suggests", never read by the policy.
- Only non-normal steps are posted; consecutive steps of one house join one incident (existing coordinator).

| v3 type | Our cause (HypothesisKind) | Channel |
|---|---|---|
| localized_grid_outage | outage | v |
| sustained_undervoltage | grid_voltage_event | v |
| transformer_overload | transformer_overload | p |
| battery_charge_failure / battery_discharge_failure | same | soc |
| pv_partial_shading | pv_underperformance | pv |
| meter_frozen, meter_dropout | frozen_or_dropout | p |
| meter_drift | sensor_drift | p |
| meter_noise | sensor_noise | p |
| meter_bias_current | sensor_bias | i |
| voltage_sensor_fault | sensor_bias (+ sensor_scale) | v |
| falsified_under_report | falsified_reporting | p |
| falsified_replay | delay_or_replay | p |

### 5.4 The agent on v3
- Law and check power studies re-run on v3 (existing `injected_study`/`check_power` modules with a v3 label reader
  over `anomaly_events.csv`), imported into `law_power.yaml`/`check_power.yaml`; `test_check_eliminations` audits the
  rules against them; rules the v3 study no longer backs become "supports only" (ADR-6).
- Reasoning catalogue: causes for the new v3 types already exist in the contract; check their channel sets.

### 5.5 Results and gates
- `scripts/evaluate_detector.py`: runs the plug-in over v3's test blocks (all 13 houses), opens labels only after,
  writes `results/detector/v3_test.json` (per type F1, event recall/precision, false alarms per house-day, compared
  with the teammate's reported scores).
- Leakage gate: on bundle load the runtime runs `leakage_lib.audit` on a sample of v3 validation rows; any SUSPECT
  pair refuses the bundle (configurable to warn); the result is stored and shown on Inside.
- Results page: a Detector section (from `v3_test.json`) above the agent section; the agent section re-run on v3's
  test split (`ml_impact_e2e` with the v3 label reader), quota-limited.

### 5.6 What lives where
- `detector/bundle/` (their detector), `detector/training/` (their `training_code/`), `docs/ml/` (their reports and
  the injection method PDF), `data/v3/` (the dataset, git-ignored; README with how to obtain it).

## 6. Decided by the user
- Approach A; the teammate's v3 work and dataset are the final ML basis.

## 7. Claude's calls (check while reading)
- Old datasets (pes-test, lightgbm_ready) stay only as test fixtures; the old LightGBM bundle and our stand-in
  reference detector are retired from the platform path (kept in git history / tests).
- The detector's suggestion columns are display-only.
- The leakage gate refuses a bundle with a SUSPECT feature by default.
- The replay clock starts the live stream at a v3 test block (so judges see detection on data the model never trained on).

## 8. Open for the user
1. Is v3 now the **published dataset** of the submission (replacing the Kaggle `pes-test` link in the README and
   report)? If yes, who publishes it (the teammate's Kaggle account)?
2. Streaming cost: measured in the first task; if 13 houses per step is too slow on the laptop, the replay speed is
   capped (decided by measurement, not by guess).

## 9. Left to the builder
Exact buffer mechanics, the folding thresholds' wording, file layout of the evaluation outputs, test structure.
