# v4 integration: where we stopped (2026-11-30)

Branch `phase2`, all committed locally, **not pushed** (push only on the user's word).

## Done (commits 5dc8fae..HEAD)

1. **Data**: `services/energymind_services/data/v4_setup.py` lays out dtstfinal/data + Cleandt in `services/data/v4` (v3's layout), hard negatives in `2_labels/hard_negatives.csv`, reference readings in `references/`.
   - Clean view: Cleandt for the 9 grid-only houses; v4's measured series for the 4 PV houses and the transformer. Cleandt's PV houses are another simulation: 14 kW of PV on a 5 kWp roof.
   - `3_clean_data_without_anomalies/unclean_windows.csv` lists the spans calibration never samples (`data/unclean.py`).
2. **Model**: `detector/bundle_v4` holds the teammate's improve_xgb final model, exported to xgboost JSON by `detector/v4_export.py`.
   - Run by `raw_stream`, with the references passed in.
   - Leakage audit: 0 suspect.
   - `test_v4_bundle.py` pins that it gives the teammate's probabilities.
   - Test blocks (our runtime): macro F1 0.666; 181 of 404 hard-negative windows alarmed (`results/detector/v4_test.json`).
3. **v4 is the default.** Each dataset config names its detector runtime; `run_stack` derives the calibration, audit and results paths from it; `up.ps1` sets v4 up.
4. **New check `check_meter_agreement`**: the second meter against the main meter.
   - Feeder check, capability, reasoning entry, words on the platform.
   - Seen live: the agent runs it.
5. **Studies with hard negatives in the no-fault cells**; the inspector names hard negatives; `detector_eval` scores them.
6. **Rules re-audited on v4**:
   - `not_frozen` and `neighbours_moved` no longer rule out frozen_or_dropout.
   - `meters_disagree` rules out an outage.
   - Policy `belief.close_min` is 1.0 (the weighing replay with hard negatives was wrong about 40 % of the time).
7. **README** and `docs/report/workflow-and-escalation.md` updated.
8. **Final review (opus)**: its fix pass is in the last commit.
   - Unclean spans now also cover every real event and every hard negative.
   - The second-meter threshold has a floor of 0.1 (its 40 W resolution).
   - A NaN overlap now gives "not evaluated".
   - Docstrings, LIME background `pv_kwp`, and tests.

## 2026-12-01: steps 1-3 done
Tables re-imported, upstream_moved excepted, the weighing re-run (close_min 1.0: 14 closures at 0.99, 6 wrong;
without comms maintenance still 2 of 10, so step 2's question does not change the outcome), policy, pins and README
updated, all suites pass.

## Next steps, in order (as written 2026-11-30)

1. **Re-run the weighing calibration.** It was interrupted; `results/agent/belief_calibration.json` and `policy.yaml` are still from the previous tables. The new studies (`results/services/check_power_v4.json`, `law_power_v4.json`) are already re-run with the fixes, on the local calibration `calibration-161769b6318a`.
   ```
   cd agent; ..\.venv\Scripts\python scripts\import_law_power.py; ..\.venv\Scripts\python scripts\import_check_power.py
   cd ..\services; $env:EMS_DATASET_CONFIG="configs/dataset_v4.yaml"; ..\.venv\Scripts\python -m energymind_services.benchmark.belief_calibration --limit 0.10
   ```
   Then:
   - Audit the eliminations (`agent/tests/test_check_eliminations.py`; move unbacked ones to `except`, with a comment).
   - Update `policy.yaml` `belief` (close_min, validated_causes, source hash = first 16 hex of the sha256 of the json).
   - Update the pins in `agent/tests/test_config_pins.py`.
   - Update the README numbers (second meter: disagrees on 33 of 339 definite no-fault windows, 23 of 25 frozen or dropped-out, 14 of 18 tampering, 0 of 48 outages).
2. **Decide (user)**: should `hn_comms_maintenance` (planned comms gaps, which really are missing data) count as "no fault" in the weighing replay? It is 4 of the 6 wrong closures at 0.99 in the previous run.
3. **Run the full suites**: `services\tests physics\tests` and `agent\tests` (`--ignore=tests/test_live_groq.py`; the agent suite takes more than 10 minutes, so run it in the background).
4. **Live check** of the platform (`.claude/launch.json` "platform"); sign in with the OPERATOR_KEY (yours).
5. **Optional**: re-run `agent/scripts/ml_impact_e2e.py` on v4. It uses Groq quota; the README still shows v3's numbers for it.
6. **Push** when the user says so.

Known, documented limits:
- L1 and L2 can't be learned on v4: the meters derive current from power and voltage, so these laws can't fail.
- `feeder_power_balance` is weak on v4: its threshold is about 9.7 kW.
- The calibration samples are fewer, because the unclean spans exclude more time.
