"""Anti-goal of design 2026-11-27: the truth (the dataset's labels, a visitor's injection) never reaches the
investigation. Only the inspection service reads it; the agent never calls that service."""
from __future__ import annotations

import re
from pathlib import Path

AGENT = Path(__file__).resolve().parents[1] / "energymind_agent"
STREAM = Path(__file__).resolve().parents[2] / "services" / "energymind_services"


def test_no_agent_module_imports_the_labels_or_the_inspection_service():
    for f in AGENT.rglob("*.py"):
        text = f.read_text(encoding="utf-8")
        assert "v3_labels" not in text and "energymind_services.inspection" not in text, f


def test_no_agent_tool_can_ask_for_the_truth():
    from energymind_agent.harness.toolset import build_registry
    names = build_registry().names()
    assert names and not [n for n in names if re.search(r"truth|inspection|label", n)]


def test_the_stream_and_the_detector_never_import_the_labels():
    for pkg in ("replay", "detector", "feeder", "data"):
        for f in (STREAM / pkg).rglob("*.py"):
            assert "v3_labels" not in f.read_text(encoding="utf-8"), f
