"""Tool-wise evaluation for Wrap-up Menu."""

import json

from app.tools import (
    add_payment_method,
    check_balance,
    get_payment_history,
    get_wrapup_menu,
    request_payment,
)
from evals.tools.conftest import new_unverified_session, new_verified_session


def test_wm_01_all_features_displayed_at_beginning(eval_db: str) -> None:
    """New session starts with all 6 modules available."""
    _sid, config = new_verified_session(eval_db)
    menu = json.loads(get_wrapup_menu.invoke({}, config=config))["data"]
    assert set(menu["available_modules"]) == {
        "check_balance",
        "make_payment",
        "payment_history",
        "add_payment_method",
        "enroll_autopay",
        "update_payment_method",
    }
    assert menu["completed_modules"] == []


def test_wm_02_completed_feature_removed_from_menu(eval_db: str) -> None:
    """Completing payment_history or add_payment_method removes it from available_modules."""
    _sid, config = new_verified_session(eval_db)
    get_payment_history.invoke({}, config=config)
    add_payment_method.invoke(
        {"brand": "Visa", "last4": "4321", "expiry_month": 8, "expiry_year": 2029, "label": "Card"},
        config=config,
    )
    menu = json.loads(get_wrapup_menu.invoke({}, config=config))["data"]
    assert "payment_history" not in menu["available_modules"]
    assert "add_payment_method" not in menu["available_modules"]


def test_wm_03_check_balance_always_stays_available(eval_db: str) -> None:
    """check_balance remains in available_modules even after it is run."""
    _sid, config = new_verified_session(eval_db)
    check_balance.invoke({}, config=config)
    menu = json.loads(get_wrapup_menu.invoke({}, config=config))["data"]
    assert "check_balance" in menu["available_modules"]


def test_wm_04_failed_or_pending_operation_does_not_mark_completed(eval_db: str) -> None:
    """Failed tool call or unconfirmed payment staging must NOT remove make_payment from menu."""
    _sid, config = new_verified_session(eval_db)
    request_payment.invoke({"policy_id": "POL-MED-1001", "amount": 9999.0}, config=config)
    request_payment.invoke({"policy_id": "POL-MED-1001", "amount": 50.0}, config=config)
    menu = json.loads(get_wrapup_menu.invoke({}, config=config))["data"]
    assert "make_payment" in menu["available_modules"]


def test_wm_05_completed_state_maintained_across_turns(eval_db: str) -> None:
    """Completed modules persist across multiple tool invocations in the same session."""
    _sid, config = new_verified_session(eval_db)
    get_payment_history.invoke({}, config=config)
    m1 = json.loads(get_wrapup_menu.invoke({}, config=config))["data"]
    assert "payment_history" in m1["completed_modules"]
    check_balance.invoke({}, config=config)
    m2 = json.loads(get_wrapup_menu.invoke({}, config=config))["data"]
    assert "payment_history" in m2["completed_modules"]


def test_wm_06_new_conversation_resets_menu_state(eval_db: str) -> None:
    """A new session starts with a fresh, empty completed_modules list."""
    _sid1, cfg1 = new_verified_session(eval_db)
    get_payment_history.invoke({}, config=cfg1)

    _sid2, cfg2 = new_unverified_session(eval_db)
    menu2 = json.loads(get_wrapup_menu.invoke({}, config=cfg2))["data"]
    assert menu2["completed_modules"] == []
    assert len(menu2["available_modules"]) == 6
