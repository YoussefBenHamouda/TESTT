r"""The agent's impact on the ML owner's detector output, end to end, on its OWN stack (no Docker, ports 9300+, a
throw-away state directory: a stack already running is never touched). The feeder serves their injected dataset, the
agent runs with rules and templates only (no LLM quota), their detector runs unchanged through our runtime, and their
labels are opened only after the run, to score it (energymind_services.benchmark.ml_impact).

    .venv\Scripts\python scripts\ml_impact_e2e.py --from 2018-11-01T00:00 --to 2019-01-01T00:00 [--limit 40]

Writes results/services/ml_impact.json (and .runs.json) and prints the summary.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("EM_STACK_BASE_PORT", "9300")
os.environ.setdefault("EM_STACK_AGENT_PORT", "9300")
os.environ.setdefault("EM_STACK_DATASET_CONFIG", "configs/dataset_injected.yaml")

import run_stack  # noqa: E402
from energymind_agent.infra.paths import SERVICES_RESULTS_DIR  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--from", dest="start", default="2018-11-01T00:00")
    ap.add_argument("--to", dest="end", default="2019-01-01T00:00")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--out", default=str(SERVICES_RESULTS_DIR / "ml_impact.json"))
    a = ap.parse_args()
    # sypen: the LLM agent investigates (there is no rules-only agent any more); its cases are counted as concluded or
    # unavailable in the summary, so a run that hits the Groq quota says so instead of scoring fallbacks as the agent
    os.environ["EM_LLM_ENABLED"], os.environ["EM_LLM_REQUIRED"] = "true", "true"
    state = Path(tempfile.mkdtemp(prefix="em-ml-impact-"))
    procs, s, p = run_stack.start(state, quiet=True)
    try:
        env = {**os.environ, "EMS_FEEDER_URL": f"http://127.0.0.1:{p['feeder']}", "EMS_ADMIN_KEY": s["ADMIN_KEY"],
               "EMS_AGENT_URL": f"http://127.0.0.1:{p['agent']}", "EMS_DETECTOR_KEY": s["DETECTOR_KEY"],
               "EMS_OPS_KEY": s["OPS_KEY"], "EMS_DATASET_CONFIG": os.environ["EM_STACK_DATASET_CONFIG"],
               "EMS_OPERATOR_KEY": s["OPERATOR_KEY"], "EMS_AGENT_AUDIT": str(state / "agent" / "audit.jsonl"),
               "PYTHONWARNINGS": "ignore"}
        cmd = [str(run_stack.SPY), "-m", "energymind_services.benchmark.ml_impact", "--from", a.start, "--to", a.end,
               "--out", a.out] + (["--limit", str(a.limit)] if a.limit else [])
        return subprocess.run(cmd, cwd=run_stack.SERVICES, env=env).returncode
    finally:
        run_stack.stop(procs)


if __name__ == "__main__":
    raise SystemExit(main())
