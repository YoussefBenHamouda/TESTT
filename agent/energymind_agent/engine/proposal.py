"""Graph steps that turn evidence into a proposal and ask the policy about each action."""
from __future__ import annotations

import copy
import os
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

import energymind_contracts as c

from ..infra.audit import AuditUnavailable
from ..case.catalog import CHECKS, LAWS
from ..infra.checkpointing import make_checkpointer
from ..infra.clock import Clock
from ..infra.gateway import Budget, CallContext, Ports, ToolGateway
from ..case.hypotheses import (apply_physics_evidence, apply_symptoms, count_independent_sources, ensure_rival_families,
                          equipment_causes, from_strings, open_families, update_hypotheses)
from ..case.attribution import pick_attribution
from ..case.inquiry import Inquiry, primary_of, verdict_hash, window_ref
from ..case.context_intake import from_grid_context, from_verdict, parse_node_context
from energymind_contracts.law_catalog import law_requirements
from ..coordination.signature import build_signature
from ..llm.client import LLMUnavailable
from ..llm.explainer import draft_explanation
from ..llm.packet import build_packet
from ..llm.planner import choose_check
from ..case.planner import could_rule_out, candidate_checks, plan_next
from ..coordination.policy import validate_approval
from ..case.catalog import REASONING
from ..infra.events import envelope
from ..case.proposal_builder import NoSafeAction, build_proposal, fallback_proposal
from ..infra.runtime_config import RuntimeConfig, default_config
from ..coordination.scope import HmacScope
from ..infra.store import Store


from .common import (ACTIVE, ALL_CRASH_POINTS, GRAPH_NODES, NODES, STEP_STATUS, _EXEC_LOCKS, _EXEC_LOCKS_GUARD, EngineError,
                     GraphState, LostRace, SimulatedCrash, _lock_for, lease_name)


class ProposalSteps:
    def _n_propose(self, state: dict) -> None:
        req = self._req(state)
        inc = req.incident
        inq = self._inquiry(state)
        if inq.stop_reason is None and (state["failed_checks"] or state["degraded"]):
            inq.stop_reason = "tool_failure"
        pid, trace = f"P-{inc.incident_id}-{inc.incident_version}-a", f"T-{inc.incident_id}-{inc.incident_version}"
        try:
            proposal = build_proposal(inq, self.policy, self.clock.now(), trace_id=trace, proposal_id=pid,
                                      language=self.language, config=self.cfg)
        except NoSafeAction as exc:
            state.update(final="rejected_input", step="done", error=str(exc))
            return
        if proposal.status != "fallback" and self._llm_ok(state, req):
            wording = self._llm_explanation(state, req, inq)     # published only if every number/id/claim checked out
            if wording is not None:
                proposal = build_proposal(inq, self.policy, self.clock.now(), trace_id=trace, proposal_id=pid,
                                          language=self.language, explanation=wording, config=self.cfg)
        resource = c.InvestigationResource(
            investigation_id=state["thread"], incident_id=inc.incident_id, incident_version=inc.incident_version,
            state="proposing", checks_used=state["checks_used"], llm_calls_used=state["llm_calls"], proposal=proposal,
            trace_id=trace, updated_at=self.clock.now())
        event = envelope("investigation.updated.v1", resource, entity_id=state["thread"],
                         entity_version=inc.incident_version, correlation_id=inc.incident_id,
                         event_time=self.clock.now(), now=self.clock.now(), asset_id=inc.feeder_id)
        if not self.store.insert_proposal(inc.incident_id, inc.incident_version, pid, proposal.model_dump_json(),
                                          event=event):
            proposal = c.Proposal.model_validate_json(self.store.get_proposal(inc.incident_id, inc.incident_version))
        state["proposal"] = proposal.model_dump(mode="json")
        self._trace({"type": "proposal", "incident_id": inc.incident_id, "incident_version": inc.incident_version,
                     "proposal_id": proposal.proposal_id, "status": proposal.status,
                     "escalation_reason": proposal.escalation_reason, "checks_used": state["checks_used"],
                     "actions": [a.action for a in proposal.proposed_actions]})
        state["step"] = "policy"

    # ---- policy ----
    def _policy_request(self, state: dict, req: c.InvestigationRequest, proposal: c.Proposal, action: c.ProposedAction,
                        n: int) -> c.PolicyRequest:
        inc = req.incident
        head = primary_of(inc)
        other = next((x for x in inc.verdicts if x.node_id == action.scope.node_id), None)
        if other is None:                      # the action is on the primary (a physics-only case has no verdict)
            v, confidence, novel_regime = head, head.confidence, head.verdict.novel_regime if head.verdict else None
        else:
            v, confidence, novel_regime = other, other.confidence, other.novel_regime
        primary = v.node_id == head.node_id
        age = max(0, int((self.clock.now() - v.end).total_seconds()))
        return c.PolicyRequest(
            request_id=f"PR-{inc.incident_id}-{inc.incident_version}-{n}", incident_id=inc.incident_id,
            incident_version=inc.incident_version, evidence_version=inc.evidence_version,
            proposal_id=proposal.proposal_id, action=action.action, action_hash=action.action_hash,
            node_id=action.scope.node_id, channels=action.scope.channels, verdict_label=v.label,
            # the 0.0 is a policy floor for an unscored (physics-only) case, never displayed
            confidence=confidence if confidence is not None else 0.0,
            independent_evidence_sources=state["sources"] if primary else 0,
            novel_regime=novel_regime, repeat_count=state["repeat_count"] if primary else 0,
            evidence_age_s=age, consequence_grade=state.get("consequence_grade"), expires_at=action.expires_at,
            lead_basis="physics_unscored" if not head.scored else state.get("lead_basis", "scored"))

    def _decide(self, state: dict, preq: c.PolicyRequest, expected_version: str) -> c.PolicyDecision:
        try:
            dec = c.PolicyDecision.model_validate(self.ports.policy.evaluate(preq))
            if dec.policy_version != expected_version or dec.action_hash != preq.action_hash:
                raise ValueError(f"policy answered for {dec.policy_version}, expected {expected_version}")
            return dec
        except Exception as exc:  # noqa: BLE001 - authority fails closed whatever went wrong
            state["error"] = f"policy unavailable or inconsistent ({type(exc).__name__}); actions denied"
            return c.PolicyDecision(request_id=preq.request_id, action_hash=preq.action_hash, outcome="deny",
                                    authority="none", reason=f"policy unavailable: {type(exc).__name__}",
                                    policy_version=expected_version, expires_at=self.clock.now())

    def _n_policy(self, state: dict) -> None:
        req = self._req(state)
        proposal = c.Proposal.model_validate(state["proposal"])
        for n, a in enumerate(proposal.proposed_actions, 1):
            if a.action_hash in state["decisions"]:
                continue
            dec = self._decide(state, self._policy_request(state, req, proposal, a, n), req.constraints.policy_version)
            state["decisions"][a.action_hash] = dec.model_dump(mode="json")
            if dec.outcome == "deny":
                state["resolved"][a.action_hash] = "denied"
            self._trace({"type": "policy_decision", "incident_id": req.incident.incident_id, "action": a.action,
                         "action_hash": a.action_hash, "outcome": dec.outcome, "reason": dec.reason})
            self.store.outbox_add(envelope(
                "decision.recorded.v1", dec, entity_id=f"{req.incident.incident_id}:{a.action_hash[7:19]}",
                entity_version=req.incident.incident_version, correlation_id=req.incident.incident_id,
                event_time=self.clock.now(), now=self.clock.now(), asset_id=a.scope.node_id))
        denied = [d for d in state["decisions"].values() if d["outcome"] == "deny"]
        if proposal.proposed_actions and len(denied) == len(proposal.proposed_actions) and not state["error"]:
            # nothing can run and nobody would be asked: say so instead of closing silently
            state["error"] = f"policy denied every proposed action ({denied[0]['reason']})"
        state["step"] = "dispatch"

    # ---- dispatch ----
