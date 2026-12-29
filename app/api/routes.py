"""FastAPI routes without login: direct chat, conversational verification, and confirmation."""

import re
from typing import Final

from fastapi import APIRouter, Depends, Request

from app.agent import BillingAgentRunner
from app.api.schemas import (
    ChatRequest,
    ChatResponse,
    ConfirmRequest,
    HealthResponse,
    SessionCreateResponse,
    SessionMenuResponse,
    TraceStep,
)
from app.logging_config import get_logger
from app.services import billing_service, session_service
from app.services.exceptions import NotFoundError

logger = get_logger(__name__)

router = APIRouter()

_CARD_RE: Final[re.Pattern[str]] = re.compile(r"\b(?:\d[ -]*?){13,19}\b")
_CVV_RE: Final[re.Pattern[str]] = re.compile(
    r"(?i)\b(cvv|cvc|security[ _]?code)\b(\s*[:=]?\s*)(\d{3,4})\b"
)


def sanitize_user_message(text: str) -> str:
    """Mask full card numbers and CVVs before they reach the LLM, logs, or checkpointer."""
    masked = _CARD_RE.sub("[REDACTED_CARD]", text)
    masked = _CVV_RE.sub(r"\1\2[REDACTED]", masked)
    return masked
    


def _get_db_path(request: Request) -> str:
    return str(request.app.state.db_path)


def _get_runner(request: Request) -> BillingAgentRunner:
    return request.app.state.agent_runner


@router.get("/health", response_model=HealthResponse)
def health_check(db_path: str = Depends(_get_db_path)) -> HealthResponse:
    """Verify API and database availability."""
    from app.database.db import db_session

    with db_session(db_path) as conn:
        conn.execute("SELECT 1;").fetchone()
    return HealthResponse(status="ok")


@router.post("/session", response_model=SessionCreateResponse)
def create_session(db_path: str = Depends(_get_db_path)) -> SessionCreateResponse:
    """Create a login-free chat session."""
    session = session_service.create_anonymous_session(db_path)
    return SessionCreateResponse(
        session_id=session.session_id,
        is_verified=session.is_verified,
        welcome_message="Hi! How can I help you today?",
    )


@router.get("/session/{session_id}", response_model=SessionMenuResponse)
def get_session_menu(session_id: str, db_path: str = Depends(_get_db_path)) -> SessionMenuResponse:
    """Return session verification state and remaining wrap-up menu options."""
    info = session_service.get_session_info(db_path, session_id)
    menu = session_service.get_wrapup_menu(db_path, session_id)
    return SessionMenuResponse(
        session_id=session_id,
        is_verified=info.is_verified,
        customer_name=info.customer_name,
        verified_policy_type=info.verified_policy_type,
        available_modules=menu.available_modules,
        completed_modules=menu.completed_modules,
    )


@router.post("/chat", response_model=ChatResponse)
def chat(
    payload: ChatRequest,
    db_path: str = Depends(_get_db_path),
    runner: BillingAgentRunner = Depends(_get_runner),
) -> ChatResponse:
    """Handle a conversational turn without login; blocks execution while a confirmation is pending."""
    if payload.session_id:
        session = session_service.get_session_info(db_path, payload.session_id)
    else:
        session = session_service.create_anonymous_session(db_path)

    safe_message = sanitize_user_message(payload.message)
    if safe_message != payload.message:
        logger.warning("Masked sensitive card/CVV data in /chat for session %s", session.session_id)

    pending = runner.get_pending_interrupt(
        session.session_id, customer_id=session.customer_id, db_path=db_path
    )
    if pending is not None:
        return ChatResponse(
            session_id=session.session_id,
            status="confirmation_required",
            reply=(
                "You have a pending confirmation waiting. "
                "Please approve or cancel it via /chat/confirm before continuing."
            ),
            confirmation=pending,
            trace=[
                TraceStep(
                    step="confirmation",
                    status="waiting_for_confirmation",
                    action_type=pending.get("action_type"),
                    confirmation_id=pending.get("confirmation_id"),
                )
            ],
        )

    result = runner.chat(
        session_id=session.session_id,
        message=safe_message,
        customer_id=session.customer_id,
        db_path=db_path,
    )
    return ChatResponse(session_id=session.session_id, **result)


@router.post("/chat/confirm", response_model=ChatResponse)
def chat_confirm(
    payload: ConfirmRequest,
    db_path: str = Depends(_get_db_path),
    runner: BillingAgentRunner = Depends(_get_runner),
) -> ChatResponse:
    """Explicitly approve or cancel a pending confirmation belonging to this verified session."""
    session = session_service.require_verified_session(db_path, payload.session_id)
    assert session.customer_id is not None

    billing_service.get_pending_confirmation_for_session(
        db_path=db_path,
        customer_id=session.customer_id,
        session_id=session.session_id,
        confirmation_id=payload.confirmation_id,
    )

    pending = runner.get_pending_interrupt(
        session.session_id, customer_id=session.customer_id, db_path=db_path
    )
    if pending is None or pending.get("confirmation_id") != payload.confirmation_id:
        raise NotFoundError("No matching active confirmation interrupt for this session.")

    result = runner.resume_confirmation(
        session_id=session.session_id,
        approved=(payload.decision == "approve"),
        customer_id=session.customer_id,
        db_path=db_path,
    )
    return ChatResponse(session_id=session.session_id, **result)
