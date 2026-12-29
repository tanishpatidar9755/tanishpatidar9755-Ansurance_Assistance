"""Tests for Step 5: LangGraph agent, conversational verification, interrupt confirmations, and fallbacks."""

import json
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage

from app.agent import BillingAgentRunner
from app.database.db import init_db
from app.database.seed import seed_synthetic_data
from app.services import billing_service, session_service
from app.services.dtos import MemberVerificationInput


class FakeToolCallingLLM:
    """Deterministic fake LLM for offline agent tests (supports bind_tools & invoke)."""

    def __init__(self, handler) -> None:
        self._handler = handler

    def bind_tools(self, tools: list[Any]) -> "FakeToolCallingLLM":
        return self

    def invoke(self, messages: list[BaseMessage]) -> AIMessage:
        return self._handler(messages)


@pytest.fixture()
def agent_db(tmp_path: Path) -> tuple[str, str, str]:
    db_file = str(tmp_path / "agent_test.db")
    init_db(db_file)
    seed_synthetic_data(db_file)
    session = session_service.create_anonymous_session(db_file)
    session_service.verify_and_bind_session(
        db_file,
        session.session_id,
        MemberVerificationInput(
            policy_type="Medical Insurance",
            member_id="MEM12345",
            dob="15/08/1998",
            zip_code="462001",
        ),
    )
    return db_file, session.session_id, "CUST-1001"


def test_conversational_verification_flow_medical_and_dental(tmp_path: Path) -> None:
    """Agent verifies member conversationally via verify_member_identity before revealing balance."""
    db_file = str(tmp_path / "agent_verify.db")
    init_db(db_file)
    seed_synthetic_data(db_file)
    session = session_service.create_anonymous_session(db_file)

    def handler(messages: list[BaseMessage]) -> AIMessage:
        last = messages[-1]
        if isinstance(last, ToolMessage):
            parsed = json.loads(str(last.content))
            if not parsed["ok"]:
                return AIMessage(content=f"Verification failed: {parsed['error']}")
            pol = parsed["data"]["policy"]
            return AIMessage(
                content=f"Verified! Your {pol['policy_type']} balance is ₹{pol['outstanding_balance']:.2f}."
            )
        text = str(last.content).lower()
        if "462001" in text:
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call_verify",
                        "name": "verify_member_identity",
                        "args": {
                            "policy_type": "Dental Insurance",
                            "member_id": "MEM12345",
                            "dob": "15/08/1998",
                            "zip_code": "462001",
                        },
                    }
                ],
            )
        return AIMessage(content="Please provide your ZIP Code.")

    runner = BillingAgentRunner(llm=FakeToolCallingLLM(handler))
    r1 = runner.chat(session.session_id, "Dental Insurance, MEM12345, 15/08/1998", db_path=db_file)
    assert "ZIP Code" in r1["reply"]

    r2 = runner.chat(session.session_id, "462001", db_path=db_file)
    assert "dental" in r2["reply"].lower()
    assert "120.00" in r2["reply"]


def test_agent_check_balance_tool_flow(agent_db: tuple[str, str, str]) -> None:
    """Agent routes balance intent to check_balance tool and summarizes the result."""
    db_file, session_id, customer_id = agent_db

    def handler(messages: list[BaseMessage]) -> AIMessage:
        if isinstance(messages[-1], ToolMessage):
            data = json.loads(str(messages[-1].content))["data"][0]
            return AIMessage(content=f"Your balance is ₹{data['outstanding_balance']:.2f} due {data['due_date']}.")
        return AIMessage(
            content="",
            tool_calls=[{"id": "call_1", "name": "check_balance", "args": {}}],
        )

    runner = BillingAgentRunner(llm=FakeToolCallingLLM(handler))
    res = runner.chat(session_id, "What is my balance?", customer_id=customer_id, db_path=db_file)

    assert res["status"] == "ok"
    assert "250.00" in res["reply"]


def test_agent_ambiguous_query_asks_clarifying_question(agent_db: tuple[str, str, str]) -> None:
    """Ambiguous queries produce a clarifying question without calling tools."""
    db_file, session_id, customer_id = agent_db

    def handler(messages: list[BaseMessage]) -> AIMessage:
        return AIMessage(content="Could you clarify which policy and amount you would like to pay?")

    runner = BillingAgentRunner(llm=FakeToolCallingLLM(handler))
    res = runner.chat(session_id, "Pay it", customer_id=customer_id, db_path=db_file)

    assert res["status"] == "ok"
    assert "clarify" in res["reply"].lower()


def test_payment_interrupt_and_resume_confirm_and_wrapup_menu(agent_db: tuple[str, str, str]) -> None:
    """Payment pauses on interrupt(), executes only on resume=True, and updates wrap-up menu."""
    db_file, session_id, customer_id = agent_db

    def handler(messages: list[BaseMessage]) -> AIMessage:
        return AIMessage(
            content="",
            tool_calls=[
                {
                    "id": "call_pay",
                    "name": "request_payment",
                    "args": {"policy_id": "POL-MED-1001", "amount": 100.0},
                }
            ],
        )

    runner = BillingAgentRunner(llm=FakeToolCallingLLM(handler))
    paused = runner.chat(session_id, "Pay ₹100 on POL-MED-1001", customer_id=customer_id, db_path=db_file)

    assert paused["status"] == "confirmation_required"
    assert paused["confirmation"]["action_type"] == "make_payment"
    assert paused["trace"] == [
        {
            "step": "tool_call",
            "tool": "request_payment",
            "args": {"policy_id": "POL-MED-1001", "amount": 100.0},
            "status": "ok",
        },
        {
            "step": "confirmation",
            "status": "waiting_for_confirmation",
            "action_type": "make_payment",
            "confirmation_id": paused["confirmation"]["confirmation_id"],
        },
    ]

    bal_before = billing_service.check_balance(db_file, customer_id, session_id, policy_type="medical")
    assert bal_before[0].outstanding_balance == 250.0

    completed = runner.resume_confirmation(session_id, approved=True, customer_id=customer_id, db_path=db_file)
    assert completed["status"] == "ok"
    assert completed["trace"] == [{"step": "confirmation", "status": "executed"}]
    assert "Payment confirmed!" in completed["reply"]
    assert "check_balance" in completed["reply"]
    assert "make_payment" not in completed["reply"]

    bal_after = billing_service.check_balance(db_file, customer_id, session_id, policy_type="medical")
    assert bal_after[0].outstanding_balance == 150.0


def test_payment_interrupt_cancel_leaves_balance_unchanged(agent_db: tuple[str, str, str]) -> None:
    """Resuming a payment interrupt with approved=False cancels without charging."""
    db_file, session_id, customer_id = agent_db

    def handler(messages: list[BaseMessage]) -> AIMessage:
        return AIMessage(
            content="",
            tool_calls=[
                {
                    "id": "call_pay_cancel",
                    "name": "request_payment",
                    "args": {"policy_id": "POL-MED-1001", "amount": 50.0},
                }
            ],
        )

    runner = BillingAgentRunner(llm=FakeToolCallingLLM(handler))
    paused = runner.chat(session_id, "Pay ₹50", customer_id=customer_id, db_path=db_file)
    assert paused["status"] == "confirmation_required"

    cancelled = runner.resume_confirmation(session_id, approved=False, customer_id=customer_id, db_path=db_file)
    assert cancelled["status"] == "ok"
    assert "Cancelled" in cancelled["reply"]

    bal = billing_service.check_balance(db_file, customer_id, session_id, policy_type="medical")
    assert bal[0].outstanding_balance == 250.0


def test_autopay_interrupt_and_resume_confirm(agent_db: tuple[str, str, str]) -> None:
    """AutoPay enrollment also pauses on interrupt() and activates only after resume=True."""
    db_file, session_id, customer_id = agent_db

    def handler(messages: list[BaseMessage]) -> AIMessage:
        return AIMessage(
            content="",
            tool_calls=[
                {
                    "id": "call_auto",
                    "name": "request_autopay",
                    "args": {"policy_id": "POL-MED-1001", "day_of_month": 12},
                }
            ],
        )

    runner = BillingAgentRunner(llm=FakeToolCallingLLM(handler))
    paused = runner.chat(session_id, "Enroll autopay on 12th", customer_id=customer_id, db_path=db_file)
    assert paused["status"] == "confirmation_required"
    assert paused["confirmation"]["action_type"] == "enroll_autopay"

    done = runner.resume_confirmation(session_id, approved=True, customer_id=customer_id, db_path=db_file)
    assert done["status"] == "ok"
    assert "AutoPay activated!" in done["reply"]
    assert "enroll_autopay" not in done["reply"]
    assert "check_balance" in done["reply"]


def test_llm_timeout_returns_friendly_fallback(agent_db: tuple[str, str, str]) -> None:
    """LLM timeout or failure returns a friendly fallback message instead of crashing."""
    db_file, session_id, customer_id = agent_db

    def failing_handler(messages: list[BaseMessage]) -> AIMessage:
        raise TimeoutError("LLM request timed out")

    runner = BillingAgentRunner(llm=FakeToolCallingLLM(failing_handler))
    res = runner.chat(session_id, "Check my balance", customer_id=customer_id, db_path=db_file)

    assert res["status"] == "ok"
    assert "trouble reaching the assistant service" in res["reply"]
