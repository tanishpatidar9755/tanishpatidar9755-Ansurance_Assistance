"""FastAPI routes with session resolution, input masking, and clean error mapping."""

import re
from typing import Final

from fastapi import APIRouter, Depends, Request

from app.agent import BillingAgentRunner
from app.api.schemas import (
    ChatRequest,
    ChatResponse,
    ConfirmRequest,
    HealthResponse,
    LoginRequest,
    LoginResponse,
    SessionMenuResponse,
    TraceStep,
)
from app.logging_config import get_logger
from app.services import billing_service, session_service
from app.services.dtos import DemoLoginInput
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
    session_service.get_wrapup_menu.__module__  # keep layer reference explicit
    from app.database.db import db_session

    with db_session(db_path) as conn:
        conn.execute("SELECT 1;").fetchone()
    return HealthResponse(status="ok")


@router.post("/auth/login", response_model=LoginResponse)
def auth_login(payload: LoginRequest, db_path: str = Depends(_get_db_path)) -> LoginResponse:
    """Authenticate a synthetic demo customer and return a server-side session_id."""
    session = session_service.login_demo_customer(
        db_path, DemoLoginInput(email=payload.email, policy_number=payload.policy_number)
    )
    return LoginResponse(
        session_id=session.session_id,
        customer_name=session.customer_name,
        completed_modules=session.completed_modules,
    )


@router.get("/session/{session_id}", response_model=SessionMenuResponse)
def get_session_menu(session_id: str, db_path: str = Depends(_get_db_path)) -> SessionMenuResponse:
    """Return session metadata and remaining wrap-up menu options."""
    info = session_service.get_session_info(db_path, session_id)
    menu = session_service.get_wrapup_menu(db_path, session_id)
    return SessionMenuResponse(
        session_id=session_id,
        customer_name=info.customer_name,
        available_modules=menu.available_modules,
        completed_modules=menu.completed_modules,
    )


@router.post("/chat", response_model=ChatResponse)
def chat(
    payload: ChatRequest,
    db_path: str = Depends(_get_db_path),
    runner: BillingAgentRunner = Depends(_get_runner),
) -> ChatResponse:
    """Handle a conversational turn; blocks execution while a confirmation is pending."""
    session = session_service.get_session_info(db_path, payload.session_id)
    safe_message = sanitize_user_message(payload.message)
    if safe_message != payload.message:
        logger.warning("Masked sensitive card/CVV data in /chat for session %s", payload.session_id)

    pending = runner.get_pending_interrupt(session.session_id, session.customer_id, db_path=db_path)
    if pending is not None:
        return ChatResponse(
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
        customer_id=session.customer_id,
        message=safe_message,
        db_path=db_path,
    )
    return ChatResponse(**result)


@router.post("/chat/confirm", response_model=ChatResponse)
def chat_confirm(
    payload: ConfirmRequest,
    db_path: str = Depends(_get_db_path),
    runner: BillingAgentRunner = Depends(_get_runner),
) -> ChatResponse:
    """Explicitly approve or cancel a pending confirmation belonging to this session."""
    session = session_service.get_session_info(db_path, payload.session_id)
    billing_service.get_pending_confirmation_for_session(
        db_path=db_path,
        customer_id=session.customer_id,
        session_id=session.session_id,
        confirmation_id=payload.confirmation_id,
    )

    pending = runner.get_pending_interrupt(session.session_id, session.customer_id, db_path=db_path)
    if pending is None or pending.get("confirmation_id") != payload.confirmation_id:
        raise NotFoundError("No matching active confirmation interrupt for this session.")

    result = runner.resume_confirmation(
        session_id=session.session_id,
        customer_id=session.customer_id,
        approved=(payload.decision == "approve"),
        db_path=db_path,
    )
    return ChatResponse(**result)
