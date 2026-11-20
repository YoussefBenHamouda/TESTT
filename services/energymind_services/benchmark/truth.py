"""BENCHMARK ONLY: the true loads and PV of each house (ground_truth view), needed to re-run the power flow.

Never imported by the feeder, the detector or any service the agent talks to (tests/test_isolation.py enforces it).
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import pandas as pd


class TruthData:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.base = Path(cfg["layout"]["root_abs"]) / cfg["layout"]["ground_truth_dir"]
        self.tz = cfg["grid"]["timezone"]

    @lru_cache(maxsize=16)
    def frame(self, node: str) -> pd.DataFrame:
        raw = pd.read_csv(self.base / f"{node}.csv", usecols=["timestamp", "P_load_W", "Q_TOT", "P_PV_W"])
        raw.index = pd.DatetimeIndex(pd.to_datetime(raw.pop("timestamp"))).tz_localize(self.tz)
        return raw

    def loads_at(self, ts: pd.Timestamp, nodes) -> tuple[dict, dict, dict]:
        p, q, pv = {}, {}, {}
        for n in nodes:
            row = self.frame(n).loc[ts]
            p[n], q[n], pv[n] = float(row.P_load_W), float(row.Q_TOT), float(row.P_PV_W)
        return p, q, pv
