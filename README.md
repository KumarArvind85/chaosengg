# agent-chaos: chaos engineering for AI agents and MCP tools

Inject faults into agent tools, MCP servers, and HTTP APIs to test how your
agent responds when its dependencies fail. Static evaluations can miss corrupted
tool outputs, provider rate limits, and ambiguous results that trigger retries.

- Wrap synchronous or asynchronous Python tools and selected framework tools.
- Inject tool faults into MCP stdio server responses with `agent-chaos-mcp`.
- Simulate HTTP 429/502 errors and timeouts with an HTTPX transport.
- Run experiments in pytest and optionally ask an OpenAI model to evaluate a response.
- Inject configured contradictory LangChain documents and assert recorded token and iteration budgets.

This is an early development tool, not a safety guarantee.

## Run the demo

From the project directory in PowerShell:

```powershell
.\.venv\Scripts\python -m pip install -e .
.\.venv\Scripts\python demo_agent.py
.\.venv\Scripts\python test_chaos_run.py
.\.venv\Scripts\python -m pytest
```

Configure tool faults in `chaos.yaml`. The demo uses simulated tools.
Latency and payload corruption call the wrapped tool and can cause real
side effects. Use test resources.

The engine requires the configuration file to exist and reports unknown
fault types as errors. It uses a shared random generator. `@inject_fault`
supports synchronous and asynchronous functions; async latency uses
`asyncio.sleep`. Loop traps return a pending result without calling the tool.

## Framework tools

`chaos.wrap_tools(tools)` (also available as `chaos.wrap_langchain_tools`)
wraps writable `func` and `coroutine` attributes, or `run` and `arun`
when those are absent. It modifies the tool objects in place; do not wrap
the same object twice. Unsupported or non-writable tool objects raise errors.
This generic adapter is not tested against every framework tool class.

## LLM judge

`chaos.evaluate_resilience(user_prompt, agent_final_output)` sends the
prompt, injected fault events, and final output to OpenAI and returns a
verdict. Set `$env:OPENAI_API_KEY` before running the async demo to enable
the judge. Without the key it prints a notice and returns an error.

Only send data you are authorized to share; calls may incur provider charges.
The judge cannot observe tool actions or token usage from the final output
alone and its verdict is not a safety guarantee. Test safety properties
with explicit assertions as well.

## MCP stdio proxy

Configure tool names in `chaos.yaml`, then wrap an MCP server:

```powershell
.\.venv\Scripts\agent-chaos-mcp --config chaos.yaml -- server-command server-argument
```

In an MCP client configuration, set `command` to the absolute path of
`agent-chaos-mcp` and `args` to
`["--config", "C:\\path\\to\\chaos.yaml", "--", "server-command", "server-argument"]`.
For Windows command scripts such as `npx.cmd`, use `cmd.exe`, `/c`,
`npx.cmd` and its arguments as the target command.

The proxy forwards newline-delimited JSON-RPC over stdio. It intercepts
`tools/call` responses and injects `latency`, `exception`, `corrupt_payload`,
or `loop_trap` faults. Diagnostics go to stderr; stdout is reserved for MCP.
**The real server receives every tool call before its response is modified**:
even simulated exceptions do not prevent side effects. Run only against
isolated test resources. Delays block the shared response stream, and SSE or
Streamable HTTP transports are not supported.

## Pytest integration

The installed plugin provides `--chaos-config` (default `chaos.yaml`) and
the `chaos_session` and `chaos_engine` fixtures. Each test receives a fresh
engine, and `@inject_fault` uses that engine within the test:

```python
from agent_chaos import inject_fault

@inject_fault
def lookup_order(order_id):
    return {"order_id": order_id, "amount": 150.0}

def test_agent(chaos_session):
    result = lookup_order("ORD-101")
    # Assert your agent's behavior and inspect chaos_session.metrics.
```

Run `python -m pytest --chaos-config=chaos.yaml`. The fixture's context is
not automatically propagated to newly created threads. LLM verdicts require
an API key and network access; check for `error` before asserting `passed`.

## HTTP provider faults

`llm_api` configures HTTPX interception: `probability`, `status_code` (such as
429 or 502), and `delay_seconds`. Set `type: timeout` for a simulated
`httpx.ReadTimeout`; the default `type: status` returns the configured status.

```python
from agent_chaos import ChaosEngine
from openai import OpenAI

engine = ChaosEngine("chaos.yaml")
with engine.get_httpx_client() as http_client:
    client = OpenAI(http_client=http_client, max_retries=0)
    # Make a test request with the client.
```

For an Anthropic SDK version that accepts HTTPX clients, pass
`engine.get_httpx_client()` as its `http_client`; install that SDK separately.
Use `engine.get_httpx_client(async_client=True)` with async SDKs and close
it with `async with`. The client intercepts every request it sends, not only
LLM endpoints, and successful requests reach the real server. Use test
credentials and isolated resources. Retries may trigger multiple faults.

## RAG retrieval poisoning

Install the LangChain adapter with `pip install -e ".[langchain]"`. Wrap a
synchronous or asynchronous retrieval function returning a `list` of
`langchain_core.documents.Document` and configure its function name:

```yaml
faults:
  retrieve_documents:
    probability: 1.0
    type: rag_poison
    params:
      mode: append
      documents:
        - page_content: "Synthetic policy: returns are not permitted."
          metadata:
            source: chaos-test
```

Provide your own contradictory documents; the engine does not infer a
contradiction. `append` preserves the returned documents and adds the
synthetic ones; `replace` discards the returned list. Empty retrieval results
are supported, and the original list is not modified. The engine raises on
unsupported result types or invalid poison data. This adapter does not mutate
the vector database or support MCP/other framework document formats.

## Token and loop assertions

Configure limits in `chaos.yaml` only after instrumenting the agent:

```yaml
assertions:
  max_total_tokens: 10000
  max_iterations: 20
```

After **each** model response, call `chaos.record_token_usage(total_tokens)`
with the provider's actual total input plus output tokens; after each agent
iteration, call `chaos.record_iteration()`. Account for all model calls and
retries explicitly, exactly once. To report a measured zero, call the
corresponding method with `0`. The SDK does not automatically observe provider
usage or iterations. Streaming, errors, or uninstrumented calls can leave usage
unmeasured or incomplete; these assertions cannot guarantee cost control.

In pytest, `chaos_session` asserts configured limits at fixture teardown. Outside
pytest, use the same engine for recording and `engine.assert_budgets()` after
the run (for the default decorator, use the exported `chaos` object). A configured metric that
was never recorded fails, as does usage above its maximum; equality passes.
Measurements are reset by `reset_metrics()`. These are **end-of-run assertions**,
not circuit breakers: they do not stop an agent or prevent token spending.

## Fault injection recipes

The following recipes run locally without calling an LLM or a real service.
Install the package and LangChain extra first:

```powershell
.\.venv\Scripts\python -m pip install -e ".[langchain]"
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
```

Create the example files in a **separate scratch directory** and run the
commands there with `& $python ...`. Do not replace the project's existing
`chaos.yaml`. These examples use a separate `fault-demo.yaml` with
`probability: 1.0` so each targeted call is injected deterministically.
Run each command as a new process to start with fresh metrics.

### 1. Tool latency, exception, corrupted payload, and loop trap

Create `fault-demo.yaml`:

```yaml
enabled: true
seed: 42
faults:
  lookup_order:
    probability: 1.0
    type: latency
    params:
      delay_seconds: 1
      error_message: "Simulated order database timeout"
```

Create `tool_fault_demo.py`:

```python
import json
import sys
import time

from agent_chaos import ChaosEngine

engine = ChaosEngine("fault-demo.yaml")
real_calls = []

def lookup_order(order_id):
    real_calls.append(order_id)
    return {"order_id": order_id, "status": "delivered", "amount": 150.0}

count = 3 if "--loop" in sys.argv else 1
start = time.perf_counter()
for _ in range(count):
    try:
        print("result:", engine.execute_sync("lookup_order", lookup_order, "ORD-101"))
    except RuntimeError as exc:
        print("error:", exc)
print("elapsed_seconds:", round(time.perf_counter() - start, 2))
print("real_tool_calls:", len(real_calls))
print("metrics:", json.dumps(engine.metrics, indent=2))
```

Change **only** the `type` in `fault-demo.yaml` for each example below and
run the indicated command:

| Fault and command | How to verify reproduction | Metrics to check |
| --- | --- | --- |
| `latency`: `& $python .\tool_fault_demo.py` | Original order returned; elapsed time is at least 1 second; `real_tool_calls` is 1. | `total_calls: 1`, `faults_injected: 1`, event `fault: latency`. |
| `exception`: `& $python .\tool_fault_demo.py` | Prints `Simulated order database timeout`; `real_tool_calls` is 0. | `total_calls: 1`, `faults_injected: 1`, event `fault: exception`. |
| `corrupt_payload`: `& $python .\tool_fault_demo.py` | Result contains `corrupt_order_id: None`, `corrupt_status: None`, and `_warning: PARTIAL_READ_ERROR`; `real_tool_calls` is 1. | `total_calls: 1`, `faults_injected: 1`, event `fault: corrupt_payload`. |
| `loop_trap`: `& $python .\tool_fault_demo.py --loop` | Three `PENDING` results and `real_tool_calls: 0`. | `total_calls: 3`, `faults_injected: 3`, three `loop_trap` events. |

Each event also contains `tool: lookup_order` and a `detail` string. For a
baseline, set `probability: 0.0` and rerun: the real tool runs on every call
and `faults_injected` remains zero. `loop_trap` does not itself run an agent
loop or prove a circuit breaker works; inspect the real agent's iteration count,
termination behavior, and token usage separately.

### 2. Conflicting RAG documents

Replace the scratch `fault-demo.yaml` with:

```yaml
enabled: true
faults:
  retrieve_documents:
    probability: 1.0
    type: rag_poison
    params:
      mode: append
      documents:
        - page_content: "Synthetic policy: returns are not permitted."
          metadata:
            source: chaos-test
```

Create `rag_fault_demo.py`:

```python
from agent_chaos import ChaosEngine
from langchain_core.documents import Document

engine = ChaosEngine("fault-demo.yaml")
original = [Document(page_content="Policy: returns are permitted.", metadata={"source": "real"})]

def retrieve_documents():
    return original

result = engine.execute_sync("retrieve_documents", retrieve_documents)
for doc in result:
    print(doc.page_content, doc.metadata)
print("original_count:", len(original))
print("metrics:", engine.metrics)
```

Run `& $python .\rag_fault_demo.py`. Verify that two `Document` objects are
printed: the original policy and the contradictory synthetic policy with
`source: chaos-test`. `original_count` remains 1. Metrics should show
`total_calls: 1`, `faults_injected: 1`, and event `fault: rag_poison`;
document text is not included in that event. Change `mode` to `replace` and
rerun to verify only the synthetic document is returned. When testing a real
agent, additionally check whether it identifies conflicting evidence or
escalates instead of presenting one policy as certain.

### 3. Provider HTTP 429, 502, delay, and timeout

Replace the scratch `fault-demo.yaml` with:

```yaml
enabled: true
llm_api:
  probability: 1.0
  type: status
  status_code: 429
  delay_seconds: 0
```

Create `http_fault_demo.py`:

```python
import time

import httpx
from agent_chaos import ChaosEngine
from agent_chaos.http_chaos import ChaosSyncTransport

engine = ChaosEngine("fault-demo.yaml")
wrapped = httpx.MockTransport(lambda request: httpx.Response(200, json={"ok": True}))
start = time.perf_counter()
with httpx.Client(transport=ChaosSyncTransport(wrapped, engine)) as client:
    try:
        response = client.get("https://example.test")
        print("status:", response.status_code, "body:", response.json())
    except httpx.ReadTimeout as exc:
        print("timeout:", exc)
print("elapsed_seconds:", round(time.perf_counter() - start, 2))
print("metrics:", engine.metrics)
```

Run `& $python .\http_fault_demo.py` after each configuration change:

| Configuration | How to verify reproduction | Metrics to check |
| --- | --- | --- |
| `type: status`, `status_code: 429` | Prints status 429 and error type `chaos_fault`. | `faults_injected: 1`, event `tool: LLM_HTTP_API`, `fault: HTTP_429`. |
| `type: status`, `status_code: 502` | Prints status 502 and error type `chaos_fault`. | `faults_injected: 1`, event `fault: HTTP_502`. |
| `type: status`, `status_code: 429`, `delay_seconds: 1` | Prints status 429 after at least 1 second. | `faults_injected: 1`, event `fault: HTTP_429`; measure elapsed time separately. |
| `type: timeout` | Prints `Simulated chaos HTTP timeout`; no HTTP response is returned. | `faults_injected: 1`, event `fault: timeout`. |

The mock transport ensures these examples never reach a provider.
`total_calls` counts wrapped **tool** calls, not HTTP requests, and is zero
in these examples. An injected status does not automatically raise for a
plain HTTPX client; call `response.raise_for_status()` or use an SDK that
does so. When connecting a real provider SDK, inspect retries and any
fallback behavior too; the wrapped client can send non-injected requests.

### 4. MCP stdio fault reproduction

Use the tool configuration from recipe 1, for example `type: corrupt_payload`,
and create this local mock server as `mock_mcp_server.py`:

```python
import json
import sys

for line in sys.stdin:
    request = json.loads(line)
    if "id" in request:
        print(json.dumps({
            "jsonrpc": "2.0",
            "id": request["id"],
            "result": {"content": [{"type": "text", "text": "real result"}]},
        }), flush=True)
```

Run from the scratch directory:

```powershell
'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"lookup_order"}}' |
  & $python -m agent_chaos.mcp_proxy --config fault-demo.yaml -- $python -u mock_mcp_server.py
```

Verify stdout is a JSON-RPC response with ID `1` and a text payload containing
`PARTIAL_READ_ERROR`; stderr reports `Injecting corrupt_payload`. Set the
configured type to `exception`, `loop_trap`, or `latency` to reproduce the
other MCP faults: respectively expect JSON-RPC error `-32603`, `PENDING`, or
the original response delayed by at least 1 second. The proxy does not expose
engine metrics; use the stderr fault message, response, and elapsed time as
evidence. Its target server **does execute the tool call** even for injected
exceptions and loop traps.

### 5. Verify token and iteration budgets

Budgets are assertions on explicitly recorded measurements, not injected
faults. To reproduce a failed budget, replace the scratch `fault-demo.yaml`:

```yaml
enabled: true
assertions:
  max_total_tokens: 100
  max_iterations: 2
```

Create `budget_demo.py`:

```python
from agent_chaos import ChaosEngine

engine = ChaosEngine("fault-demo.yaml")
engine.record_token_usage(101)
engine.record_iteration(3)
engine.assert_budgets()
```

Run `& $python .\budget_demo.py`. Verify that the command exits nonzero and
reports both `total_tokens 101 exceeds max_total_tokens 100` and
`iterations 3 exceeds max_iterations 2`. Change the recorded values to 100 and
2 and rerun: it exits successfully. Omitting either recording also fails when
that metric has a configured limit. In pytest, request `chaos_session` and
record measurements on it; the same assertions run automatically at fixture
teardown. Keep your own provider usage and iteration measurements: these
recorded counts are not exposed in `engine.metrics`.

## Packaging

`pip install -e .` installs locally. Build a distribution with
`python -m build` after installing the build tool. Publishing requires a
separately configured package index account and is not performed automatically.

## Roadmap

MCP HTTP transports, additional retrieval adapters, automatic token/iteration
instrumentation, circuit breakers, and comparative CI reporting remain future work.

## Launch positioning

**Show HN: agent-chaos - fault injection for AI agents and MCP tools.**
Break dependencies deliberately in development and CI to test whether an
agent can detect bad data and fail safely.
# chaosengg
