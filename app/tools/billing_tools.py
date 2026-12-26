"""LLM-callable tool wrappers that bind customer_id and session_id from RunnableConfig."""

import json
from typing import Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, tool
from pydantic import ValidationError as PydanticValidationError

from app.config import get_settings
from app.logging_config import get_logger
from app.services import billing_service, payment_method_service, session_service
from app.services.dtos import (
    AddPaymentMethodInput,
    AutoPayRequestInput,
    PaymentRequestInput,
    UpdatePaymentMethodInput,
)
from app.services.exceptions import BillingServiceError

logger = get_logger(__name__)


def _extract_context(config: RunnableConfig) -> tuple[str, str, str]:
    """Read customer_id, session_id, and db_path from server-side RunnableConfig."""
    configurable = config.get("configurable") or {}
    customer_id = str(configurable.get("customer_id", "")).strip()
    session_id = str(configurable.get("session_id", "")).strip()
    db_path = str(configurable.get("db_path") or get_settings().database_path)
    if not customer_id or not session_id:
        raise ValueError("Missing server-side customer_id or session_id in tool configuration.")
    return customer_id, session_id, db_path


def _ok(data: Any) -> str:
    return json.dumps({"ok": True, "data": data}, default=str)


def _err(message: str) -> str:
    return json.dumps({"ok": False, "error": message})


def _handle_tool_error(tool_name: str, exc: Exception) -> str:
    if isinstance(exc, (BillingServiceError, PydanticValidationError, ValueError)):
        logger.warning("Tool %s validation/domain error: %s", tool_name, exc)
        return _err(str(exc))
    logger.error("Tool %s unexpected failure: %s", tool_name, type(exc).__name__)
    return _err("Unable to complete this request right now due to a system issue. Please try again.")


@tool
def check_balance(config: RunnableConfig) -> str:
    """Check the customer's outstanding insurance premium balances, due dates, and policy status."""
    try:
        customer_id, session_id, db_path = _extract_context(config)
        balances = billing_service.check_balance(db_path, customer_id, session_id)
        return _ok([b.model_dump() for b in balances])
    except Exception as exc:
        return _handle_tool_error("check_balance", exc)


@tool
def get_payment_history(config: RunnableConfig) -> str:
    """Retrieve the customer's previous insurance premium payment transactions."""
    try:
        customer_id, session_id, db_path = _extract_context(config)
        history = billing_service.get_payment_history(db_path, customer_id, session_id)
        return _ok([item.model_dump() for item in history])
    except Exception as exc:
        return _handle_tool_error("get_payment_history", exc)


@tool
def list_payment_methods(config: RunnableConfig) -> str:
    """List the customer's saved masked payment methods (brand, last 4 digits, expiry, label)."""
    try:
        customer_id, _session_id, db_path = _extract_context(config)
        methods = payment_method_service.list_methods(db_path, customer_id)
        return _ok([m.model_dump() for m in methods])
    except Exception as exc:
        return _handle_tool_error("list_payment_methods", exc)


@tool
def add_payment_method(
    brand: str,
    last4: str,
    expiry_month: int,
    expiry_year: int,
    label: str,
    config: RunnableConfig,
    is_default: bool = False,
) -> str:
    """Register a new masked/tokenized dummy payment method (only last 4 digits, never full card or CVV)."""
    try:
        customer_id, session_id, db_path = _extract_context(config)
        dto = AddPaymentMethodInput(
            brand=brand,
            last4=last4,
            expiry_month=expiry_month,
            expiry_year=expiry_year,
            label=label,
            is_default=is_default,
        )
        created = payment_method_service.add_method(db_path, customer_id, session_id, dto)
        return _ok(created.model_dump())
    except Exception as exc:
        return _handle_tool_error("add_payment_method", exc)


@tool
def update_payment_method(
    method_id: str,
    config: RunnableConfig,
    expiry_month: int | None = None,
    expiry_year: int | None = None,
    label: str | None = None,
    is_default: bool | None = None,
) -> str:
    """Modify an existing payment method's expiry date, label, or default status."""
    try:
        customer_id, session_id, db_path = _extract_context(config)
        dto = UpdatePaymentMethodInput(
            method_id=method_id,
            expiry_month=expiry_month,
            expiry_year=expiry_year,
            label=label,
            is_default=is_default,
        )
        updated = payment_method_service.update_method(db_path, customer_id, session_id, dto)
        return _ok(updated.model_dump())
    except Exception as exc:
        return _handle_tool_error("update_payment_method", exc)


@tool
def request_payment(
    policy_id: str,
    amount: float,
    config: RunnableConfig,
    method_id: str | None = None,
) -> str:
    """Stage a pending premium payment request for explicit user confirmation. Does NOT execute payment."""
    try:
        customer_id, session_id, db_path = _extract_context(config)
        dto = PaymentRequestInput(policy_id=policy_id, amount=amount, method_id=method_id)
        pending = billing_service.request_payment_confirmation(db_path, customer_id, session_id, dto)
        return _ok(pending.model_dump())
    except Exception as exc:
        return _handle_tool_error("request_payment", exc)


@tool
def request_autopay(
    policy_id: str,
    config: RunnableConfig,
    method_id: str | None = None,
    day_of_month: int = 15,
) -> str:
    """Stage a pending AutoPay enrollment request for explicit user confirmation. Does NOT activate AutoPay."""
    try:
        customer_id, session_id, db_path = _extract_context(config)
        dto = AutoPayRequestInput(policy_id=policy_id, method_id=method_id, day_of_month=day_of_month)
        pending = billing_service.request_autopay_confirmation(db_path, customer_id, session_id, dto)
        return _ok(pending.model_dump())
    except Exception as exc:
        return _handle_tool_error("request_autopay", exc)


@tool
def get_wrapup_menu(config: RunnableConfig) -> str:
    """Get the remaining wrap-up menu options for this session (excludes completed modules except check_balance)."""
    try:
        _customer_id, session_id, db_path = _extract_context(config)
        menu = session_service.get_wrapup_menu(db_path, session_id)
        return _ok(menu.model_dump())
    except Exception as exc:
        return _handle_tool_error("get_wrapup_menu", exc)


ALL_BILLING_TOOLS: list[BaseTool] = [
    check_balance,
    get_payment_history,
    list_payment_methods,
    add_payment_method,
    update_payment_method,
    request_payment,
    request_autopay,
    get_wrapup_menu,
]
