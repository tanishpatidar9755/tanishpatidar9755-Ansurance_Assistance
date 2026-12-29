"""SQLite repository functions for billing, payment methods, confirmations, and sessions."""

from datetime import datetime, timedelta, timezone
import json
import sqlite3
from typing import Any
import uuid

IST = timezone(timedelta(hours=5, minutes=30))


def _utc_now_iso() -> str:
    """Return current Indian Standard Time (IST +05:30) timestamp in ISO-8601 format."""
    return datetime.now(IST).isoformat()


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    """Convert a sqlite3.Row to a plain dict, or return None."""
    return dict(row) if row is not None else None


# --- Customers & Policies ---

def verify_customer_and_policy(
    conn: sqlite3.Connection,
    member_id: str,
    dob: str,
    zip_code: str,
    policy_type: str,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Verify Member ID, DOB, ZIP Code, and policy_type ('medical' or 'dental')."""
    cust_row = conn.execute(
        """
        SELECT customer_id, name, member_id, dob, zip_code, email, created_at
        FROM customers
        WHERE UPPER(member_id) = UPPER(?)
          AND dob = ?
          AND zip_code = ?
        """,
        (member_id.strip(), dob.strip(), zip_code.strip()),
    ).fetchone()
    if cust_row is None:
        return None

    customer = dict(cust_row)
    pol_row = conn.execute(
        """
        SELECT policy_id, customer_id, policy_number, policy_type, plan_name,
               premium_amount, outstanding_balance, due_date, status
        FROM policies
        WHERE customer_id = ? AND LOWER(policy_type) = LOWER(?)
        """,
        (customer["customer_id"], policy_type.strip()),
    ).fetchone()
    if pol_row is None:
        return None
    return customer, dict(pol_row)


def get_customer_by_id(conn: sqlite3.Connection, customer_id: str) -> dict[str, Any] | None:
    """Fetch a customer by ID."""
    row = conn.execute(
        """
        SELECT customer_id, name, member_id, dob, zip_code, email, created_at
        FROM customers
        WHERE customer_id = ?
        """,
        (customer_id,),
    ).fetchone()
    return _row_to_dict(row)


def get_policies_by_customer(
    conn: sqlite3.Connection, customer_id: str, policy_type: str | None = None
) -> list[dict[str, Any]]:
    """Return all policies belonging to a customer, optionally filtered by policy_type."""
    if policy_type:
        rows = conn.execute(
            """
            SELECT policy_id, customer_id, policy_number, policy_type, plan_name,
                   premium_amount, outstanding_balance, due_date, status
            FROM policies
            WHERE customer_id = ? AND LOWER(policy_type) = LOWER(?)
            ORDER BY policy_number ASC
            """,
            (customer_id, policy_type.strip()),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT policy_id, customer_id, policy_number, policy_type, plan_name,
                   premium_amount, outstanding_balance, due_date, status
            FROM policies
            WHERE customer_id = ?
            ORDER BY policy_number ASC
            """,
            (customer_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_policy_by_id(
    conn: sqlite3.Connection, policy_id: str, customer_id: str
) -> dict[str, Any] | None:
    """Fetch a single policy scoped to the given customer."""
    row = conn.execute(
        """
        SELECT policy_id, customer_id, policy_number, policy_type, plan_name,
               premium_amount, outstanding_balance, due_date, status
        FROM policies
        WHERE policy_id = ? AND customer_id = ?
        """,
        (policy_id, customer_id),
    ).fetchone()
    return _row_to_dict(row)


def update_policy_balance(
    conn: sqlite3.Connection, policy_id: str, customer_id: str, new_balance: float
) -> bool:
    """Update the outstanding balance for a customer's policy."""
    cursor = conn.execute(
        """
        UPDATE policies
        SET outstanding_balance = ?
        WHERE policy_id = ? AND customer_id = ?
        """,
        (round(new_balance, 2), policy_id, customer_id),
    )
    return cursor.rowcount > 0


# --- Payment Methods (masked/tokenized only) ---

def list_payment_methods(conn: sqlite3.Connection, customer_id: str) -> list[dict[str, Any]]:
    """List all tokenized payment methods for a customer."""
    rows = conn.execute(
        """
        SELECT method_id, customer_id, brand, last4, expiry_month,
               expiry_year, token, label, is_default, created_at
        FROM payment_methods
        WHERE customer_id = ?
        ORDER BY is_default DESC, created_at ASC
        """,
        (customer_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_payment_method_by_id(
    conn: sqlite3.Connection, method_id: str, customer_id: str
) -> dict[str, Any] | None:
    """Fetch a payment method only if it belongs to the given customer."""
    row = conn.execute(
        """
        SELECT method_id, customer_id, brand, last4, expiry_month,
               expiry_year, token, label, is_default, created_at
        FROM payment_methods
        WHERE method_id = ? AND customer_id = ?
        """,
        (method_id, customer_id),
    ).fetchone()
    return _row_to_dict(row)


def clear_default_payment_methods(conn: sqlite3.Connection, customer_id: str) -> None:
    """Clear the default flag across all payment methods for a customer."""
    conn.execute(
        "UPDATE payment_methods SET is_default = 0 WHERE customer_id = ?",
        (customer_id,),
    )


def create_payment_method(
    conn: sqlite3.Connection,
    customer_id: str,
    brand: str,
    last4: str,
    expiry_month: int,
    expiry_year: int,
    token: str,
    label: str,
    is_default: bool = False,
) -> dict[str, Any]:
    """Insert a new masked/tokenized payment method."""
    if is_default:
        clear_default_payment_methods(conn, customer_id)

    method_id = f"PM-{uuid.uuid4().hex[:8].upper()}"
    created_at = _utc_now_iso()
    conn.execute(
        """
        INSERT INTO payment_methods (
            method_id, customer_id, brand, last4, expiry_month,
            expiry_year, token, label, is_default, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            method_id,
            customer_id,
            brand,
            last4,
            expiry_month,
            expiry_year,
            token,
            label,
            1 if is_default else 0,
            created_at,
        ),
    )
    created = get_payment_method_by_id(conn, method_id, customer_id)
    assert created is not None
    return created


def update_payment_method(
    conn: sqlite3.Connection,
    method_id: str,
    customer_id: str,
    expiry_month: int | None = None,
    expiry_year: int | None = None,
    label: str | None = None,
    is_default: bool | None = None,
) -> dict[str, Any] | None:
    """Update allowed fields on a customer-owned payment method."""
    existing = get_payment_method_by_id(conn, method_id, customer_id)
    if existing is None:
        return None

    if is_default is True:
        clear_default_payment_methods(conn, customer_id)

    new_month = expiry_month if expiry_month is not None else existing["expiry_month"]
    new_year = expiry_year if expiry_year is not None else existing["expiry_year"]
    new_label = label if label is not None else existing["label"]
    new_default = (1 if is_default else 0) if is_default is not None else existing["is_default"]

    conn.execute(
        """
        UPDATE payment_methods
        SET expiry_month = ?, expiry_year = ?, label = ?, is_default = ?
        WHERE method_id = ? AND customer_id = ?
        """,
        (new_month, new_year, new_label, new_default, method_id, customer_id),
    )
    return get_payment_method_by_id(conn, method_id, customer_id)


# --- Pending Confirmations ---

def create_pending_confirmation(
    conn: sqlite3.Connection,
    customer_id: str,
    session_id: str,
    action_type: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Create a pending confirmation record whose ID serves as the idempotency key."""
    confirmation_id = f"CONF-{uuid.uuid4().hex[:10].upper()}"
    created_at = _utc_now_iso()
    conn.execute(
        """
        INSERT INTO pending_confirmations (
            confirmation_id, customer_id, session_id, action_type,
            payload_json, status, created_at, confirmed_at
        ) VALUES (?, ?, ?, ?, ?, 'pending', ?, NULL)
        """,
        (confirmation_id, customer_id, session_id, action_type, json.dumps(payload), created_at),
    )
    row = get_pending_confirmation(conn, confirmation_id, customer_id)
    assert row is not None
    return row


def get_pending_confirmation(
    conn: sqlite3.Connection, confirmation_id: str, customer_id: str
) -> dict[str, Any] | None:
    """Fetch a confirmation record scoped to the customer."""
    row = conn.execute(
        """
        SELECT confirmation_id, customer_id, session_id, action_type,
               payload_json, status, created_at, confirmed_at
        FROM pending_confirmations
        WHERE confirmation_id = ? AND customer_id = ?
        """,
        (confirmation_id, customer_id),
    ).fetchone()
    if row is None:
        return None
    data = dict(row)
    data["payload"] = json.loads(data.pop("payload_json"))
    return data


def mark_confirmation_status(
    conn: sqlite3.Connection, confirmation_id: str, customer_id: str, status: str
) -> bool:
    """Update confirmation status ('confirmed', 'cancelled', or 'expired')."""
    confirmed_at = _utc_now_iso() if status == "confirmed" else None
    cursor = conn.execute(
        """
        UPDATE pending_confirmations
        SET status = ?, confirmed_at = ?
        WHERE confirmation_id = ? AND customer_id = ?
        """,
        (status, confirmed_at, confirmation_id, customer_id),
    )
    return cursor.rowcount > 0


def claim_pending_confirmation(
    conn: sqlite3.Connection,
    confirmation_id: str,
    customer_id: str,
    session_id: str,
    action_type: str,
) -> bool:
    """Atomically claim a pending confirmation for the exact customer, session, and action."""
    cursor = conn.execute(
        """
        UPDATE pending_confirmations
        SET status = 'confirmed', confirmed_at = ?
        WHERE confirmation_id = ?
          AND customer_id = ?
          AND session_id = ?
          AND action_type = ?
          AND status = 'pending'
        """,
        (_utc_now_iso(), confirmation_id, customer_id, session_id, action_type),
    )
    return cursor.rowcount == 1


# --- Payments ---

def list_payments_by_customer(
    conn: sqlite3.Connection, customer_id: str, policy_type: str | None = None
) -> list[dict[str, Any]]:
    """Return payment history for a customer, optionally filtered by policy_type."""
    if policy_type:
        rows = conn.execute(
            """
            SELECT p.payment_id, p.customer_id, p.policy_id, p.method_id,
                   p.amount, p.status, p.idempotency_key, p.created_at,
                   pm.brand AS method_brand, pm.last4 AS method_last4,
                   pol.policy_type AS policy_type
            FROM payments p
            JOIN payment_methods pm ON p.method_id = pm.method_id
            JOIN policies pol ON p.policy_id = pol.policy_id
            WHERE p.customer_id = ? AND LOWER(pol.policy_type) = LOWER(?)
            ORDER BY p.created_at DESC
            """,
            (customer_id, policy_type.strip()),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT p.payment_id, p.customer_id, p.policy_id, p.method_id,
                   p.amount, p.status, p.idempotency_key, p.created_at,
                   pm.brand AS method_brand, pm.last4 AS method_last4,
                   pol.policy_type AS policy_type
            FROM payments p
            JOIN payment_methods pm ON p.method_id = pm.method_id
            JOIN policies pol ON p.policy_id = pol.policy_id
            WHERE p.customer_id = ?
            ORDER BY p.created_at DESC
            """,
            (customer_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_payment_by_idempotency_key(
    conn: sqlite3.Connection, idempotency_key: str, customer_id: str
) -> dict[str, Any] | None:
    """Look up an existing payment by idempotency key for deduplication."""
    row = conn.execute(
        """
        SELECT payment_id, customer_id, policy_id, method_id,
               amount, status, idempotency_key, created_at
        FROM payments
        WHERE idempotency_key = ? AND customer_id = ?
        """,
        (idempotency_key, customer_id),
    ).fetchone()
    return _row_to_dict(row)


def create_payment(
    conn: sqlite3.Connection,
    customer_id: str,
    policy_id: str,
    method_id: str,
    amount: float,
    idempotency_key: str,
    status: str = "completed",
) -> dict[str, Any]:
    """Insert a simulated payment transaction with a unique idempotency key."""
    payment_id = f"PAY-{uuid.uuid4().hex[:8].upper()}"
    created_at = _utc_now_iso()
    conn.execute(
        """
        INSERT INTO payments (
            payment_id, customer_id, policy_id, method_id,
            amount, status, idempotency_key, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (payment_id, customer_id, policy_id, method_id, round(amount, 2), status, idempotency_key, created_at),
    )
    created = get_payment_by_idempotency_key(conn, idempotency_key, customer_id)
    assert created is not None
    return created


# --- AutoPay Enrollments ---

def get_autopay_by_customer(conn: sqlite3.Connection, customer_id: str) -> list[dict[str, Any]]:
    """Return active/existing AutoPay enrollments for a customer."""
    rows = conn.execute(
        """
        SELECT autopay_id, customer_id, policy_id, method_id,
               day_of_month, idempotency_key, status, authorized_at
        FROM autopay_enrollments
        WHERE customer_id = ?
        ORDER BY authorized_at DESC
        """,
        (customer_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_autopay_by_idempotency_key(
    conn: sqlite3.Connection, idempotency_key: str, customer_id: str
) -> dict[str, Any] | None:
    """Look up an AutoPay enrollment by idempotency key."""
    row = conn.execute(
        """
        SELECT autopay_id, customer_id, policy_id, method_id,
               day_of_month, idempotency_key, status, authorized_at
        FROM autopay_enrollments
        WHERE idempotency_key = ? AND customer_id = ?
        """,
        (idempotency_key, customer_id),
    ).fetchone()
    return _row_to_dict(row)


def upsert_autopay_enrollment(
    conn: sqlite3.Connection,
    customer_id: str,
    policy_id: str,
    method_id: str,
    day_of_month: int,
    idempotency_key: str,
) -> dict[str, Any]:
    """Create or update an AutoPay enrollment for a policy."""
    autopay_id = f"AUTO-{uuid.uuid4().hex[:8].upper()}"
    authorized_at = _utc_now_iso()
    conn.execute(
        """
        INSERT INTO autopay_enrollments (
            autopay_id, customer_id, policy_id, method_id,
            day_of_month, idempotency_key, status, authorized_at
        ) VALUES (?, ?, ?, ?, ?, ?, 'active', ?)
        ON CONFLICT(policy_id) DO UPDATE SET
            method_id = excluded.method_id,
            day_of_month = excluded.day_of_month,
            idempotency_key = excluded.idempotency_key,
            status = 'active',
            authorized_at = excluded.authorized_at
        """,
        (autopay_id, customer_id, policy_id, method_id, day_of_month, idempotency_key, authorized_at),
    )
    created = get_autopay_by_idempotency_key(conn, idempotency_key, customer_id)
    assert created is not None
    return created


# --- Sessions & Wrap-up Menu State ---

def create_session(conn: sqlite3.Connection, customer_id: str | None = None) -> dict[str, Any]:
    """Create a new server-side session (unverified until member verification succeeds)."""
    session_id = str(uuid.uuid4())
    created_at = _utc_now_iso()
    conn.execute(
        """
        INSERT INTO sessions (
            session_id, customer_id, verified_policy_type, verified_policy_id,
            completed_modules_json, created_at
        ) VALUES (?, ?, NULL, NULL, '[]', ?)
        """,
        (session_id, customer_id, created_at),
    )
    session = get_session(conn, session_id)
    assert session is not None
    return session


def bind_verified_session(
    conn: sqlite3.Connection,
    session_id: str,
    customer_id: str,
    policy_type: str,
    policy_id: str,
) -> dict[str, Any] | None:
    """Bind a verified customer and policy to an existing session."""
    conn.execute(
        """
        UPDATE sessions
        SET customer_id = ?, verified_policy_type = ?, verified_policy_id = ?
        WHERE session_id = ?
        """,
        (customer_id, policy_type, policy_id, session_id),
    )
    return get_session(conn, session_id)


def get_session(conn: sqlite3.Connection, session_id: str) -> dict[str, Any] | None:
    """Fetch session details including verification state and completed_modules."""
    row = conn.execute(
        """
        SELECT session_id, customer_id, verified_policy_type, verified_policy_id,
               completed_modules_json, created_at
        FROM sessions
        WHERE session_id = ?
        """,
        (session_id,),
    ).fetchone()
    if row is None:
        return None
    data = dict(row)
    data["completed_modules"] = json.loads(data.pop("completed_modules_json"))
    return data


def add_completed_module(conn: sqlite3.Connection, session_id: str, module_name: str) -> list[str]:
    """Mark a module as completed for the session (idempotent) and return the updated list."""
    session = get_session(conn, session_id)
    if session is None:
        return []
    completed: list[str] = session["completed_modules"]
    if module_name not in completed:
        completed.append(module_name)
        conn.execute(
            "UPDATE sessions SET completed_modules_json = ? WHERE session_id = ?",
            (json.dumps(completed), session_id),
        )
    return completed
