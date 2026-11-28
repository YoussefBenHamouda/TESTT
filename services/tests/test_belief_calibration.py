"""The weighing threshold, measured on held-out labelled events (design 2026-11-28, 5.6): the smallest threshold
whose wrong automatic closures stay within the limit, with enough closures to say so; else 1.0, with the reason."""
from __future__ import annotations

from energymind_services.benchmark.belief_calibration import calibrate

THRESHOLDS = [0.80, 0.85, 0.90, 0.95, 0.99]


def ev(lead, p, truth, eligible=True):
    return {"lead": lead, "p": p, "truth": truth, "eligible": eligible}


def test_the_threshold_closing_the_most_within_the_limit_is_chosen():
    events = [ev("frozen_or_dropout", 0.96, "frozen_or_dropout")] * 9 + [ev("frozen_or_dropout", 0.86, "sensor_noise")] * 2 \
        + [ev("sensor_noise", 0.91, "sensor_noise")] * 3
    out = calibrate(events, limit=0.10, thresholds=THRESHOLDS, min_closures=5)
    assert out["close_min"] == 0.90 and out["by_threshold"]["0.85"]["wrong"] == 2
    assert out["by_threshold"]["0.9"]["closed"] == 12 and out["by_threshold"]["0.9"]["wrong_share"] == 0.0


def test_no_threshold_within_the_limit_gives_one_with_the_reason():
    events = [ev("frozen_or_dropout", 0.99, "sensor_noise")] * 6 + [ev("frozen_or_dropout", 0.99, "frozen_or_dropout")] * 4
    out = calibrate(events, limit=0.10, thresholds=THRESHOLDS, min_closures=5)
    assert out["close_min"] == 1.0 and "limit" in out["reason"]


def test_too_few_closures_gives_one_with_the_reason():
    out = calibrate([ev("frozen_or_dropout", 0.99, "frozen_or_dropout")] * 3, limit=0.10, thresholds=THRESHOLDS,
                    min_closures=5)
    assert out["close_min"] == 1.0 and "too few" in out["reason"]


def test_ineligible_events_never_count_as_closures():
    events = [ev("frozen_or_dropout", 0.99, "frozen_or_dropout")] * 6 + [ev("sensor_drift", 0.99, "outage", False)] * 6
    out = calibrate(events, limit=0.10, thresholds=THRESHOLDS, min_closures=5)
    assert out["close_min"] == 0.99 and out["by_threshold"]["0.8"]["closed"] == 6       # ties: the safest


def test_thresholds_that_tie_pick_the_safest():
    # measured 2026-11-28: every eligible held-out event reached ~1.0, so all thresholds tie; take the highest
    out = calibrate([ev("frozen_or_dropout", 1.0, "frozen_or_dropout")] * 21, limit=0.10, thresholds=THRESHOLDS,
                    min_closures=5)
    assert out["close_min"] == 0.99


def test_the_causes_that_closed_are_recorded():
    events = [ev("frozen_or_dropout", 1.0, "frozen_or_dropout")] * 6 + [ev("delay_or_replay", 1.0, "delay_or_replay")] * 2
    out = calibrate(events, limit=0.10, thresholds=THRESHOLDS, min_closures=5)
    assert out["validated_causes"] == ["delay_or_replay", "frozen_or_dropout"]
