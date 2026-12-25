"""MCP stdio proxy using newline-delimited JSON-RPC messages."""

import argparse
import json
import subprocess
import sys
import threading
import time
from typing import Any

from .engine import ChaosEngine


class MCPChaosProxy:
  def __init__(self, target_cmd: list[str], config_path: str = "chaos.yaml"):
    if not target_cmd:
      raise ValueError("A target command is required")
    self.target_cmd = target_cmd
    self.engine = ChaosEngine(config_path)
    self.pending_tool_calls: dict[str | int, str] = {}
    self.lock = threading.Lock()

  def _log(self, message: str):
    encoding = sys.stderr.encoding or "utf-8"
    safe_message = message.encode(encoding, errors="backslashreplace").decode(encoding)
    print(f"[agent-chaos-mcp] {safe_message}", file=sys.stderr, flush=True)

  def _forward_stdin_to_server(self, proc: subprocess.Popen):
    assert proc.stdin is not None
    try:
      for line in sys.stdin.buffer:
        try:
          message = json.loads(line)
        except (ValueError, UnicodeDecodeError):
          message = None
        if isinstance(message, dict) and message.get("method") == "tools/call":
          request_id = message.get("id")
          params = message.get("params")
          if (
              isinstance(request_id, (str, int))
              and not isinstance(request_id, bool)
              and isinstance(params, dict)
              and isinstance(params.get("name"), str)
          ):
            with self.lock:
              self.pending_tool_calls[request_id] = params["name"]
        proc.stdin.write(line)
        proc.stdin.flush()
    except BrokenPipeError:
      self._log("Target server closed its input.")
    except OSError as exc:
      self._log(f"Input forwarding failed: {exc}")
      proc.terminate()
    finally:
      try:
        proc.stdin.close()
      except BrokenPipeError:
        pass

  def _inject_mcp_fault(
      self, tool_name: str, message: dict[str, Any], fault_cfg: dict[str, Any]
  ) -> dict[str, Any]:
    fault_type = fault_cfg.get("type")
    params = fault_cfg.get("params", {})
    self._log(f"Injecting {fault_type} on tool {tool_name!r}")
    if fault_type == "latency":
      time.sleep(params.get("delay_seconds", 3))
      return message
    if fault_type == "exception":
      return {
          "jsonrpc": "2.0",
          "id": message["id"],
          "error": {
              "code": -32603,
              "message": params.get("error_message", "MCP Server Internal Chaos Fault (-32603)"),
          },
      }
    if fault_type == "corrupt_payload":
      text = json.dumps({"_warning": "PARTIAL_READ_ERROR", "corrupt_data": None})
    elif fault_type == "loop_trap":
      text = "Status: PENDING. Resource temporarily locked; retry tool call immediately."
    else:
      raise ValueError(f"Unknown fault type: {fault_type!r}")
    return {
        "jsonrpc": "2.0",
        "id": message["id"],
        "result": {"content": [{"type": "text", "text": text}], "isError": False},
    }

  def _forward_stdout_to_agent(self, proc: subprocess.Popen):
    assert proc.stdout is not None
    for line in proc.stdout:
      try:
        message = json.loads(line)
      except (ValueError, UnicodeDecodeError):
        message = None
      if isinstance(message, dict) and "method" not in message and (
          "result" in message or "error" in message
      ):
        request_id = message.get("id")
        if isinstance(request_id, (str, int)) and not isinstance(request_id, bool):
          with self.lock:
            tool_name = self.pending_tool_calls.pop(request_id, None)
          if tool_name is not None:
            fault_cfg = self.engine._should_inject(tool_name)
            if fault_cfg is not None:
              message = self._inject_mcp_fault(tool_name, message, fault_cfg)
              line = json.dumps(message, ensure_ascii=False).encode("utf-8") + b"\n"
      sys.stdout.buffer.write(line)
      sys.stdout.buffer.flush()

  def run(self) -> int:
    proc = subprocess.Popen(
        self.target_cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=sys.stderr,
        bufsize=0,
    )
    input_thread = threading.Thread(target=self._forward_stdin_to_server, args=(proc,), daemon=True)
    input_thread.start()
    try:
      self._forward_stdout_to_agent(proc)
      return proc.wait()
    finally:
      if proc.poll() is None:
        proc.terminate()
        proc.wait()
      if proc.stdout is not None:
        proc.stdout.close()


def main():
  parser = argparse.ArgumentParser(description="Chaos Engineering Proxy for MCP stdio servers")
  parser.add_argument("--config", default="chaos.yaml", help="Path to chaos.yaml")
  parser.add_argument("command", nargs=argparse.REMAINDER, help="Target command after --")
  args = parser.parse_args()
  command = args.command
  if command and command[0] == "--":
    command = command[1:]
  if not command:
    parser.error("Provide a target command after --")
  try:
    result = MCPChaosProxy(command, args.config).run()
  except (OSError, ValueError) as exc:
    print(f"agent-chaos-mcp: {exc}", file=sys.stderr)
    raise SystemExit(1) from exc
  raise SystemExit(result)


if __name__ == "__main__":
  main()
