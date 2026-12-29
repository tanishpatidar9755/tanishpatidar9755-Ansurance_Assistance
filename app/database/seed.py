"""Idempotent synthetic seed data for Medical and Dental insurance policies."""

from app.database.db import db_session
from app.logging_config import get_logger

logger = get_logger(__name__)


def seed_synthetic_data(db_path: str) -> None:
    """Populate synthetic members, Medical/Dental policies, masked cards, and sample payments."""
    with db_session(db_path) as conn:
        conn.executemany(
            """
            INSERT OR IGNORE INTO customers (
                customer_id, name, member_id, dob, zip_code, email, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    "CUST-1001",
                    "Alice Sharma",
                    "MEM12345",
                    "15/08/1998",
                    "462001",
                    "alice@example.com",
                    "2026-01-01T00:00:00+05:30",
                ),
                (
                    "CUST-1002",
                    "Bob Verma",
                    "MEM67890",
                    "20/03/1992",
                    "110001",
                    "bob@example.com",
                    "2026-01-02T00:00:00+05:30",
                ),
            ],
        )

        conn.executemany(
            """
            INSERT OR IGNORE INTO policies (
                policy_id, customer_id, policy_number, policy_type, plan_name,
                premium_amount, outstanding_balance, due_date, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    "POL-MED-1001",
                    "CUST-1001",
                    "POL-MED-1001",
                    "medical",
                    "Comprehensive Medical Care",
                    250.00,
                    250.00,
                    "2027-01-15",
                    "active",
                ),
                (
                    "POL-DEN-1001",
                    "CUST-1001",
                    "POL-DEN-1001",
                    "dental",
                    "Smile Dental Plus",
                    120.00,
                    120.00,
                    "2027-01-20",
                    "active",
                ),
                (
                    "POL-MED-1002",
                    "CUST-1002",
                    "POL-MED-1002",
                    "medical",
                    "Family Medical Shield",
                    420.00,
                    420.00,
                    "2027-01-25",
                    "active",
                ),
                (
                    "POL-DEN-1002",
                    "CUST-1002",
                    "POL-DEN-1002",
                    "dental",
                    "Essential Dental Care",
                    95.00,
                    95.00,
                    "2027-01-28",
                    "active",
                ),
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
                    "2026-01-05T00:00:00+05:30",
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
                    "2026-01-06T00:00:00+05:30",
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
                    "PAY-SEED-MED-001",
                    "CUST-1001",
                    "POL-MED-1001",
                    "PM-1001",
                    250.00,
                    "completed",
                    "SEED-KEY-MED-001",
                    "2026-11-15T10:00:00+05:30",
                ),
                (
                    "PAY-SEED-DEN-001",
                    "CUST-1001",
                    "POL-DEN-1001",
                    "PM-1001",
                    120.00,
                    "completed",
                    "SEED-KEY-DEN-001",
                    "2026-11-20T10:00:00+05:30",
                ),
            ],
        )

    logger.info("Seeded synthetic Medical and Dental billing data in %s", db_path)
