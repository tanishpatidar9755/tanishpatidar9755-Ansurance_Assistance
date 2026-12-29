"""Tool-wise evaluation for Payment History."""

import json
import sqlite3

import pytest

from app.tools import get_payment_history, verify_member_identity
from evals.tools.conftest import new_unverified_session, new_verified_session


def test_ph_01_retrieve_medical_payment_history(eval_db: str) -> None:
    """Verified Medical Insurance session returns Medical payment records."""
    _sid, config = new_verified_session(eval_db, policy_type="Medical Insurance")
    res = json.loads(get_payment_history.invoke({"policy_type": "Medical Insurance"}, config=config))
    assert res["ok"] is True
    assert len(res["data"]) == 1
    assert res["data"][0]["policy_id"] == "POL-MED-1001"
    assert res["data"][0]["amount"] == 250.0


def test_ph_02_retrieve_dental_payment_history(eval_db: str) -> None:
    """Verified Dental Insurance session returns Dental payment records."""
    _sid, config = new_verified_session(eval_db, policy_type="Dental Insurance")
    res = json.loads(get_payment_history.invoke({"policy_type": "Dental Insurance"}, config=config))
    assert res["ok"] is True
    assert len(res["data"]) == 1
    assert res["data"][0]["policy_id"] == "POL-DEN-1001"
    assert res["data"][0]["amount"] == 120.0


def test_ph_03_member_with_no_payment_history(eval_db: str) -> None:
    """Member with zero past payments receives an empty list cleanly."""
    _sid, config = new_verified_session(
        eval_db, policy_type="Medical Insurance", member_id="MEM67890", dob="20/03/1992", zip_code="110001"
    )
    res = json.loads(get_payment_history.invoke({}, config=config))
    assert res["ok"] is True
    assert res["data"] == []


def test_ph_04_invalid_member_id_blocked(eval_db: str) -> None:
    """Invalid Member ID fails verification and blocks payment history."""
    _sid, config = new_unverified_session(eval_db)
    v = json.loads(
        verify_member_identity.invoke(
            {"policy_type": "Medical Insurance", "member_id": "BAD999", "dob": "15/08/1998", "zip_code": "462001"},
            config=config,
        )
    )
    assert v["ok"] is False
    assert json.loads(get_payment_history.invoke({}, config=config))["ok"] is False


def test_ph_05_unverified_member_blocked(eval_db: str) -> None:
    """Unverified session cannot retrieve payment history."""
    _sid, config = new_unverified_session(eval_db)
    res = json.loads(get_payment_history.invoke({}, config=config))
    assert res["ok"] is False
    assert "verify" in res["error"].lower()


def test_ph_06_correct_dates_and_masked_card_info(eval_db: str) -> None:
    """History items contain transaction dates, amounts, and masked card last4 only."""
    _sid, config = new_verified_session(eval_db, policy_type="Medical Insurance")
    res = json.loads(get_payment_history.invoke({}, config=config))
    item = res["data"][0]
    assert item["created_at"].endswith("+05:30")
    assert item["method_last4"] == "4242"
    assert item["status"] == "completed"


def test_ph_07_database_failure_handled_cleanly(
    eval_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Database error returns clean JSON error without stack trace."""
    _sid, config = new_verified_session(eval_db)

    def _db_fail(*args, **kwargs):
        raise sqlite3.OperationalError("db unavailable")

    monkeypatch.setattr("app.database.repositories.list_payments_by_customer", _db_fail)
    res = json.loads(get_payment_history.invoke({}, config=config))
    assert res["ok"] is False
    assert "Traceback" not in res["error"]
