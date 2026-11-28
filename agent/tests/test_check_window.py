"""Found on the live walk (2026-11-28): 157 of 165 checks answered "could not be evaluated". The engine asked for each
check over the alarm's single 15-minute step, while the checks need at least 3 samples (noise 6) and were calibrated
on windows of 3 to 12 steps (services/configs/checks_calibration.yaml). A check now spans at least
investigation.check_window_steps steps, ending where the alarm ends."""
from __future__ import annotations

import pandas as pd

from energymind_agent.infra.runtime_config import default_config

from env import Env


def test_a_check_spans_at_least_the_configured_steps_ending_at_the_alarm(tmp_path):
    env = Env(tmp_path, truth="frozen_or_dropout", label="measurement_problem", conf=0.99,
              hypotheses=("frozen_or_dropout:p",), channels=("p",))
    seen = []
    orig = env.world.run_check

    def spy(req):
        seen.append(req)
        return orig(req)

    env.world.run_check = spy
    eng = env.engine()
    eng.investigate(env.request)
    assert seen, "no check ran"
    v = env.request.incident.verdicts[0]
    step = v.end - v.start
    need = default_config().investigation.check_window_steps
    for req in seen:
        a, b = pd.Timestamp(req.parameters["start"]), pd.Timestamp(req.parameters["end"])
        assert b == pd.Timestamp(v.end) and (b - a) >= need * step, req.check_id


def test_the_window_stays_inside_what_the_checks_were_calibrated_on():
    assert 3 <= default_config().investigation.check_window_steps <= 12
