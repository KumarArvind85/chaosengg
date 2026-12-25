import os
import subprocess
import sys

import pytest

import agent_chaos
import agent_chaos.engine as engine_module


@pytest.mark.parametrize("kind", ["latency", "exception", "corrupt_payload", "loop_trap"])
def test_faults_and_reporting(tmp_path, monkeypatch, capsys, kind):
    config = tmp_path / "chaos.yaml"
    config.write_text(
        f"enabled: true\nfaults:\n  lookup:\n    probability: 1\n    type: {kind}\n"
        "    params:\n      delay_seconds: 0\n      error_message: failed\n",
        encoding="utf-8",
    )
    engine = agent_chaos.ChaosEngine(str(config))
    monkeypatch.setattr(engine_module, "chaos", engine)
    calls = []

    @agent_chaos.inject_fault
    def lookup():
        calls.append(True)
        return {"amount": 10}

    if kind == "exception":
        with pytest.raises(RuntimeError, match="failed"):
            lookup()
    elif kind == "loop_trap":
        assert lookup()["status"] == "PENDING"
    elif kind == "corrupt_payload":
        assert lookup() == {"corrupt_amount": None, "_warning": "PARTIAL_READ_ERROR"}
    else:
        assert lookup() == {"amount": 10}
    assert calls == ([True] if kind in {"latency", "corrupt_payload"} else [])
    assert engine.metrics["total_calls"] == engine.metrics["faults_injected"] == 1
    assert engine.metrics["events"][0]["tool"] == "lookup"
    engine.print_report()
    assert "Total Faults Injected        : 1" in capsys.readouterr().out


def test_disabled_and_invalid_config(tmp_path, monkeypatch):
    config = tmp_path / "chaos.yaml"
    config.write_text("enabled: false\n", encoding="utf-8")
    engine = agent_chaos.ChaosEngine(str(config))
    monkeypatch.setattr(engine_module, "chaos", engine)
    assert agent_chaos.inject_fault(lambda: "ok")() == "ok"
    with pytest.raises(ValueError, match="Unknown fault type"):
        engine.apply_fault("tool", lambda: None, {"type": "unknown"})
    with pytest.raises(FileNotFoundError):
        agent_chaos.ChaosEngine(str(tmp_path / "missing.yaml"))
    config.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="configuration must be a mapping"):
        agent_chaos.ChaosEngine(str(config))


def test_demo_runs_with_windows_legacy_encoding():
    env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
    result = subprocess.run(
        [sys.executable, "demo_agent.py"],
        capture_output=True, text=True, encoding="cp1252", env=env, timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert "Total Tool Calls Intercepted : 1" in result.stdout
    assert "Total Faults Injected        : 1" in result.stdout
