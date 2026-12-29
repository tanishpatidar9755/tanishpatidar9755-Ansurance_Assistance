"""Tests for Step 2: SQLite database schema, repositories, and Medical/Dental seeding."""

from pathlib import Path
import sqlite3

import pytest

from app.database.db import db_session, init_db
from app.database import repositories as repo
from app.database.seed import seed_synthetic_data


@pytest.fixture()
def temp_db(tmp_path: Path) -> str:
    """Create and seed an isolated temporary SQLite database."""
    db_file = str(tmp_path / "test_billing.db")
    init_db(db_file)
    seed_synthetic_data(db_file)
    return db_file


def test_seed_is_idempotent(temp_db: str) -> None:
    """Running seed_synthetic_data multiple times must not duplicate rows."""
    seed_synthetic_data(temp_db)
    with db_session(temp_db) as conn:
        policies = repo.get_policies_by_customer(conn, "CUST-1001")
        methods = repo.list_payment_methods(conn, "CUST-1001")
        payments = repo.list_payments_by_customer(conn, "CUST-1001")

    assert len(policies) == 2
    assert {p["policy_type"] for p in policies} == {"medical", "dental"}
    assert len(methods) == 1
    assert len(payments) == 2


def test_member_verification_medical_dental_and_invalid(temp_db: str) -> None:
    """Verification succeeds for matching Medical/Dental records and fails on invalid fields."""
    with db_session(temp_db) as conn:
        med = repo.verify_customer_and_policy(conn, "mem12345", "15/08/1998", "462001", "medical")
        den = repo.verify_customer_and_policy(conn, "MEM12345", "15/08/1998", "462001", "dental")
        bad_id = repo.verify_customer_and_policy(conn, "MEM99999", "15/08/1998", "462001", "medical")
        bad_dob = repo.verify_customer_and_policy(conn, "MEM12345", "01/01/1990", "462001", "medical")
        bad_zip = repo.verify_customer_and_policy(conn, "MEM12345", "15/08/1998", "000000", "medical")

    assert med is not None and med[1]["policy_id"] == "POL-MED-1001"
    assert den is not None and den[1]["policy_id"] == "POL-DEN-1001"
    assert bad_id is None
    assert bad_dob is None
    assert bad_zip is None


def test_payment_method_create_and_owner_scoped_update(temp_db: str) -> None:
    """Creating and updating a payment method respects ownership and stores only masked data."""
    with db_session(temp_db) as conn:
        created = repo.create_payment_method(
            conn,
            customer_id="CUST-1001",
            brand="RuPay",
            last4="9876",
            expiry_month=10,
            expiry_year=2029,
            token="tok_demo_rupay_9876",
            label="Backup Card",
            is_default=True,
        )
        assert created["last4"] == "9876"
        assert created["is_default"] == 1

        blocked = repo.update_payment_method(
            conn, method_id=created["method_id"], customer_id="CUST-1002", label="Hijacked"
        )
        assert blocked is None

        updated = repo.update_payment_method(
            conn, method_id=created["method_id"], customer_id="CUST-1001", label="Travel Card"
        )
        assert updated is not None
        assert updated["label"] == "Travel Card"


def test_payment_idempotency_key_enforced_in_db(temp_db: str) -> None:
    """Duplicate idempotency_key must be rejected at the database level."""
    with db_session(temp_db) as conn:
        repo.create_payment(
            conn,
            customer_id="CUST-1001",
            policy_id="POL-MED-1001",
            method_id="PM-1001",
            amount=100.0,
            idempotency_key="CONF-UNIQUE-1",
        )
        with pytest.raises(sqlite3.IntegrityError):
            repo.create_payment(
                conn,
                customer_id="CUST-1001",
                policy_id="POL-MED-1001",
                method_id="PM-1001",
                amount=100.0,
                idempotency_key="CONF-UNIQUE-1",
            )


def test_pending_confirmation_and_session_binding(temp_db: str) -> None:
    """Anonymous sessions bind to a verified customer and track completed modules."""
    with db_session(temp_db) as conn:
        session = repo.create_session(conn)
        assert session["customer_id"] is None

        bound = repo.bind_verified_session(
            conn, session["session_id"], "CUST-1001", "medical", "POL-MED-1001"
        )
        assert bound is not None
        assert bound["customer_id"] == "CUST-1001"
        assert bound["verified_policy_type"] == "medical"

        conf = repo.create_pending_confirmation(
            conn,
            customer_id="CUST-1001",
            session_id=session["session_id"],
            action_type="make_payment",
            payload={"policy_id": "POL-MED-1001", "method_id": "PM-1001", "amount": 250.0},
        )
        assert conf["status"] == "pending"
        assert repo.mark_confirmation_status(conn, conf["confirmation_id"], "CUST-1001", "confirmed")

        modules = repo.add_completed_module(conn, session["session_id"], "make_payment")
        modules_again = repo.add_completed_module(conn, session["session_id"], "make_payment")
        assert modules == ["make_payment"]
        assert modules_again == ["make_payment"]
