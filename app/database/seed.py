"""Idempotent synthetic seed data for demo and testing."""

from app.database.db import db_session
from app.logging_config import get_logger

logger = get_logger(__name__)


def seed_synthetic_data(db_path: str) -> None:
    """Populate synthetic customers, policies, tokenized payment methods, and sample payments."""
    with db_session(db_path) as conn:
        conn.executemany(
            """
            INSERT OR IGNORE INTO customers (customer_id, name, email, policy_number, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                ("CUST-1001", "Alice Sharma", "alice@example.com", "POL-1001", "2026-01-01T00:00:00+00:00"),
                ("CUST-1002", "Bob Verma", "bob@example.com", "POL-1002", "2026-01-02T00:00:00+00:00"),
            ],
        )

        conn.executemany(
            """
            INSERT OR IGNORE INTO policies (
                policy_id, customer_id, policy_number, plan_name,
                premium_amount, outstanding_balance, due_date, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("POL-1001", "CUST-1001", "POL-1001", "Comprehensive Auto", 250.00, 250.00, "2027-01-15", "active"),
                ("POL-1002", "CUST-1002", "POL-1002", "Family Health Plus", 420.00, 420.00, "2027-01-20", "active"),
            ],
        )

        conn.executemany(
            """
            INSERT OR IGNORE INTO payment_methods (
                method_id, customer_id, brand, last4, expiry_month,
                expiry_year, token, label, is_default, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    "PM-1001",
                    "CUST-1001",
                    "Visa",
                    "4242",
                    12,
                    2028,
                    "tok_demo_visa_4242",
                    "Personal Visa",
                    1,
                    "2026-01-05T00:00:00+00:00",
                ),
                (
                    "PM-1002",
                    "CUST-1002",
                    "Mastercard",
                    "5555",
                    8,
                    2029,
                    "tok_demo_mc_5555",
                    "Primary Mastercard",
                    1,
                    "2026-01-06T00:00:00+00:00",
                ),
            ],
        )

        conn.executemany(
            """
            INSERT OR IGNORE INTO payments (
                payment_id, customer_id, policy_id, method_id,
                amount, status, idempotency_key, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    "PAY-SEED-001",
                    "CUST-1001",
                    "POL-1001",
                    "PM-1001",
                    250.00,
                    "completed",
                    "SEED-KEY-001",
                    "2026-11-15T10:00:00+00:00",
                ),
            ],
        )

    logger.info("Seeded synthetic billing data in %s", db_path)
