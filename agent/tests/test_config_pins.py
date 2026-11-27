"""The version pins are content hashes of two config files. Editing one byte of them (a comment included) changes the
pin, and a case paused for approval before the edit is then superseded on resume. The values below are the ones the
files had before the folder reorganisation (2efd2f9): a move must not change them. sypen 2026-11-20: agent.yaml
gained the `llm` block of the agent loop; 2026-11-22 deadline_s 600 for the free Groq tier (behaviour changes, new pins)."""
from energymind_agent.case.catalog import REASONING
from energymind_agent.infra.runtime_config import RuntimeConfig


def test_reasoning_version_is_the_pre_reorganisation_pin():
    # 2026-11-25: eliminations the v3 studies do not back moved to `except` (supports only, ADR-6)
    # 2026-11-27: model_leads (the model's suspect and the check that tests it, design 5.3)
    assert REASONING.version == "sha256:cfbe3d1aa0581b59b8e49f5e73e71767c5f8a817314490fe4e2645a02210d2f6"


def test_runtime_config_version_is_the_sypen_llm_pin():
    # 2026-11-27: llm.min_rest_s (a 429 rests a key at least 2 s), investigation.unfinished_nudges (design 5.3)
    assert RuntimeConfig.load().version == "sha256:52008461b0913261cf87990fabcaab5dbac7aa28c8d6b42ee03ddd95d468d0cb"
