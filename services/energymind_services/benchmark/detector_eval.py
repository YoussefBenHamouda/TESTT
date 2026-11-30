"""The detector measured by OUR code on the dataset's test blocks (v3 spec 5.5, G4; v4 plan Task 4).

    set EMS_DATASET_CONFIG=configs\\dataset_v4.yaml
    python -m energymind_services.benchmark.detector_eval        # -> results/detector/v4_test.json
    (v3: dataset_v3.yaml with EMS_DETECTOR_RUNTIME=detector_runtime_v3.yaml -> v3_test.json)

1. Predict: the runtime's own raw_stream source scores every step of the test blocks for every house (28 days of
   history before each block), exactly what the live platform runs. No label is open yet.
2. Score: only then the test labels decide. Per type: step precision / recall / F1 and events found (an event is
   found when one of its steps on its house has its type active). Detection: any anomaly per step. A false alarm is a
   run of consecutive alarm steps on a house with no labelled step in it, per house-day. Types the model disables are
   named, never scored as 0. The scores reported at training are shown beside ours (v4 reports validation scores).
3. Hard negatives (v4): normal events made to look like faults (2_labels/hard_negatives.csv). One raised an alarm
   when any step of its window on its house was flagged.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from ..detector.runtime.open import bundle_folder, runtime_config
from ..settings import ROOT, load_dataset_config

RESULTS = ROOT.parent / "results" / "detector"


def out_path(cfg: dict) -> Path:
    """results/detector/<v3|v4>_test.json, from the dataset's name (dataset-v4 -> v4_test.json)."""
    return RESULTS / f"{cfg['name'].removeprefix('dataset-')}_test.json"


def score_hard_negatives(pred: pd.DataFrame, hn: pd.DataFrame) -> dict:
    """pred: timestamp, house_id, anomalies; hn: label, houses, start, end (exclusive), naive times. Per kind: the
    windows, how many raised an alarm on their house, and the types raised."""
    alarm = pred[pred["anomalies"] != "normal"]
    per: dict = {}
    for r in hn.itertuples():
        a, b = pd.Timestamp(r.start), pd.Timestamp(r.end)
        for h in str(r.houses).split(";"):
            on = alarm[(alarm["house_id"] == h) & (alarm["timestamp"] >= a) & (alarm["timestamp"] < b)]
            k = per.setdefault(r.label, {"windows": 0, "alarmed": 0, "types": {}})
            k["windows"] += 1
            if len(on):
                k["alarmed"] += 1
                for t in set("|".join(on["anomalies"]).split("|")):
                    k["types"][t] = k["types"].get(t, 0) + 1
    n, al = sum(v["windows"] for v in per.values()), sum(v["alarmed"] for v in per.values())
    return {"windows": n, "alarmed": al, "alarmed_share": al / n if n else None, "per_kind": per}
STEP = pd.Timedelta(minutes=15)


def _f1(p, r):
    return None if p is None or r is None or p + r == 0 else 2 * p * r / (p + r)


def _runs(keys: pd.DataFrame) -> list[pd.DataFrame]:
    """Maximal runs of consecutive steps per house (keys: timestamp, house_id)."""
    out = []
    for _, g in keys.sort_values(["house_id", "timestamp"]).groupby("house_id"):
        gap = g["timestamp"].diff() != STEP
        out += [part for _, part in g.groupby(gap.cumsum())]
    return out


def score_steps(pred: pd.DataFrame, truth: pd.DataFrame, *, types: list[str], disabled: list[str]) -> dict:
    """pred: timestamp, house_id, anomalies ('normal' or 'a|b'); truth: timestamp, house_id, anomaly_type, event_id."""
    p = pred.assign(t=pred["anomalies"].str.split("|")).explode("t")
    p = p[p["t"] != "normal"]
    P = set(zip(p["timestamp"], p["house_id"], p["t"]))
    T = set(zip(truth["timestamp"], truth["house_id"], truth["anomaly_type"]))
    per, f1s, ev_rec, ev_prec = {}, [], [], []
    for t in types:
        if t in disabled:
            per[t] = "disabled by the model"
            continue
        pt, tt = {x for x in P if x[2] == t}, {x for x in T if x[2] == t}
        tp = len(pt & tt)
        prec = tp / len(pt) if pt else None
        rec = tp / len(tt) if tt else None
        g = truth[truth["anomaly_type"] == t].groupby(["event_id", "house_id"])
        events = g.ngroups
        found = sum(1 for (_, h), part in g if any((ts, h, t) in pt for ts in part["timestamp"]))
        runs = _runs(p[p["t"] == t][["timestamp", "house_id"]])
        hit = sum(1 for r in runs if any((ts, h, t) in tt for ts, h in zip(r["timestamp"], r["house_id"])))
        f1 = _f1(prec, rec)
        per[t] = {"precision": prec, "recall": rec, "f1": f1, "steps_labelled": len(tt), "steps_flagged": len(pt),
                  "events": events, "events_found": found, "alarm_runs": len(runs), "alarm_runs_on_an_event": hit}
        if tt:
            f1s.append(f1 or 0.0)
            ev_rec.append(found / events if events else 0.0)
        if runs:
            ev_prec.append(hit / len(runs))
    alarm = pred[pred["anomalies"] != "normal"][["timestamp", "house_id"]]
    A, L = set(zip(alarm["timestamp"], alarm["house_id"])), set(zip(truth["timestamp"], truth["house_id"]))
    dp = len(A & L) / len(A) if A else None
    dr = len(A & L) / len(L) if L else None
    false_runs = sum(1 for r in _runs(alarm) if not any(k in L for k in zip(r["timestamp"], r["house_id"])))
    house_days = pred.assign(d=pred["timestamp"].dt.normalize())[["house_id", "d"]].drop_duplicates().shape[0]
    mean = lambda xs: sum(xs) / len(xs) if xs else None      # noqa: E731
    # the teammate's convention, for a like-for-like comparison: every type of the model, a disabled one counting 0
    all_types = [0.0 if isinstance(v, str) else (v["f1"] or 0.0) for v in per.values()]
    return {"per_type": per, "macro_f1": mean(f1s), "macro_f1_all_types": mean(all_types), "detect": {"precision": dp, "recall": dr, "f1": _f1(dp, dr)},
            "event_recall_macro": mean(ev_rec), "event_precision_macro": mean(ev_prec),
            "false_alarms_per_house_day": false_runs / house_days if house_days else None,
            "steps": len(pred), "house_days": house_days}


def test_blocks(cfg: dict) -> list[tuple[int, pd.Timestamp, pd.Timestamp]]:
    """The test blocks of v3's split calendar (block, start, end exclusive): dates only, no anomaly in it."""
    cal = pd.read_csv(Path(cfg["layout"]["root_abs"]) / "2_labels" / "split_calendar.csv")
    cal = cal[cal["split"] == "test"]
    return [(int(r.block), pd.Timestamp(r.start), pd.Timestamp(r.end) + STEP) for r in cal.itertuples()]


def predict(cfg: dict, rt: dict, blocks) -> pd.DataFrame:
    from ..detector.runtime.open import open_runtime
    _, source = open_runtime(rt, cfg)
    parts = []
    for _, a, b in blocks:
        for day in pd.date_range(a, b, freq="1D", inclusive="left"):        # the runtime's own 1-day chunk
            rows = source.rows(day, min(day + pd.Timedelta(days=1), b))
            parts.append(rows[["timestamp", "house_id", "anomalies"]])
    return pd.concat(parts, ignore_index=True)


def main() -> None:
    argparse.ArgumentParser(description=__doc__.split("\n\n")[0]).parse_args()
    from .v3_labels import read_v3_labels
    cfg, rt = load_dataset_config(), runtime_config()
    mcfg = json.loads((bundle_folder(rt["plugin"]) / "model" / "model_config.json").read_text(encoding="utf-8"))
    blocks = test_blocks(cfg)
    pred = predict(cfg, rt, blocks)                                        # 1. predictions, no label open
    truth = read_v3_labels(cfg, splits=("labels_test.csv",))               # 2. only now the labels
    s = score_steps(pred, truth, types=list(mcfg["labels"]), disabled=list(mcfg.get("disabled_labels") or []))
    hn_file = Path(cfg["layout"]["root_abs"]) / "2_labels" / "hard_negatives.csv"
    if hn_file.exists():                                                   # 3. v4's hard negatives
        hn = pd.read_csv(hn_file)
        s["hard_negatives"] = score_hard_negatives(pred, hn[hn["split"] == "test"])
    reported = mcfg.get("test_scores") or {"macro_f1": mcfg.get("validation_macro_f1"),
                                           "false_alarms_per_house_day": mcfg.get("validation_false_alarms_per_house_day"),
                                           "on": "validation blocks (the teammate has not read the test blocks)"}
    report = {"dataset": cfg["name"], "model": mcfg["model"], "blocks": [b for b, _, _ in blocks],
              "houses": int(pred["house_id"].nunique()), **s, "training_report": reported,
              "note": "computed by our scripts from the platform's own streaming runtime on the test blocks; labels "
                      "opened only after every step was scored. Simulated feeder, injected anomalies: not field "
                      "performance."}
    out = out_path(cfg)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8", newline="\n")
    hn = s.get("hard_negatives")
    print(f"macro F1 {s['macro_f1']:.3f} (reported {reported['macro_f1']}), detect P {s['detect']['precision']:.3f}"
          f" R {s['detect']['recall']:.3f}, false alarms {s['false_alarms_per_house_day']:.3f}/house-day"
          + (f", hard negatives alarmed {hn['alarmed']}/{hn['windows']}" if hn else "") + f" -> {out}")


if __name__ == "__main__":
    main()
