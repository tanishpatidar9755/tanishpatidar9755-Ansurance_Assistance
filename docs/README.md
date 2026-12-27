---
title: Insurance Billing Assistant
emoji: 🛡️
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
---

# Agentic AI Insurance Billing Assistant

An AI-powered conversational assistant built with **FastAPI**, **LangGraph**, **Pydantic**, and **SQLite** that lets customers manage insurance premium billing operations using natural language—while enforcing strict session isolation, input redaction, and two-step payment/AutoPay confirmation in code.

---

## Features

1. **Intent Detection & Tool Routing** — LangGraph `StateGraph` routes natural-language queries to typed billing tools and asks clarifying questions for ambiguous requests.
2. **Check Balance** — Retrieves outstanding premium amounts, due dates, and policy status.
3. **Make Payment (Two-Step Confirmed & Idempotent)** — Stages a pending payment request and pauses at a LangGraph `interrupt()`. Execution happens only after a separate `/chat/confirm` call (or CLI confirmation) with `confirmation_id` enforced as the `idempotency_key`.
4. **Payment History** — Lists previous masked payment transactions.
5. **Add Payment Method** — Registers masked/tokenized dummy payment methods (`brand`, `last4`, expiry, `label`) without storing full card numbers or CVVs.
6. **Enroll AutoPay (Two-Step Confirmed)** — Stages and activates recurring AutoPay authorization using the same explicit confirmation + idempotency flow.
7. **Update Payment Method** — Updates expiry, label, or default status after verifying customer ownership.
8. **Wrap-up Menu** — Tracks completed modules per session and excludes them from subsequent menus, **except `check_balance`**, which always remains available.

---

## Project Structure

```text
app/
├── config.py                  # Typed pydantic-settings config (.env)
├── logging_config.py          # Structured logging + sensitive-data redaction filter
├── api/                       # Layer 1: FastAPI routes, schemas, card/CVV masking, HTTP error mapping
├── agent/                     # Layer 2: LangGraph StateGraph, interrupt() confirmation, LLM fallback
├── tools/                     # Layer 3: LLM-callable tools (customer_id/session_id from RunnableConfig)
├── services/                  # Layer 4: Business logic, validation, TTL, atomic confirmation & idempotency
└── database/                  # Layer 5: SQLite schema, repositories, synthetic seed data
scripts/
└── chat_cli.py                # Interactive terminal CLI
tests/                         # 35 offline unit & integration tests (fake LLM)
```

---

## Setup & Run (Windows)

### 1. Create Virtual Environment & Install Dependencies
```powershell
python -m venv .venv
.venv\Scripts\Activate
pip install -r requirements.txt
```

### 2. Configure Environment Variables
Copy `.env.example` to `.env` and fill in your key:
```powershell
Copy-Item .env.example .env
```

Supported `.env` variables (see `app/config.py`):

| Variable | Description | Example / Default |
|---|---|---|
| `APP_NAME` | FastAPI application title | `Insurance Billing Assistant` |
| `DATABASE_PATH` | SQLite database file path | `data/billing.db` |
| `LOG_LEVEL` | Logging verbosity | `INFO` |
| `LLM_PROVIDER` | Provider identifier | `openai_compatible` |
| `LLM_MODEL` | Chat model name | `openai/gpt-oss-20b` |
| `LLM_API_KEY` | Primary API key (or use `GROQ_API_KEY`) | `""` |
| `GROQ_API_KEY` | Fallback API key when `LLM_API_KEY` is unset | `""` |
| `LLM_BASE_URL` | OpenAI-compatible base URL (e.g., Groq) | `https://api.groq.com/openai/v1` |
| `LLM_TIMEOUT_SECONDS` | LLM request timeout in seconds (`> 0`) | `15.0` |

### 3. Run the FastAPI Server
On Windows, port `8000` can be reserved by Hyper-V/WinNAT; run on port `8080`:
```powershell
uvicorn app.api.main:app --reload --host 127.0.0.1 --port 8080
```
Open Swagger UI at: `http://127.0.0.1:8080/docs`

### 4. Run the Terminal CLI (Optional)
```powershell
.venv\Scripts\python.exe -m scripts.chat_cli
```

---

## Synthetic Demo Login Accounts

Seeded automatically on startup by `app/database/seed.py`:

| Customer ID | Name | Email | Policy Number | Plan | Outstanding Balance | Due Date |
|---|---|---|---|---|---|---|
| `CUST-1001` | Alice Sharma | `alice@example.com` | `POL-1001` | Comprehensive Auto | `$250.00` | `2027-01-15` |
| `CUST-1002` | Bob Verma | `bob@example.com` | `POL-1002` | Family Health Plus | `$420.00` | `2027-01-20` |

---

## API Documentation & Examples

### `GET /health`
Verifies API and SQLite database connectivity (`200 OK` or `503 Service Unavailable`).
```json
{
  "status": "ok"
}
```

### `POST /auth/login`
Validates synthetic `email` + `policy_number` and issues a server-side `session_id` (`401 Unauthorized` on mismatch).

**Request:**
```json
{
  "email": "alice@example.com",
  "policy_number": "POL-1001"
}
```

**Response (`200 OK`):**
```json
{
  "session_id": "55cc1553-6a51-4353-9366-0eb17b10c11c",
  "customer_name": "Alice Sharma",
  "completed_modules": []
}
```

### `GET /session/{session_id}`
Returns the customer name, completed modules, and remaining wrap-up menu options (`check_balance` is always included).

**Response (`200 OK`):**
```json
{
  "session_id": "55cc1553-6a51-4353-9366-0eb17b10c11c",
  "customer_name": "Alice Sharma",
  "available_modules": [
    "check_balance",
    "make_payment",
    "payment_history",
    "add_payment_method",
    "enroll_autopay",
    "update_payment_method"
  ],
  "completed_modules": []
}
```

### `POST /chat`
Masks any full card numbers or CVVs before reaching the LLM, logs, or checkpointer. If a confirmation interrupt is already pending for the session, `/chat` blocks execution and prompts the user to use `/chat/confirm`.

**Request:**
```json
{
  "session_id": "55cc1553-6a51-4353-9366-0eb17b10c11c",
  "message": "Pay 100 on POL-1001"
}
```

**Response (`200 OK` — when Payment/AutoPay confirmation is required):**
```json
{
  "status": "confirmation_required",
  "reply": "Pay $100.00 for policy POL-1001 using Visa ending in 4242. Please confirm (yes) or cancel (no).",
  "confirmation": {
    "confirmation_id": "CONF-1A2B3C4D5E",
    "action_type": "make_payment",
    "summary": "Pay $100.00 for policy POL-1001 using Visa ending in 4242",
    "prompt": "Pay $100.00 for policy POL-1001 using Visa ending in 4242. Please confirm (yes) or cancel (no)."
  }
}
```

### `POST /chat/confirm`
Explicitly approves or cancels an active confirmation belonging to the session (`decision` must be `"approve"` or `"cancel"`). Returns `401` for invalid session, `404` if confirmation does not belong to the session or is not active, and `422` for expired/duplicate/invalid requests.

**Request:**
```json
{
  "session_id": "55cc1553-6a51-4353-9366-0eb17b10c11c",
  "confirmation_id": "CONF-1A2B3C4D5E",
  "decision": "approve"
}
```

**Response (`200 OK`):**
```json
{
  "status": "ok",
  "reply": "Payment confirmed! Payment ID: PAY-1234ABCD, Amount: $100.00, Remaining balance: $150.00. Remaining options: check_balance, payment_history, add_payment_method, enroll_autopay, update_payment_method.",
  "confirmation": null
}
```

---

## Architecture & Confirmation Workflow

### Layered Architecture
```mermaid
flowchart TD
    UI["Client / Swagger / CLI"] --> API["api layer (FastAPI, input masking, HTTP error mapping)"]
    API --> Agent["agent layer (LangGraph StateGraph, interrupt, fallback)"]
    Agent --> Tools["tools layer (Pydantic tools, customer_id from RunnableConfig)"]
    Tools --> Services["services layer (Business rules, TTL, atomic confirmation)"]
    Services --> DB["database layer (SQLite repositories & synthetic seed)"]
```

### Two-Step Confirmation Flow (Payment & AutoPay)
```mermaid
sequenceDiagram
    participant U as User
    participant API as FastAPI (/chat, /chat/confirm)
    participant G as LangGraph (agent / tools / confirmation)
    participant S as billing_service
    participant DB as SQLite

    U->>API: POST /chat ("Pay $100 on POL-1001")
    API->>API: Mask any card/CVV & check pending interrupt
    API->>G: invoke(message, thread_id=session_id)
    G->>Tools: request_payment(policy_id, amount) [customer_id from config]
    Tools->>S: request_payment_confirmation(...)
    S->>DB: Insert pending_confirmations (CONF-xxx, status=pending)
    G->>G: confirmation_node calls interrupt(CONF-xxx)
    G-->>API: status="confirmation_required"
    API-->>U: Show summary + confirmation_id

    U->>API: POST /chat/confirm (confirmation_id, decision="approve")
    API->>S: Verify confirmation belongs to session & customer
    API->>G: invoke(Command(resume={approved: true}))
    G->>S: confirm_and_make_payment(CONF-xxx)
    S->>DB: Atomic claim (status=pending -> confirmed) + insert payment (idempotency_key=CONF-xxx) + update balance
    S-->>G: Receipt + updated wrap-up menu
    G-->>API: status="ok"
    API-->>U: Payment confirmed + remaining menu options
```

---

## Testing

All **35 tests** run completely offline using a fake LLM (`FakeToolCallingLLM` / `FakeApiLLM`) and isolated temporary SQLite databases.

```powershell
.venv\Scripts\python.exe -m pytest -v
```

Latest verified result: **`35 passed in 5.60s`**

| # | File | Test Case | Type | Expected Behaviour |
|---|---|---|---|---|
| 1 | `test_config_and_logging.py` | `test_settings_defaults` | Positive | Loads safe defaults without hardcoded secrets. |
| 2 | `test_config_and_logging.py` | `test_settings_groq_key_fallback` | Positive | Falls back to `GROQ_API_KEY` when `LLM_API_KEY` is unset. |
| 3 | `test_config_and_logging.py` | `test_settings_rejects_non_positive_timeout` | Negative | Rejects `llm_timeout_seconds <= 0` with `ValidationError`. |
| 4 | `test_config_and_logging.py` | `test_redact_sensitive_text_masks_card_cvv_and_secrets` | Positive | Masks card numbers, CVVs, and API keys/tokens in text. |
| 5 | `test_config_and_logging.py` | `test_sensitive_data_filter_applies_to_logger` | Positive | Redacts card/CVV values automatically before log emission. |
| 6 | `test_database.py` | `test_seed_is_idempotent` | Positive | Repeated seeding does not duplicate customers, policies, or methods. |
| 7 | `test_database.py` | `test_demo_login_customer_lookup` | Pos / Neg | Matches synthetic email + policy; returns `None` on mismatch. |
| 8 | `test_database.py` | `test_payment_method_create_and_owner_scoped_update` | Pos / Neg | Stores only `last4`/token; blocks updates from another customer. |
| 9 | `test_database.py` | `test_payment_idempotency_key_enforced_in_db` | Negative | Duplicate `idempotency_key` raises `sqlite3.IntegrityError`. |
| 10 | `test_database.py` | `test_pending_confirmation_and_session_modules` | Positive | Persists confirmation status and deduplicates completed modules. |
| 11 | `test_services.py` | `test_demo_login_and_wrapup_menu_behavior` | Pos / Neg | Rejects bad login; hides completed modules except `check_balance`. |
| 12 | `test_services.py` | `test_payment_method_add_and_ownership_enforced_on_update` | Pos / Neg | Rejects invalid `last4`; blocks cross-customer update (`NotFoundError`). |
| 13 | `test_services.py` | `test_payment_validation_and_session_isolation` | Negative | Rejects `amount <= 0`, `amount > balance`, and cross-session/customer confirms. |
| 14 | `test_services.py` | `test_payment_confirmation_expires_after_ttl` | Negative | Rejects expired confirmations with `ConfirmationExpiredError`. |
| 15 | `test_services.py` | `test_parallel_payment_confirmation_never_double_charges` | Negative | Across 4 concurrent threads, only 1 succeeds; others get `DuplicatePaymentError`. |
| 16 | `test_services.py` | `test_payment_and_balance_update_are_atomic` | Negative | If balance update fails, payment insert rolls back atomically. |
| 17 | `test_services.py` | `test_autopay_requires_confirmation_and_is_idempotent` | Pos / Neg | Stages then activates AutoPay; duplicate confirm raises `DuplicatePaymentError`. |
| 18 | `test_services.py` | `test_request_payment_fails_when_no_payment_method_exists` | Negative | Raises `ValidationError` when customer has no saved payment method. |
| 19 | `test_tools.py` | `test_tools_never_expose_customer_or_session_id_to_llm` | Negative | Ensures `customer_id`, `session_id`, `db_path` are absent from tool schemas. |
| 20 | `test_tools.py` | `test_no_confirmation_or_execution_tool_exists` | Negative | Ensures no LLM tool can confirm or execute payment/AutoPay. |
| 21 | `test_tools.py` | `test_read_and_payment_method_tools` | Positive | Balance, history, add/update/list methods, and wrap-up menu work via `RunnableConfig`. |
| 22 | `test_tools.py` | `test_request_payment_and_autopay_only_stage_pending` | Positive | Staging tools create `pending` requests without deducting balance. |
| 23 | `test_tools.py` | `test_tool_domain_errors_return_clean_messages` | Negative | Returns clean JSON errors without stack traces on invalid inputs or missing config. |
| 24 | `test_agent.py` | `test_agent_check_balance_tool_flow` | Positive | Routes balance query to `check_balance` tool and summarizes result. |
| 25 | `test_agent.py` | `test_agent_ambiguous_query_asks_clarifying_question` | Negative | Ambiguous query returns a clarifying question without tool execution. |
| 26 | `test_agent.py` | `test_payment_interrupt_and_resume_confirm_and_wrapup_menu` | Positive | Pauses at `interrupt()`, executes only on `resume=True`, updates wrap-up menu. |
| 27 | `test_agent.py` | `test_payment_interrupt_cancel_leaves_balance_unchanged` | Negative | Resuming with `approved=False` cancels without charging. |
| 28 | `test_agent.py` | `test_autopay_interrupt_and_resume_confirm` | Positive | AutoPay pauses at `interrupt()` and activates only on `resume=True`. |
| 29 | `test_agent.py` | `test_llm_timeout_returns_friendly_fallback` | Negative | LLM timeout returns a friendly fallback message without crashing. |
| 30 | `test_api.py` | `test_health_and_auth_login_status_codes` | Pos / Neg | `/health` -> `200`; valid login -> `200`; invalid login -> `401`. |
| 31 | `test_api.py` | `test_chat_masks_card_and_cvv_before_llm_and_checkpointer` | Negative | Full card & CVV are masked before reaching LLM, logs, or checkpointer. |
| 32 | `test_api.py` | `test_pending_confirmation_blocks_normal_chat_and_requires_matching_session` | Pos / Neg | Pending interrupt blocks `/chat`; wrong session -> `404`; bad decision -> `422`; approve -> `200`. |
| 33 | `test_api.py` | `test_invalid_session_and_db_failure_return_401_and_503` | Negative | Invalid session -> `401`; DB failure -> `503` without stack trace. |
| 34 | `test_api.py` | `test_api_payment_cancel_and_duplicate_confirm_rejected` | Pos / Neg | `/chat/confirm` cancel leaves balance intact; duplicate confirm returns `404`. |
| 35 | `test_api.py` | `test_api_invalid_amount_and_llm_failure_return_clean_responses` | Negative | Over-balance tool call and LLM outage return clean `200` messages without crashing. |

---

## Design Decisions, Limitations & Future Scope

### Key Design Decisions
- **Session Identity Isolation:** `customer_id` and `session_id` are injected via LangGraph `RunnableConfig` and are never part of any LLM tool schema.
- **Code-Enforced Two-Step Confirmation:** The LLM can only stage `pending_confirmations`; execution happens exclusively after a LangGraph `interrupt()` is resumed via `/chat/confirm` (or CLI prompt), using `confirmation_id` as the database `idempotency_key`.
- **Atomic Transactions & TTL:** Pending confirmations expire after 5 minutes and are claimed atomically (`UPDATE ... WHERE status = 'pending'`) inside the same SQLite transaction that records the payment and updates the policy balance.

### Limitations
- **Demo Login Only:** `POST /auth/login` uses synthetic `email` + `policy_number` matching for local demonstration. It is **not** real authentication (no password hashing, MFA, OAuth/JWT, or session expiration).
- **In-Memory Checkpointer:** LangGraph uses `MemorySaver`, so active conversation threads and pending `interrupt()` states reset if the server restarts.
- **Simulated Payments:** No real payment gateway is called; payment methods store only masked `last4` and dummy tokens.

### Future Scope
- Replace `MemorySaver` with a persistent SQLite/PostgreSQL LangGraph checkpointer.
- Add real JWT/OAuth2 authentication and a Streamlit demo UI (`streamlit_app.py`).
- Integrate a real payment gateway webhook/tokenization flow.
