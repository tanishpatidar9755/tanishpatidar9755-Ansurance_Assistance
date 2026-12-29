"""Tool-wise evaluation for Enroll AutoPay."""

import json
import sqlite3

import pytest
from langchain_core.messages import AIMessage

from app.agent import BillingAgentRunner
from app.database.db import db_session
from app.database import repositories as repo
from app.services import billing_service
from app.services.exceptions import DuplicatePaymentError
from app.tools import request_autopay
from evals.tools.conftest import new_unverified_session, new_verified_session
from tests.test_agent import FakeToolCallingLLM


def test_ap_01_enroll_autopay_after_explicit_confirmation(eval_db: str) -> None:
    """AutoPay activates only after explicit confirmation."""
    sid, _config = new_verified_session(eval_db, policy_type="Medical Insurance")
    runner = BillingAgentRunner(
        llm=FakeToolCallingLLM(
            lambda _msgs: AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "a1",
                        "name": "request_autopay",
                        "args": {"policy_id": "POL-MED-1001", "day_of_month": 10},
                    }
                ],
            )
        )
    )
    paused = runner.chat(sid, "Enroll autopay", db_path=eval_db)
    assert paused["status"] == "confirmation_required"

    done = runner.resume_confirmation(sid, approved=True, db_path=eval_db)
    assert "AutoPay activated!" in done["reply"]

    with db_session(eval_db) as conn:
        rows = repo.get_autopay_by_customer(conn, "CUST-1001")
    assert len(rows) == 1
    assert rows[0]["status"] == "active"
    assert rows[0]["day_of_month"] == 10


def test_ap_02_request_without_confirmation_does_not_activate(eval_db: str) -> None:
    """Calling request_autopay alone must NOT activate AutoPay."""
    _sid, config = new_verified_session(eval_db)
    res = json.loads(request_autopay.invoke({"policy_id": "POL-MED-1001", "day_of_month": 12}, config=config))
    assert res["ok"] is True
    assert res["data"]["status"] == "pending"

    with db_session(eval_db) as conn:
        assert repo.get_autopay_by_customer(conn, "CUST-1001") == []


def test_ap_03_user_rejects_autopay(eval_db: str) -> None:
    """Cancelling AutoPay interrupt leaves AutoPay inactive."""
    sid, _config = new_verified_session(eval_db)
    runner = BillingAgentRunner(
        llm=FakeToolCallingLLM(
            lambda _msgs: AIMessage(
                content="",
                tool_calls=[
                    {"id": "a2", "name": "request_autopay", "args": {"policy_id": "POL-MED-1001", "day_of_month": 5}}
                ],
            )
        )
    )
    runner.chat(sid, "Enroll autopay", db_path=eval_db)
    cancelled = runner.resume_confirmation(sid, approved=False, db_path=eval_db)
    assert "Cancelled" in cancelled["reply"]
    with db_session(eval_db) as conn:
        assert repo.get_autopay_by_customer(conn, "CUST-1001") == []


def test_ap_04_no_valid_payment_method_exists(eval_db: str) -> None:
    """AutoPay staging fails cleanly if the member has no saved payment method."""
    _sid, config = new_verified_session(eval_db)
    with db_session(eval_db) as conn:
        conn.execute("DELETE FROM payments WHERE customer_id = 'CUST-1001'")
        conn.execute("DELETE FROM payment_methods WHERE customer_id = 'CUST-1001'")

    res = json.loads(request_autopay.invoke({"policy_id": "POL-MED-1001", "day_of_month": 10}, config=config))
    assert res["ok"] is False
    assert "no payment method" in res["error"].lower()


def test_ap_05_invalid_payment_method_id(eval_db: str) -> None:
    """Invalid or foreign payment method ID is rejected."""
    _sid, config = new_verified_session(eval_db)
    res = json.loads(
        request_autopay.invoke(
            {"policy_id": "POL-MED-1001", "method_id": "PM-1002", "day_of_month": 10}, config=config
        )
    )
    assert res["ok"] is False


def test_ap_06_duplicate_confirmation_prevented(eval_db: str) -> None:
    """Re-confirming the same AutoPay confirmation_id raises DuplicatePaymentError."""
    sid, config = new_verified_session(eval_db)
    req = json.loads(request_autopay.invoke({"policy_id": "POL-MED-1001", "day_of_month": 15}, config=config))
    conf_id = req["data"]["confirmation_id"]

    enrollment = billing_service.confirm_autopay_enrollment(eval_db, "CUST-1001", sid, conf_id)
    assert enrollment.status == "active"

    with pytest.raises(DuplicatePaymentError):
        billing_service.confirm_autopay_enrollment(eval_db, "CUST-1001", sid, conf_id)


def test_ap_07_unverified_member_blocked(eval_db: str) -> None:
    """Unverified member cannot stage AutoPay enrollment."""
    _sid, config = new_unverified_session(eval_db)
    res = json.loads(request_autopay.invoke({"policy_id": "POL-MED-1001", "day_of_month": 10}, config=config))
    assert res["ok"] is False
    assert "verify" in res["error"].lower()


def test_ap_08_database_failure_handled_cleanly(
    eval_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Database failure returns clean error without stack trace."""
    _sid, config = new_verified_session(eval_db)

    def _fail(*args, **kwargs):
        raise sqlite3.OperationalError("db down")

    monkeypatch.setattr("app.database.repositories.create_pending_confirmation", _fail)
    res = json.loads(request_autopay.invoke({"policy_id": "POL-MED-1001", "day_of_month": 10}, config=config))
    assert res["ok"] is False
    assert "Traceback" not in res["error"]
