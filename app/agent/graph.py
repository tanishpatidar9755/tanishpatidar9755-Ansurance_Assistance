"""LangGraph workflow with agent node, ToolNode, and interrupt-based confirmation node."""

import json
from typing import Any, Protocol

from langchain_core.messages import AIMessage, AnyMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import Command, interrupt

from app.agent.state import AgentState
from app.config import Settings, get_settings
from app.logging_config import get_logger, redact_sensitive_text
from app.services import billing_service, session_service
from app.services.exceptions import BillingServiceError
from app.tools import ALL_BILLING_TOOLS

logger = get_logger(__name__)

SYSTEM_PROMPT = """You are a friendly, human-like Insurance Billing Assistant.
You help customers with two policy categories:
- Medical Insurance
- Dental Insurance

Capabilities:
- Verify member identity (`verify_member_identity`)
- Check policy balance and due dates (`check_balance`)
- View payment history (`get_payment_history`)
- List, add, or update masked payment methods (`list_payment_methods`, `add_payment_method`, `update_payment_method`)
- Request a premium payment (`request_payment`) or AutoPay enrollment (`request_autopay`)
- Show remaining wrap-up menu options (`get_wrapup_menu`)

Conversational Verification Rules (CRITICAL):
1. Do NOT reveal any policy details, balances, or payment history until the user has been verified via `verify_member_identity`.
2. If the user has not verified yet, collect ONLY ONE piece of information per message in this order, remembering anything they already gave and never repeating a question:
   a) Policy type: ask whether they have Medical Insurance or Dental Insurance.
   b) Member ID (e.g., MEM12345).
   c) Date of Birth (e.g., 15/08/1998).
   d) ZIP Code (e.g., 462001).
3. Never ask for all 4 details in a single message.
4. Once all 4 details are collected, immediately call `verify_member_identity`.
5. If verification fails, give a friendly message and allow the user to retry (e.g., re-check Member ID, Date of Birth, or ZIP Code).
6. If a verified user switches policy type (e.g., from Medical Insurance to Dental Insurance), call `check_balance` or `get_payment_history` with the new `policy_type` (or re-verify if needed).

Billing & Safety Rules:
7. Never ask for or accept full card numbers, CVVs, or bank account numbers; only ask for brand, last 4 digits, expiry month/year, and label.
8. If a user query is ambiguous (e.g., "Pay my bill" without an amount after verification), ask a clear, short clarifying question directly WITHOUT calling `get_payment_history`.
9. You cannot confirm or execute payments or AutoPay yourself; you can only stage a request with `request_payment` or `request_autopay`. Both tools have an optional `method_id`—omit `method_id` when the user already provides `policy_id` and `amount` (or `day_of_month`).
10. When the user asks what other billing options are available, call `get_wrapup_menu`.
11. Never invent balances, dates, or confirmation IDs—always rely on tool outputs.
12. All currency amounts are in Indian Rupees (INR / ₹). Always display amounts in ₹ and report `outstanding_balance` as the current balance due."""


class SupportsBindTools(Protocol):
    """Minimal protocol for real or fake chat models used by the agent."""

    def bind_tools(self, tools: list[Any]) -> Any: ...


def build_llm(settings: Settings | None = None) -> ChatOpenAI:
    """Create the configured OpenAI-compatible LLM (e.g., Groq) with timeout."""
    cfg = settings or get_settings()
    kwargs: dict[str, Any] = {
        "model": cfg.llm_model,
        "api_key": cfg.resolved_llm_api_key or "missing-key",
        "timeout": cfg.llm_timeout_seconds,
        "max_retries": 1,
    }
    if cfg.llm_base_url:
        kwargs["base_url"] = cfg.llm_base_url
    return ChatOpenAI(**kwargs)


def _extract_pending_from_recent_tools(messages: list[AnyMessage]) -> dict[str, Any] | None:
    """Pure helper: inspect trailing ToolMessages for a staged payment/AutoPay confirmation."""
    for msg in reversed(messages):
        if not isinstance(msg, ToolMessage):
            break
        if msg.name not in {"request_payment", "request_autopay"}:
            continue
        try:
            parsed = json.loads(str(msg.content))
        except json.JSONDecodeError:
            continue
        if parsed.get("ok") and isinstance(parsed.get("data"), dict):
            data = parsed["data"]
            if data.get("status") == "pending" and data.get("confirmation_id"):
                return data
    return None


def build_billing_graph(
    llm: SupportsBindTools | None = None,
    checkpointer: BaseCheckpointSaver | None = None,
) -> Any:
    """Build and compile the LangGraph StateGraph for the billing assistant."""
    model = llm or build_llm()
    llm_with_tools = model.bind_tools(ALL_BILLING_TOOLS)
    tool_node = ToolNode(ALL_BILLING_TOOLS)
    saver = checkpointer or MemorySaver()

    def agent_node(state: AgentState) -> dict[str, list[AnyMessage]]:
        prompt_messages: list[AnyMessage] = [SystemMessage(content=SYSTEM_PROMPT), *state["messages"]]
        try:
            response = llm_with_tools.invoke(prompt_messages)
            return {"messages": [response]}
        except Exception as exc:
            if llm is None and "RateLimit" in type(exc).__name__:
                cfg = get_settings()
                for alt_model in ("qwen/qwen3.8-27b", "openai/gpt-oss-120b", "openai/gpt-oss-20b"):
                    if alt_model == cfg.llm_model:
                        continue
                    try:
                        logger.warning("Rate limit on %s; retrying with %s", cfg.llm_model, alt_model)
                        alt_llm = build_llm(cfg.model_copy(update={"llm_model": alt_model})).bind_tools(
                            ALL_BILLING_TOOLS
                        )
                        return {"messages": [alt_llm.invoke(prompt_messages)]}
                    except Exception:
                        continue
            logger.error("LLM invocation failed (%s)", type(exc).__name__)
            fallback = AIMessage(
                content=(
                    "I'm sorry, I'm having trouble reaching the assistant service right now. "
                    "Please try again in a moment."
                )
            )
            return {"messages": [fallback]}

    def route_after_agent(state: AgentState) -> str:
        last_msg = state["messages"][-1]
        if isinstance(last_msg, AIMessage) and getattr(last_msg, "tool_calls", None):
            return "tools"
        return END

    def route_after_tools(state: AgentState) -> str:
        if _extract_pending_from_recent_tools(state["messages"]) is not None:
            return "confirmation"
        return "agent"

    def confirmation_node(state: AgentState, config: RunnableConfig) -> dict[str, list[AnyMessage]]:
        # Pure read before interrupt() — zero side effects because this node re-runs on resume.
        pending = _extract_pending_from_recent_tools(state["messages"])
        if pending is None:
            return {"messages": [AIMessage(content="No pending confirmation found.")]}

        confirmation_id = str(pending["confirmation_id"])
        action_type = str(pending["action_type"])
        summary = str(pending.get("summary", "Please confirm this action."))

        decision = interrupt(
            {
                "confirmation_id": confirmation_id,
                "action_type": action_type,
                "summary": summary,
                "prompt": f"{summary}. Please confirm (yes) or cancel (no).",
            }
        )

        # Normalize resume payload (bool, str, or dict)
        approved = False
        if isinstance(decision, bool):
            approved = decision
        elif isinstance(decision, dict):
            approved = bool(decision.get("approved", False))
        elif isinstance(decision, str):
            approved = decision.strip().lower() in {"yes", "y", "confirm", "approved", "true"}

        configurable = config.get("configurable") or {}
        session_id = str(configurable.get("session_id", ""))
        db_path = str(configurable.get("db_path") or get_settings().database_path)
        customer_id = str(configurable.get("customer_id") or "")
        if not customer_id and session_id:
            session_info = session_service.require_verified_session(db_path, session_id)
            customer_id = str(session_info.customer_id or "")

        if not approved:
            try:
                billing_service.cancel_pending_confirmation(
                    db_path, customer_id, session_id, confirmation_id
                )
            except Exception as exc:
                logger.error("Failed to cancel confirmation %s: %s", confirmation_id, type(exc).__name__)
            return {
                "messages": [
                    AIMessage(
                        content=f"Cancelled: {summary}. No changes were made."
                    )
                ]
            }

        try:
            if action_type == "make_payment":
                receipt = billing_service.confirm_and_make_payment(
                    db_path, customer_id, session_id, confirmation_id
                )
                menu = session_service.get_wrapup_menu(db_path, session_id)
                reply = (
                    f"Payment confirmed! Payment ID: {receipt.payment_id}, "
                    f"Amount: ₹{receipt.amount:.2f}, Remaining balance: ₹{receipt.remaining_balance:.2f}. "
                    f"Remaining options: {', '.join(menu.available_modules)}."
                )
            elif action_type == "enroll_autopay":
                enrollment = billing_service.confirm_autopay_enrollment(
                    db_path, customer_id, session_id, confirmation_id
                )
                menu = session_service.get_wrapup_menu(db_path, session_id)
                reply = (
                    f"AutoPay activated! Enrollment ID: {enrollment.autopay_id}, "
                    f"Policy: {enrollment.policy_id}, Day of month: {enrollment.day_of_month}. "
                    f"Remaining options: {', '.join(menu.available_modules)}."
                )
            else:
                reply = "Unsupported confirmation action."
        except BillingServiceError as exc:
            logger.warning("Confirmation execution rejected (%s): %s", confirmation_id, exc)
            reply = f"Could not complete action: {exc}"
        except Exception as exc:
            logger.error("Confirmation execution system error (%s): %s", confirmation_id, type(exc).__name__)
            reply = "I'm sorry, a system error occurred while processing your confirmation. Please try again."

        return {"messages": [AIMessage(content=reply)]}

    graph = StateGraph(AgentState)
    graph.add_node("agent", agent_node)
    graph.add_node("tools", tool_node)
    graph.add_node("confirmation", confirmation_node)

    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", route_after_agent, {"tools": "tools", END: END})
    graph.add_conditional_edges(
        "tools", route_after_tools, {"confirmation": "confirmation", "agent": "agent"}
    )
    graph.add_edge("confirmation", END)

    return graph.compile(checkpointer=saver)


_SENSITIVE_ARG_KEYS = {
    "customer_id",
    "session_id",
    "db_path",
    "token",
    "secret",
    "password",
    "api_key",
    "cvv",
    "cvc",
}


def _sanitize_trace_args(args: dict[str, Any]) -> dict[str, Any]:
    """Strip internal/sensitive keys and redact card/CVV patterns in tool args."""
    safe: dict[str, Any] = {}
    for key, value in args.items():
        if key.lower() in _SENSITIVE_ARG_KEYS:
            continue
        safe[key] = redact_sensitive_text(value) if isinstance(value, str) else value
    return safe


def _build_turn_trace(
    new_messages: list[AnyMessage],
    result: dict[str, Any],
    is_resume: bool = False,
    resume_approved: bool | None = None,
) -> list[dict[str, Any]]:
    """Build an execution trace strictly from this turn's LangGraph messages and interrupt state."""
    tool_statuses: dict[str, str] = {}
    for msg in new_messages:
        if isinstance(msg, ToolMessage):
            tc_id = getattr(msg, "tool_call_id", "")
            status = "ok"
            try:
                parsed = json.loads(str(msg.content))
                if isinstance(parsed, dict) and parsed.get("ok") is False:
                    status = "error"
            except json.JSONDecodeError:
                pass
            if tc_id:
                tool_statuses[tc_id] = status

    trace: list[dict[str, Any]] = []
    for msg in new_messages:
        if isinstance(msg, AIMessage):
            for tc in getattr(msg, "tool_calls", None) or []:
                tc_id = str(tc.get("id", ""))
                trace.append(
                    {
                        "step": "tool_call",
                        "tool": str(tc.get("name", "")),
                        "args": _sanitize_trace_args(dict(tc.get("args") or {})),
                        "status": tool_statuses.get(tc_id, "ok"),
                    }
                )

    interrupts = result.get("__interrupt__")
    if interrupts:
        payload = interrupts[0].value
        trace.append(
            {
                "step": "confirmation",
                "status": "waiting_for_confirmation",
                "action_type": payload.get("action_type"),
                "confirmation_id": payload.get("confirmation_id"),
            }
        )
    elif is_resume:
        reply_text = str(new_messages[-1].content) if new_messages else ""
        if resume_approved is False:
            conf_status = "cancelled"
        elif reply_text.startswith(("Could not complete", "I'm sorry")):
            conf_status = "error"
        else:
            conf_status = "executed"
        trace.append({"step": "confirmation", "status": conf_status})

    return trace


class BillingAgentRunner:
    """Thin convenience wrapper for running chat turns and confirmation resumes by session_id."""

    def __init__(
        self,
        llm: SupportsBindTools | None = None,
        checkpointer: BaseCheckpointSaver | None = None,
    ) -> None:
        self.graph = build_billing_graph(llm=llm, checkpointer=checkpointer)

    def _config(
        self, session_id: str, customer_id: str | None = None, db_path: str | None = None
    ) -> dict[str, Any]:
        configurable: dict[str, Any] = {
            "thread_id": session_id,
            "session_id": session_id,
            "db_path": db_path or get_settings().database_path,
        }
        if customer_id:
            configurable["customer_id"] = customer_id
        return {"configurable": configurable}

    def _prev_message_count(self, cfg: dict[str, Any]) -> int:
        snapshot = self.graph.get_state(cfg)
        if snapshot and snapshot.values:
            return len(snapshot.values.get("messages", []))
        return 0

    def chat(
        self,
        session_id: str,
        message: str,
        customer_id: str | None = None,
        db_path: str | None = None,
    ) -> dict[str, Any]:
        """Send a user message and return either a reply or a pending interrupt payload."""
        cfg = self._config(session_id, customer_id, db_path)
        prev_len = self._prev_message_count(cfg)
        result = self.graph.invoke({"messages": [("user", message)]}, config=cfg)
        new_messages = result.get("messages", [])[prev_len:]
        return self._format_result(result, new_messages)

    def get_pending_interrupt(
        self, session_id: str, customer_id: str | None = None, db_path: str | None = None
    ) -> dict[str, Any] | None:
        """Return the active interrupt payload for this session if one is pending."""
        snapshot = self.graph.get_state(self._config(session_id, customer_id, db_path))
        for task in getattr(snapshot, "tasks", ()) or ():
            interrupts = getattr(task, "interrupts", ()) or ()
            if interrupts:
                return dict(interrupts[0].value)
        return None

    def resume_confirmation(
        self,
        session_id: str,
        approved: bool,
        customer_id: str | None = None,
        db_path: str | None = None,
    ) -> dict[str, Any]:
        """Resume an interrupted payment/AutoPay confirmation with explicit user approval."""
        cfg = self._config(session_id, customer_id, db_path)
        prev_len = self._prev_message_count(cfg)
        result = self.graph.invoke(Command(resume={"approved": approved}), config=cfg)
        new_messages = result.get("messages", [])[prev_len:]
        return self._format_result(result, new_messages, is_resume=True, resume_approved=approved)

    @staticmethod
    def _format_result(
        result: dict[str, Any],
        new_messages: list[AnyMessage],
        is_resume: bool = False,
        resume_approved: bool | None = None,
    ) -> dict[str, Any]:
        trace = _build_turn_trace(
            new_messages, result, is_resume=is_resume, resume_approved=resume_approved
        )
        interrupts = result.get("__interrupt__")
        if interrupts:
            payload = interrupts[0].value
            return {
                "status": "confirmation_required",
                "reply": payload.get("prompt", "Please confirm or cancel."),
                "confirmation": payload,
                "trace": trace,
            }
        messages = result.get("messages", [])
        reply_text = str(messages[-1].content) if messages else ""
        return {
            "status": "ok",
            "reply": reply_text,
            "confirmation": None,
            "trace": trace,
        }
