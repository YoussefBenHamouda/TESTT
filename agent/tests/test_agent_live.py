"""The real Groq model drives one investigation through the real loop and tools, over the test world (fake grid
services). It shows the LLM choosing tools and concluding; the grid data are the test doubles', not the dataset."""
from __future__ import annotations

import pytest
import yaml

from env import Env, planner_agent
from energymind_agent.harness.groq_client import GroqLLM
from energymind_agent.harness.ratelimit import RateLimiter
from energymind_agent.infra.config import Settings
from energymind_agent.infra.paths import REPO_ROOT

pytestmark = pytest.mark.live


def test_the_real_model_investigates_and_concludes(tmp_path):
    key = Settings().groq_api_key
    if key is None:
        pytest.skip("GROQ_API_KEY not set")
    cfg = yaml.safe_load((REPO_ROOT / "agent" / "configs" / "agent.yaml").read_text(encoding="utf-8"))["llm"]
    llm = GroqLLM(cfg, api_key=key.get_secret_value(), limiter=RateLimiter(cfg["assumed_tpm"], cfg["assumed_rpd"]))
    env = Env(tmp_path, deadline_s=900)
    holder: list = []
    eng = env.engine(agent=planner_agent(lambda: holder[0], env.audit, llm=llm), language="en")
    holder.append(eng)
    res = eng.investigate(env.request)
    trace = eng.trace_of(env.thread)
    tools = [t["tool"] for t in trace["turns"]]
    print("\nTOOLS:", tools)
    for t in trace["turns"]:
        print(f"- turn {t['n']} {t['tool']} {t['args']} -> {str(t['result_summary'])[:160]}")
    print("RECOMMENDATION:", trace["recommendation"])
    print("EXPLANATION:", res.proposal.explanation.generator, res.proposal.explanation.text[:600])
    import json
    out = REPO_ROOT / "results" / "agent" / "live_trace.json"
    out.write_text(json.dumps({"note": "live Groq model, test-double grid services", "trace": trace,
                               "actions": [a.action for a in res.proposal.proposed_actions],
                               "explanation": res.proposal.explanation.model_dump(mode="json")},
                              indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    assert tools and len(set(tools)) >= 2              # it looked at more than one thing
    assert res.proposal is not None
    assert env.audit.verify()
