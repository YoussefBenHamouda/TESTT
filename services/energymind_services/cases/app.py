"""Shared case library (stand-in for teammates D and G; report 9.3 and Table 8 "JSON cards, nearest neighbour").

Flow: candidate (from the agent's curation, after a REVIEWED outcome) -> validation (origin, label vocabulary,
duplicates, reduced fields only) -> human review (scope) -> approved card -> retrieval as a HINT. A revocation blocks
retrieval at once and the references are kept. Neo4j / Qdrant GraphRAG is D's service behind the same URL; it must
pass contracts/conformance/test_grid_and_retrieval_service.py, as this stand-in does.

    EMS_SCOPE_SECRET=... EMS_CURATION_KEY=... EMS_REVIEWER_KEYS=rev-1:key ... uvicorn energymind_services.cases.app:app
"""
from __future__ import annotations

import hmac
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel

import energymind_contracts as c

from ..common import install_chaos, KV, ScopeVerifier, error, key_guard, scope_from_env
from ..settings import ROOT

DUPLICATE_DISTANCE = 0.05        # two candidates this close with the same cause are one case


class ReviewIn(BaseModel):
    decision: str                  # approve | reject
    scope: str = ""
    reason: str = ""


class RevokeIn(BaseModel):
    reason: str


def _distance(a: dict[str, float], b: dict[str, float]) -> float:
    keys = sorted(set(a) | set(b))
    if not keys:
        return float("inf")
    va = np.array([a.get(k, 0.0) for k in keys])
    vb = np.array([b.get(k, 0.0) for k in keys])
    return float(np.linalg.norm(va - vb) / np.sqrt(len(keys)))


class CaseLibrary:
    def __init__(self, state_dir: Path, *, certificate_ttl_s: int = 900):
        self.kv = KV(Path(state_dir) / "cases.db")
        self.ttl = certificate_ttl_s

    # ---- candidates and review
    def submit(self, cand: c.CaseCandidate) -> dict:
        now = datetime.now(timezone.utc)
        if cand.expires_at <= now:
            raise ValueError("candidate already expired")
        for other in self.kv.all("candidates"):
            if other["status"] in ("pending", "approved") and other["verified_cause"] == cand.verified_cause and \
                    _distance(other["signature"], cand.signature) < DUPLICATE_DISTANCE:
                return {"status": "duplicate", "of": other["candidate_id"]}
        row = {**cand.model_dump(mode="json"), "status": "pending"}
        if not self.kv.put("candidates", cand.candidate_id, row, overwrite=False):
            return {"status": "already_submitted"}
        return {"status": "pending"}

    def review(self, candidate_id: str, reviewer: str, r: ReviewIn) -> c.CaseReference | None:
        cand = self.kv.get("candidates", candidate_id)
        if cand is None:
            raise KeyError(candidate_id)
        if cand["status"] != "pending":
            raise ValueError(f"candidate is {cand['status']}")
        if r.decision == "reject":
            if not r.reason.strip():
                raise ValueError("a rejection needs a reason")
            cand["status"] = "rejected"
            self.kv.put("candidates", candidate_id, cand)
            return None
        if r.decision != "approve" or not r.scope.strip():
            raise ValueError("approve needs a sharing scope")
        case_id = "C-" + uuid.uuid4().hex[:10]
        case = {"case_id": case_id, "case_version": 1, "candidate_id": candidate_id, "status": "approved",
                "verified_cause": cand["verified_cause"], "equipment_class": cand["equipment_class"],
                "supported_checks": cand["supported_checks"], "signature": cand["signature"], "scope": r.scope,
                "reviewer_id": reviewer, "valid_until": cand["expires_at"],
                "source_hash": c.sha256_of({k: cand[k] for k in ("verified_cause", "equipment_class", "signature",
                                                                 "supported_checks")})}
        self.kv.put("cases", case_id, case)
        cand["status"] = "approved"
        self.kv.put("candidates", candidate_id, cand)
        return self._reference(case)

    def revoke(self, case_id: str, reviewer: str, reason: str) -> c.CaseReference:
        case = self.kv.get("cases", case_id)
        if case is None:
            raise KeyError(case_id)
        case.update(status="revoked", revoked_reason=reason, revoked_by=reviewer)
        self.kv.put("cases", case_id, case)               # retrieval is blocked from this write on
        return self._reference(case, reason=reason)

    def _reference(self, case: dict, reason: str = "") -> c.CaseReference:
        ref = c.CaseReference(case_id=case["case_id"], case_version=case["case_version"], status=case["status"],
                              verified_cause=case["verified_cause"], equipment_class=case["equipment_class"],
                              scope=case["scope"], reviewer_id=case.get("revoked_by", case["reviewer_id"]),
                              reason=reason, source_hash=case["source_hash"], valid_until=case["valid_until"])
        self.kv.put("events", f"{case['case_id']}:{case['status']}", ref.model_dump(mode="json"))
        return ref

    # ---- retrieval
    def query(self, q: c.CaseQuery) -> c.EvidenceCertificate:
        now = datetime.now(timezone.utc)
        hits = []
        for case in self.kv.all("cases"):
            if case["status"] != "approved" or datetime.fromisoformat(case["valid_until"]) <= now:
                continue
            if q.equipment_class and case["equipment_class"] != q.equipment_class:
                continue                                    # other equipment: refused, never "close enough"
            shared = set(case["signature"]) & set(q.signature)
            if not shared:
                continue
            d = _distance({k: case["signature"][k] for k in shared}, {k: q.signature[k] for k in shared})
            gate = len(shared) >= 0.5 * max(len(case["signature"]), 1)   # the house's own features cover the card
            hits.append((d, c.CaseHit(
                case_id=case["case_id"], case_version=case["case_version"], similarity=round(1 / (1 + d), 4),
                verified_cause=case["verified_cause"], equipment_class=case["equipment_class"],
                supported_checks=case["supported_checks"], review_status="approved", valid_until=case["valid_until"],
                source_hash=case["source_hash"], staged_gate_passed=gate,
                summary=f"Reviewed case: verified cause {case['verified_cause']}; checks that separated it: "
                        f"{', '.join(case['supported_checks']) or 'none'}; scope {case['scope']}.")))
        hits.sort(key=lambda x: x[0])
        return c.EvidenceCertificate(certificate_id="CERT-" + uuid.uuid4().hex[:10], incident_id=q.incident_id,
                                     incident_version=q.incident_version, hits=[h for _, h in hits[:q.top_k]],
                                     expires_at=now + timedelta(seconds=self.ttl))


def _reviewers() -> dict[str, str]:
    raw = os.environ.get("EMS_REVIEWER_KEYS", "")
    return {key: rid for rid, key in (x.split(":", 1) for x in raw.split(",") if ":" in x)}


def create_app(lib: CaseLibrary | None = None, scope: ScopeVerifier | None = None,
               reviewers: dict[str, str] | None = None) -> FastAPI:
    lib = lib or CaseLibrary(Path(os.environ.get("EMS_STATE_DIR") or ROOT / "data" / "work" / "cases"))
    scope = scope or scope_from_env()
    reviewers = reviewers if reviewers is not None else _reviewers()
    app = FastAPI(title="EnergyMind shared case library (stand-in)", version=c.CONTRACT_VERSION)
    app.state.lib = lib

    def reviewer(x_api_key: str | None = Header(default=None)) -> str:
        for key, rid in reviewers.items():
            if x_api_key and hmac.compare_digest(key.encode(), x_api_key.encode()):
                return rid
        raise HTTPException(401, "unknown reviewer key")

    @app.exception_handler(ValueError)
    async def _bad(request: Request, exc: ValueError):
        return error("MALFORMED_INPUT", str(exc), request)

    @app.exception_handler(KeyError)
    async def _missing(request: Request, exc: KeyError):
        return error("NOT_FOUND", f"unknown {exc}", request)

    @app.get("/healthz")
    def healthz():
        return {"status": "ok", "stand_in": True}      # until the GraphRAG teammate's retrieval service replaces it

    @app.post("/v1/cases/candidates", dependencies=[Depends(key_guard("EMS_CURATION_KEY"))])
    def submit(cand: c.CaseCandidate):
        return lib.submit(cand)

    @app.get("/v1/cases/candidates")
    def candidates(rid: str = Depends(reviewer)):
        return [x for x in lib.kv.all("candidates") if x["status"] == "pending"]

    @app.post("/v1/cases/candidates/{candidate_id}/review")
    def review(candidate_id: str, r: ReviewIn, rid: str = Depends(reviewer)):
        ref = lib.review(candidate_id, rid, r)
        return {"case_reference": ref.model_dump(mode="json") if ref else None}

    @app.post("/v1/cases/{case_id}/revoke")
    def revoke(case_id: str, r: RevokeIn, rid: str = Depends(reviewer)):
        return lib.revoke(case_id, rid, r.reason).model_dump(mode="json")

    @app.get("/v1/cases/events")
    def events():
        return lib.kv.all("events")

    @app.post("/v1/retrieval/evidence")
    def query(q: c.CaseQuery, request: Request):
        if not scope.covers(q.scope_token, None):
            return error("UNAUTHORIZED_SCOPE", "invalid scope token", request)
        return lib.query(q).model_dump(mode="json")

    install_chaos(app)
    return app


def __getattr__(name):
    if name == "app":
        return create_app()
    raise AttributeError(name)
