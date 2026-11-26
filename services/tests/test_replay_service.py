"""The replay service: the ML team's detector output streamed into the agent, started, watched and stopped over HTTP
(the platform's Live view drives it). One run at a time; a failure is shown, never swallowed."""
from __future__ import annotations

import threading
import time

import pytest
from fastapi.testclient import TestClient

from energymind_services.replay.app import create_app

KEY = {"X-API-Key": "admin-k"}


class FakeDriver:
    """events_mode(start, end, nodes, limit, should_stop, on_progress) like StreamDriver."""

    def __init__(self, events=3, fail=False, gate: threading.Event | None = None):
        self.events, self.fail, self.gate = events, fail, gate

    def events_mode(self, start, end, nodes=None, limit=None, skip=0, should_stop=None, on_progress=None):
        if on_progress:
            on_progress({"phase": "scored", "events": self.events})
        reports = []
        for k in range(self.events):
            if should_stop and should_stop():
                break
            if self.gate:
                self.gate.wait(2)
            if self.fail:
                raise RuntimeError("agent unreachable")
            reports.append({"event": k, "nodes": ["house_01"], "posted": 1, "errors": []})
            if on_progress:
                on_progress({"phase": "event", "report": reports[-1]})
        return reports


def client(monkeypatch, driver) -> TestClient:
    monkeypatch.setenv("EMS_ADMIN_KEY", "admin-k")
    return TestClient(create_app(driver_factory=lambda: driver))


def wait_state(c, *states, timeout=5.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = c.get("/v1/replay", headers=KEY).json()
        if s["state"] in states:
            return s
        time.sleep(0.02)
    raise AssertionError(f"state never reached {states}: {s}")


def test_a_replay_runs_to_the_end_and_reports_each_event(monkeypatch):
    c = client(monkeypatch, FakeDriver(events=3))
    r = c.post("/v1/replay/start", headers=KEY, json={"from": "2018-11-01T00:00", "to": "2018-11-02T00:00"})
    assert r.status_code == 202
    s = wait_state(c, "done")
    assert s["events_total"] == 3 and s["events_done"] == 3 and len(s["recent"]) == 3 and s["error"] is None


def test_a_second_start_is_refused_while_one_runs(monkeypatch):
    gate = threading.Event()
    c = client(monkeypatch, FakeDriver(events=2, gate=gate))
    assert c.post("/v1/replay/start", headers=KEY, json={"from": "a", "to": "b"}).status_code == 202
    assert c.post("/v1/replay/start", headers=KEY, json={"from": "a", "to": "b"}).status_code == 409
    gate.set()
    wait_state(c, "done")


def test_stop_ends_the_run_before_the_next_event(monkeypatch):
    gate = threading.Event()
    c = client(monkeypatch, FakeDriver(events=50, gate=gate))
    c.post("/v1/replay/start", headers=KEY, json={"from": "a", "to": "b"})
    wait_state(c, "running")
    assert c.post("/v1/replay/stop", headers=KEY).status_code == 202
    gate.set()
    s = wait_state(c, "stopped")
    assert s["events_done"] < 50


def test_a_failure_is_shown_with_its_reason(monkeypatch):
    c = client(monkeypatch, FakeDriver(events=1, fail=True))
    c.post("/v1/replay/start", headers=KEY, json={"from": "a", "to": "b"})
    s = wait_state(c, "failed")
    assert "agent unreachable" in s["error"]


def test_the_admin_key_is_required(monkeypatch):
    c = client(monkeypatch, FakeDriver())
    assert c.get("/v1/replay").status_code == 401
    assert c.post("/v1/replay/start", json={"from": "a", "to": "b"}, headers={"X-API-Key": "nope"}).status_code == 401


class RecordingDriver(FakeDriver):
    def events_mode(self, start, end, *a, **k):
        self.range = (str(start), str(end))
        return super().events_mode(start, end, *a, **k)


LIVE = {"from": "2018-02-12T00:00", "to": "2018-02-26T00:00"}


def test_an_empty_start_streams_the_declared_live_range(monkeypatch):
    d = RecordingDriver(events=1)
    monkeypatch.setenv("EMS_ADMIN_KEY", "admin-k")
    c = TestClient(create_app(driver_factory=lambda: d, live_range=LIVE))
    assert c.post("/v1/replay/start", json={}, headers=KEY).status_code == 202
    wait_state(c, "done")
    assert d.range == ("2018-02-12 00:00:00", "2018-02-26 00:00:00")


def test_replay_status_names_the_live_range(monkeypatch):
    monkeypatch.setenv("EMS_ADMIN_KEY", "admin-k")
    c = TestClient(create_app(driver_factory=lambda: FakeDriver(), live_range=LIVE))
    assert c.get("/v1/replay", headers=KEY).json()["live_range"] == LIVE
