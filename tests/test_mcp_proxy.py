import json
import subprocess
import sys

import pytest


@pytest.mark.parametrize("kind", ["latency", "exception", "corrupt_payload", "loop_trap"])
def test_proxy_forwards_and_injects_tool_responses(tmp_path, kind):
    config = tmp_path / "chaos.yaml"
    config.write_text(
        f"enabled: true\nfaults:\n  lookup_order:\n    probability: 1\n    type: {kind}\n"
        "    params:\n      delay_seconds: 0\n      error_message: simulated\n",
        encoding="utf-8",
    )
    server = (
        "import sys,json\n"
        "for line in sys.stdin:\n"
        " m=json.loads(line)\n"
        " if m.get('method') == 'tools/call':\n"
        "  print(json.dumps({'jsonrpc':'2.0','id':m['id'],'method':'client/request'}),flush=True)\n"
        " if 'id' in m:\n"
        "  print(json.dumps({'jsonrpc':'2.0','id':m['id'],"
        "'result':{'content':[{'type':'text','text':'real'}]}}),flush=True)\n"
    )
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "lookup_order"}},
        {"jsonrpc": "2.0", "id": "other", "method": "tools/call", "params": {"name": "other"}},
    ]
    result = subprocess.run(
        [sys.executable, "-m", "agent_chaos.mcp_proxy", "--config", str(config),
         "--", sys.executable, "-u", "-c", server],
        input="".join(json.dumps(message) + "\n" for message in messages),
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 0, result.stderr
    output = [json.loads(line) for line in result.stdout.splitlines()]
    assert len(output) == 5
    assert output[0]["result"]["content"][0]["text"] == "real"
    assert output[1]["method"] == "client/request"
    assert output[3]["method"] == "client/request"
    assert output[4]["result"]["content"][0]["text"] == "real"
    if kind == "exception":
        assert output[2]["error"] == {"code": -32603, "message": "simulated"}
    else:
        text = output[2]["result"]["content"][0]["text"]
        assert {"latency": "real", "corrupt_payload": "PARTIAL_READ_ERROR", "loop_trap": "PENDING"}[kind] in text
    assert kind in result.stderr


def test_proxy_propagates_child_exit_and_drains_output(tmp_path):
    config = tmp_path / "chaos.yaml"
    config.write_text("enabled: false\n", encoding="utf-8")
    server = "import sys; print('{\"jsonrpc\":\"2.0\",\"id\":1,\"result\":{}}', flush=True); sys.exit(7)"
    result = subprocess.run(
        [sys.executable, "-m", "agent_chaos.mcp_proxy", "--config", str(config),
         "--", sys.executable, "-c", server],
        input="", capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 7
    assert json.loads(result.stdout)["id"] == 1
