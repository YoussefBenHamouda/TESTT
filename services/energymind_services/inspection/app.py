"""The inspection service (design 2026-11-27, 5.5): the simulated inspector, and the only service that reads the truth.

An approved `request_inspection` opens a ticket at the agent. This service picks up open tickets, waits `delay_s`
(an inspector takes time), looks up what is really wrong with that house in that case's data window, and reports it
to the agent as a SIMULATED inspection. The truth is, in order: the visitor's injection (Try it), else the v3
dataset's fault label, else "nothing found". It also scores the agent's own closures after the fact, as aggregates
only (never a per-case answer).

Rule R10 (benchmark/v3_labels.py): the labels are read here and nowhere the agent or the stream can reach. The agent
never calls this service; it only receives reports on its inspector key.

    EMS_AGENT_URL=... EMS_INSPECTOR_KEY=... EMS_REPLAY_URL=... EMS_ADMIN_KEY=... \
        uvicorn energymind_services.inspection.app:app --port 8108
"""
from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Callable

import httpx
import pandas as pd
from fastapi import Depends, FastAPI

from energymind_contracts import kind_of

from ..common import key_guard
from ..detector.v3_verdict import TYPES
from ..settings import load_yaml

log = logging.getLogger("energymind.inspection")

# the dataset's fault names -> the agent's cause vocabulary: the same table that turns the teammate's labels into
# verdicts (detector/v3_verdict.py), first cause of each
FAULT_TO_CAUSE = {name: kind_of(hyps[0]) for name, (_, hyps, _) in TYPES.items()}


def _ts(x) -> pd.Timestamp:
    return pd.Timestamp(x)


class Inspector:
    def __init__(self, *, case_of: Callable[[str], dict | None], injections: Callable[[], list[dict]],
                 labels: Callable[[], list[dict]], open_tickets: Callable[[], list[dict]],
                 report: Callable[[str, dict], object], closed_by_agent: Callable[[], list[dict]],
                 fault_to_cause: dict[str, str] | None = None, delay_s: float = 90,
                 hard_negatives: Callable[[], list[dict]] | None = None,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.case_of, self.injections, self.labels = case_of, injections, labels
        self.open_tickets, self.report, self.closed_by_agent = open_tickets, report, closed_by_agent
        self.fault_to_cause = fault_to_cause or FAULT_TO_CAUSE
        self.delay_s, self.now = float(delay_s), now
        self.hard_negatives: Callable[[], list[dict]] = hard_negatives or (lambda: [])
        self.done: set[str] = set()

    def truth(self, incident_id: str, house: str) -> dict:
        case = self.case_of(incident_id)
        if not case:
            return {"finding": None, "source": "dataset", "detail": "nothing found"}
        if case.get("injected"):
            inj = next((r for r in self.injections() if r.get("injection_id") == case["injected"]), None)
            if inj and inj.get("house") == house:
                return {"finding": self.fault_to_cause.get(inj["fault"]), "source": "injection",
                        "detail": inj["fault"].replace("_", " ")}
        a, b = _ts(case["data_start"]), _ts(case["data_end"])
        hit = next((e for e in self.labels() if e["house_id"] == house and e["start"] < b and e["end"] >= a), None)
        if hit is None:
            # v4: a hard negative (a normal event made to look like a fault) is no fault, and the inspector says what
            hn = next((e for e in self.hard_negatives() if e["house_id"] == house and e["start"] < b and e["end"] >= a),
                      None)
            if hn is not None:
                what = str(hn["kind"]).removeprefix("hn_").replace("_", " ")
                return {"finding": None, "source": "dataset", "detail": f"no fault: {what} (normal behaviour)",
                        "no_fault": True}
            return {"finding": None, "source": "dataset", "detail": "nothing found"}
        return {"finding": self.fault_to_cause.get(hit["type"]), "source": "dataset",
                "detail": hit["type"].replace("_", " ")}

    def tick(self) -> int:
        """Report every open ticket older than the delay, once. Returns how many were reported."""
        n = 0
        for t in self.open_tickets():
            if t["ticket_id"] in self.done:
                continue
            age = (self.now() - datetime.fromisoformat(t["created_at"])).total_seconds()
            if age < self.delay_s:
                continue
            found = {k: v for k, v in self.truth(t["incident_id"], t["node_id"]).items() if k != "no_fault"}
            self.report(t["ticket_id"], {**found, "simulated": True})
            self.done.add(t["ticket_id"])
            n += 1
        return n

    def evaluation(self) -> dict:
        """The agent's own closures, checked after they closed against the truth: counts only."""
        out = {"closed_by_agent": 0, "correct": 0, "wrong": 0, "unknown": 0}
        for c in self.closed_by_agent():
            out["closed_by_agent"] += 1
            t = self.truth(c["incident_id"], c["node_id"])
            found = t["finding"]
            out["wrong" if t.get("no_fault") else "unknown" if found is None
                else "correct" if found == c["verified_cause"] else "wrong"] += 1
        return out


def _http_inspector(settings: dict) -> Inspector:
    agent, replay = os.environ["EMS_AGENT_URL"].rstrip("/"), os.environ["EMS_REPLAY_URL"].rstrip("/")
    ins_key, admin = {"X-API-Key": os.environ["EMS_INSPECTOR_KEY"]}, {"X-API-Key": os.environ["EMS_ADMIN_KEY"]}
    cache: dict = {}

    def get(url, headers, missing=None):
        r = httpx.get(url, headers=headers, timeout=10)
        if r.status_code == 404:
            return missing
        r.raise_for_status()
        return r.json()

    def labels():
        if "labels" not in cache:
            from ..benchmark.v3_labels import v3_events          # R10: the one service allowed to open them
            from ..settings import load_dataset_config
            cache["labels"] = v3_events(load_dataset_config(), None)     # the source the stack serves (v3 or v4)
        return cache["labels"]

    def hard_negatives():
        if "hard" not in cache:
            from ..benchmark.v3_labels import hard_negative_windows
            from ..settings import load_dataset_config
            cache["hard"] = hard_negative_windows(load_dataset_config(), None)
        return cache["hard"]

    return Inspector(hard_negatives=hard_negatives,
        case_of=lambda inc: get(f"{replay}/v1/replay/cases/{inc}", admin),
        injections=lambda: get(f"{replay}/v1/replay/injections", admin, []),
        labels=labels,
        open_tickets=lambda: get(f"{agent}/v1/inspections?status=open", ins_key, []),
        report=lambda tid, body: httpx.post(f"{agent}/v1/inspections/{tid}/report", json=body, headers=ins_key,
                                            timeout=10).raise_for_status(),
        closed_by_agent=lambda: get(f"{agent}/v1/inspections/closed-by-agent", ins_key, []),
        delay_s=float(settings.get("delay_s", 90)))


def inspection_settings() -> dict:
    try:
        return load_yaml("inspection.yaml") or {}
    except FileNotFoundError:
        return {}


def create_app(inspector: Inspector | None = None, settings: dict | None = None) -> FastAPI:
    settings = settings if settings is not None else inspection_settings()
    inspector = inspector or _http_inspector(settings)
    guard = [Depends(key_guard("EMS_INSPECTOR_KEY"))]

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async def loop():
            while True:
                await asyncio.sleep(float(settings.get("poll_s", 10)))
                try:
                    await asyncio.to_thread(inspector.tick)
                except Exception as exc:  # noqa: BLE001 - the agent or the stream may be restarting
                    log.warning("inspection round failed: %s", type(exc).__name__)
        task = asyncio.create_task(loop())
        try:
            yield
        finally:
            task.cancel()

    app = FastAPI(title="EnergyMind inspection service (simulated inspector)", lifespan=lifespan)

    @app.get("/healthz")
    def healthz():
        return {"status": "ok", "simulated": True}

    @app.get("/v1/evaluation", dependencies=guard)
    def evaluation():
        return inspector.evaluation()

    return app


def __getattr__(name):
    if name == "app":
        return create_app()
    raise AttributeError(name)
