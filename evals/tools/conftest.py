"""Shared isolated database and session fixtures for tool-wise evaluations."""

from pathlib import Path
from typing import Any

import pytest

from app.database.db import init_db
from app.database.seed import seed_synthetic_data
from app.services import session_service
from app.services.dtos import MemberVerificationInput


@pytest.fixture()
def eval_db(tmp_path: Path) -> str:
    """Create an isolated seeded SQLite DB separate from data/billing.db."""
    db_file = str(tmp_path / "eval_tools.db")
    init_db(db_file)
    seed_synthetic_data(db_file)
    return db_file


def make_config(session_id: str, db_path: str) -> dict[str, Any]:
    """Build server-side RunnableConfig bound to a session_id."""
    return {"configurable": {"session_id": session_id, "db_path": db_path}}


def new_unverified_session(db_path: str) -> tuple[str, dict[str, Any]]:
    """Create a fresh unverified session and its RunnableConfig."""
    session = session_service.create_anonymous_session(db_path)
    return session.session_id, make_config(session.session_id, db_path)


def new_verified_session(
    db_path: str,
    policy_type: str = "Medical Insurance",
    member_id: str = "MEM12345",
    dob: str = "15/08/1998",
    zip_code: str = "462001",
) -> tuple[str, dict[str, Any]]:
    """Create and verify a session against synthetic member data."""
    session_id, config = new_unverified_session(db_path)
    session_service.verify_and_bind_session(
        db_path,
        session_id,
        MemberVerificationInput(
            policy_type=policy_type,
            member_id=member_id,
            dob=dob,
            zip_code=zip_code,
        ),
    )
    return session_id, config
