"""Login-free session management, conversational verification binding, and Wrap-up Menu service."""

from app.database import repositories as repo
from app.database.db import db_session
from app.logging_config import get_logger
from app.services.dtos import (
    MemberVerificationInput,
    PolicyBalanceDTO,
    SessionInfoDTO,
    VerificationResultDTO,
    WrapUpMenuDTO,
)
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


def create_anonymous_session(db_path: str) -> SessionInfoDTO:
    """Create a new login-free session awaiting conversational member verification."""
    with db_session(db_path) as conn:
        session = repo.create_session(conn, customer_id=None)
    logger.info("Created anonymous session %s", session["session_id"])
    return SessionInfoDTO(
        session_id=session["session_id"],
        is_verified=False,
        completed_modules=session["completed_modules"],
    )


def get_session_info(db_path: str, session_id: str) -> SessionInfoDTO:
    """Resolve a session_id to its verification state, customer (if verified), and completed modules."""
    with db_session(db_path) as conn:
        session = repo.get_session(conn, session_id)
        if session is None:
            raise UnauthorizedError("Invalid or expired session.")
        customer_id = session.get("customer_id")
        customer_name: str | None = None
        if customer_id:
            customer = repo.get_customer_by_id(conn, customer_id)
            if customer is None:
                raise UnauthorizedError("Session customer not found.")
            customer_name = customer["name"]
        return SessionInfoDTO(
            session_id=session["session_id"],
            is_verified=bool(customer_id),
            customer_id=customer_id,
            customer_name=customer_name,
            verified_policy_type=session.get("verified_policy_type"),
            verified_policy_id=session.get("verified_policy_id"),
            completed_modules=session["completed_modules"],
        )


def verify_and_bind_session(
    db_path: str, session_id: str, data: MemberVerificationInput
) -> VerificationResultDTO:
    """Verify Member ID, DOB, ZIP Code, and policy_type, then bind the customer to the session."""
    with db_session(db_path, immediate=True) as conn:
        session = repo.get_session(conn, session_id)
        if session is None:
            raise UnauthorizedError("Invalid or expired session.")

        matched = repo.verify_customer_and_policy(
            conn,
            member_id=data.member_id,
            dob=data.dob,
            zip_code=data.zip_code,
            policy_type=data.policy_type,
        )
        if matched is None:
            logger.warning("Verification failed for session %s (policy_type=%s)", session_id, data.policy_type)
            raise UnauthorizedError(
                "Verification failed. Please double-check your policy type, Member ID, "
                "Date of Birth, and ZIP Code and try again."
            )

        customer, policy = matched
        repo.bind_verified_session(
            conn,
            session_id=session_id,
            customer_id=customer["customer_id"],
            policy_type=policy["policy_type"],
            policy_id=policy["policy_id"],
        )

    logger.info(
        "Verified session %s for customer %s (%s)",
        session_id,
        customer["customer_id"],
        policy["policy_type"],
    )
    return VerificationResultDTO(
        verified=True,
        customer_name=customer["name"],
        policy_type=policy["policy_type"],
        policy=PolicyBalanceDTO(**policy),
    )


def require_verified_session(db_path: str, session_id: str) -> SessionInfoDTO:
    """Return SessionInfoDTO only if the session has completed member verification."""
    info = get_session_info(db_path, session_id)
    if not info.is_verified or not info.customer_id:
        raise UnauthorizedError(
            "Please verify your policy type (Medical or Dental Insurance), Member ID, "
            "Date of Birth, and ZIP Code first."
        )
    return info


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
