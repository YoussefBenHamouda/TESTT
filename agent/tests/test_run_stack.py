"""scripts/run_stack.py: EM_WATCH_ENABLED=1 turns the agent's physics watch on for the stack (nothing is started here)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "run_stack.py"


@pytest.fixture()
def stack():
    spec = importlib.util.spec_from_file_location("run_stack_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _env(mod, tmp_path):
    secrets = {k: "s" for k in mod.KEYS}
    return mod.env_for(secrets, mod.ports(), tmp_path)["agent"]


def test_the_watch_stays_off_unless_asked(stack, tmp_path, monkeypatch):
    monkeypatch.delenv("EM_WATCH_ENABLED", raising=False)
    monkeypatch.delenv("EM_WATCH_NODES", raising=False)
    env = _env(stack, tmp_path)
    assert "EM_WATCH_ENABLED" not in env and "EM_WATCH_NODES" not in env


def test_the_watch_is_given_the_houses_of_the_dataset(stack, tmp_path, monkeypatch):
    monkeypatch.setenv("EM_WATCH_ENABLED", "1")
    monkeypatch.delenv("EM_WATCH_NODES", raising=False)
    monkeypatch.setattr(stack, "house_ids", lambda: ["house_01", "house_02"])
    env = _env(stack, tmp_path)
    assert env["EM_WATCH_ENABLED"] == "1" and env["EM_WATCH_NODES"] == "house_01,house_02"


def test_a_node_list_given_by_hand_wins(stack, tmp_path, monkeypatch):
    monkeypatch.setenv("EM_WATCH_ENABLED", "1")
    monkeypatch.setenv("EM_WATCH_NODES", "house_07")
    monkeypatch.setattr(stack, "house_ids", lambda: pytest.fail("the dataset must not be read"))
    assert _env(stack, tmp_path)["EM_WATCH_NODES"] == "house_07"


def test_the_house_ids_come_from_the_services_own_dataset_config(stack, tmp_path, monkeypatch):
    if not stack.SPY.exists():
        pytest.skip("the services are not installed")
    (tmp_path / "clean").mkdir()
    (tmp_path / "clean" / "house_inventory.csv").write_text("house_id,name\nhouse_01,a\nhouse_02,b\n", encoding="utf-8")
    monkeypatch.setenv("EMS_DATA_ROOT", str(tmp_path))
    monkeypatch.delenv("EM_STACK_DATASET_CONFIG", raising=False)
    assert stack.house_ids() == ["house_01", "house_02"]


# ---------------------------------------------------------------- the demo store (jury plan Task 7)
def _demo(tmp_path):
    demo = tmp_path / "demo"
    (demo / "agent").mkdir(parents=True)
    (demo / "agent" / "audit.jsonl").write_text("{}\n")
    (demo / "RECORDED").write_text("2026-11-26")
    return demo


def test_demo_store_fills_only_an_empty_state(stack, tmp_path):
    demo = _demo(tmp_path)
    assert stack.seed_demo_store(tmp_path / "state", demo) is True
    assert (tmp_path / "state" / "agent" / "audit.jsonl").exists()
    assert stack.seed_demo_store(tmp_path / "state", demo) is False                 # never over a store with a history


def test_a_state_with_its_own_history_is_never_replaced(stack, tmp_path):
    state = tmp_path / "state"
    (state / "agent").mkdir(parents=True)
    (state / "agent" / "audit.jsonl").write_text('{"type": "mine"}\n')
    assert stack.seed_demo_store(state, _demo(tmp_path)) is False
    assert "mine" in (state / "agent" / "audit.jsonl").read_text()


def test_without_any_groq_key_the_agent_runs_without_a_model(stack, tmp_path, monkeypatch):
    # up.ps1 offers "Enter to run without the model": the stack must then start, every case ending 'agent unavailable'
    monkeypatch.setattr(stack, "root_env", lambda: {})
    for k in ("GROQ_API_KEY", "GROQ_API_KEYS", "EM_LLM_REQUIRED"):
        monkeypatch.delenv(k, raising=False)
    assert _env(stack, tmp_path)["EM_LLM_REQUIRED"] == "false"


def test_with_a_groq_key_the_model_stays_required(stack, tmp_path, monkeypatch):
    monkeypatch.setattr(stack, "root_env", lambda: {"GROQ_API_KEYS": "gsk_a,gsk_b"})
    monkeypatch.delenv("EM_LLM_REQUIRED", raising=False)
    assert "EM_LLM_REQUIRED" not in _env(stack, tmp_path)


def test_the_stack_runs_the_simulated_inspector_with_its_own_key(stack, tmp_path):
    secrets = {k: f"s-{k}" for k in stack.KEYS}
    envs = stack.env_for(secrets, stack.ports(), tmp_path)
    assert "INSPECTOR_KEY" in stack.KEYS and stack.ports()["inspection"] == stack.ports()["graph"] + 1
    ins = envs["inspection"]
    assert ins["EMS_INSPECTOR_KEY"] == "s-INSPECTOR_KEY" and ins["EMS_AGENT_URL"].endswith(":8000")
    assert ins["EMS_REPLAY_URL"].endswith(str(stack.ports()["replay"]))
    assert envs["agent"]["EM_INSPECTOR_API_KEY"] == "s-INSPECTOR_KEY"
    assert envs["agent"]["EM_INSPECTION_URL"].endswith(str(stack.ports()["inspection"]))
    assert "INSPECTOR_KEY" not in str({k: v for k, v in envs["replay"].items() if "INSPECTOR" in k})


def test_a_v4_stack_reads_the_v4_calibration_and_detector_audit(stack, tmp_path, monkeypatch):
    monkeypatch.setenv("EM_STACK_DATASET_CONFIG", "configs/dataset_v4.yaml")
    monkeypatch.delenv("EMS_DETECTOR_DIR", raising=False)
    env = _env(stack, tmp_path)
    assert Path(env["EM_CALIBRATION_DIR"]).name == "calibration-v4"
    assert Path(env["EM_DETECTOR_AUDIT"]).parent.name == "bundle_v4"
