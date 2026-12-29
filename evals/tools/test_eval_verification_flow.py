"""Tool-wise evaluation for Conversational Verification Flow."""

import json
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, SystemMessage, ToolMessage

from app.agent import BillingAgentRunner
from app.services import session_service
from app.tools import check_balance, verify_member_identity
from evals.tools.conftest import new_unverified_session


def test_vf_01_select_medical_insurance(eval_db: str) -> None:
    """Selecting Medical Insurance binds Medical policy to the session."""
    sid, config = new_unverified_session(eval_db)
    res = json.loads(
        verify_member_identity.invoke(
            {"policy_type": "Medical Insurance", "member_id": "MEM12345", "dob": "15/08/1998", "zip_code": "462001"},
            config=config,
        )
    )
    assert res["ok"] is True
    info = session_service.get_session_info(eval_db, sid)
    assert info.is_verified is True
    assert info.verified_policy_type == "medical"


def test_vf_02_select_dental_insurance(eval_db: str) -> None:
    """Selecting Dental Insurance binds Dental policy to the session."""
    sid, config = new_unverified_session(eval_db)
    res = json.loads(
        verify_member_identity.invoke(
            {"policy_type": "Dental Insurance", "member_id": "MEM12345", "dob": "15/08/1998", "zip_code": "462001"},
            config=config,
        )
    )
    assert res["ok"] is True
    info = session_service.get_session_info(eval_db, sid)
    assert info.verified_policy_type == "dental"


def test_vf_03_incorrect_member_id(eval_db: str) -> None:
    """Incorrect Member ID keeps session unverified."""
    sid, config = new_unverified_session(eval_db)
    res = json.loads(
        verify_member_identity.invoke(
            {"policy_type": "Medical Insurance", "member_id": "WRONG1", "dob": "15/08/1998", "zip_code": "462001"},
            config=config,
        )
    )
    assert res["ok"] is False
    assert session_service.get_session_info(eval_db, sid).is_verified is False


def test_vf_04_incorrect_dob(eval_db: str) -> None:
    """Incorrect DOB keeps session unverified."""
    sid, config = new_unverified_session(eval_db)
    res = json.loads(
        verify_member_identity.invoke(
            {"policy_type": "Medical Insurance", "member_id": "MEM12345", "dob": "01/01/2000", "zip_code": "462001"},
            config=config,
        )
    )
    assert res["ok"] is False
    assert session_service.get_session_info(eval_db, sid).is_verified is False


def test_vf_05_incorrect_zip_code(eval_db: str) -> None:
    """Incorrect ZIP Code keeps session unverified."""
    sid, config = new_unverified_session(eval_db)
    res = json.loads(
        verify_member_identity.invoke(
            {"policy_type": "Medical Insurance", "member_id": "MEM12345", "dob": "15/08/1998", "zip_code": "123456"},
            config=config,
        )
    )
    assert res["ok"] is False
    assert session_service.get_session_info(eval_db, sid).is_verified is False


def test_vf_06_skipped_required_field_rejected(eval_db: str) -> None:
    """Skipping ZIP or DOB fails validation without leaking policy info."""
    _sid, config = new_unverified_session(eval_db)
    res = json.loads(
        verify_member_identity.invoke(
            {"policy_type": "Medical Insurance", "member_id": "MEM12345", "dob": "15/08/1998", "zip_code": ""},
            config=config,
        )
    )
    assert res["ok"] is False


def test_vf_07_change_policy_type_during_conversation(eval_db: str) -> None:
    """Member verified on Medical can switch to Dental Insurance in the same session."""
    sid, config = new_unverified_session(eval_db)
    verify_member_identity.invoke(
        {"policy_type": "Medical Insurance", "member_id": "MEM12345", "dob": "15/08/1998", "zip_code": "462001"},
        config=config,
    )
    den = json.loads(check_balance.invoke({"policy_type": "Dental Insurance"}, config=config))
    assert den["ok"] is True
    assert den["data"][0]["policy_type"] == "dental"
    assert den["data"][0]["outstanding_balance"] == 120.0
    assert session_service.get_session_info(eval_db, sid).customer_id == "CUST-1001"


def test_vf_08_details_in_different_format_or_order(eval_db: str) -> None:
    """DOB with hyphens (15-08-1998) and lowercase member_id normalize cleanly."""
    _sid, config = new_unverified_session(eval_db)
    res = json.loads(
        verify_member_identity.invoke(
            {"policy_type": "medical", "member_id": "mem12345", "dob": "15-08-1998", "zip_code": "462001"},
            config=config,
        )
    )
    assert res["ok"] is True


def test_vf_09_access_policy_before_verification_blocked(eval_db: str) -> None:
    """Attempting to check balance before verification is blocked."""
    _sid, config = new_unverified_session(eval_db)
    bal = json.loads(check_balance.invoke({}, config=config))
    assert bal["ok"] is False
    assert "verify" in bal["error"].lower()


def test_vf_10_multi_turn_state_and_thread_isolation(eval_db: str) -> None:
    """Multi-turn state is retained per session_id and never leaks across threads."""
    sid_alice, _ = new_unverified_session(eval_db)
    sid_other, other_cfg = new_unverified_session(eval_db)

    class MultiTurnVerifyLLM:
        def bind_tools(self, tools: list[Any]) -> "MultiTurnVerifyLLM":
            return self

        def invoke(self, messages: list[BaseMessage]) -> AIMessage:
            last = messages[-1]
            if isinstance(last, ToolMessage):
                data = json.loads(str(last.content))["data"]["policy"]
                return AIMessage(content=f"Verified balance: ₹{data['outstanding_balance']:.2f}")
            joined = " ".join(
                str(m.content) for m in messages if not isinstance(m, SystemMessage)
            ).lower()
            if "462001" in joined and "mem12345" in joined and "15/08/1998" in joined:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "v1",
                            "name": "verify_member_identity",
                            "args": {
                                "policy_type": "Medical Insurance",
                                "member_id": "MEM12345",
                                "dob": "15/08/1998",
                                "zip_code": "462001",
                            },
                        }
                    ],
                )
            if "15/08/1998" in joined:
                return AIMessage(content="Please provide your ZIP Code.")
            if "mem12345" in joined:
                return AIMessage(content="Thank you. Please provide your Date of Birth.")
            return AIMessage(content="Please provide your Member ID.")

    runner = BillingAgentRunner(llm=MultiTurnVerifyLLM())
    assert "Member ID" in runner.chat(sid_alice, "Medical Insurance", db_path=eval_db)["reply"]
    assert "Date of Birth" in runner.chat(sid_alice, "MEM12345", db_path=eval_db)["reply"]
    assert "ZIP Code" in runner.chat(sid_alice, "15/08/1998", db_path=eval_db)["reply"]
    done = runner.chat(sid_alice, "462001", db_path=eval_db)
    assert "250.00" in done["reply"]

    # Separate session thread must STILL be unverified
    assert session_service.get_session_info(eval_db, sid_other).is_verified is False
    assert json.loads(check_balance.invoke({}, config=other_cfg))["ok"] is False
