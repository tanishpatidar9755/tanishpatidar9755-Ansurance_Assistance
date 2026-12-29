"""Pydantic request and response schemas for the FastAPI layer."""

from typing import Any, Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Health check response."""

    status: str


class SessionCreateResponse(BaseModel):
    """Login-free session creation response."""

    session_id: str
    is_verified: bool
    welcome_message: str


class ChatRequest(BaseModel):
    """Chat turn request payload (session_id optional; auto-created if omitted)."""

    session_id: str | None = None
    message: str = Field(min_length=1, max_length=2000)


class ConfirmRequest(BaseModel):
    """Explicit confirmation request payload."""

    session_id: str = Field(min_length=1)
    confirmation_id: str = Field(min_length=3)
    decision: Literal["approve", "cancel"]


class TraceStep(BaseModel):
    """Single safe execution step observed from LangGraph messages/state."""

    step: Literal["tool_call", "confirmation"]
    status: str
    tool: str | None = None
    args: dict[str, Any] | None = None
    action_type: str | None = None
    confirmation_id: str | None = None


class ChatResponse(BaseModel):
    """Unified chat / confirmation response."""

    session_id: str
    status: Literal["ok", "confirmation_required"]
    reply: str
    confirmation: dict[str, Any] | None = None
    trace: list[TraceStep] = Field(default_factory=list)


class SessionMenuResponse(BaseModel):
    """Current session verification state and wrap-up menu."""

    session_id: str
    is_verified: bool
    customer_name: str | None = None
    verified_policy_type: str | None = None
    available_modules: list[str]
    completed_modules: list[str]
