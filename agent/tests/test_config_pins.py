"""The version pins are content hashes of two config files. Editing one byte of them (a comment included) changes the
pin, and a case paused for approval before the edit is then superseded on resume. The values below are the ones the
files had before the folder reorganisation (2efd2f9): a move must not change them. sypen 2026-11-20: agent.yaml
gained the `llm` block of the agent loop (a behaviour change, so a new pin)."""
from energymind_agent.case.catalog import REASONING
from energymind_agent.infra.runtime_config import RuntimeConfig


def test_reasoning_version_is_the_pre_reorganisation_pin():
    assert REASONING.version == "sha256:31fd758bd97ecf723bdc5171bc7638fe5a75e6a88d7c50f370d5b853aee0883a"


def test_runtime_config_version_is_the_sypen_llm_pin():
    assert RuntimeConfig.load().version == "sha256:53b72c65c383b082b346228fd19e9d12bae5692e36b04781af63569c24645099"
