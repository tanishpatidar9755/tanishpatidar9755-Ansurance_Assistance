"""Service for managing masked/tokenized customer payment methods."""

import uuid

from app.database import repositories as repo
from app.database.db import db_session
from app.logging_config import get_logger
from app.services.dtos import (
    AddPaymentMethodInput,
    PaymentMethodDTO,
    UpdatePaymentMethodInput,
)
from app.services.exceptions import NotFoundError, ValidationError

logger = get_logger(__name__)


def _to_dto(row: dict[str, object]) -> PaymentMethodDTO:
    return PaymentMethodDTO(
        method_id=str(row["method_id"]),
        brand=str(row["brand"]),
        last4=str(row["last4"]),
        expiry_month=int(row["expiry_month"]),  # type: ignore[arg-type]
        expiry_year=int(row["expiry_year"]),  # type: ignore[arg-type]
        label=str(row["label"]),
        is_default=bool(row["is_default"]),
    )


def list_methods(db_path: str, customer_id: str) -> list[PaymentMethodDTO]:
    """List all masked payment methods belonging to a customer."""
    with db_session(db_path) as conn:
        rows = repo.list_payment_methods(conn, customer_id)
    return [_to_dto(r) for r in rows]


def add_method(
    db_path: str, customer_id: str, session_id: str, data: AddPaymentMethodInput
) -> PaymentMethodDTO:
    """Register a simulated tokenized payment method and mark module completed on success."""
    simulated_token = f"tok_demo_{data.brand.lower().replace(' ', '_')}_{data.last4}_{uuid.uuid4().hex[:6]}"
    with db_session(db_path, immediate=True) as conn:
        created = repo.create_payment_method(
            conn,
            customer_id=customer_id,
            brand=data.brand.strip(),
            last4=data.last4,
            expiry_month=data.expiry_month,
            expiry_year=data.expiry_year,
            token=simulated_token,
            label=data.label.strip(),
            is_default=data.is_default,
        )
        repo.add_completed_module(conn, session_id, "add_payment_method")
    logger.info("Added payment method %s (last4=%s) for customer %s", created["method_id"], data.last4, customer_id)
    return _to_dto(created)


def update_method(
    db_path: str, customer_id: str, session_id: str, data: UpdatePaymentMethodInput
) -> PaymentMethodDTO:
    """Update an existing payment method after verifying it belongs to the session customer."""
    if (
        data.expiry_month is None
        and data.expiry_year is None
        and data.label is None
        and data.is_default is None
    ):
        raise ValidationError("Provide at least one field to update.")

    with db_session(db_path, immediate=True) as conn:
        updated = repo.update_payment_method(
            conn,
            method_id=data.method_id,
            customer_id=customer_id,
            expiry_month=data.expiry_month,
            expiry_year=data.expiry_year,
            label=data.label.strip() if data.label is not None else None,
            is_default=data.is_default,
        )
        if updated is None:
            raise NotFoundError("Payment method not found for this customer.")
        repo.add_completed_module(conn, session_id, "update_payment_method")

    logger.info("Updated payment method %s for customer %s", data.method_id, customer_id)
    return _to_dto(updated)
