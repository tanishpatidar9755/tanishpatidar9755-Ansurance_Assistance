"""Login-free Streamlit UI for the Agentic AI Insurance Billing Assistant."""

import os
import uuid

import httpx
import streamlit as st

st.set_page_config(
    page_title="Insurance billing assistant",
    page_icon=":material/shield:",
    layout="centered",
)

DEFAULT_API_URL = os.getenv("API_BASE_URL", "http://127.0.0.1:8081")
WELCOME_MESSAGE = "Hi! How can I help you today?"


def _init_state() -> None:
    st.session_state.setdefault("api_url", DEFAULT_API_URL)
    st.session_state.setdefault("session_id", None)
    st.session_state.setdefault("is_verified", False)
    st.session_state.setdefault("customer_name", None)
    st.session_state.setdefault("verified_policy_type", None)
    st.session_state.setdefault(
        "messages",
        [{"id": uuid.uuid4().hex, "role": "assistant", "content": WELCOME_MESSAGE, "trace": []}],
    )
    st.session_state.setdefault("pending_confirmation", None)
    st.session_state.setdefault("available_modules", [])


def _reset_conversation() -> None:
    st.session_state.session_id = None
    st.session_state.is_verified = False
    st.session_state.customer_name = None
    st.session_state.verified_policy_type = None
    st.session_state.pending_confirmation = None
    st.session_state.available_modules = []
    st.session_state.messages = [
        {"id": uuid.uuid4().hex, "role": "assistant", "content": WELCOME_MESSAGE, "trace": []}
    ]


def _refresh_session(api_url: str, session_id: str) -> None:
    try:
        resp = httpx.get(f"{api_url}/session/{session_id}", timeout=10.0)
        if resp.status_code == 200:
            data = resp.json()
            st.session_state.is_verified = bool(data.get("is_verified"))
            st.session_state.customer_name = data.get("customer_name")
            st.session_state.verified_policy_type = data.get("verified_policy_type")
            st.session_state.available_modules = data.get("available_modules", [])
    except httpx.HTTPError:
        pass


def _render_trace(trace: list[dict]) -> None:
    """Render the safe LangGraph execution trace inside a collapsed expander."""
    if not trace:
        return
    with st.expander("Behind the scenes", expanded=False):
        for idx, step in enumerate(trace, start=1):
            step_type = step.get("step", "step")
            status = step.get("status", "unknown")
            if step_type == "tool_call":
                tool_name = step.get("tool", "unknown")
                args = step.get("args") or {}
                st.markdown(f"**{idx}. Tool:** `{tool_name}` — **Status:** `{status}`")
                st.json(args)
            elif step_type == "confirmation":
                action = step.get("action_type") or "confirmation"
                conf_id = step.get("confirmation_id")
                detail = f" (`{conf_id}`)" if conf_id else ""
                st.markdown(f"**{idx}. Confirmation ({action}{detail}):** `{status}`")


def _send_chat_message(prompt: str) -> None:
    st.session_state.messages.append(
        {"id": uuid.uuid4().hex, "role": "user", "content": prompt}
    )
    with st.chat_message("user"):
        st.markdown(prompt)

    api_url = st.session_state.api_url.rstrip("/")
    payload: dict[str, object] = {"message": prompt}
    if st.session_state.session_id:
        payload["session_id"] = st.session_state.session_id

    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            try:
                resp = httpx.post(f"{api_url}/chat", json=payload, timeout=30.0)
                data = resp.json()
            except httpx.HTTPError:
                st.error("Unable to reach the FastAPI server. Make sure uvicorn is running.")
                return

    if resp.status_code != 200:
        st.error(data.get("detail", "Request failed."))
        return

    st.session_state.session_id = data.get("session_id", st.session_state.session_id)
    st.session_state.messages.append(
        {
            "id": uuid.uuid4().hex,
            "role": "assistant",
            "content": data.get("reply", ""),
            "trace": data.get("trace", []),
        }
    )
    if data.get("status") == "confirmation_required":
        st.session_state.pending_confirmation = data.get("confirmation")
    else:
        st.session_state.pending_confirmation = None

    if st.session_state.session_id:
        _refresh_session(api_url, st.session_state.session_id)
    st.rerun()


def _handle_confirm(decision: str) -> None:
    pending = st.session_state.pending_confirmation
    if not pending or not st.session_state.session_id:
        return
    api_url = st.session_state.api_url.rstrip("/")
    session_id = st.session_state.session_id
    conf_id = pending.get("confirmation_id", "")

    with st.spinner("Processing confirmation..."):
        try:
            resp = httpx.post(
                f"{api_url}/chat/confirm",
                json={
                    "session_id": session_id,
                    "confirmation_id": conf_id,
                    "decision": decision,
                },
                timeout=30.0,
            )
            data = resp.json()
        except httpx.HTTPError:
            st.error("Unable to reach the FastAPI server. Make sure uvicorn is running.")
            return

    if resp.status_code != 200:
        st.error(data.get("detail", "Could not process confirmation."))
        return

    st.session_state.pending_confirmation = None
    st.session_state.messages.append(
        {
            "id": uuid.uuid4().hex,
            "role": "assistant",
            "content": data.get("reply", ""),
            "trace": data.get("trace", []),
        }
    )
    _refresh_session(api_url, session_id)


_init_state()

with st.sidebar:
    st.header("Assistant info")
    st.session_state.api_url = st.text_input("API base URL", value=st.session_state.api_url)

    st.subheader("Supported policies")
    st.markdown("- **Medical Insurance**\n- **Dental Insurance**")

    if st.session_state.is_verified:
        policy_label = (
            "Medical Insurance"
            if st.session_state.verified_policy_type == "medical"
            else "Dental Insurance"
        )
        st.success(f"Verified: {st.session_state.customer_name} ({policy_label})")
        if st.session_state.available_modules:
            st.subheader("Available actions")
            for mod in st.session_state.available_modules:
                st.write(f"- `{mod}`")
    else:
        st.info("No login required. Just start chatting—verification happens in conversation.")

    st.caption("Demo member: `MEM12345` | DOB: `15/08/1998` | ZIP: `462001`")

    if st.button("New conversation", icon=":material/refresh:", width="stretch"):
        _reset_conversation()
        st.rerun()

st.title("Insurance billing assistant")

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg["role"] == "assistant":
            _render_trace(msg.get("trace", []))

if not st.session_state.is_verified and len(st.session_state.messages) <= 3:
    with st.container(horizontal=True):
        if st.button("Check my balance", icon=":material/account_balance_wallet:"):
            _send_chat_message("I want to check my balance.")
        if st.button("Medical Insurance", icon=":material/medical_services:"):
            _send_chat_message("Medical Insurance")
        if st.button("Dental Insurance", icon=":material/dentistry:"):
            _send_chat_message("Dental Insurance")

if pending := st.session_state.pending_confirmation:
    with st.container(border=True):
        st.markdown(f"**Confirmation required:** {pending.get('summary', '')}")
        with st.container(horizontal=True):
            if st.button("Approve", icon=":material/check:", type="primary", width="stretch"):
                _handle_confirm("approve")
                st.rerun()
            if st.button("Cancel", icon=":material/close:", width="stretch"):
                _handle_confirm("cancel")
                st.rerun()

if prompt := st.chat_input("Ask about Medical or Dental Insurance, balance, payments, or AutoPay"):
    _send_chat_message(prompt)
