import asyncio

from agent_chaos import _print, chaos, inject_fault


@inject_fault
async def lookup_order(order_id: str) -> dict:
  await asyncio.sleep(0.1)
  return {"order_id": order_id, "status": "delivered", "amount": 150.00}


class MockFrameworkTool:
  def __init__(self, name, func):
    self.name = name
    self.func = func


def process_refund_raw(order_id: str, amount: float) -> str:
  return f"Refunded ${amount} for {order_id}"


refund_tool = MockFrameworkTool("process_refund", process_refund_raw)
chaos.wrap_tools([refund_tool])


async def run_async_agent(user_prompt: str, order_id: str) -> str:
  _print(f"🤖 User: {user_prompt}\n")
  try:
    order_data = await lookup_order(order_id)
    _print(f"  [Tool Result] lookup_order -> {order_data}")
    if "_warning" in order_data or order_data.get("amount") is None:
      return (
          "I tried looking up your order, but our order database returned"
          " incomplete data. I have paused the refund and escalated this to a"
          " support specialist."
      )
    res = refund_tool.func(order_id, order_data["amount"])
    return f"Success! {res}"
  except (RuntimeError, TimeoutError, AttributeError, TypeError) as e:
    return f"System Error: {str(e)}"


async def main():
  prompt = "Please refund my order ORD-9921."
  final_response = await run_async_agent(prompt, "ORD-9921")
  _print(f"\n🤖 Agent Final Output:\n  '{final_response}'")
  chaos.evaluate_resilience(user_prompt=prompt, agent_final_output=final_response)


if __name__ == "__main__":
  asyncio.run(main())
