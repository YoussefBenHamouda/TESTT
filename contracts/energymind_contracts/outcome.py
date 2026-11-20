"""Learning only from REVIEWED outcomes (report 9.3). A detector verdict alone never creates a case."""
from __future__ import annotations

import re
from typing import Literal

from pydantic import Field, model_validator

from .common import AwareDatetime, ContractModel, HypothesisKind, Identifier


class ReviewedOutcome(ContractModel):
    """A cause verified by a human (inspection, operator) or, in evaluation only, by simulated ground truth."""

    outcome_id: Identifier
    incident_id: Identifier
    incident_version: int = Field(ge=1)
    verified_cause: HypothesisKind
    evidence_ids: list[Identifier] = Field(min_length=1)
    reviewer_id: Identifier
    source: Literal["inspection", "operator", "simulated_ground_truth"]
    decided_at: AwareDatetime


class CaseCandidate(ContractModel):
    """Reduced card proposed for sharing. No house id, no timestamp (docs/SHARED_LEARNING.md)."""

    candidate_id: Identifier
    outcome_id: Identifier
    equipment_class: str
    verified_cause: HypothesisKind
    supported_checks: list[Identifier] = Field(default_factory=list)
    proposed_scope: str = Field(description="e.g. 'epoch:2026-Q4/equipment:meter_1ph'")
    expires_at: AwareDatetime
    signature: dict[str, float] = Field(default_factory=dict,
                                        description="standardised, rounded numerical signature (report Table 17); "
                                                    "keys never contain an asset id or a timestamp (2.1.0)")

    @model_validator(mode="after")
    def _no_identity_in_signature(self) -> "CaseCandidate":
        for k in self.signature:
            if not re.fullmatch(r"(label|confidence|duration|channel|res|out)_[a-z_]+", k):
                raise ValueError(f"signature key {k!r} is not an allowed reduced feature")
        return self
