"""Tests for Step 3: login-free verification, payment method, and billing services."""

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
    MemberVerificationInput,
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


def _verify_alice(db_path: str, policy_type: str = "Medical Insurance") -> str:
    session = session_service.create_anonymous_session(db_path)
    session_service.verify_and_bind_session(
        db_path,
        session.session_id,
        MemberVerificationInput(
            policy_type=policy_type,
            member_id="MEM12345",
            dob="15/08/1998",
            zip_code="462001",
        ),
    )
    return session.session_id


def test_verification_medical_dental_and_invalid_inputs(seeded_db: str) -> None:
    """Conversational verification supports Medical & Dental and rejects invalid details."""
    s1 = session_service.create_anonymous_session(seeded_db)
    with pytest.raises(UnauthorizedError):
        session_service.require_verified_session(seeded_db, s1.session_id)

    # Invalid Member ID / DOB / ZIP
    with pytest.raises(UnauthorizedError):
        session_service.verify_and_bind_session(
            seeded_db,
            s1.session_id,
            MemberVerificationInput(
                policy_type="Medical Insurance", member_id="WRONG", dob="15/08/1998", zip_code="462001"
            ),
        )
    with pytest.raises(UnauthorizedError):
        session_service.verify_and_bind_session(
            seeded_db,
            s1.session_id,
            MemberVerificationInput(
                policy_type="Medical Insurance", member_id="MEM12345", dob="01/01/1990", zip_code="462001"
            ),
        )
    with pytest.raises(UnauthorizedError):
        session_service.verify_and_bind_session(
            seeded_db,
            s1.session_id,
            MemberVerificationInput(
                policy_type="Dental Insurance", member_id="MEM12345", dob="15/08/1998", zip_code="999999"
            ),
        )

    # Valid Medical & Dental verification
    med_res = session_service.verify_and_bind_session(
        seeded_db,
        s1.session_id,
        MemberVerificationInput(
            policy_type="Medical Insurance", member_id="MEM12345", dob="15/08/1998", zip_code="462001"
        ),
    )
    assert med_res.verified is True
    assert med_res.policy_type == "medical"
    assert med_res.policy.outstanding_balance == 250.0

    s2 = _verify_alice(seeded_db, policy_type="Dental Insurance")
    den_bal = billing_service.check_balance(seeded_db, "CUST-1001", s2, policy_type="dental")
    assert den_bal[0].policy_id == "POL-DEN-1001"
    assert den_bal[0].outstanding_balance == 120.0


def test_wrapup_menu_behavior(seeded_db: str) -> None:
    """Wrap-up menu excludes completed modules except check_balance."""
    session_id = _verify_alice(seeded_db)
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

    alice_session = _verify_alice(seeded_db)
    bob_s = session_service.create_anonymous_session(seeded_db)
    session_service.verify_and_bind_session(
        seeded_db,
        bob_s.session_id,
        MemberVerificationInput(
            policy_type="Medical Insurance", member_id="MEM67890", dob="20/03/1992", zip_code="110001"
        ),
    )

    added = payment_method_service.add_method(
        seeded_db,
        "CUST-1001",
        alice_session,
        AddPaymentMethodInput(brand="Mastercard", last4="1111", expiry_month=6, expiry_year=2029, label="Spare"),
    )
    assert added.last4 == "1111"

    with pytest.raises(NotFoundError):
        payment_method_service.update_method(
            seeded_db,
            "CUST-1002",
            bob_s.session_id,
            UpdatePaymentMethodInput(method_id=added.method_id, label="Hijacked"),
        )
    assert "update_payment_method" not in session_service.get_session_info(seeded_db, bob_s.session_id).completed_modules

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
    alice_s1 = _verify_alice(seeded_db)
    alice_s2 = _verify_alice(seeded_db)

    with pytest.raises(PydanticValidationError):
        PaymentRequestInput(policy_id="POL-MED-1001", amount=0)

    with pytest.raises(ValidationError):
        billing_service.request_payment_confirmation(
            seeded_db, "CUST-1001", alice_s1, PaymentRequestInput(policy_id="POL-MED-1001", amount=999.0)
        )

    staged = billing_service.request_payment_confirmation(
        seeded_db, "CUST-1001", alice_s1, PaymentRequestInput(policy_id="POL-MED-1001", amount=100.0)
    )

    with pytest.raises(ConfirmationRequiredError):
        billing_service.confirm_and_make_payment(seeded_db, "CUST-1001", alice_s2, staged.confirmation_id)

    with pytest.raises(ConfirmationRequiredError):
        billing_service.confirm_and_make_payment(seeded_db, "CUST-1002", alice_s1, staged.confirmation_id)


def test_payment_confirmation_expires_after_ttl(seeded_db: str) -> None:
    """Expired pending confirmations must be rejected."""
    session_id = _verify_alice(seeded_db)
    staged = billing_service.request_payment_confirmation(
        seeded_db, "CUST-1001", session_id, PaymentRequestInput(policy_id="POL-MED-1001", amount=50.0)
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
    session_id = _verify_alice(seeded_db)
    staged = billing_service.request_payment_confirmation(
        seeded_db, "CUST-1001", session_id, PaymentRequestInput(policy_id="POL-MED-1001", amount=100.0)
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

    balances = billing_service.check_balance(seeded_db, "CUST-1001", session_id, policy_type="medical")
    assert balances[0].outstanding_balance == 150.0


def test_payment_and_balance_update_are_atomic(seeded_db: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """If balance update fails, the payment insert must also roll back."""
    session_id = _verify_alice(seeded_db)
    staged = billing_service.request_payment_confirmation(
        seeded_db, "CUST-1001", session_id, PaymentRequestInput(policy_id="POL-MED-1001", amount=75.0)
    )
    before_history = billing_service.get_payment_history(seeded_db, "CUST-1001", session_id)

    def _fail_balance(*args, **kwargs) -> bool:
        raise RuntimeError("Simulated DB failure")

    monkeypatch.setattr("app.database.repositories.update_policy_balance", _fail_balance)

    with pytest.raises(RuntimeError, match="Simulated DB failure"):
        billing_service.confirm_and_make_payment(seeded_db, "CUST-1001", session_id, staged.confirmation_id)

    after_history = billing_service.get_payment_history(seeded_db, "CUST-1001", session_id)
    balances = billing_service.check_balance(seeded_db, "CUST-1001", session_id, policy_type="medical")
    assert len(after_history) == len(before_history)
    assert balances[0].outstanding_balance == 250.0


def test_autopay_requires_confirmation_and_is_idempotent(seeded_db: str) -> None:
    """AutoPay enrollment uses two-step confirmation and rejects duplicate confirmation."""
    session_id = _verify_alice(seeded_db)
    staged = billing_service.request_autopay_confirmation(
        seeded_db, "CUST-1001", session_id, AutoPayRequestInput(policy_id="POL-MED-1001", day_of_month=10)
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
    session_id = _verify_alice(seeded_db)
    with db_session(seeded_db) as conn:
        conn.execute("DELETE FROM payments WHERE customer_id = 'CUST-1001'")
        conn.execute("DELETE FROM payment_methods WHERE customer_id = 'CUST-1001'")

    with pytest.raises(ValidationError, match="No payment method on file"):
        billing_service.request_payment_confirmation(
            seeded_db, "CUST-1001", session_id, PaymentRequestInput(policy_id="POL-MED-1001", amount=50.0)
        )
