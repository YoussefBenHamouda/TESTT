# The detector and the dataset: reports

| File | What it shows |
|---|---|
| `EnergyMind_anomaly_injection_method.pdf` | How the 14 anomaly types were injected: physical events through a power flow, measurement faults on the meter readings, with their Tunisian causes |
| `02_injection_validation.md`, `injection_validation.json` | Checks that every injected event is visible where it should be and physically consistent |
| `EnergyMind_meters_and_data_sources.pdf` | The meters, channels and sources the dataset is built from |
| `dataset_v3_README.md` | The dataset: 13 houses, 2018 at 15 minutes, 492 events, train / validation / test by 14-day blocks |
| `EnergyMind_model_benchmark.pdf`, `benchmark_single_house.csv`, `baselines.csv` | The model against unsupervised baselines (statistical, Isolation Forest, one-class SVM) and per house |
| `explainability.md`, `xai_shap_top_features.csv`, `xai_lime_vs_shap.csv` | SHAP and LIME: which features drive each type, and how far the two agree |
| `leakage_audit.md`, `leakage_audit.csv` | Features that alone separate a type: expected by definition or suspect (none suspect) |
| `figures/` | The figures of these reports |

The platform measures the detector again with its own scripts on the test blocks (`results/detector/v3_test.json`) and
serves a bundle only if its leakage audit, run once per bundle, is clean and matches the model (`detector/bundle/leakage_audit.json`). The training and injection
code is in `detector/training/scripts`.
