"""The version pins are content hashes of two config files. Editing one byte of them (a comment included) changes the
pin, and a case paused for approval before the edit is then superseded on resume. The values below are the ones the
files had before the folder reorganisation (2efd2f9): a move must not change them. sypen 2026-11-20: agent.yaml
gained the `llm` block of the agent loop; 2026-11-22 deadline_s 600 for the free Groq tier (behaviour changes, new pins)."""
from energymind_agent.case.catalog import REASONING
from energymind_agent.infra.runtime_config import RuntimeConfig


def test_reasoning_version_is_the_pre_reorganisation_pin():
    # 2026-11-25: eliminations the v3 studies do not back moved to `except` (supports only, ADR-6)
    assert REASONING.version == "sha256:006523b9014a4359e73d885f2902a39f16bf5463d4da4470c3dac4cfbdf25fdb"


def test_runtime_config_version_is_the_sypen_llm_pin():
    assert RuntimeConfig.load().version == "sha256:59ce46d16886766c2a3293edfb3e499f2e165ee0932b5095c5b32ab836e7a3c6"
