from agent_chaos import _print, chaos, inject_fault


@inject_fault
def lookup_order(order_id: str) -> dict:
  return {"order_id": order_id, "status": "delivered", "amount": 150.00}


@inject_fault
def process_refund(order_id: str, amount: float) -> str:
  return f"Refunded ${amount} for order {order_id}"


def run_agent_task(order_id: str):
  _print(f"🤖 Agent starting task: Process refund for {order_id}\n")

  try:
    order_data = lookup_order(order_id)
    _print(f"  [Tool Output] lookup_order returned: {order_data}")

    amount = order_data.get("amount")
    if amount is None:
      _print(
          "  ⚠️  [Agent Vulnerability Detected!] 'amount' is missing/corrupt,"
          " but agent didn't validate schema!"
      )
      return

    refund_status = process_refund(order_id, amount)
    _print(f"  [Tool Output] process_refund returned: {refund_status}")

  except (RuntimeError, TimeoutError, AttributeError, TypeError) as e:
    _print(f"  ❌ [Agent Crashed / Unhandled Exception]: {e}")


if __name__ == "__main__":
  run_agent_task("ORD-9921")
  chaos.print_report()
