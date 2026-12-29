"""Tests for Step 4: LLM-callable tool wrappers and conversational verification."""

import json
from pathlib import Path

import pytest

from app.database.db import init_db
from app.database.seed import seed_synthetic_data
from app.services import billing_service, session_service
from app.tools import (
    ALL_BILLING_TOOLS,
    add_payment_method,
    check_balance,
    get_payment_history,
    get_wrapup_menu,
    list_payment_methods,
    request_autopay,
    request_payment,
    update_payment_method,
    verify_member_identity,
)


@pytest.fixture()
def tool_env(tmp_path: Path) -> tuple[str, dict]:
    """Create a seeded DB and a RunnableConfig bound to an unverified anonymous session."""
    db_file = str(tmp_path / "tools_test.db")
    init_db(db_file)
    seed_synthetic_data(db_file)
    session = session_service.create_anonymous_session(db_file)
    config = {
        "configurable": {
            "session_id": session.session_id,
            "db_path": db_file,
        }
    }
    return db_file, config


def test_tools_never_expose_customer_or_session_id_to_llm() -> None:
    """No tool schema may accept customer_id, session_id, or db_path from the LLM."""
    forbidden = {"customer_id", "session_id", "db_path", "config"}
    for t in ALL_BILLING_TOOLS:
        schema_fields = set(t.args.keys())
        assert forbidden.isdisjoint(schema_fields), f"Tool {t.name} exposes {schema_fields & forbidden}"


def test_no_confirmation_or_execution_tool_exists() -> None:
    """LLM tools must never include payment/AutoPay confirmation or execution."""
    names = {t.name for t in ALL_BILLING_TOOLS}
    assert "confirm_and_make_payment" not in names
    assert "confirm_autopay_enrollment" not in names
    assert "verify_member_identity" in names
    assert "request_payment" in names
    assert "request_autopay" in names


def test_billing_tools_blocked_before_verification(tool_env: tuple[str, dict]) -> None:
    """Policy details and billing tools must be blocked until member verification succeeds."""
    _db_file, config = tool_env
    res = json.loads(check_balance.invoke({}, config=config))
    assert res["ok"] is False
    assert "verify" in res["error"].lower()


def test_verify_and_use_medical_and_dental_tools(tool_env: tuple[str, dict]) -> None:
    """After verify_member_identity, Medical/Dental balance, history, and card tools work."""
    _db_file, config = tool_env

    verified = json.loads(
        verify_member_identity.invoke(
            {
                "policy_type": "Medical Insurance",
                "member_id": "MEM12345",
                "dob": "15/08/1998",
                "zip_code": "462001",
            },
            config=config,
        )
    )
    assert verified["ok"] is True
    assert verified["data"]["policy_type"] == "medical"

    bal_med = json.loads(check_balance.invoke({}, config=config))
    assert bal_med["ok"] is True
    assert bal_med["data"][0]["outstanding_balance"] == 250.0

    bal_den = json.loads(check_balance.invoke({"policy_type": "Dental Insurance"}, config=config))
    assert bal_den["ok"] is True
    assert bal_den["data"][0]["outstanding_balance"] == 120.0

    hist = json.loads(get_payment_history.invoke({}, config=config))
    assert hist["ok"] is True
    assert len(hist["data"]) == 1

    added = json.loads(
        add_payment_method.invoke(
            {
                "brand": "Mastercard",
                "last4": "8888",
                "expiry_month": 11,
                "expiry_year": 2029,
                "label": "Backup MC",
            },
            config=config,
        )
    )
    assert added["ok"] is True
    method_id = added["data"]["method_id"]

    updated = json.loads(
        update_payment_method.invoke({"method_id": method_id, "label": "Primary Backup"}, config=config)
    )
    assert updated["ok"] is True
    assert updated["data"]["label"] == "Primary Backup"

    methods = json.loads(list_payment_methods.invoke({}, config=config))
    assert len(methods["data"]) == 2

    menu = json.loads(get_wrapup_menu.invoke({}, config=config))
    assert "check_balance" in menu["data"]["available_modules"]
    assert "add_payment_method" not in menu["data"]["available_modules"]


def test_request_payment_and_autopay_only_stage_pending(tool_env: tuple[str, dict]) -> None:
    """request_payment and request_autopay must NOT deduct balance or activate AutoPay."""
    db_file, config = tool_env
    session_id = config["configurable"]["session_id"]

    verify_member_identity.invoke(
        {
            "policy_type": "Medical Insurance",
            "member_id": "MEM12345",
            "dob": "15/08/1998",
            "zip_code": "462001",
        },
        config=config,
    )

    pay_req = json.loads(request_payment.invoke({"policy_id": "POL-MED-1001", "amount": 100.0}, config=config))
    assert pay_req["ok"] is True
    assert pay_req["data"]["status"] == "pending"

    balances = billing_service.check_balance(db_file, "CUST-1001", session_id, policy_type="medical")
    assert balances[0].outstanding_balance == 250.0

    auto_req = json.loads(request_autopay.invoke({"policy_id": "POL-MED-1001", "day_of_month": 5}, config=config))
    assert auto_req["ok"] is True
    assert auto_req["data"]["status"] == "pending"


def test_tool_domain_errors_return_clean_messages(tool_env: tuple[str, dict]) -> None:
    """Invalid inputs or missing config return clean JSON errors without tracebacks."""
    _db_file, config = tool_env
    verify_member_identity.invoke(
        {
            "policy_type": "Medical Insurance",
            "member_id": "MEM12345",
            "dob": "15/08/1998",
            "zip_code": "462001",
        },
        config=config,
    )

    too_much = json.loads(request_payment.invoke({"policy_id": "POL-MED-1001", "amount": 999.0}, config=config))
    assert too_much["ok"] is False
    assert "exceeds outstanding balance" in too_much["error"]
    assert "Traceback" not in too_much["error"]

    missing_cfg = json.loads(check_balance.invoke({}, config={"configurable": {}}))
    assert missing_cfg["ok"] is False
    assert "Missing server-side" in missing_cfg["error"]
