"""Tool-wise evaluation for Check Balance & member verification."""

import json
import sqlite3

import pytest

from app.tools import check_balance, verify_member_identity
from evals.tools.conftest import new_unverified_session, new_verified_session


def test_cb_01_valid_verification_and_balance(eval_db: str) -> None:
    """Valid Member ID, DOB, ZIP, and Medical Insurance allow balance retrieval."""
    _sid, config = new_unverified_session(eval_db)
    v = json.loads(
        verify_member_identity.invoke(
            {"policy_type": "Medical Insurance", "member_id": "MEM12345", "dob": "15/08/1998", "zip_code": "462001"},
            config=config,
        )
    )
    assert v["ok"] is True
    bal = json.loads(check_balance.invoke({}, config=config))
    assert bal["ok"] is True
    assert bal["data"][0]["outstanding_balance"] == 250.0


def test_cb_02_medical_insurance_balance(eval_db: str) -> None:
    """Medical Insurance returns the Medical policy balance and due date."""
    _sid, config = new_verified_session(eval_db, policy_type="Medical Insurance")
    bal = json.loads(check_balance.invoke({"policy_type": "Medical Insurance"}, config=config))
    assert bal["ok"] is True
    assert bal["data"][0]["policy_id"] == "POL-MED-1001"
    assert bal["data"][0]["policy_type"] == "medical"
    assert bal["data"][0]["outstanding_balance"] == 250.0


def test_cb_03_dental_insurance_balance(eval_db: str) -> None:
    """Dental Insurance returns the Dental policy balance and due date."""
    _sid, config = new_verified_session(eval_db, policy_type="Dental Insurance")
    bal = json.loads(check_balance.invoke({"policy_type": "Dental Insurance"}, config=config))
    assert bal["ok"] is True
    assert bal["data"][0]["policy_id"] == "POL-DEN-1001"
    assert bal["data"][0]["policy_type"] == "dental"
    assert bal["data"][0]["outstanding_balance"] == 120.0


def test_cb_04_incorrect_member_id(eval_db: str) -> None:
    """Incorrect Member ID fails verification and keeps balance blocked."""
    _sid, config = new_unverified_session(eval_db)
    v = json.loads(
        verify_member_identity.invoke(
            {"policy_type": "Medical Insurance", "member_id": "MEM00000", "dob": "15/08/1998", "zip_code": "462001"},
            config=config,
        )
    )
    assert v["ok"] is False
    assert json.loads(check_balance.invoke({}, config=config))["ok"] is False


def test_cb_05_incorrect_dob(eval_db: str) -> None:
    """Incorrect Date of Birth fails verification."""
    _sid, config = new_unverified_session(eval_db)
    v = json.loads(
        verify_member_identity.invoke(
            {"policy_type": "Medical Insurance", "member_id": "MEM12345", "dob": "01/01/1990", "zip_code": "462001"},
            config=config,
        )
    )
    assert v["ok"] is False


def test_cb_06_incorrect_zip_code(eval_db: str) -> None:
    """Incorrect ZIP Code fails verification."""
    _sid, config = new_unverified_session(eval_db)
    v = json.loads(
        verify_member_identity.invoke(
            {"policy_type": "Medical Insurance", "member_id": "MEM12345", "dob": "15/08/1998", "zip_code": "999999"},
            config=config,
        )
    )
    assert v["ok"] is False


def test_cb_07_nonexistent_member_id(eval_db: str) -> None:
    """Non-existent Member ID is rejected cleanly."""
    _sid, config = new_unverified_session(eval_db)
    v = json.loads(
        verify_member_identity.invoke(
            {"policy_type": "Dental Insurance", "member_id": "NOPE999", "dob": "15/08/1998", "zip_code": "462001"},
            config=config,
        )
    )
    assert v["ok"] is False
    assert "Verification failed" in v["error"]


def test_cb_08_missing_required_information(eval_db: str) -> None:
    """Empty/invalid verification fields are rejected by Pydantic validation."""
    _sid, config = new_unverified_session(eval_db)
    v = json.loads(
        verify_member_identity.invoke(
            {"policy_type": "Medical Insurance", "member_id": "", "dob": "15/08/1998", "zip_code": "462001"},
            config=config,
        )
    )
    assert v["ok"] is False


def test_cb_09_unverified_user_blocked(eval_db: str) -> None:
    """Unverified session cannot retrieve balance."""
    _sid, config = new_unverified_session(eval_db)
    bal = json.loads(check_balance.invoke({}, config=config))
    assert bal["ok"] is False
    assert "verify" in bal["error"].lower()


def test_cb_10_exact_balance_and_due_date(eval_db: str) -> None:
    """Returned payload includes exact outstanding balance, due date, and plan name."""
    _sid, config = new_verified_session(
        eval_db, policy_type="Medical Insurance", member_id="MEM67890", dob="20/03/1992", zip_code="110001"
    )
    bal = json.loads(check_balance.invoke({}, config=config))
    assert bal["ok"] is True
    item = bal["data"][0]
    assert item["outstanding_balance"] == 420.0
    assert item["due_date"] == "2027-01-25"
    assert item["plan_name"] == "Family Medical Shield"


def test_cb_11_database_error_handled_cleanly(eval_db: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Database failure during balance retrieval returns a clean error without stack traces."""
    _sid, config = new_verified_session(eval_db)

    def _db_fail(*args, **kwargs):
        raise sqlite3.OperationalError("simulated db outage")

    monkeypatch.setattr("app.database.repositories.get_policies_by_customer", _db_fail)
    bal = json.loads(check_balance.invoke({}, config=config))
    assert bal["ok"] is False
    assert "Traceback" not in bal["error"]
