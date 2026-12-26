"""FastAPI application factory with lifespan initialization and exception mapping."""

from contextlib import asynccontextmanager
import sqlite3
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.agent import BillingAgentRunner
from app.agent.graph import SupportsBindTools
from app.api.routes import router
from app.config import Settings, get_settings
from app.database.db import init_db
from app.database.seed import seed_synthetic_data
from app.logging_config import configure_logging, get_logger
from app.services.exceptions import (
    BillingServiceError,
    ConfirmationExpiredError,
    ConfirmationRequiredError,
    DuplicatePaymentError,
    NotFoundError,
    UnauthorizedError,
    ValidationError,
)

logger = get_logger(__name__)


def create_app(
    settings: Settings | None = None,
    llm: SupportsBindTools | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    cfg = settings or get_settings()
    configure_logging(cfg.log_level)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        init_db(cfg.database_path)
        seed_synthetic_data(cfg.database_path)
        yield

    application = FastAPI(title=cfg.app_name, lifespan=lifespan)
    application.state.db_path = cfg.database_path
    application.state.agent_runner = BillingAgentRunner(llm=llm)
    application.include_router(router)

    @application.exception_handler(UnauthorizedError)
    async def handle_unauthorized(_request: Request, exc: UnauthorizedError) -> JSONResponse:
        return JSONResponse(status_code=401, content={"detail": str(exc)})

    @application.exception_handler(NotFoundError)
    @application.exception_handler(ConfirmationRequiredError)
    async def handle_not_found(_request: Request, exc: BillingServiceError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @application.exception_handler(ValidationError)
    @application.exception_handler(ConfirmationExpiredError)
    @application.exception_handler(DuplicatePaymentError)
    async def handle_validation(_request: Request, exc: BillingServiceError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @application.exception_handler(sqlite3.Error)
    async def handle_db_error(_request: Request, exc: sqlite3.Error) -> JSONResponse:
        logger.error("Database error: %s", type(exc).__name__)
        return JSONResponse(
            status_code=503,
            content={"detail": "Service temporarily unavailable. Please try again later."},
        )

    @application.exception_handler(Exception)
    async def handle_unexpected(_request: Request, exc: Exception) -> JSONResponse:
        logger.error("Unhandled API error: %s", type(exc).__name__)
        return JSONResponse(
            status_code=503,
            content={"detail": "Service temporarily unavailable. Please try again later."},
        )

    return application


app = create_app()
