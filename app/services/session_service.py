"""Session identity and Wrap-up Menu service."""

from app.database import repositories as repo
from app.database.db import db_session
from app.logging_config import get_logger
from app.services.dtos import DemoLoginInput, SessionInfoDTO, WrapUpMenuDTO
from app.services.exceptions import UnauthorizedError

logger = get_logger(__name__)

ALL_MODULES: tuple[str, ...] = (
    "check_balance",
    "make_payment",
    "payment_history",
    "add_payment_method",
    "enroll_autopay",
    "update_payment_method",
)


def login_demo_customer(db_path: str, data: DemoLoginInput) -> SessionInfoDTO:
    """Authenticate a synthetic customer and create a server-side session."""
    with db_session(db_path) as conn:
        customer = repo.get_customer_by_email_and_policy(
            conn, email=data.email, policy_number=data.policy_number
        )
        if customer is None:
            logger.warning("Failed demo login attempt for policy %s", data.policy_number)
            raise UnauthorizedError("Invalid email or policy number.")

        session = repo.create_session(conn, customer["customer_id"])
        logger.info("Created session %s for customer %s", session["session_id"], customer["customer_id"])
        return SessionInfoDTO(
            session_id=session["session_id"],
            customer_id=customer["customer_id"],
            customer_name=customer["name"],
            completed_modules=session["completed_modules"],
        )


def get_session_info(db_path: str, session_id: str) -> SessionInfoDTO:
    """Resolve a session_id to its customer and completed modules."""
    with db_session(db_path) as conn:
        session = repo.get_session(conn, session_id)
        if session is None:
            raise UnauthorizedError("Invalid or expired session.")
        customer = repo.get_customer_by_id(conn, session["customer_id"])
        if customer is None:
            raise UnauthorizedError("Session customer not found.")
        return SessionInfoDTO(
            session_id=session["session_id"],
            customer_id=customer["customer_id"],
            customer_name=customer["name"],
            completed_modules=session["completed_modules"],
        )


def get_wrapup_menu(db_path: str, session_id: str) -> WrapUpMenuDTO:
    """Return remaining menu options, excluding completed modules except check_balance."""
    info = get_session_info(db_path, session_id)
    completed_set = set(info.completed_modules)
    available = [
        module
        for module in ALL_MODULES
        if module == "check_balance" or module not in completed_set
    ]
    return WrapUpMenuDTO(
        session_id=session_id,
        available_modules=available,
        completed_modules=info.completed_modules,
    )
