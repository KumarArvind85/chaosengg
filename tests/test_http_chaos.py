import asyncio

import httpx
import pytest
from openai import APITimeoutError, OpenAI, RateLimitError

from agent_chaos import ChaosEngine
from agent_chaos.http_chaos import ChaosAsyncTransport, ChaosSyncTransport


def make_engine(tmp_path, *, probability=1, status=429, kind="status", enabled=True):
    config = tmp_path / "chaos.yaml"
    config.write_text(
        f"enabled: {'true' if enabled else 'false'}\nllm_api:\n"
        f"  probability: {probability}\n  status_code: {status}\n  type: {kind}\n",
        encoding="utf-8",
    )
    return ChaosEngine(str(config))


@pytest.mark.parametrize("status", [429, 502])
def test_sync_and_async_http_status(tmp_path, status):
    engine = make_engine(tmp_path, status=status)
    with httpx.Client(transport=ChaosSyncTransport(httpx.MockTransport(
        lambda request: httpx.Response(200)), engine)) as client:
        response = client.get("https://example.test")
        assert response.status_code == status
        assert response.json()["error"]["type"] == "chaos_fault"

    async def run():
        transport = ChaosAsyncTransport(httpx.MockTransport(
            lambda request: httpx.Response(200)), engine)
        async with httpx.AsyncClient(transport=transport) as client:
            response = await client.get("https://example.test")
            assert response.status_code == status

    asyncio.run(run())
    assert [event["fault"] for event in engine.metrics["events"]] == [f"HTTP_{status}"] * 2


def test_timeout_and_passthrough(tmp_path):
    engine = make_engine(tmp_path, kind="timeout")
    with httpx.Client(transport=ChaosSyncTransport(httpx.MockTransport(
        lambda request: httpx.Response(200)), engine)) as client:
        with pytest.raises(httpx.ReadTimeout):
            client.get("https://example.test")

    async def run():
        transport = ChaosAsyncTransport(httpx.MockTransport(
            lambda request: httpx.Response(200)), engine)
        async with httpx.AsyncClient(transport=transport) as client:
            with pytest.raises(httpx.ReadTimeout):
                await client.get("https://example.test")

    asyncio.run(run())
    engine = make_engine(tmp_path, enabled=False)
    with httpx.Client(transport=ChaosSyncTransport(httpx.MockTransport(
        lambda request: httpx.Response(200)), engine)) as client:
        assert client.get("https://example.test").status_code == 200
    assert engine.metrics["faults_injected"] == 0


@pytest.mark.parametrize("kind", ["status", "timeout"])
def test_openai_sdk_receives_injected_fault_without_network(tmp_path, kind):
    engine = make_engine(tmp_path, kind=kind)
    transport = ChaosSyncTransport(httpx.MockTransport(lambda request: httpx.Response(200)), engine)
    with httpx.Client(transport=transport) as client:
        sdk = OpenAI(api_key="test-key", http_client=client, max_retries=0)
        with pytest.raises(RateLimitError if kind == "status" else APITimeoutError):
            sdk.chat.completions.create(model="test", messages=[{"role": "user", "content": "test"}])
    assert engine.metrics["faults_injected"] == 1


def test_invalid_http_config_is_reported(tmp_path):
    engine = make_engine(tmp_path, probability=2)
    with httpx.Client(transport=ChaosSyncTransport(httpx.MockTransport(
        lambda request: httpx.Response(200)), engine)) as client:
        with pytest.raises(ValueError, match="probability"):
            client.get("https://example.test")
