"""The ML teammate's v3 dataset as a declared measurement source (v3 plan Task 1). Needs services/data/v3 (built once
by `python -m energymind_services.data.v3_setup --from <dataset dir>`); skipped when it is absent."""
from __future__ import annotations

from pathlib import Path

import pytest

from energymind_services.data.feeder_data import FeederData
from energymind_services.data.sources import GroundTruthRefused, guard_path
from energymind_services.settings import CONFIGS, load_dataset_config

V3 = load_dataset_config(str(CONFIGS / "dataset_v3.yaml"))
pytestmark = pytest.mark.skipif(not (Path(V3["layout"]["root_abs"]) / "house_inventory.csv").exists(),
                                reason="services/data/v3 not set up (energymind_services.data.v3_setup)")


@pytest.fixture(scope="module")
def fd():
    return FeederData.load(V3)


def test_v3_source_serves_13_houses_and_the_measured_transformer(fd):
    assert fd.nodes == [f"house_{i:02d}" for i in range(1, 14)]
    assert fd.house("house_02")["pv_kwp"] == 5.0 and fd.house("house_04")["battery_kwh"] == 5.12
    assert fd.house("house_01")["pv_kwp"] == 0.0 and not fd.house("house_01")["has_pv"]
    v = fd.boundary("v")
    assert len(v) == 35040 and 200 < v.median() < 260          # transformer_U_pu * 230
    assert fd.boundary("p").median() > 1000                       # kW -> W
    assert 0 < fd.boundary("loading").median() < 2                # percent -> fraction


def test_v3_source_never_serves_appliances_or_text_columns(fd):
    f = fd.frame("house_02")
    assert not [c for c in f.columns if c.startswith("app_")]
    assert "soc" in f.columns and "transfer_switch" not in f.columns and "inverter_status" not in f.columns


def test_v3_labels_are_refused():
    labels = Path(V3["layout"]["root_abs"]) / "2_labels"
    for name in ("anomaly_events.csv", "labels_test.csv", "split_calendar.csv"):
        with pytest.raises(GroundTruthRefused):
            guard_path(labels / name, V3)


def test_clean_view_is_the_same_feeder_without_anomalies():
    clean = FeederData.load(load_dataset_config(str(CONFIGS / "dataset_v3_clean.yaml")))
    assert clean.nodes == [f"house_{i:02d}" for i in range(1, 14)]
    assert len(clean.boundary("v")) == 35040
