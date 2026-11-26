"""Replay service: the ML team's detector (unchanged) scores a range of their data through our runtime and its verdicts
go to the agent event by event, exactly as their producer will. The platform's Live view starts, watches and stops it.

    EMS_ADMIN_KEY=... EMS_FEEDER_URL=... EMS_AGENT_URL=... EMS_DETECTOR_KEY=... \
        uvicorn energymind_services.replay.app:app --port 8106

One run at a time. A replay is labelled as such everywhere: there is no live meter feed in this project.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from typing import Callable

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from ..common import key_guard

log = logging.getLogger(__name__)
RECENT = 20                      # last event reports kept for the status page (display bound, not a decision value)


class StartIn(BaseModel):
    start: str | None = Field(default=None, alias="from")     # None: the dataset's declared live range
    end: str | None = Field(default=None, alias="to")
    nodes: list[str] | None = None
    limit: int | None = Field(default=None, ge=1)


def default_driver():
    """The real StreamDriver over HTTP ports (needs EMS_FEEDER_URL, EMS_ADMIN_KEY, EMS_AGENT_URL, EMS_DETECTOR_KEY)."""
    from datetime import timedelta

    from ..detector.runtime.__main__ import http_ports
    from ..detector.runtime.open import open_runtime, runtime_config
    from ..detector.runtime.stream import StreamDriver
    from ..settings import load_dataset_config
    rt, dcfg = runtime_config(), load_dataset_config()
    tz, step = dcfg["grid"]["timezone"], timedelta(minutes=int(dcfg["grid"]["step_minutes"]))
    plugin, source = open_runtime(rt, dcfg)
    return StreamDriver(plugin, source, http_ports(), rt["stream"], tz, step=step)


def declared_live_range() -> dict | None:
    """The range the platform streams live by default (dataset config `replay.live_range`, e.g. a v3 test block)."""
    from ..settings import load_dataset_config
    return (load_dataset_config().get("replay") or {}).get("live_range")


class Runner:
    def __init__(self, driver_factory: Callable, live_range: dict | None = None):
        self.factory, self.lock, self.live_range = driver_factory, threading.Lock(), live_range
        self.state: dict = {"state": "idle", "events_total": None, "events_done": 0, "recent": [], "error": None,
                            "started_at": None, "finished_at": None, "range": None}
        self._stop = threading.Event()

    def status(self) -> dict:
        with self.lock:
            return {**self.state, "recent": list(self.state["recent"]), "live_range": self.live_range}

    def start(self, body: StartIn) -> dict:
        if body.start is None or body.end is None:
            if not self.live_range:
                raise HTTPException(422, "give from and to: the dataset declares no replay.live_range")
            body = StartIn(**{"from": body.start or self.live_range["from"], "to": body.end or self.live_range["to"],
                              "nodes": body.nodes, "limit": body.limit})
        with self.lock:
            if self.state["state"] in ("starting", "running", "stopping"):
                raise HTTPException(409, "a replay is already running: stop it first")
            self._stop.clear()
            self.state = {"state": "starting", "events_total": None, "events_done": 0, "recent": [], "error": None,
                          "started_at": datetime.now(timezone.utc).isoformat(), "finished_at": None,
                          "range": {"from": body.start, "to": body.end, "nodes": body.nodes, "limit": body.limit}}
        threading.Thread(target=self._run, args=(body,), daemon=True, name="replay").start()
        return self.status()

    def stop(self) -> dict:
        with self.lock:
            if self.state["state"] in ("starting", "running"):
                self.state["state"] = "stopping"
                self._stop.set()
        return self.status()

    def _progress(self, p: dict) -> None:
        with self.lock:
            if p.get("phase") == "scored":
                self.state["events_total"] = p["events"]
                if self.state["state"] == "starting":
                    self.state["state"] = "running"
            elif p.get("phase") == "event":
                self.state["events_done"] += 1
                self.state["recent"] = (self.state["recent"] + [p["report"]])[-RECENT:]

    def _run(self, body: StartIn) -> None:
        import pandas as pd
        try:
            driver = self.factory()
            driver.events_mode(pd.Timestamp(body.start) if body.start[:1].isdigit() else body.start,
                               pd.Timestamp(body.end) if body.end[:1].isdigit() else body.end, body.nodes,
                               limit=body.limit, should_stop=self._stop.is_set, on_progress=self._progress)
            final = "stopped" if self._stop.is_set() else "done"
            err = None
        except Exception as exc:  # noqa: BLE001 - shown on the status, never swallowed
            log.exception("replay failed")
            final, err = "failed", f"{type(exc).__name__}: {exc}"[:400]
        with self.lock:
            self.state.update(state=final, error=err, finished_at=datetime.now(timezone.utc).isoformat())


def create_app(driver_factory: Callable | None = None, live_range: dict | None = None) -> FastAPI:
    app = FastAPI(title="EnergyMind replay service (the ML team's detector output into the agent)")
    runner = Runner(driver_factory or default_driver,
                    live_range if live_range is not None or driver_factory else declared_live_range())
    admin = [Depends(key_guard("EMS_ADMIN_KEY"))]

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz():
        return {"ready": True, "replay": True, "state": runner.status()["state"]}

    @app.get("/v1/replay", dependencies=admin)
    def status():
        return runner.status()

    @app.post("/v1/replay/start", dependencies=admin, status_code=202)
    def start(body: StartIn):
        return runner.start(body)

    @app.post("/v1/replay/stop", dependencies=admin, status_code=202)
    def stop():
        return runner.stop()

    return app


def __getattr__(name):     # `uvicorn energymind_services.replay.app:app` builds the app lazily
    if name == "app":
        return create_app()
    raise AttributeError(name)
