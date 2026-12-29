"""Billing service: balance, history, two-step confirmed payments, and AutoPay."""

from datetime import datetime, timedelta, timezone
from typing import Final

from app.database import repositories as repo
from app.database.db import db_session
from app.logging_config import get_logger
from app.services.dtos import (
    AutoPayEnrollmentDTO,
    AutoPayRequestInput,
    PaymentHistoryItemDTO,
    PaymentReceiptDTO,
    PaymentRequestInput,
    PendingConfirmationDTO,
    PolicyBalanceDTO,
)
from app.services.exceptions import (
    ConfirmationExpiredError,
    ConfirmationRequiredError,
    DuplicatePaymentError,
    NotFoundError,
    ValidationError,
)

logger = get_logger(__name__)

DEFAULT_CONFIRMATION_TTL_MINUTES: Final[int] = 5
IST: Final[timezone] = timezone(timedelta(hours=5, minutes=30))


def _resolve_payment_method_id(conn, customer_id: str, requested_method_id: str | None) -> str:
    """Resolve and verify ownership of the requested or default payment method."""
    if requested_method_id is not None:
        method = repo.get_payment_method_by_id(conn, requested_method_id, customer_id)
        if method is None:
            raise NotFoundError("Payment method not found for this customer.")
        return str(method["method_id"])

    methods = repo.list_payment_methods(conn, customer_id)
    if not methods:
        raise ValidationError("No payment method on file. Please add a payment method first.")
    return str(methods[0]["method_id"])


def _is_expired(created_at_iso: str, ttl_minutes: int) -> bool:
    created_at = datetime.fromisoformat(created_at_iso)
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=IST)
    return datetime.now(IST) - created_at > timedelta(minutes=ttl_minutes)


def check_balance(
    db_path: str, customer_id: str, session_id: str, policy_type: str | None = None
) -> list[PolicyBalanceDTO]:
    """Retrieve outstanding premium balances and due dates for the session customer."""
    with db_session(db_path) as conn:
        policies = repo.get_policies_by_customer(conn, customer_id, policy_type=policy_type)
        if not policies:
            raise NotFoundError("No matching insurance policies found for this customer.")
        repo.add_completed_module(conn, session_id, "check_balance")
    return [PolicyBalanceDTO(**p) for p in policies]


def get_payment_history(
    db_path: str, customer_id: str, session_id: str, policy_type: str | None = None
) -> list[PaymentHistoryItemDTO]:
    """Retrieve previous payment transactions for the session customer."""
    with db_session(db_path) as conn:
        rows = repo.list_payments_by_customer(conn, customer_id, policy_type=policy_type)
        repo.add_completed_module(conn, session_id, "payment_history")
    return [PaymentHistoryItemDTO(**r) for r in rows]


def request_payment_confirmation(
    db_path: str,
    customer_id: str,
    session_id: str,
    data: PaymentRequestInput,
    ttl_minutes: int = DEFAULT_CONFIRMATION_TTL_MINUTES,
) -> PendingConfirmationDTO:
    """Validate and stage a payment request; execution requires separate confirmation."""
    with db_session(db_path, immediate=True) as conn:
        policy = repo.get_policy_by_id(conn, data.policy_id, customer_id)
        if policy is None:
            raise NotFoundError("Policy not found for this customer.")

        outstanding = float(policy["outstanding_balance"])
        if outstanding <= 0:
            raise ValidationError("This policy has no outstanding balance.")
        if data.amount > outstanding:
            raise ValidationError(
                f"Payment amount ({data.amount:.2f}) exceeds outstanding balance ({outstanding:.2f})."
            )

        method_id = _resolve_payment_method_id(conn, customer_id, data.method_id)
        method = repo.get_payment_method_by_id(conn, method_id, customer_id)
        assert method is not None

        conf = repo.create_pending_confirmation(
            conn,
            customer_id=customer_id,
            session_id=session_id,
            action_type="make_payment",
            payload={
                "policy_id": data.policy_id,
                "method_id": method_id,
                "amount": round(data.amount, 2),
            },
        )

    summary = (
        f"Pay ₹{data.amount:.2f} for policy {data.policy_id} "
        f"using {method['brand']} ending in {method['last4']}"
    )
    logger.info("Staged payment confirmation %s for customer %s", conf["confirmation_id"], customer_id)
    return PendingConfirmationDTO(
        confirmation_id=conf["confirmation_id"],
        action_type="make_payment",
        status=conf["status"],
        expires_in_minutes=ttl_minutes,
        summary=summary,
        payload=conf["payload"],
    )


def confirm_and_make_payment(
    db_path: str,
    customer_id: str,
    session_id: str,
    confirmation_id: str,
    ttl_minutes: int = DEFAULT_CONFIRMATION_TTL_MINUTES,
) -> PaymentReceiptDTO:
    """Execute a payment only for a valid, non-expired pending confirmation of the same customer/session."""
    with db_session(db_path, immediate=True) as conn:
        conf = repo.get_pending_confirmation(conn, confirmation_id, customer_id)
        if conf is None or conf["session_id"] != session_id or conf["action_type"] != "make_payment":
            raise ConfirmationRequiredError("Valid pending payment confirmation not found for this session.")

        if conf["status"] == "confirmed":
            raise DuplicatePaymentError("This payment confirmation has already been processed.")
        if conf["status"] != "pending":
            raise ConfirmationRequiredError(f"Confirmation is {conf['status']} and cannot be executed.")

        if _is_expired(conf["created_at"], ttl_minutes):
            repo.mark_confirmation_status(conn, confirmation_id, customer_id, "expired")
            raise ConfirmationExpiredError("Payment confirmation has expired. Please request a new payment.")

        claimed = repo.claim_pending_confirmation(
            conn,
            confirmation_id=confirmation_id,
            customer_id=customer_id,
            session_id=session_id,
            action_type="make_payment",
        )
        if not claimed:
            raise DuplicatePaymentError("This payment confirmation has already been processed.")

        payload = conf["payload"]
        policy_id = str(payload["policy_id"])
        method_id = str(payload["method_id"])
        amount = float(payload["amount"])

        policy = repo.get_policy_by_id(conn, policy_id, customer_id)
        if policy is None:
            raise NotFoundError("Policy not found for this customer.")
        outstanding = float(policy["outstanding_balance"])
        if amount <= 0 or amount > outstanding:
            raise ValidationError(
                f"Payment amount ({amount:.2f}) is invalid for outstanding balance ({outstanding:.2f})."
            )

        payment = repo.create_payment(
            conn,
            customer_id=customer_id,
            policy_id=policy_id,
            method_id=method_id,
            amount=amount,
            idempotency_key=confirmation_id,
        )
        new_balance = round(outstanding - amount, 2)
        updated = repo.update_policy_balance(conn, policy_id, customer_id, new_balance)
        if not updated:
            raise NotFoundError("Failed to update policy balance.")

        repo.add_completed_module(conn, session_id, "make_payment")

    logger.info(
        "Executed payment %s (confirmation=%s) for customer %s",
        payment["payment_id"],
        confirmation_id,
        customer_id,
    )
    return PaymentReceiptDTO(
        payment_id=payment["payment_id"],
        policy_id=policy_id,
        method_id=method_id,
        amount=amount,
        remaining_balance=new_balance,
        status=payment["status"],
        idempotency_key=payment["idempotency_key"],
        created_at=payment["created_at"],
    )


def request_autopay_confirmation(
    db_path: str,
    customer_id: str,
    session_id: str,
    data: AutoPayRequestInput,
    ttl_minutes: int = DEFAULT_CONFIRMATION_TTL_MINUTES,
) -> PendingConfirmationDTO:
    """Stage an AutoPay enrollment request awaiting explicit user confirmation."""
    with db_session(db_path, immediate=True) as conn:
        policy = repo.get_policy_by_id(conn, data.policy_id, customer_id)
        if policy is None:
            raise NotFoundError("Policy not found for this customer.")
        method_id = _resolve_payment_method_id(conn, customer_id, data.method_id)
        method = repo.get_payment_method_by_id(conn, method_id, customer_id)
        assert method is not None

        conf = repo.create_pending_confirmation(
            conn,
            customer_id=customer_id,
            session_id=session_id,
            action_type="enroll_autopay",
            payload={
                "policy_id": data.policy_id,
                "method_id": method_id,
                "day_of_month": data.day_of_month,
            },
        )

    summary = (
        f"Enroll AutoPay for policy {data.policy_id} on day {data.day_of_month} "
        f"using {method['brand']} ending in {method['last4']}"
    )
    logger.info("Staged AutoPay confirmation %s for customer %s", conf["confirmation_id"], customer_id)
    return PendingConfirmationDTO(
        confirmation_id=conf["confirmation_id"],
        action_type="enroll_autopay",
        status=conf["status"],
        expires_in_minutes=ttl_minutes,
        summary=summary,
        payload=conf["payload"],
    )


def confirm_autopay_enrollment(
    db_path: str,
    customer_id: str,
    session_id: str,
    confirmation_id: str,
    ttl_minutes: int = DEFAULT_CONFIRMATION_TTL_MINUTES,
) -> AutoPayEnrollmentDTO:
    """Execute AutoPay enrollment only after explicit user confirmation."""
    with db_session(db_path, immediate=True) as conn:
        conf = repo.get_pending_confirmation(conn, confirmation_id, customer_id)
        if conf is None or conf["session_id"] != session_id or conf["action_type"] != "enroll_autopay":
            raise ConfirmationRequiredError("Valid pending AutoPay confirmation not found for this session.")

        if conf["status"] == "confirmed":
            raise DuplicatePaymentError("This AutoPay confirmation has already been processed.")
        if conf["status"] != "pending":
            raise ConfirmationRequiredError(f"Confirmation is {conf['status']} and cannot be executed.")

        if _is_expired(conf["created_at"], ttl_minutes):
            repo.mark_confirmation_status(conn, confirmation_id, customer_id, "expired")
            raise ConfirmationExpiredError("AutoPay confirmation has expired. Please request again.")

        claimed = repo.claim_pending_confirmation(
            conn,
            confirmation_id=confirmation_id,
            customer_id=customer_id,
            session_id=session_id,
            action_type="enroll_autopay",
        )
        if not claimed:
            raise DuplicatePaymentError("This AutoPay confirmation has already been processed.")

        payload = conf["payload"]
        enrollment = repo.upsert_autopay_enrollment(
            conn,
            customer_id=customer_id,
            policy_id=str(payload["policy_id"]),
            method_id=str(payload["method_id"]),
            day_of_month=int(payload["day_of_month"]),
            idempotency_key=confirmation_id,
        )
        repo.add_completed_module(conn, session_id, "enroll_autopay")

    logger.info("Activated AutoPay %s for customer %s", enrollment["autopay_id"], customer_id)
    return AutoPayEnrollmentDTO(**enrollment)


def cancel_pending_confirmation(
    db_path: str, customer_id: str, session_id: str, confirmation_id: str
) -> bool:
    """Cancel a pending confirmation owned by the customer and session."""
    with db_session(db_path, immediate=True) as conn:
        conf = repo.get_pending_confirmation(conn, confirmation_id, customer_id)
        if conf is None or conf["session_id"] != session_id or conf["status"] != "pending":
            return False
        return repo.mark_confirmation_status(conn, confirmation_id, customer_id, "cancelled")


def get_pending_confirmation_for_session(
    db_path: str, customer_id: str, session_id: str, confirmation_id: str
) -> PendingConfirmationDTO:
    """Verify a pending confirmation belongs to the given customer and session."""
    with db_session(db_path) as conn:
        conf = repo.get_pending_confirmation(conn, confirmation_id, customer_id)
        if conf is None or conf["session_id"] != session_id or conf["status"] != "pending":
            raise NotFoundError("Pending confirmation not found for this session.")
        return PendingConfirmationDTO(
            confirmation_id=conf["confirmation_id"],
            action_type=conf["action_type"],
            status=conf["status"],
            expires_in_minutes=DEFAULT_CONFIRMATION_TTL_MINUTES,
            summary=f"{conf['action_type']} ({conf['confirmation_id']})",
            payload=conf["payload"],
        )
