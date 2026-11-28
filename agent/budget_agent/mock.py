"""A scripted stand-in for Claude, used in tests and in ASSISTANT_MODE=mock (offline dev,
load tests). It exercises the real tool path: call get_budget_status, then summarise it."""
import json
import re
from types import SimpleNamespace


class _Block(SimpleNamespace):
    def model_dump(self, **_):
        return dict(self.__dict__)


class ScriptedLLM:
    def create(self, *, model, system, messages, tools):
        last = messages[-1]
        if last["role"] == "user" and isinstance(last["content"], str):
            text = last["content"].lower()
            amount = re.search(r"\$?(\d[\d,]*(?:\.\d+)?)", text)
            if amount and any(w in text for w in ("repair", "bill", "unexpected", "surprise", "emergency")):
                category = "transportation" if any(w in text for w in ("car", "tire", "repair")) else "other"
                tool = _Block(type="tool_use", id="toolu_mock_1", name="propose_rebalance",
                              input={"category": category, "amount": float(amount.group(1).replace(",", "")),
                                     "summary": "Surprise expense"})
            else:
                tool = _Block(type="tool_use", id="toolu_mock_1", name="get_budget_status", input={})
            return SimpleNamespace(stop_reason="tool_use", content=[
                _Block(type="text", text="Let me check your numbers."), tool])

        # After tool results: summarise the first result.
        result = json.loads(last["content"][0]["content"]) if not last["content"][0].get("is_error") else {}
        if "changes" in result:
            reply = (f"(mock) I drafted a plan covering ${result['covered']} of the ${result['amount']} expense; "
                     f"${result['uncovered']} is uncovered. Review it and press Apply if it looks right.")
        else:
            reply = (f"(mock) This month: income ${result.get('income', '?')}, "
                     f"expenses ${result.get('expenses', '?')}, surplus ${result.get('surplus', '?')}.")
        return SimpleNamespace(stop_reason="end_turn", content=[_Block(type="text", text=reply)])
