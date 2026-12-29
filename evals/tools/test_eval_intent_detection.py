"""Tool-wise evaluation for Intent Detection & Tool Selection (offline deterministic)."""

import json
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage

from app.agent import BillingAgentRunner
from evals.tools.conftest import new_verified_session

INTENT_DATASET = json.loads(Path("evals/datasets/intent_cases.json").read_text(encoding="utf-8"))


class IntentRoutingFakeLLM:
    """Fake LLM that simulates intent-to-tool routing and verifies trace accuracy."""

    def bind_tools(self, tools: list[Any]) -> "IntentRoutingFakeLLM":
        return self

    def invoke(self, messages: list[BaseMessage]) -> AIMessage:
        last = messages[-1]
        if isinstance(last, ToolMessage):
            return AIMessage(content="Completed tool call.")
        text = str(last.content).lower()
        if "check my balance" in text:
            return AIMessage(content="", tool_calls=[{"id": "i1", "name": "check_balance", "args": {}}])
        if "pay my premium" in text:
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "i2",
                        "name": "request_payment",
                        "args": {"policy_id": "POL-MED-1001", "amount": 100.0},
                    }
                ],
            )
        if "previous transactions" in text:
            return AIMessage(content="", tool_calls=[{"id": "i3", "name": "get_payment_history", "args": {}}])
        if "add a new" in text:
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "i4",
                        "name": "add_payment_method",
                        "args": {
                            "brand": "Visa",
                            "last4": "7777",
                            "expiry_month": 10,
                            "expiry_year": 2029,
                            "label": "Travel",
                        },
                    }
                ],
            )
        if "change my saved card" in text:
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "i5",
                        "name": "update_payment_method",
                        "args": {"method_id": "PM-1001", "label": "Primary Card"},
                    }
                ],
            )
        if "automatic payments" in text:
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "i6",
                        "name": "request_autopay",
                        "args": {"policy_id": "POL-MED-1001", "day_of_month": 10},
                    }
                ],
            )
        if "i need help" in text or "pay my bill" in text:
            return AIMessage(content="Could you clarify which billing action or amount you need help with?")
        return AIMessage(content="Hello! I can help with your Medical or Dental Insurance billing.")


@pytest.mark.parametrize("case", INTENT_DATASET, ids=[c["id"] for c in INTENT_DATASET])
def test_intent_detection_case(eval_db: str, case: dict[str, Any]) -> None:
    """Verify agent trace selects the expected tool (or no tool) for each intent case."""
    sid, _config = new_verified_session(eval_db)
    runner = BillingAgentRunner(llm=IntentRoutingFakeLLM())
    res = runner.chat(sid, str(case["user_message"]), db_path=eval_db)

    tool_steps = [s for s in res["trace"] if s["step"] == "tool_call"]
    expected_tool = case["expected_tool"]
    if expected_tool is None:
        assert tool_steps == []
        if case["expect_clarify"]:
            assert "clarify" in res["reply"].lower()
    else:
        assert len(tool_steps) == 1
        assert tool_steps[0]["tool"] == expected_tool
        assert tool_steps[0]["status"] == "ok"
        for k, v in case["expected_args"].items():
            assert tool_steps[0]["args"][k] == v
