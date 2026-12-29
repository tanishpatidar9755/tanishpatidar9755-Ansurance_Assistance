"""Tool-wise evaluation for Update Payment Method."""

import json
import sqlite3

import pytest

from app.tools import add_payment_method, update_payment_method
from evals.tools.conftest import new_unverified_session, new_verified_session


def test_upm_01_update_existing_payment_method(eval_db: str) -> None:
    """Verified owner can update label and expiry of their payment method."""
    _sid, config = new_verified_session(eval_db)
    res = json.loads(
        update_payment_method.invoke(
            {"method_id": "PM-1001", "label": "Updated Visa", "expiry_month": 11, "expiry_year": 2030},
            config=config,
        )
    )
    assert res["ok"] is True
    assert res["data"]["label"] == "Updated Visa"
    assert res["data"]["expiry_month"] == 11


def test_upm_02_update_debit_credit_and_bank_methods(eval_db: str) -> None:
    """Newly added debit, credit, or bank methods can each be updated by owner."""
    _sid, config = new_verified_session(eval_db)
    for brand, last4, new_label in [
        ("Debit", "1111", "Primary Debit"),
        ("Credit", "2222", "Travel Credit"),
        ("ACH Bank", "3333", "Salary Checking"),
    ]:
        added = json.loads(
            add_payment_method.invoke(
                {"brand": brand, "last4": last4, "expiry_month": 6, "expiry_year": 2029, "label": "Temp"},
                config=config,
            )
        )
        updated = json.loads(
            update_payment_method.invoke(
                {"method_id": added["data"]["method_id"], "label": new_label}, config=config
            )
        )
        assert updated["ok"] is True
        assert updated["data"]["label"] == new_label


def test_upm_03_invalid_payment_method_id(eval_db: str) -> None:
    """Non-existent method_id returns a clean NotFound error."""
    _sid, config = new_verified_session(eval_db)
    res = json.loads(update_payment_method.invoke({"method_id": "PM-DOES-NOT-EXIST", "label": "X"}, config=config))
    assert res["ok"] is False
    assert "not found" in res["error"].lower()


def test_upm_04_method_belonging_to_another_member_blocked(eval_db: str) -> None:
    """Bob cannot update Alice's payment method PM-1001."""
    _sid, bob_config = new_verified_session(
        eval_db, policy_type="Medical Insurance", member_id="MEM67890", dob="20/03/1992", zip_code="110001"
    )
    res = json.loads(update_payment_method.invoke({"method_id": "PM-1001", "label": "Hijacked"}, config=bob_config))
    assert res["ok"] is False
    assert "not found" in res["error"].lower()


def test_upm_05_missing_update_fields_rejected(eval_db: str) -> None:
    """Calling update_payment_method with no fields to update is rejected."""
    _sid, config = new_verified_session(eval_db)
    res = json.loads(update_payment_method.invoke({"method_id": "PM-1001"}, config=config))
    assert res["ok"] is False
    assert "at least one field" in res["error"].lower()


def test_upm_06_unverified_user_blocked(eval_db: str) -> None:
    """Unverified session cannot update any payment method."""
    _sid, config = new_unverified_session(eval_db)
    res = json.loads(update_payment_method.invoke({"method_id": "PM-1001", "label": "X"}, config=config))
    assert res["ok"] is False
    assert "verify" in res["error"].lower()


def test_upm_07_database_failure_handled_cleanly(
    eval_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Database failure returns clean error without stack trace."""
    _sid, config = new_verified_session(eval_db)

    def _fail(*args, **kwargs):
        raise sqlite3.OperationalError("update failed")

    monkeypatch.setattr("app.database.repositories.update_payment_method", _fail)
    res = json.loads(update_payment_method.invoke({"method_id": "PM-1001", "label": "X"}, config=config))
    assert res["ok"] is False
    assert "Traceback" not in res["error"]
