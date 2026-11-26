"""The stream from the detector to the agent (spec 4.2). Scores a time range, groups non-normal windows into events,
maps data time onto live time through the feeder's replay mount, posts verdicts (oldest first) and the producer's
explanations, and waits for the agent's investigations.

Two modes. `events`: accelerated, one event at a time; each event is mounted so that its end is "now" and the run
waits for its investigations before the next. `realtime`: one mount, each window posted once it has ended on the live
clock. A verdict's content is the producer's: only start/end are shifted, a constant model_run_id is replaced (and
recorded in `window.runtime`), and the producer's own most faithful artifact may ride along as `attribution`.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable
from zoneinfo import ZoneInfo

import pandas as pd


@dataclass
class Event:
    nodes: list[str]
    verdicts: list[dict]
    start: datetime
    end: datetime
    injected: str | None = None        # the injection id when a visitor's fault caused it ("Try it")

    def summary(self) -> dict:
        return {"nodes": self.nodes, "labels": sorted({v["label"] for v in self.verdicts}),
                "types": sorted({t for v in self.verdicts for t in ((v.get("window") or {}).get("detector") or {})
                                 .get("types", [])}),
                "data_start": self.start.isoformat(), "data_end": self.end.isoformat(), "injected": self.injected}


@dataclass
class Ports:
    mount: Callable[[dict], dict]
    post_verdict: Callable[[dict], dict | None]
    post_artifact: Callable[[dict], dict | None]
    investigation: Callable[[str], dict]
    now: Callable[[], datetime]
    sleep: Callable[[float], None]


def _t(s: str) -> datetime:
    return datetime.fromisoformat(s)


def group_events(verdicts: list[dict], step: timedelta, max_gap_steps: int, margin: timedelta) -> list[Event]:
    """Non-normal windows only. A node's windows separated by at most `max_gap_steps` normal steps form an episode;
    episodes of any nodes whose spans come within `margin` of each other form one event (one feeder incident)."""
    alarms = sorted((v for v in verdicts if v["label"] != "normal"), key=lambda v: (v["node_id"], _t(v["start"])))
    episodes: list[list[dict]] = []
    for v in alarms:
        last = episodes[-1][-1] if episodes else None
        if last is not None and last["node_id"] == v["node_id"] and \
                _t(v["start"]) <= _t(last["end"]) + max_gap_steps * step:
            episodes[-1].append(v)
        else:
            episodes.append([v])
    episodes.sort(key=lambda e: _t(e[0]["start"]))
    events: list[Event] = []
    for ep in episodes:
        a, b = _t(ep[0]["start"]), _t(ep[-1]["end"])
        if events and a <= events[-1].end + margin:
            ev = events[-1]
            ev.verdicts += ep
            ev.end = max(ev.end, b)
            ev.nodes = sorted({*ev.nodes, ep[0]["node_id"]})
        else:
            events.append(Event([ep[0]["node_id"]], list(ep), a, b))
    for ev in events:
        ev.verdicts.sort(key=lambda v: (_t(v["start"]), v["node_id"]))
    return events


@dataclass
class RunIdentity:
    """A producer that writes the same model_run_id on every verdict cannot tell its runs apart, and the agent matches
    late explanations on it: replace the declared constant by a run id minted for this run, and say so."""
    constant: str | None
    token: str
    model_version: str | None = None     # the run's, from its verdicts: artifacts carry none, and must match them

    def apply(self, item: dict) -> dict:
        if not self.constant or item.get("model_run_id") != self.constant:
            return item
        out = {**item, "model_run_id": f"{self.model_version or item.get('model_version') or 'detector'}-{self.token}"}
        if "probs" in item:                          # a verdict (not an artifact): the substitution stays visible
            out["window"] = {**(item.get("window") or {}),
                             "runtime": {"minted_model_run_id": True, "producer_model_run_id": self.constant,
                                         "run": self.token}}
        return out


def _shift(v: dict, offset: timedelta) -> dict:
    return {**v, "start": (_t(v["start"]) + offset).isoformat(), "end": (_t(v["end"]) + offset).isoformat()}


def _err(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"[:300]


class StreamDriver:
    def __init__(self, plugin, source, ports: Ports, settings: dict, tz: str, *, step: timedelta):
        self.plugin, self.source, self.ports, self.s, self.tz, self.step = plugin, source, ports, settings, tz, step
        self._rows: dict[tuple[str, str], pd.Series] = {}       # (node, verdict start) -> the row it scored
        self.model_version: str | None = None

    # ------------------------------------------------------------------ scoring
    def score_range(self, start, end, nodes=None) -> list[dict]:
        out = []
        edges = list(pd.date_range(pd.Timestamp(start), pd.Timestamp(end), freq=self.s["chunk"]))
        if not edges or edges[-1] < pd.Timestamp(end):
            edges.append(pd.Timestamp(end))
        for a, b in zip(edges[:-1], edges[1:]):
            rows = self.source.rows(a, b, nodes=nodes)
            for (_, r), v in zip(rows.iterrows(), self.plugin.score(rows)):
                if v["label"] != "normal":
                    self._rows[(v["node_id"], v["start"])] = r
                self.model_version = self.model_version or v.get("model_version")
                out.append(v)
        return out

    def _identity(self, *parts) -> RunIdentity:
        token = hashlib.sha256("|".join(map(str, [*parts, self.ports.now().isoformat()])).encode()).hexdigest()[:10]
        return RunIdentity(self.plugin.constant_run_id, token)

    def _explain(self, newest: list[dict], ident: RunIdentity) -> dict[str, list[dict]]:
        """{node: [artifacts]} for the newest window of each node (explanations never delay a verdict for long: one
        window per node and event)."""
        methods = list((self.s.get("explain") or {}).get("methods") or [])
        out: dict[str, list[dict]] = {}
        for v in newest:
            row = self._rows.get((v["node_id"], v["start"]))
            if row is None or not methods:
                continue
            out[v["node_id"]] = [ident.apply(a) for a in self.plugin.explain(row.to_frame().T, methods)]
        return out

    # ------------------------------------------------------------------ posting
    def _post(self, report: dict, verdicts: list[dict], offset: timedelta, ident: RunIdentity,
              artifacts: dict[str, list[dict]]) -> list[str]:
        newest = {}
        for v in verdicts:
            newest[v["node_id"]] = v["start"]
        ids = []
        for v in verdicts:
            body = ident.apply(_shift(v, offset))
            rated = [a for a in artifacts.get(v["node_id"], []) if a.get("fidelity") is not None]
            if rated and newest[v["node_id"]] == v["start"]:
                body["attribution"] = max(rated, key=lambda a: a["fidelity"])
            try:
                ans = self.ports.post_verdict({"verdict": body, "source_tz": self.tz}) or {}
            except Exception as exc:  # noqa: BLE001 - a refused verdict or a dead agent is reported, the run goes on
                report["errors"].append(f"verdict {v['node_id']} {v['start']}: {_err(exc)}")
                continue
            report["posted"] += 1
            report.setdefault("verdicts", []).append({"node": v["node_id"], "label": v["label"],
                                                      "confidence": v["confidence"], "data_start": v["start"],
                                                      "data_end": v["end"], "investigation_id": ans.get("investigation_id"),
                                                      "absorbed": bool(ans.get("absorbed"))})
            if ans.get("investigation_id"):
                ids.append(ans["investigation_id"])
                report["investigations"][ans["investigation_id"]] = ans.get("incident_id")
        for arts in artifacts.values():
            for a in arts:
                try:
                    self.ports.post_artifact(a)
                    report["artifacts"] += 1
                except Exception as exc:  # noqa: BLE001
                    report["errors"].append(f"artifact {a.get('artifact_id')}: {_err(exc)}")
        return list(dict.fromkeys(ids))

    def _wait(self, report: dict, ids: list[str], idle=None) -> bool:
        """True when every investigation settled (or none was started). `idle()` runs between polls (queue mode scores
        ahead there) and returns False when it has nothing left to do."""
        w = self.s["wait"]
        settled = set(w["settled"])
        deadline = self.ports.now() + timedelta(seconds=float(w["wait_s"]))
        states: dict[str, str] = {}
        while ids:
            for i in ids:
                try:
                    states[i] = self.ports.investigation(i).get("state", "unknown")
                except Exception as exc:  # noqa: BLE001
                    states[i] = f"unreadable ({type(exc).__name__})"
            if all(s in settled for s in states.values()):
                break
            if self.ports.now() >= deadline:
                report["errors"].append(f"gave up waiting after {w['wait_s']} s: "
                                        + ", ".join(f"{i}={s}" for i, s in states.items() if s not in settled))
                break
            if not (idle and idle()):
                self.ports.sleep(float(w["poll_s"]))
        report["states"] = states
        return all(s in settled for s in states.values())

    # ------------------------------------------------------------------ modes
    def events_mode(self, start, end, nodes=None, limit=None, skip=0, should_stop=None, on_progress=None) -> list[dict]:
        """`should_stop()`: checked before each event (the replay service's stop button). `on_progress(dict)`: told
        when scoring is done ({"phase": "scored", "events": n}) and after each event ({"phase": "event", "report"})."""
        ident = self._identity("events", start, end, nodes)
        events = group_events(self.score_range(start, end, nodes), self.step, int(self.s["max_gap_steps"]),
                              timedelta(minutes=float(self.s["event_margin_minutes"])))
        ident.model_version = self.model_version
        chosen = events[skip:None if limit is None else skip + limit]
        keep = int(self.s["windows_posted_per_node"])
        reports = []
        if on_progress:
            on_progress({"phase": "scored", "events": len(chosen)})
        for k, ev in enumerate(chosen, start=skip):
            if should_stop and should_stop():
                break
            report, settled = self._run_event(k, ev, ident, keep)
            reports.append(report)
            if on_progress:
                on_progress({"phase": "event", "report": report})
            if settled is None:
                continue
            if not settled:
                # the next mount would move the feeder's clock under investigations that still read it
                report["errors"].append("stopped: investigations of this event have not settled, so the next event "
                                        "is not mounted (rerun with --skip to continue)")
                break
        return reports

    def _run_event(self, k: int, ev: Event, ident: RunIdentity, keep: int, idle=None,
                   on_posted=None) -> tuple[dict, bool | None]:
        """Mount the event so that its end is "now", post its newest windows and explanations, wait for its
        investigations. (report, settled); settled None = the mount failed and nothing was posted."""
        report = {"event": k, "nodes": ev.nodes, "data_start": ev.start.isoformat(), "data_end": ev.end.isoformat(),
                  "windows": len(ev.verdicts), "posted": 0, "artifacts": 0, "investigations": {}, "errors": [],
                  "injected": ev.injected}
        live = self.ports.now()
        offset = live - ev.end
        try:
            self.ports.mount({"set_dir": None, "mount_id": f"run-{ident.token}-{k}", "data_t0": ev.end.isoformat(),
                              "live_t0": live.isoformat()})
        except Exception as exc:  # noqa: BLE001 - without the mount the agent would read the wrong hours: skip it
            report["errors"].append(f"mount: {_err(exc)}")
            return report, None
        per_node: dict[str, list[dict]] = {}
        for v in ev.verdicts:
            per_node.setdefault(v["node_id"], []).append(v)
        posted = sorted((v for vs in per_node.values() for v in vs[-keep:]), key=lambda v: (_t(v["start"]), v["node_id"]))
        report["posted_windows"] = len(posted)
        artifacts = self._explain([vs[-1] for vs in per_node.values()], ident)
        ids = self._post(report, posted, offset, ident, artifacts)
        if on_posted:
            on_posted(report)
        settled = self._wait(report, ids, idle=idle)
        report["seconds"] = round((self.ports.now() - live).total_seconds(), 1)
        return report, settled

    def queue_mode(self, start, end, nodes=None, should_stop=None, on_progress=None, take_injection=None) -> list[dict]:
        """The platform's live stream. Scoring runs ahead one chunk at a time (between polls of the running
        investigation), every detected event joins a visible queue, and the agent gets them ONE AT A TIME (one model
        budget, one feeder clock: each event is mounted at "now" when its investigation starts). `take_injection()`
        returns None or a job `job(driver) -> Event | None` (a visitor's fault, built in this thread): it runs before
        the next queued event. `on_progress` gets {"phase": "queue", "queue", "current", "position"} on every change."""
        ident = self._identity("queue", start, end, nodes)
        keep = int(self.s["windows_posted_per_node"])
        gap, margin = int(self.s["max_gap_steps"]), timedelta(minutes=float(self.s["event_margin_minutes"]))
        edges = list(pd.date_range(pd.Timestamp(start), pd.Timestamp(end), freq=self.s["chunk"]))
        if not edges or edges[-1] < pd.Timestamp(end):
            edges.append(pd.Timestamp(end))
        chunks = list(zip(edges[:-1], edges[1:]))
        queue: list[Event] = []
        state: dict = {"current": None, "position": None}

        def publish():
            if on_progress:
                on_progress({"phase": "queue", "queue": [e.summary() for e in queue],
                             "current": state["current"].summary() if state["current"] else None,
                             "position": state["position"]})

        def score_next() -> bool:
            """Score one more chunk into the queue; False when nothing is left to score."""
            if not chunks:
                return False
            a, b = chunks.pop(0)
            queue.extend(group_events(self.score_range(a, b, nodes), self.step, gap, margin))
            ident.model_version = ident.model_version or self.model_version
            publish()
            return True

        reports, k = [], 0
        while not (should_stop and should_stop()):
            job = take_injection() if take_injection else None
            ev = job(self) if job else None
            if ev is None:
                while not queue and score_next():
                    pass
                if not queue:
                    break
                ev = queue.pop(0)
            state["current"], state["position"] = ev, ev.end.isoformat()
            publish()
            report, settled = self._run_event(k, ev, ident, keep, idle=score_next,
                                              on_posted=(lambda r: on_progress({"phase": "posted", "report": r}))
                                              if on_progress else None)
            reports.append(report)
            k += 1
            if on_progress:
                on_progress({"phase": "event", "report": report})
            if settled is False:
                report["errors"].append("stopped: investigations of this event have not settled")
                break
        state["current"] = None
        publish()
        return reports

    def realtime_mode(self, start, end, nodes=None, max_steps=None) -> list[dict]:
        ident = self._identity("realtime", start, end, nodes)
        tz = ZoneInfo(self.tz)
        a = pd.Timestamp(start)
        a = a.tz_localize(tz) if a.tz is None else a
        live0 = self.ports.now()
        offset = live0 - a.to_pydatetime()
        self.ports.mount({"set_dir": None, "mount_id": f"run-{ident.token}", "data_t0": a.isoformat(),
                          "live_t0": live0.isoformat()})
        reports = []
        steps = pd.date_range(pd.Timestamp(start), pd.Timestamp(end), freq=self.step, inclusive="left")
        for n, t in enumerate(steps):
            if max_steps is not None and n >= max_steps:
                break
            due = (t + self.step).tz_localize(tz).to_pydatetime() + offset if t.tz is None else \
                (t + self.step).to_pydatetime() + offset
            while (left := (due - self.ports.now()).total_seconds()) > 0:
                self.ports.sleep(left)
            alarms = [v for v in self.score_range(t, t + self.step, nodes) if v["label"] != "normal"]
            ident.model_version = ident.model_version or self.model_version
            if not alarms:
                continue
            report = {"step": t.isoformat(), "nodes": sorted({v["node_id"] for v in alarms}), "posted": 0,
                      "artifacts": 0, "investigations": {}, "errors": []}
            reports.append(report)
            self._post(report, alarms, offset, ident, self._explain(alarms, ident))
        return reports


__all__ = ["Event", "Ports", "RunIdentity", "StreamDriver", "group_events"]
