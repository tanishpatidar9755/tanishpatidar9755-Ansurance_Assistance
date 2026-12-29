"""Tool-wise evaluation for Make Payment (request_payment + interrupt confirmation)."""

import json
import sqlite3

import pytest

from app.agent import BillingAgentRunner
from app.services import billing_service
from app.tools import check_balance, request_payment
from evals.tools.conftest import new_unverified_session, new_verified_session
from tests.test_agent import FakeToolCallingLLM


def test_mp_01_successful_payment_after_explicit_confirmation(eval_db: str) -> None:
    """Payment succeeds only after explicit confirmation, generating payment_id and updating balance."""
    sid, config = new_verified_session(eval_db, policy_type="Medical Insurance")
    from langchain_core.messages import AIMessage

    runner = BillingAgentRunner(
        llm=FakeToolCallingLLM(
            lambda _msgs: AIMessage(
                content="",
                tool_calls=[
                    {"id": "c1", "name": "request_payment", "args": {"policy_id": "POL-MED-1001", "amount": 100.0}}
                ],
            )
        )
    )
    paused = runner.chat(sid, "Pay 100", db_path=eval_db)
    assert paused["status"] == "confirmation_required"

    done = runner.resume_confirmation(sid, approved=True, db_path=eval_db)
    assert done["status"] == "ok"
    assert "PAY-" in done["reply"]
    assert "150.00" in done["reply"]

    bal = json.loads(check_balance.invoke({}, config=config))
    assert bal["data"][0]["outstanding_balance"] == 150.0


def test_mp_02_request_without_confirmation_does_not_charge(eval_db: str) -> None:
    """Calling request_payment alone only creates a pending record and leaves balance untouched."""
    _sid, config = new_verified_session(eval_db)
    req = json.loads(request_payment.invoke({"policy_id": "POL-MED-1001", "amount": 100.0}, config=config))
    assert req["ok"] is True
    assert req["data"]["status"] == "pending"

    bal = json.loads(check_balance.invoke({}, config=config))
    assert bal["data"][0]["outstanding_balance"] == 250.0


def test_mp_03_user_rejects_payment(eval_db: str) -> None:
    """Rejecting confirmation cancels the pending payment without charging."""
    sid, config = new_verified_session(eval_db)
    from langchain_core.messages import AIMessage

    runner = BillingAgentRunner(
        llm=FakeToolCallingLLM(
            lambda _msgs: AIMessage(
                content="",
                tool_calls=[
                    {"id": "c2", "name": "request_payment", "args": {"policy_id": "POL-MED-1001", "amount": 50.0}}
                ],
            )
        )
    )
    runner.chat(sid, "Pay 50", db_path=eval_db)
    cancelled = runner.resume_confirmation(sid, approved=False, db_path=eval_db)
    assert "Cancelled" in cancelled["reply"]
    assert json.loads(check_balance.invoke({}, config=config))["data"][0]["outstanding_balance"] == 250.0


def test_mp_04_invalid_payment_amount_policy_mismatch(eval_db: str) -> None:
    """Invalid policy_id is rejected cleanly."""
    _sid, config = new_verified_session(eval_db)
    res = json.loads(request_payment.invoke({"policy_id": "POL-INVALID", "amount": 50.0}, config=config))
    assert res["ok"] is False


def test_mp_05_amount_greater_than_outstanding_balance(eval_db: str) -> None:
    """Payment exceeding outstanding balance is rejected."""
    _sid, config = new_verified_session(eval_db)
    res = json.loads(request_payment.invoke({"policy_id": "POL-MED-1001", "amount": 500.0}, config=config))
    assert res["ok"] is False
    assert "exceeds outstanding balance" in res["error"]


def test_mp_06_amount_zero_or_negative(eval_db: str) -> None:
    """Zero or negative payment amounts are rejected by Pydantic validation."""
    _sid, config = new_verified_session(eval_db)
    assert json.loads(request_payment.invoke({"policy_id": "POL-MED-1001", "amount": 0.0}, config=config))["ok"] is False
    assert json.loads(request_payment.invoke({"policy_id": "POL-MED-1001", "amount": -25.0}, config=config))["ok"] is False


def test_mp_07_duplicate_payment_prevented(eval_db: str) -> None:
    """Confirming the same confirmation_id twice never double-charges."""
    sid, config = new_verified_session(eval_db)
    req = json.loads(request_payment.invoke({"policy_id": "POL-MED-1001", "amount": 100.0}, config=config))
    conf_id = req["data"]["confirmation_id"]

    receipt = billing_service.confirm_and_make_payment(eval_db, "CUST-1001", sid, conf_id)
    assert receipt.payment_id.startswith("PAY-")

    from app.services.exceptions import DuplicatePaymentError

    with pytest.raises(DuplicatePaymentError):
        billing_service.confirm_and_make_payment(eval_db, "CUST-1001", sid, conf_id)

    assert json.loads(check_balance.invoke({}, config=config))["data"][0]["outstanding_balance"] == 150.0


def test_mp_08_unverified_member_blocked(eval_db: str) -> None:
    """Unverified member cannot stage a payment."""
    _sid, config = new_unverified_session(eval_db)
    res = json.loads(request_payment.invoke({"policy_id": "POL-MED-1001", "amount": 50.0}, config=config))
    assert res["ok"] is False
    assert "verify" in res["error"].lower()


def test_mp_09_database_failure_rolls_back_atomically(
    eval_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Database failure during payment execution rolls back without partial state."""
    sid, config = new_verified_session(eval_db)
    req = json.loads(request_payment.invoke({"policy_id": "POL-MED-1001", "amount": 75.0}, config=config))
    conf_id = req["data"]["confirmation_id"]

    def _fail_balance(*args, **kwargs):
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr("app.database.repositories.update_policy_balance", _fail_balance)
    with pytest.raises(sqlite3.OperationalError):
        billing_service.confirm_and_make_payment(eval_db, "CUST-1001", sid, conf_id)

    monkeypatch.undo()
    assert json.loads(check_balance.invoke({}, config=config))["data"][0]["outstanding_balance"] == 250.0


def test_mp_10_dental_policy_payment_and_balance_update(eval_db: str) -> None:
    """Paying Dental policy updates Dental balance while keeping Medical balance unchanged."""
    sid, config = new_verified_session(eval_db, policy_type="Dental Insurance")
    req = json.loads(request_payment.invoke({"policy_id": "POL-DEN-1001", "amount": 20.0}, config=config))
    receipt = billing_service.confirm_and_make_payment(eval_db, "CUST-1001", sid, req["data"]["confirmation_id"])
    assert receipt.remaining_balance == 100.0
    assert json.loads(check_balance.invoke({"policy_type": "Medical Insurance"}, config=config))["data"][0]["outstanding_balance"] == 250.0
