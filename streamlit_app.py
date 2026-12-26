"""Streamlit demo UI for the Agentic AI Insurance Billing Assistant."""

import os
import uuid

import httpx
import streamlit as st

st.set_page_config(page_title="Insurance billing assistant", page_icon=":material/shield:")

DEFAULT_API_URL = os.getenv("API_BASE_URL", "http://127.0.0.1:8080")


def _init_state() -> None:
    st.session_state.setdefault("api_url", DEFAULT_API_URL)
    st.session_state.setdefault("session_id", None)
    st.session_state.setdefault("customer_name", None)
    st.session_state.setdefault("messages", [])
    st.session_state.setdefault("pending_confirmation", None)
    st.session_state.setdefault("available_modules", [])


def _refresh_menu(api_url: str, session_id: str) -> None:
    try:
        resp = httpx.get(f"{api_url}/session/{session_id}", timeout=10.0)
        if resp.status_code == 200:
            data = resp.json()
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
                st.markdown(
                    f"**{idx}. Confirmation ({action}{detail}):** `{status}`"
                )


def _handle_confirm(decision: str) -> None:
    pending = st.session_state.pending_confirmation
    if not pending:
        return
    api_url = st.session_state.api_url.rstrip("/")
    session_id = st.session_state.session_id
    conf_id = pending.get("confirmation_id", "")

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
        _refresh_menu(api_url, session_id)
    except httpx.HTTPError:
        st.error("Unable to reach the FastAPI server. Make sure uvicorn is running.")


_init_state()

with st.sidebar:
    st.header("Session")
    st.session_state.api_url = st.text_input("API base URL", value=st.session_state.api_url)

    if st.session_state.session_id is None:
        st.caption("Demo accounts: `alice@example.com` / `POL-1001` or `bob@example.com` / `POL-1002`")
        email = st.text_input("Email", value="alice@example.com")
        policy = st.text_input("Policy number", value="POL-1001")
        if st.button("Sign in", icon=":material/login:", width="stretch"):
            try:
                api_url = st.session_state.api_url.rstrip("/")
                resp = httpx.post(
                    f"{api_url}/auth/login",
                    json={"email": email, "policy_number": policy},
                    timeout=10.0,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    st.session_state.session_id = data["session_id"]
                    st.session_state.customer_name = data["customer_name"]
                    st.session_state.messages = []
                    st.session_state.pending_confirmation = None
                    _refresh_menu(api_url, data["session_id"])
                    st.rerun()
                else:
                    st.error(resp.json().get("detail", "Invalid login credentials."))
            except httpx.HTTPError:
                st.error("Unable to connect to the FastAPI server.")
    else:
        st.success(f"Signed in as {st.session_state.customer_name}")
        if st.session_state.available_modules:
            st.subheader("Wrap-up menu")
            for mod in st.session_state.available_modules:
                st.write(f"- `{mod}`")
        if st.button("Sign out", icon=":material/logout:", width="stretch"):
            st.session_state.session_id = None
            st.session_state.customer_name = None
            st.session_state.messages = []
            st.session_state.pending_confirmation = None
            st.session_state.available_modules = []
            st.rerun()

st.title("Insurance billing assistant")

if st.session_state.session_id is None:
    st.info("Sign in from the sidebar to start chatting with your billing assistant.")
    st.stop()

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg["role"] == "assistant":
            _render_trace(msg.get("trace", []))

if pending := st.session_state.pending_confirmation:
    with st.container(border=True):
        st.markdown(f"**Confirmation required:** {pending.get('summary', '')}")
        col1, col2 = st.columns(2)
        with col1:
            if st.button("Approve", icon=":material/check:", type="primary", width="stretch"):
                _handle_confirm("approve")
                st.rerun()
        with col2:
            if st.button("Cancel", icon=":material/close:", width="stretch"):
                _handle_confirm("cancel")
                st.rerun()

if prompt := st.chat_input("Ask about your balance, payments, or AutoPay"):
    st.session_state.messages.append(
        {"id": uuid.uuid4().hex, "role": "user", "content": prompt}
    )
    api_url = st.session_state.api_url.rstrip("/")
    session_id = st.session_state.session_id

    try:
        resp = httpx.post(
            f"{api_url}/chat",
            json={"session_id": session_id, "message": prompt},
            timeout=30.0,
        )
        data = resp.json()
        if resp.status_code != 200:
            st.error(data.get("detail", "Request failed."))
        else:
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
            _refresh_menu(api_url, session_id)
            st.rerun()
    except httpx.HTTPError:
        st.error("Unable to reach the FastAPI server. Make sure uvicorn is running.")
