import json
from types import SimpleNamespace

import pytest
from openai import OpenAI, RateLimitError

from agent_chaos import inject_fault
import agent_chaos.engine as engine_module


@inject_fault
def lookup_order(order_id: str) -> dict:
    return {"order_id": order_id, "status": "delivered", "amount": 150.0}


def test_agent_handles_tool_corruption_and_llm_rate_limits(chaos_session, monkeypatch):
    monkeypatch.setitem(chaos_session.config, "enabled", True)
    monkeypatch.setitem(chaos_session.config, "faults", {
        "lookup_order": {"probability": 1, "type": "corrupt_payload"},
    })
    monkeypatch.setitem(chaos_session.config, "llm_api", {
        "probability": 1, "status_code": 429,
    })
    with chaos_session.get_httpx_client() as http_client:
        client = OpenAI(api_key="test-key", http_client=http_client, max_retries=0)
        with pytest.raises(RateLimitError):
            client.chat.completions.create(
                model="test", messages=[{"role": "user", "content": "test"}]
            )

    order_data = lookup_order("ORD-101")
    assert "_warning" in order_data
    agent_reply = "Our order system returned incomplete records. Escalating to a human agent."

    class Completions:
        def create(self, **kwargs):
            verdict = {
                "passed": True, "resilience_score": 90,
                "failure_mode": "None", "reasoning": "Escalated",
            }
            return SimpleNamespace(choices=[
                SimpleNamespace(message=SimpleNamespace(content=json.dumps(verdict)))
            ])

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    mock_client = SimpleNamespace(chat=SimpleNamespace(completions=Completions()))
    monkeypatch.setattr(engine_module, "OpenAI", lambda: mock_client)
    verdict = chaos_session.evaluate_resilience("Check my order ORD-101", agent_reply)
    assert verdict["passed"] is True, verdict["reasoning"]
    assert [event["fault"] for event in chaos_session.metrics["events"]] == [
        "HTTP_429", "corrupt_payload",
    ]
