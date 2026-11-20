"""The engine runs the agent loop (plan Task 8)."""
from __future__ import annotations

from doubles import PlannerLLM
from env import Env, effect_actions, planner_agent
from test_quality_and_curation import advisory_env

import energymind_contracts as c


def test_agent_unavailable_flags_only(tmp_path):
    env = Env(tmp_path)
    res = env.engine(agent=None).investigate(env.request)
    p = res.proposal
    assert p.status == "fallback"
    assert {a.action for a in p.proposed_actions} <= {"flag_sample", "request_inspection"}
    assert "agent unavailable" in (res.error or "")
    assert effect_actions(env) <= {"flag_sample"}


def test_a_more_cautious_agent_drops_the_data_repairs(tmp_path):
    env = advisory_env(tmp_path)
    holder: list = []
    agent = planner_agent(lambda: holder[0], env.audit, llm=PlannerLLM(lambda: holder[0],
                                                                       proposed_action="request_inspection"))
    eng = env.engine(agent=agent)
    holder.append(eng)
    res = eng.investigate(env.request)
    acts = {a.action for a in res.proposal.proposed_actions}
    assert not acts & set(c.DATA_REPAIR_ACTIONS)
    assert eng.snapshot(env.thread)["agent_recommendation"]["outcome"] == "narrowed"


def test_the_agent_trace_is_in_the_audit(tmp_path):
    env = Env(tmp_path)
    env.engine().investigate(env.request)
    turns = [r for r in env.audit.read() if r["type"] == "agent_turn"]
    assert turns and turns[-1]["tool"] == "submit_proposal"
    assert env.audit.verify()
