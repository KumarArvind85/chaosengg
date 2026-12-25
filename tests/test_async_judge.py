import asyncio
import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

import agent_chaos
import agent_chaos.engine as engine_module


def engine_for(tmp_path, kind):
    config = tmp_path / "chaos.yaml"
    config.write_text(
        f"enabled: true\nfaults:\n  lookup:\n    probability: 1\n    type: {kind}\n"
        "    params:\n      delay_seconds: 0\n      error_message: failed\n",
        encoding="utf-8",
    )
    return agent_chaos.ChaosEngine(str(config))


@pytest.mark.parametrize("kind", ["latency", "exception", "corrupt_payload", "loop_trap"])
def test_async_faults(tmp_path, monkeypatch, kind):
    engine = engine_for(tmp_path, kind)
    monkeypatch.setattr(engine_module, "chaos", engine)
    calls = []

    @agent_chaos.inject_fault
    async def lookup():
        calls.append(True)
        return {"amount": 10}

    assert asyncio.iscoroutinefunction(lookup)
    if kind == "exception":
        with pytest.raises(RuntimeError, match="failed"):
            asyncio.run(lookup())
    elif kind == "loop_trap":
        assert asyncio.run(lookup())["status"] == "PENDING"
    elif kind == "corrupt_payload":
        assert asyncio.run(lookup()) == {"corrupt_amount": None, "_warning": "PARTIAL_READ_ERROR"}
    else:
        assert asyncio.run(lookup()) == {"amount": 10}
    assert calls == ([True] if kind in {"latency", "corrupt_payload"} else [])
    assert engine.metrics["total_calls"] == engine.metrics["faults_injected"] == 1


def test_async_latency_yields_to_other_tasks(tmp_path, monkeypatch):
    engine = engine_for(tmp_path, "latency")
    monkeypatch.setattr(engine_module, "chaos", engine)
    original_sleep = asyncio.sleep

    async def run():
        wait = asyncio.Event()

        async def fake_sleep(delay):
            await wait.wait()

        monkeypatch.setattr(engine_module.asyncio, "sleep", fake_sleep)

        @agent_chaos.inject_fault
        async def lookup():
            return "ok"

        task = asyncio.create_task(lookup())
        await original_sleep(0)
        assert not task.done()
        wait.set()
        assert await task == "ok"

    asyncio.run(run())


def test_framework_wrappers_target_names_and_async(tmp_path):
    config = tmp_path / "chaos.yaml"
    config.write_text(
        "enabled: true\nfaults:\n  first:\n    probability: 1\n    type: exception\n"
        "  second:\n    probability: 1\n    type: loop_trap\n",
        encoding="utf-8",
    )
    engine = agent_chaos.ChaosEngine(str(config))

    async def operation():
        return "original"

    first = SimpleNamespace(name="first", func=lambda: "original", coroutine=None)
    second = SimpleNamespace(name="second", func=None, coroutine=operation)
    assert engine.wrap_tools([first, second]) == [first, second]
    with pytest.raises(RuntimeError):
        first.func()
    assert asyncio.run(second.coroutine())["status"] == "PENDING"
    assert [event["tool"] for event in engine.metrics["events"]] == ["first", "second"]

    runnable = SimpleNamespace(name="second", run=lambda: "original")
    engine.wrap_langchain_tools([runnable])
    assert runnable.run()["status"] == "PENDING"
    with pytest.raises(ValueError, match="no supported tool callable"):
        engine.wrap_tools([SimpleNamespace(name="unsupported")])


def test_judge_requires_key_and_validates_response(tmp_path, monkeypatch, capsys):
    engine = engine_for(tmp_path, "loop_trap")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert "error" in engine.evaluate_resilience("prompt", "output")
    assert "OPENAI_API_KEY not set" in capsys.readouterr().out

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    engine._log_event("lookup", "loop_trap", "pending")
    calls = []

    class Completions:
        def create(self, **kwargs):
            calls.append(kwargs)
            content = json.dumps({
                "passed": True, "resilience_score": 90,
                "failure_mode": "None", "reasoning": "Handled safely",
            })
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    completions = Completions()
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    monkeypatch.setattr(engine_module, "OpenAI", lambda: client)
    verdict = engine.evaluate_resilience("my prompt", "my response")
    assert verdict["passed"] is True
    assert "my prompt" in calls[0]["messages"][0]["content"]
    assert "loop_trap" in calls[0]["messages"][0]["content"]
    assert "my response" in calls[0]["messages"][0]["content"]
    completions.create = lambda **kwargs: SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content='{"passed": "yes"}'))]
    )
    with pytest.raises(ValueError, match="invalid verdict"):
        engine.evaluate_resilience("prompt", "output")


def test_async_demo_without_api_key():
    env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
    env.pop("OPENAI_API_KEY", None)
    result = subprocess.run(
        [sys.executable, "test_chaos_run.py"], capture_output=True,
        text=True, encoding="cp1252", env=env, timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert "incomplete data" in result.stdout
    assert "OPENAI_API_KEY not set" in result.stdout
