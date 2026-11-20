"""What the LLM is shown of a tool result: compact JSON with the evidence id first, never a raw series.

The full result stays in the investigation state and the audit; the LLM gets enough to reason and the evidence id to
cite. Any list of more than a few numbers is reduced to n/min/median/max/first/last.
"""
from __future__ import annotations

import json
import statistics

from .tools import ToolOutcome

_MAX_LIST = 6


def _is_numbers(x) -> bool:
    return isinstance(x, list) and len(x) > _MAX_LIST and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                                                            for v in x)


def _reduce(x):
    if _is_numbers(x):
        return {"n": len(x), "min": round(min(x), 4), "median": round(statistics.median(x), 4),
                "max": round(max(x), 4), "delta": round(x[-1] - x[0], 4)}
    if isinstance(x, dict):
        return {k: _reduce(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_reduce(v) for v in x[:20]]
    if isinstance(x, float):
        return round(x, 4)
    return x


def summarise(outcome: ToolOutcome, max_chars: int) -> str:
    head: dict = {}
    if outcome.evidence_id:
        head["evidence_id"] = outcome.evidence_id
    head["ok"] = outcome.ok
    if outcome.error:
        head["error"] = outcome.error
    body = {**head, **_reduce(outcome.summary)}
    text = json.dumps(body, ensure_ascii=False, default=str)
    if len(text) <= max_chars:
        return text
    cut = max_chars - len(' …"}') - 1
    return text[:cut] + ' …"}' if cut > 0 else text[:max_chars]
