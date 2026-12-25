"""HTTPX transports for simulated provider errors."""

import asyncio
import math
import random
import time
from typing import TYPE_CHECKING, Any

import httpx

if TYPE_CHECKING:
  from .engine import ChaosEngine


def _http_fault(engine: "ChaosEngine") -> dict[str, Any] | None:
  config = engine.config.get("llm_api", {})
  if not isinstance(config, dict):
    raise ValueError("llm_api must be a mapping")
  probability = config.get("probability", 0.0)
  delay = config.get("delay_seconds", 0)
  status = config.get("status_code", 429)
  for name, value in (("probability", probability), ("delay_seconds", delay)):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
      raise ValueError(f"llm_api.{name} must be a non-negative finite number")
  if probability > 1:
    raise ValueError("llm_api.probability must not exceed 1")
  if isinstance(status, bool) or not isinstance(status, int) or not 400 <= status <= 599:
    raise ValueError("llm_api.status_code must be an HTTP error status (400-599)")
  if config.get("type", "status") not in ("status", "timeout"):
    raise ValueError("llm_api.type must be status or timeout")
  if engine.config.get("enabled", False) and random.random() < probability:
    return config
  return None


def _response(engine: "ChaosEngine", request: httpx.Request, config: dict[str, Any]) -> httpx.Response:
  if config.get("type", "status") == "timeout":
    engine._log_event("LLM_HTTP_API", "timeout", "Simulated read timeout")
    raise httpx.ReadTimeout("Simulated chaos HTTP timeout", request=request)
  status = config.get("status_code", 429)
  engine._log_event("LLM_HTTP_API", f"HTTP_{status}", f"Intercepted {request.url.host}")
  return httpx.Response(
      status,
      json={"error": {"message": f"Simulated Chaos HTTP {status} Error", "type": "chaos_fault"}},
      request=request,
  )


class ChaosSyncTransport(httpx.BaseTransport):
  def __init__(self, wrapped_transport: httpx.BaseTransport, engine: "ChaosEngine"):
    self.wrapped_transport = wrapped_transport
    self.engine = engine

  def handle_request(self, request: httpx.Request) -> httpx.Response:
    config = _http_fault(self.engine)
    if config is not None:
      time.sleep(config.get("delay_seconds", 0))
      return _response(self.engine, request, config)
    return self.wrapped_transport.handle_request(request)

  def close(self) -> None:
    self.wrapped_transport.close()


class ChaosAsyncTransport(httpx.AsyncBaseTransport):
  def __init__(self, wrapped_transport: httpx.AsyncBaseTransport, engine: "ChaosEngine"):
    self.wrapped_transport = wrapped_transport
    self.engine = engine

  async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
    config = _http_fault(self.engine)
    if config is not None:
      await asyncio.sleep(config.get("delay_seconds", 0))
      return _response(self.engine, request, config)
    return await self.wrapped_transport.handle_async_request(request)

  async def aclose(self) -> None:
    await self.wrapped_transport.aclose()
