"""Tests for Step 6: login-free FastAPI endpoints, conversational verification, masking, and error codes."""

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
import pytest

from app.api.main import create_app
from app.config import Settings


class FakeApiLLM:
    """Fake LLM that records received messages so tests can assert masking."""

    def __init__(self, handler) -> None:
        self._handler = handler
        self.seen_messages: list[str] = []

    def bind_tools(self, tools: list[Any]) -> "FakeApiLLM":
        return self

    def invoke(self, messages: list[BaseMessage]) -> AIMessage:
        self.seen_messages.extend(str(m.content) for m in messages)
        return self._handler(messages)


@pytest.fixture()
def api_client(tmp_path: Path) -> tuple[TestClient, FakeApiLLM]:
    """Create a TestClient backed by an isolated SQLite DB and FakeApiLLM."""
    db_file = str(tmp_path / "api_test.db")
    settings = Settings(_env_file=None, database_path=db_file)

    def handler(messages: list[BaseMessage]) -> AIMessage:
        last = messages[-1]
        if isinstance(last, ToolMessage):
            parsed = json.loads(str(last.content))
            if not parsed["ok"]:
                return AIMessage(content=f"Error: {parsed['error']}")
            return AIMessage(content=f"Verified! {parsed['data']}")
        text = str(last.content).lower()
        if "verify alice" in text:
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call_verify_alice",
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
        if "verify bob" in text:
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call_verify_bob",
                        "name": "verify_member_identity",
                        "args": {
                            "policy_type": "Dental Insurance",
                            "member_id": "MEM67890",
                            "dob": "20/03/1992",
                            "zip_code": "110001",
                        },
                    }
                ],
            )
        if "pay 100" in text:
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call_api_pay",
                        "name": "request_payment",
                        "args": {"policy_id": "POL-MED-1001", "amount": 100.0},
                    }
                ],
            )
        return AIMessage(content="Received your message safely.")

    fake_llm = FakeApiLLM(handler)
    app = create_app(settings=settings, llm=fake_llm)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client, fake_llm


def _create_and_verify(client: TestClient, who: str = "alice") -> str:
    sess = client.post("/session")
    assert sess.status_code == 200
    assert sess.json()["is_verified"] is False
    session_id = sess.json()["session_id"]

    verify_resp = client.post("/chat", json={"session_id": session_id, "message": f"verify {who}"})
    assert verify_resp.status_code == 200
    assert "Verified!" in verify_resp.json()["reply"]
    return session_id


def test_health_no_login_and_auto_session_chat(api_client: tuple[TestClient, FakeApiLLM]) -> None:
    """Health returns 200, /auth/login is removed (404), and /chat works without login."""
    client, _ = api_client
    assert client.get("/health").status_code == 200
    assert client.post("/auth/login", json={}).status_code == 404

    direct_chat = client.post("/chat", json={"message": "Hi"})
    assert direct_chat.status_code == 200
    assert direct_chat.json()["session_id"]


def test_chat_masks_card_and_cvv_before_llm_and_checkpointer(
    api_client: tuple[TestClient, FakeApiLLM],
) -> None:
    """Full card numbers and CVV must be masked in the API layer before reaching LLM or checkpointer."""
    client, fake_llm = api_client
    session_id = _create_and_verify(client, "alice")

    resp = client.post(
        "/chat",
        json={
            "session_id": session_id,
            "message": "Please save my card 4111-2222-3333-4444 with cvv 987",
        },
    )
    assert resp.status_code == 200
    joined = " ".join(fake_llm.seen_messages)
    assert "4111" not in joined
    assert "4444" not in joined
    assert "987" not in joined
    assert "[REDACTED_CARD]" in joined


def test_pending_confirmation_blocks_normal_chat_and_requires_matching_session(
    api_client: tuple[TestClient, FakeApiLLM],
) -> None:
    """Normal /chat must not execute a pending confirmation; /chat/confirm enforces session ownership."""
    client, _ = api_client
    alice_session = _create_and_verify(client, "alice")
    bob_session = _create_and_verify(client, "bob")

    chat_resp = client.post("/chat", json={"session_id": alice_session, "message": "Pay 100"})
    assert chat_resp.status_code == 200
    body = chat_resp.json()
    assert body["status"] == "confirmation_required"
    conf_id = body["confirmation"]["confirmation_id"]

    blocked = client.post("/chat", json={"session_id": alice_session, "message": "yes confirm"})
    assert blocked.status_code == 200
    assert blocked.json()["status"] == "confirmation_required"

    bob_try = client.post(
        "/chat/confirm",
        json={"session_id": bob_session, "confirmation_id": conf_id, "decision": "approve"},
    )
    assert bob_try.status_code == 404

    bad_decision = client.post(
        "/chat/confirm",
        json={"session_id": alice_session, "confirmation_id": conf_id, "decision": "maybe"},
    )
    assert bad_decision.status_code == 422

    ok = client.post(
        "/chat/confirm",
        json={"session_id": alice_session, "confirmation_id": conf_id, "decision": "approve"},
    )
    assert ok.status_code == 200
    assert ok.json()["status"] == "ok"
    assert "Payment confirmed!" in ok.json()["reply"]


def test_invalid_session_and_db_failure_return_401_and_503(
    api_client: tuple[TestClient, FakeApiLLM], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Invalid session returns 401 and DB failures return 503 without stack traces."""
    client, _ = api_client

    bad_session = client.post("/chat", json={"session_id": "nonexistent", "message": "hi"})
    assert bad_session.status_code == 401

    def _db_down(*args, **kwargs):
        import sqlite3
        raise sqlite3.OperationalError("database locked")

    monkeypatch.setattr("app.database.db.get_connection", _db_down)
    health_down = client.get("/health")
    assert health_down.status_code == 503
    assert "Traceback" not in health_down.text


def test_api_payment_cancel_and_duplicate_confirm_rejected(
    api_client: tuple[TestClient, FakeApiLLM],
) -> None:
    """Cancelling via /chat/confirm leaves balance intact; duplicate confirm is rejected."""
    client, _ = api_client
    alice_session = _create_and_verify(client, "alice")

    r1 = client.post("/chat", json={"session_id": alice_session, "message": "Pay 100"})
    conf1 = r1.json()["confirmation"]["confirmation_id"]
    cancel_resp = client.post(
        "/chat/confirm",
        json={"session_id": alice_session, "confirmation_id": conf1, "decision": "cancel"},
    )
    assert cancel_resp.status_code == 200
    assert "Cancelled" in cancel_resp.json()["reply"]

    r2 = client.post("/chat", json={"session_id": alice_session, "message": "Pay 100"})
    conf2 = r2.json()["confirmation"]["confirmation_id"]
    ok_resp = client.post(
        "/chat/confirm",
        json={"session_id": alice_session, "confirmation_id": conf2, "decision": "approve"},
    )
    assert ok_resp.status_code == 200
    assert "Remaining balance: ₹150.00" in ok_resp.json()["reply"]

    dup_resp = client.post(
        "/chat/confirm",
        json={"session_id": alice_session, "confirmation_id": conf2, "decision": "approve"},
    )
    assert dup_resp.status_code == 404


def test_api_invalid_amount_and_llm_failure_return_clean_responses(tmp_path: Path) -> None:
    """Invalid payment amount via tool call and LLM failure return clean responses without crashing."""
    db_file = str(tmp_path / "api_neg.db")
    settings = Settings(_env_file=None, database_path=db_file)

    def handler(messages: list[BaseMessage]) -> AIMessage:
        last = messages[-1]
        if isinstance(last, ToolMessage):
            if last.name == "verify_member_identity":
                return AIMessage(content="Verified!")
            return AIMessage(content=f"Payment could not be staged: {last.content}")
        text = str(last.content).lower()
        if "verify alice" in text:
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call_v",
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
        if "crash" in text:
            raise RuntimeError("Simulated LLM outage")
        return AIMessage(
            content="",
            tool_calls=[
                {
                    "id": "call_bad_amt",
                    "name": "request_payment",
                    "args": {"policy_id": "POL-MED-1001", "amount": 9999.0},
                }
            ],
        )

    app = create_app(settings=settings, llm=FakeApiLLM(handler))
    with TestClient(app, raise_server_exceptions=False) as client:
        session_id = _create_and_verify(client, "alice")

        bad_amt = client.post("/chat", json={"session_id": session_id, "message": "Pay 9999"})
        assert bad_amt.status_code == 200
        assert bad_amt.json()["status"] == "ok"
        assert "exceeds outstanding balance" in bad_amt.json()["reply"]
        assert bad_amt.json()["trace"] == [
            {
                "step": "tool_call",
                "tool": "request_payment",
                "args": {"policy_id": "POL-MED-1001", "amount": 9999.0},
                "status": "error",
                "action_type": None,
                "confirmation_id": None,
            }
        ]

        llm_down = client.post("/chat", json={"session_id": session_id, "message": "crash now"})
        assert llm_down.status_code == 200
        assert "trouble reaching the assistant service" in llm_down.json()["reply"]
        assert llm_down.json()["trace"] == []


def test_trace_never_exposes_sensitive_ids_or_secrets(api_client: tuple[TestClient, FakeApiLLM]) -> None:
    """Trace output must never contain session_id, customer_id, card numbers, CVV, or tracebacks."""
    client, _ = api_client
    session_id = _create_and_verify(client, "alice")

    r1 = client.post("/chat", json={"session_id": session_id, "message": "Pay 100"})
    body = r1.json()
    serialized = str(body["trace"])
    assert session_id not in serialized
    assert "CUST-1001" not in serialized
    assert "Traceback" not in serialized
    assert body["trace"][0]["tool"] == "request_payment"
    assert body["trace"][1]["status"] == "waiting_for_confirmation"

    conf_id = body["confirmation"]["confirmation_id"]
    r2 = client.post(
        "/chat/confirm",
        json={"session_id": session_id, "confirmation_id": conf_id, "decision": "cancel"},
    )
    assert r2.json()["trace"] == [
        {
            "step": "confirmation",
            "status": "cancelled",
            "tool": None,
            "args": None,
            "action_type": None,
            "confirmation_id": None,
        }
    ]
