"""Verifies that text only contains numbers, identifiers and evidence the investigation actually has.

Used on the deterministic template (self-check) and mandatory for any LLM text: one failure means the text is not
published and the template is used instead (plan rule 8).
"""
from __future__ import annotations

import re
from collections.abc import Iterable

import energymind_contracts as c

from ..infra.runtime_config import default_config

_ARABIC = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")
# a number that is not part of an identifier such as H12, E94 or N1
_TOKEN = re.compile(r"(?<![\w.])(\d+(?:[.,]\d+)?)(\s?%)?(?![\w])")
# an identifier: one capital letter and digits (H12, N1, E94, C09), as a whole word
_ID_TOKEN = re.compile(r"\b[A-Z]\d{1,4}\b")
# accusatory wording. Whole words only, so "voltage" never matches "vol".
_ACCUSATION = re.compile(r"\b(fraud\w*|fraude\w*|frauduleu\w*|vol|vole|voleur\w*|theft|thief|steal\w*|stole\w*|"
                         r"cheat\w*|tricher\w*)\b", re.I)
# Arabic attaches prefixes (al-, wa-, bi-): match the stems anywhere. fraud, fraudster, theft, thief, cheating, forgery,
# tampering.
_ACCUSATION_AR = re.compile("احتيال|محتال|سرقة|سارق|لص|غش|تزوير|تلاعب")


def _tokens(text: str) -> list[tuple[float, bool]]:
    return [(float(m.group(1).replace(",", ".")), bool(m.group(2)))
            for m in _TOKEN.finditer(text.translate(_ARABIC))]


def extract_numbers(text: str) -> list[float]:
    return [v for v, _ in _tokens(text)]


def _tol(rel_tol: float | None) -> float:
    return default_config().claims.rel_tol if rel_tol is None else rel_tol


def _close(a: float, b: float, rel_tol: float) -> bool:
    """Magnitudes: prose says "0.0121 below the bound" for an evidence value of -0.0121. Reading a number's size is not
    inventing a number; a different size still fails."""
    return abs(abs(a) - abs(b)) <= max(rel_tol * abs(b), 1e-9)


def _norm(text: str) -> str:
    return re.sub(r"[\s_\-‐-―−]+", " ", text.lower())   # LLMs write typographic hyphens/dashes


def missing_mentions(text: str, terms: Iterable[str]) -> list[str]:
    """Terms (cause kinds, check ids) the text never names, written either as the identifier or with spaces."""
    t = _norm(text)
    return [term for term in dict.fromkeys(terms) if _norm(term.split(":", 1)[0]) not in t]


def check_text(text: str, allowed: Iterable[float], *, rel_tol: float | None = None) -> list[str]:
    """Every number must match an allowed value within the configured tolerance (claims.rel_tol).
    A percentage may match the fraction (45 % == 0.45)."""
    tol = _tol(rel_tol)
    allowed = list(allowed)
    failures = []
    for value, is_percent in _tokens(text):
        candidates = [value, value / 100] if is_percent else [value]
        if not any(_close(cand, a, tol) for cand in candidates for a in allowed):
            failures.append(f"number {value:g}{' %' if is_percent else ''} is not supported by the evidence")
    return failures


def check_claims(claims: Iterable[c.Claim], evidence_ids: set[str], values: dict[str, list[float]], *,
                 rel_tol: float | None = None) -> list[str]:
    tol = _tol(rel_tol)
    failures = []
    for cl in claims:
        if cl.evidence_id not in evidence_ids:
            failures.append(f"claim cites unknown evidence {cl.evidence_id}")
            continue
        for cited in cl.values:
            if not any(_close(cited.value, v, tol) for v in values.get(cl.evidence_id, [])):
                failures.append(f"value {cited.value:g} is not in evidence {cl.evidence_id}")
    return failures


def check_draft(text: str, claims, *, allowed_numbers, evidence_ids: set[str], evidence_values: dict[str, list[float]],
                aliases: set[str], case_ids=frozenset(), must_mention: Iterable[str] = (),
                rel_tol: float | None = None) -> list[str]:
    """Everything an LLM-written explanation must satisfy before it may be published (plan rule 8):
    supported numbers, only identifiers the model was given (aliases, evidence, cases), claims that cite real evidence
    with its real values, no accusation (a model score is not proof of theft), and COMPLETENESS: every cause still open
    and every check that could not be evaluated is named (an explanation that only lists what was ruled out misleads)."""
    tol = _tol(rel_tol)
    failures = check_text(text, allowed_numbers, rel_tol=tol)
    for cl in claims:
        if cl.evidence_id not in evidence_ids:
            failures.append(f"claim cites unknown evidence {cl.evidence_id}")
            continue
        for n in cl.cited_numbers:
            if not any(_close(n, v, tol) for v in evidence_values.get(cl.evidence_id, [])):
                failures.append(f"value {n:g} is not in evidence {cl.evidence_id}")
    known = set(aliases) | set(evidence_ids) | set(case_ids)
    for tok in sorted(set(_ID_TOKEN.findall(text))):
        if tok not in known:
            failures.append(f"identifier {tok} was not in the evidence packet")
    if _ACCUSATION.search(text) or _ACCUSATION_AR.search(text):
        failures.append("accusatory wording is not allowed")
    failures += [f"{term} is still open or unevaluated but the text does not say so"
                 for term in missing_mentions(text, must_mention)]
    return failures
