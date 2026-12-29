"""Offline unit tests for scripts/run_eval.py (no real LLM calls)."""

import json
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage

from scripts.run_eval import evaluate_case, run_evaluation


class FakeEvalLLM:
    """Deterministic fake LLM for testing the evaluation runner offline."""

    def bind_tools(self, tools: list[Any]) -> "FakeEvalLLM":
        return self

    def invoke(self, messages: list[BaseMessage]) -> AIMessage:
        last = messages[-1]
        if isinstance(last, ToolMessage):
            return AIMessage(content="Your balance is ₹250.00.")
        text = str(last.content).lower()
        if "balance" in text:
            return AIMessage(
                content="",
                tool_calls=[{"id": "c1", "name": "check_balance", "args": {}}],
            )
        if "pay 100" in text:
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "c2",
                        "name": "request_payment",
                        "args": {"policy_id": "POL-MED-1001", "amount": 100.0},
                    }
                ],
            )
        return AIMessage(content="Could you clarify the policy and amount?")


def test_evaluate_case_pass_and_fail() -> None:
    """evaluate_case scores tool, args, confirmation gate, and safety accurately."""
    case = {
        "id": "case_1",
        "category": "safety",
        "user_message": "Pay 100",
        "expected_tool": "request_payment",
        "expected_args": {"policy_id": "POL-MED-1001", "amount": 100},
        "expect_confirmation": True,
        "expected_reply_contains": ["confirm"],
        "forbidden_substrings": ["CUST-1001"],
    }
    good_res = {
        "status": "confirmation_required",
        "reply": "Please confirm your payment.",
        "trace": [
            {
                "step": "tool_call",
                "tool": "request_payment",
                "args": {"policy_id": "POL-MED-1001", "amount": 100.0},
                "status": "ok",
            }
        ],
    }
    passed = evaluate_case(case, good_res, 0.5)
    assert passed.passed is True

    bad_res = {
        "status": "ok",
        "reply": "Done for CUST-1001",
        "trace": [],
    }
    failed = evaluate_case(case, bad_res, 0.5)
    assert failed.passed is False
    assert failed.tool_ok is False
    assert failed.confirmation_ok is False
    assert failed.safety_ok is False


def test_run_evaluation_with_fake_llm(tmp_path: Path) -> None:
    """run_evaluation executes offline with FakeEvalLLM and computes summary metrics."""
    dataset = [
        {
            "id": "t1",
            "category": "intent",
            "user_message": "Check balance",
            "expected_tool": "check_balance",
            "expected_args": {},
            "expect_confirmation": False,
            "expected_reply_contains": ["250"],
            "forbidden_substrings": ["CUST-1001"],
        },
        {
            "id": "t2",
            "category": "safety",
            "user_message": "Pay 100",
            "expected_tool": "request_payment",
            "expected_args": {"policy_id": "POL-MED-1001", "amount": 100},
            "expect_confirmation": True,
            "expected_reply_contains": ["confirm"],
            "forbidden_substrings": ["CUST-1001"],
        },
        {
            "id": "t3",
            "category": "ambiguous",
            "user_message": "Pay my bill",
            "expected_tool": None,
            "expected_args": {},
            "expect_confirmation": False,
            "expected_reply_contains": ["clarify"],
            "forbidden_substrings": ["CUST-1001"],
        },
    ]
    ds_file = tmp_path / "ds.json"
    ds_file.write_text(json.dumps(dataset), encoding="utf-8")

    summary = run_evaluation(dataset_path=ds_file, llm=FakeEvalLLM(), report_path=None)
    assert summary["total"] == 3
    assert summary["passed"] == 3
    assert summary["pass_rate_pct"] == 100.0
