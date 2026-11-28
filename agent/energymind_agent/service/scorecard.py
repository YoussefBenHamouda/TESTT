"""The scorecard (design 2026-11-27, 5.6): how the model, the agent and the escalations did, measured from the audit
trail in the open, plus the inspection service's after-the-fact evaluation of the agent's own closures (counts only,
never a per-case answer). A later version of a case replaces the earlier one."""
from __future__ import annotations

from statistics import median


def scorecard(rows: list[dict], evaluation: dict | None) -> dict:
    cases: dict[str, dict] = {}
    seconds: dict[str, float] = {}
    inspected: dict[str, bool] = {}
    tickets: set[str] = set()
    model = {"tested": 0, "confirmed": 0, "contradicted": 0}
    weighed = 0
    for e in rows:
        t, inc = e.get("type"), e.get("incident_id")
        if t == "proposal":
            cases[inc] = {"reason": e.get("escalation_reason") or "none", "decisions": []}
        elif t == "policy_decision" and inc in cases:
            cases[inc]["decisions"].append(e.get("outcome"))
        elif t == "investigation_timing" and e.get("seconds") is not None:
            seconds[inc] = float(e["seconds"])
        elif t == "execution_result" and e.get("action") == "request_inspection" and e.get("state") == "succeeded":
            tickets.add(inc)
        elif t == "inspection_reported":
            inspected[inc] = bool(e.get("confirmed"))
        elif t == "outcome_reviewed" and e.get("source") == "weighed":
            weighed += 1
        elif t == "model_lead_tested":
            model["tested"] += 1
            model["confirmed" if e.get("result") == "confirmed" else "contradicted"] += 1
    to_person: dict[str, int] = {}
    closed = not_acted = 0
    for c in cases.values():
        if "review" in c["decisions"]:
            reason = c["reason"] if c["reason"] != "none" else "policy"
            to_person[reason] = to_person.get(reason, 0) + 1
        elif "allow" in c["decisions"]:
            closed += 1                      # something ran, nothing waits for a person
        else:
            not_acted += 1                   # every action refused (e.g. evidence too old after a restart)
    times = list(seconds.values())
    return {"cases": len(cases), "closed_by_agent": closed, "not_acted": not_acted, "closed_by_weighing": weighed,
            "to_a_person": {"total": sum(to_person.values()), "by_reason": to_person},
            "inspections": {"confirmed": sum(inspected.values()),
                            "contradicted": sum(1 for v in inspected.values() if not v),
                            "pending": len(tickets - set(inspected))},
            "model": model,
            "seconds_to_decision": {"median": round(median(times), 1) if times else None, "n": len(times)},
            "evaluation": evaluation}


__all__ = ["scorecard"]
