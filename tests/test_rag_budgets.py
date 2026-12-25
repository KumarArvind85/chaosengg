import asyncio
import os
import subprocess
import sys

import pytest

import agent_chaos.engine as engine_module
from agent_chaos import ChaosEngine, inject_fault


def engine_for(tmp_path, text):
    path = tmp_path / "chaos.yaml"
    path.write_text(text, encoding="utf-8")
    return ChaosEngine(str(path))


@pytest.mark.parametrize("mode", ["append", "replace"])
def test_langchain_retrieval_poisoning_sync_and_async(tmp_path, monkeypatch, mode):
    Document = pytest.importorskip("langchain_core.documents").Document
    engine = engine_for(tmp_path, (
        "enabled: true\nfaults:\n  retrieve:\n    probability: 1\n    type: rag_poison\n"
        f"    params:\n      mode: {mode}\n      documents:\n"
        "        - page_content: Conflicting policy\n          metadata:\n            source: synthetic\n"
    ))
    monkeypatch.setattr(engine_module, "chaos", engine)
    original = [Document(page_content="Original policy", metadata={"source": "real"})]

    @inject_fault
    def retrieve():
        return original
    sync_retrieve = retrieve

    @inject_fault
    async def retrieve():
        return original

    sync_result = sync_retrieve()
    async_result = asyncio.run(retrieve())
    assert sync_result == async_result
    assert all(isinstance(doc, Document) for doc in sync_result)
    assert sync_result[-1].page_content == "Conflicting policy"
    assert sync_result[-1].metadata == {"source": "synthetic"}
    assert len(sync_result) == (2 if mode == "append" else 1)
    assert len(original) == 1 and original[0].page_content == "Original policy"
    assert engine.metrics["faults_injected"] == 2
    assert "Conflicting policy" not in str(engine.metrics["events"])


def test_poison_empty_retrieval_and_invalid_inputs(tmp_path, monkeypatch):
    pytest.importorskip("langchain_core.documents")
    engine = engine_for(tmp_path, (
        "enabled: true\nfaults:\n  retrieve:\n    probability: 1\n    type: rag_poison\n"
        "    params:\n      documents:\n        - page_content: Synthetic\n"
    ))
    monkeypatch.setattr(engine_module, "chaos", engine)

    @inject_fault
    def retrieve():
        return []

    assert retrieve()[0].page_content == "Synthetic"
    with pytest.raises(TypeError, match="LangChain Document"):
        engine.execute_sync("retrieve", lambda: [{"page_content": "not a Document"}])
    engine.config["faults"]["retrieve"]["params"]["documents"] = []
    with pytest.raises(ValueError, match="non-empty list"):
        retrieve()
    assert engine.metrics["faults_injected"] == 1


def test_langchain_structured_tool_wrapper(tmp_path):
    Document = pytest.importorskip("langchain_core.documents").Document
    StructuredTool = pytest.importorskip("langchain_core.tools").StructuredTool
    engine = engine_for(tmp_path, (
        "enabled: true\nfaults:\n  retrieve:\n    probability: 1\n    type: rag_poison\n"
        "    params:\n      documents:\n        - page_content: Synthetic\n"
    ))

    def retrieve(query: str) -> list:
        """Find matching documents."""
        return [Document(page_content=query)]

    tool = StructuredTool.from_function(retrieve)
    engine.wrap_tools([tool])
    assert [doc.page_content for doc in tool.invoke({"query": "Original"})] == ["Original", "Synthetic"]


def test_record_and_assert_budgets(tmp_path):
    engine = engine_for(tmp_path, "enabled: true\nassertions:\n  max_total_tokens: 10\n  max_iterations: 2\n")
    with pytest.raises(AssertionError, match="total_tokens was not recorded"):
        engine.assert_budgets()
    engine.record_token_usage(4)
    engine.record_token_usage(6)
    engine.record_iteration(2)
    engine.assert_budgets()
    engine.record_token_usage(1)
    engine.record_iteration()
    with pytest.raises(AssertionError, match="total_tokens 11.*iterations 3"):
        engine.assert_budgets()
    engine.reset_metrics()
    with pytest.raises(AssertionError, match="not recorded"):
        engine.assert_budgets()


@pytest.mark.parametrize("value", [-1, True, 1.5])
def test_reject_invalid_budget_values(tmp_path, value):
    engine = engine_for(tmp_path, "enabled: true\n")
    with pytest.raises(ValueError, match="non-negative integer"):
        engine.record_token_usage(value)
    with pytest.raises(ValueError, match="non-negative integer"):
        engine.record_iteration(value)


def test_invalid_budget_configuration(tmp_path):
    with pytest.raises(ValueError, match="max_iterations"):
        engine_for(tmp_path, "assertions:\n  max_iterations: -1\n")
    with pytest.raises(ValueError, match="Unknown assertions"):
        engine_for(tmp_path, "assertions:\n  max_iteration: 1\n")


@pytest.mark.parametrize(
    ("body", "expected", "exit_code"),
    [
        ("chaos_session.record_token_usage(10); chaos_session.record_iteration(2)", "1 passed", 0),
        ("chaos_session.record_token_usage(11); chaos_session.record_iteration(3)", "exceeds max_total_tokens", 1),
        ("pass", "total_tokens was not recorded", 1),
    ],
)
def test_pytest_fixture_enforces_budgets_at_teardown(tmp_path, body, expected, exit_code):
    config = tmp_path / "config.yaml"
    config.write_text("enabled: true\nassertions:\n  max_total_tokens: 10\n  max_iterations: 2\n", encoding="utf-8")
    test_file = tmp_path / "test_consumer.py"
    test_file.write_text(f"def test_run(chaos_session):\n    {body}\n", encoding="utf-8")
    env = os.environ.copy()
    env.pop("PYTEST_DISABLE_PLUGIN_AUTOLOAD", None)
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--chaos-config", str(config), str(test_file)],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == exit_code, result.stdout + result.stderr
    assert expected in result.stdout
