"""Tests for Step 3: session, payment method, and billing services."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError as PydanticValidationError

from app.database.db import db_session, init_db
from app.database.seed import seed_synthetic_data
from app.services import billing_service, payment_method_service, session_service
from app.services.dtos import (
    AddPaymentMethodInput,
    AutoPayRequestInput,
    DemoLoginInput,
    PaymentRequestInput,
    UpdatePaymentMethodInput,
)
from app.services.exceptions import (
    ConfirmationExpiredError,
    ConfirmationRequiredError,
    DuplicatePaymentError,
    NotFoundError,
    UnauthorizedError,
    ValidationError,
)


@pytest.fixture()
def seeded_db(tmp_path: Path) -> str:
    """Create and seed an isolated SQLite database for service tests."""
    db_file = str(tmp_path / "services_test.db")
    init_db(db_file)
    seed_synthetic_data(db_file)
    return db_file


def _login_alice(db_path: str) -> str:
    session = session_service.login_demo_customer(
        db_path, DemoLoginInput(email="alice@example.com", policy_number="POL-1001")
    )
    return session.session_id


def test_demo_login_and_wrapup_menu_behavior(seeded_db: str) -> None:
    """Login succeeds for valid synthetic user and wrap-up menu keeps check_balance."""
    with pytest.raises(UnauthorizedError):
        session_service.login_demo_customer(
            seeded_db, DemoLoginInput(email="alice@example.com", policy_number="WRONG")
        )

    session_id = _login_alice(seeded_db)
    billing_service.check_balance(seeded_db, "CUST-1001", session_id)
    billing_service.get_payment_history(seeded_db, "CUST-1001", session_id)

    menu = session_service.get_wrapup_menu(seeded_db, session_id)
    assert "check_balance" in menu.available_modules
    assert "payment_history" not in menu.available_modules
    assert "make_payment" in menu.available_modules


def test_payment_method_add_and_ownership_enforced_on_update(seeded_db: str) -> None:
    """Adding and updating payment methods validates inputs and enforces customer ownership."""
    with pytest.raises(PydanticValidationError):
        AddPaymentMethodInput(brand="Visa", last4="12ab", expiry_month=12, expiry_year=2028, label="Bad")

    alice_session = _login_alice(seeded_db)
    bob_session = session_service.login_demo_customer(
        seeded_db, DemoLoginInput(email="bob@example.com", policy_number="POL-1002")
    ).session_id

    added = payment_method_service.add_method(
        seeded_db,
        "CUST-1001",
        alice_session,
        AddPaymentMethodInput(brand="Mastercard", last4="1111", expiry_month=6, expiry_year=2029, label="Spare"),
    )
    assert added.last4 == "1111"

    # Bob cannot update Alice's payment method
    with pytest.raises(NotFoundError):
        payment_method_service.update_method(
            seeded_db,
            "CUST-1002",
            bob_session,
            UpdatePaymentMethodInput(method_id=added.method_id, label="Hijacked"),
        )
    # Failed update must not mark Bob's wrap-up module as completed
    assert "update_payment_method" not in session_service.get_session_info(seeded_db, bob_session).completed_modules

    # Alice can update her own method
    updated = payment_method_service.update_method(
        seeded_db,
        "CUST-1001",
        alice_session,
        UpdatePaymentMethodInput(method_id=added.method_id, label="Updated Spare", is_default=True),
    )
    assert updated.label == "Updated Spare"
    assert updated.is_default is True


def test_payment_validation_and_session_isolation(seeded_db: str) -> None:
    """Payment rejects invalid amounts and confirmations from another session or customer."""
    alice_s1 = _login_alice(seeded_db)
    alice_s2 = _login_alice(seeded_db)

    with pytest.raises(PydanticValidationError):
        PaymentRequestInput(policy_id="POL-1001", amount=0)

    with pytest.raises(ValidationError):
        billing_service.request_payment_confirmation(
            seeded_db, "CUST-1001", alice_s1, PaymentRequestInput(policy_id="POL-1001", amount=999.0)
        )

    staged = billing_service.request_payment_confirmation(
        seeded_db, "CUST-1001", alice_s1, PaymentRequestInput(policy_id="POL-1001", amount=100.0)
    )

    # Another session of the same customer cannot execute alice_s1's confirmation
    with pytest.raises(ConfirmationRequiredError):
        billing_service.confirm_and_make_payment(seeded_db, "CUST-1001", alice_s2, staged.confirmation_id)

    # Another customer cannot execute it either
    with pytest.raises(ConfirmationRequiredError):
        billing_service.confirm_and_make_payment(seeded_db, "CUST-1002", alice_s1, staged.confirmation_id)


def test_payment_confirmation_expires_after_ttl(seeded_db: str) -> None:
    """Expired pending confirmations must be rejected."""
    session_id = _login_alice(seeded_db)
    staged = billing_service.request_payment_confirmation(
        seeded_db, "CUST-1001", session_id, PaymentRequestInput(policy_id="POL-1001", amount=50.0)
    )

    ist = timezone(timedelta(hours=5, minutes=30))
    expired_ts = (datetime.now(ist) - timedelta(minutes=10)).isoformat()
    with db_session(seeded_db) as conn:
        conn.execute(
            "UPDATE pending_confirmations SET created_at = ? WHERE confirmation_id = ?",
            (expired_ts, staged.confirmation_id),
        )

    with pytest.raises(ConfirmationExpiredError):
        billing_service.confirm_and_make_payment(
            seeded_db, "CUST-1001", session_id, staged.confirmation_id, ttl_minutes=5
        )


def test_parallel_payment_confirmation_never_double_charges(seeded_db: str) -> None:
    """Concurrent confirmations with the same confirmation_id must succeed only once."""
    session_id = _login_alice(seeded_db)
    staged = billing_service.request_payment_confirmation(
        seeded_db, "CUST-1001", session_id, PaymentRequestInput(policy_id="POL-1001", amount=100.0)
    )

    def _attempt() -> str:
        try:
            receipt = billing_service.confirm_and_make_payment(
                seeded_db, "CUST-1001", session_id, staged.confirmation_id
            )
            return f"ok:{receipt.payment_id}"
        except DuplicatePaymentError:
            return "duplicate"

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: _attempt(), range(4)))

    assert sum(1 for r in results if r.startswith("ok:")) == 1
    assert sum(1 for r in results if r == "duplicate") == 3

    balances = billing_service.check_balance(seeded_db, "CUST-1001", session_id)
    assert balances[0].outstanding_balance == 150.0


def test_payment_and_balance_update_are_atomic(seeded_db: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """If balance update fails, the payment insert must also roll back."""
    session_id = _login_alice(seeded_db)
    staged = billing_service.request_payment_confirmation(
        seeded_db, "CUST-1001", session_id, PaymentRequestInput(policy_id="POL-1001", amount=75.0)
    )
    before_history = billing_service.get_payment_history(seeded_db, "CUST-1001", session_id)

    def _fail_balance(*args, **kwargs) -> bool:
        raise RuntimeError("Simulated DB failure")

    monkeypatch.setattr("app.database.repositories.update_policy_balance", _fail_balance)

    with pytest.raises(RuntimeError, match="Simulated DB failure"):
        billing_service.confirm_and_make_payment(seeded_db, "CUST-1001", session_id, staged.confirmation_id)

    after_history = billing_service.get_payment_history(seeded_db, "CUST-1001", session_id)
    balances = billing_service.check_balance(seeded_db, "CUST-1001", session_id)
    assert len(after_history) == len(before_history)
    assert balances[0].outstanding_balance == 250.0


def test_autopay_requires_confirmation_and_is_idempotent(seeded_db: str) -> None:
    """AutoPay enrollment uses two-step confirmation and rejects duplicate confirmation."""
    session_id = _login_alice(seeded_db)
    staged = billing_service.request_autopay_confirmation(
        seeded_db, "CUST-1001", session_id, AutoPayRequestInput(policy_id="POL-1001", day_of_month=10)
    )
    enrollment = billing_service.confirm_autopay_enrollment(
        seeded_db, "CUST-1001", session_id, staged.confirmation_id
    )
    assert enrollment.status == "active"
    assert enrollment.day_of_month == 10
    assert enrollment.idempotency_key == staged.confirmation_id

    with pytest.raises(DuplicatePaymentError):
        billing_service.confirm_autopay_enrollment(
            seeded_db, "CUST-1001", session_id, staged.confirmation_id
        )


def test_request_payment_fails_when_no_payment_method_exists(seeded_db: str) -> None:
    """Requesting a payment without any saved payment method must raise ValidationError."""
    session_id = _login_alice(seeded_db)
    with db_session(seeded_db) as conn:
        conn.execute("DELETE FROM payments WHERE customer_id = 'CUST-1001'")
        conn.execute("DELETE FROM payment_methods WHERE customer_id = 'CUST-1001'")

    with pytest.raises(ValidationError, match="No payment method on file"):
        billing_service.request_payment_confirmation(
            seeded_db, "CUST-1001", session_id, PaymentRequestInput(policy_id="POL-1001", amount=50.0)
        )
