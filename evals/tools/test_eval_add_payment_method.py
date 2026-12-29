"""Tool-wise evaluation for Add Payment Method."""

import json
import sqlite3

import pytest

from app.database.db import db_session
from app.tools import add_payment_method, list_payment_methods
from evals.tools.conftest import new_unverified_session, new_verified_session


def test_apm_01_add_valid_dummy_debit_card(eval_db: str) -> None:
    """Verified member can add a masked dummy debit card."""
    _sid, config = new_verified_session(eval_db)
    res = json.loads(
        add_payment_method.invoke(
            {"brand": "Visa Debit", "last4": "1234", "expiry_month": 5, "expiry_year": 2029, "label": "Debit Card"},
            config=config,
        )
    )
    assert res["ok"] is True
    assert res["data"]["last4"] == "1234"


def test_apm_02_add_credit_card_and_set_default(eval_db: str) -> None:
    """Verified member can add a dummy credit card and mark it default."""
    _sid, config = new_verified_session(eval_db)
    res = json.loads(
        add_payment_method.invoke(
            {
                "brand": "Mastercard Credit",
                "last4": "5678",
                "expiry_month": 9,
                "expiry_year": 2030,
                "label": "Credit Card",
                "is_default": True,
            },
            config=config,
        )
    )
    assert res["ok"] is True
    assert res["data"]["is_default"] is True


def test_apm_03_add_bank_account_masked(eval_db: str) -> None:
    """Verified member can add a masked bank-account-style dummy payment method."""
    _sid, config = new_verified_session(eval_db)
    res = json.loads(
        add_payment_method.invoke(
            {"brand": "ACH Bank", "last4": "4321", "expiry_month": 12, "expiry_year": 2032, "label": "Checking"},
            config=config,
        )
    )
    assert res["ok"] is True
    assert res["data"]["brand"] == "ACH Bank"


def test_apm_04_invalid_last4_and_expiry_rejected(eval_db: str) -> None:
    """Non-4-digit last4 or out-of-range expiry is rejected."""
    _sid, config = new_verified_session(eval_db)
    bad_last4 = json.loads(
        add_payment_method.invoke(
            {"brand": "Visa", "last4": "12345", "expiry_month": 5, "expiry_year": 2029, "label": "Bad"},
            config=config,
        )
    )
    assert bad_last4["ok"] is False

    bad_month = json.loads(
        add_payment_method.invoke(
            {"brand": "Visa", "last4": "1234", "expiry_month": 13, "expiry_year": 2029, "label": "Bad"},
            config=config,
        )
    )
    assert bad_month["ok"] is False


def test_apm_05_missing_required_fields_rejected(eval_db: str) -> None:
    """Empty brand or label is rejected by Pydantic validation."""
    _sid, config = new_verified_session(eval_db)
    res = json.loads(
        add_payment_method.invoke(
            {"brand": "", "last4": "1234", "expiry_month": 5, "expiry_year": 2029, "label": ""},
            config=config,
        )
    )
    assert res["ok"] is False


def test_apm_06_no_sensitive_cvv_or_full_card_stored_in_db(eval_db: str) -> None:
    """Database schema and stored rows must never contain CVV or full card numbers."""
    _sid, config = new_verified_session(eval_db)
    add_payment_method.invoke(
        {"brand": "RuPay", "last4": "9999", "expiry_month": 7, "expiry_year": 2029, "label": "RuPay"},
        config=config,
    )
    with db_session(eval_db) as conn:
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(payment_methods);").fetchall()]
        assert "cvv" not in cols
        assert "card_number" not in cols
        methods = json.loads(list_payment_methods.invoke({}, config=config))["data"]
        assert any(m["last4"] == "9999" for m in methods)


def test_apm_07_unverified_member_blocked(eval_db: str) -> None:
    """Unverified session cannot add a payment method."""
    _sid, config = new_unverified_session(eval_db)
    res = json.loads(
        add_payment_method.invoke(
            {"brand": "Visa", "last4": "1234", "expiry_month": 5, "expiry_year": 2029, "label": "Card"},
            config=config,
        )
    )
    assert res["ok"] is False
    assert "verify" in res["error"].lower()


def test_apm_08_database_failure_handled_cleanly(
    eval_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Database failure returns clean error without stack trace."""
    _sid, config = new_verified_session(eval_db)

    def _fail(*args, **kwargs):
        raise sqlite3.OperationalError("write failed")

    monkeypatch.setattr("app.database.repositories.create_payment_method", _fail)
    res = json.loads(
        add_payment_method.invoke(
            {"brand": "Visa", "last4": "1234", "expiry_month": 5, "expiry_year": 2029, "label": "Card"},
            config=config,
        )
    )
    assert res["ok"] is False
    assert "Traceback" not in res["error"]
