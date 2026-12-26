# Build Flow — Agentic AI Insurance Billing Assistant

Is file mein step-by-step record hai ki kaunsa code kab aur kyun likha gaya hai. Har naye step ke saath isse update kiya jayega taaki aap end-to-end project flow easily samjha sakein.

## Architecture Order (Bottom-Up)
Dependencies sirf neeche ki taraf flow karti hain:
`api -> agent -> tools -> services -> database`

---

## Step 0 — Project Rules & Setup
- **[AGENTS.md](AGENTS.md)**: Architecture layers, type hints, Pydantic validation, session-based `customer_id`, payment confirmation + idempotency, no sensitive data, offline tests, aur simplicity rules.
- **[requirement.md](requirement.md)**: 8 functional modules + technical deliverables.
- **[.gitignore](.gitignore)**: `.env`, `.venv/`, `__pycache__/`, `.pytest_cache/`, aur `*.db` ko GitHub push se exclude kiya.

---

## Step 1 — Config, Logging & Tests *(Done)*
**Files created:**
- `requirements.txt` — Free/open-source stack (`fastapi`, `uvicorn`, `pydantic-settings`, `langgraph`, `langchain-core`, `langchain-openai`, `pytest`, `httpx`, `streamlit`).
- `.env.example` — Safe environment variable template (no hardcoded secrets).
- `app/__init__.py`
- `app/config.py` — `Settings` (`pydantic-settings`) with `llm_timeout_seconds` validation.
- `app/logging_config.py` — Structured logging + `SensitiveDataFilter` (card numbers, CVVs, aur secrets ko `[REDACTED]` karta hai).
- `tests/test_config_and_logging.py` — 4 unit tests (defaults, invalid timeout, redaction, logger filter).

**Verified:** `4 passed`

---

## Step 2 — `database` Layer & Tests *(Done)*
**Files created / updated:**
- `app/database/__init__.py`
- `app/database/db.py` — SQLite connection (`PRAGMA foreign_keys = ON`), `db_session(..., immediate=...)` transaction context manager, aur `init_db()` (7 tables: `customers`, `policies`, `payment_methods`, `pending_confirmations`, `payments`, `autopay_enrollments`, `sessions`).
- `app/database/repositories.py` — Pure SQLite queries (`customer_id`-scoped lookups, masked-only `payment_methods`, atomic `claim_pending_confirmation`, unique `idempotency_key` on `payments` and `autopay_enrollments`, session `completed_modules`).
- `app/database/seed.py` — Idempotent synthetic demo data (`CUST-1001` Alice / `POL-1001`, `CUST-1002` Bob / `POL-1002`).
- `tests/test_database.py` — 5 tests (idempotent seeding, demo login lookup, owner-scoped payment method update, DB idempotency rejection, confirmation + session tracking).

**Verified:** `9 passed` (Step 1 + Step 2)

---

## Step 3 — `services` Layer & Tests *(Done)*
**Files created:**
- `app/services/__init__.py`
- `app/services/exceptions.py` — Domain exceptions (`NotFoundError`, `UnauthorizedError`, `ValidationError`, `ConfirmationRequiredError`, `ConfirmationExpiredError`, `DuplicatePaymentError`).
- `app/services/dtos.py` — Pydantic DTOs for all service inputs/outputs.
- `app/services/session_service.py` — Demo login (`login_demo_customer`), session resolution, aur **Wrap-up Menu** (completed modules exclude hote hain, **except `check_balance`**).
- `app/services/payment_method_service.py` — `list_methods`, `add_method` (masked `last4` + simulated token only), aur `update_method` (customer ownership check enforced).
- `app/services/billing_service.py`:
  - `check_balance` & `get_payment_history`
  - `request_payment_confirmation` & `confirm_and_make_payment` (customer + session match, 5-min TTL expiry, atomic `claim_pending_confirmation`, `confirmation_id` as `idempotency_key`, `0 < amount <= outstanding_balance`, payment + balance update ek hi transaction mein).
  - `request_autopay_confirmation` & `confirm_autopay_enrollment` (same two-step confirmation + expiry + idempotency).
  - Wrap-up modules sirf success par completed mark hote hain.
- `tests/test_services.py` — 7 tests (wrap-up menu, ownership enforcement, session/customer isolation, TTL expiry, 4-thread parallel confirmation safety, transaction rollback atomicity, AutoPay idempotency).

**Verified:** `16 passed` (Step 1 + Step 2 + Step 3)

---

## Step 4 — `tools` Layer & Tests *(Done)*
**Files created:**
- `app/tools/__init__.py`
- `app/tools/billing_tools.py` — 8 LLM-callable tools (`check_balance`, `get_payment_history`, `list_payment_methods`, `add_payment_method`, `update_payment_method`, `request_payment`, `request_autopay`, `get_wrapup_menu`). `customer_id` aur `session_id` sirf `RunnableConfig` se inject hote hain; `confirm_and_make_payment` aur `confirm_autopay_enrollment` tools ke roop mein exposed nahi hain; domain errors clean JSON error messages return karte hain.
- `tests/test_tools.py` — 5 tests (LLM schema isolation check, no confirmation tool check, tool CRUD/wrap-up flow, pending-only staging check, clean error handling).

**Verified:** `21 passed` (Step 1 + Step 2 + Step 3 + Step 4)

## Step 5 — `agent` Layer & Tests *(Done)*
**Files created:**
- `app/agent/__init__.py`
- `app/agent/state.py` — Typed `AgentState` (`messages` with `add_messages` reducer).
- `app/agent/graph.py` — LangGraph `StateGraph` (`agent` node, `ToolNode`, aur `confirmation` node) + `MemorySaver` checkpointer keyed by `thread_id=session_id`. Payment aur AutoPay ke liye `interrupt()` use hota hai (node mein `interrupt()` se pehle zero side-effects); execution sirf separate user resume (`Command(resume=...)`) par hota hai. LLM timeout + friendly fallback aur `FakeToolCallingLLM` support included.
- `scripts/chat_cli.py` — Terminal CLI demo login + interactive chat + confirmation prompt ke saath.
- `tests/test_agent.py` — 6 offline tests (balance tool flow, ambiguous query clarification, payment interrupt+confirm+wrap-up menu, payment cancel, AutoPay interrupt+confirm, LLM timeout fallback).

**Verified:** `27 passed` (Step 1 + Step 2 + Step 3 + Step 4 + Step 5)

## Step 6 — `api` Layer & Tests *(Pending)*
- FastAPI routes (`/health`, `/auth/login`, `/chat`, `/chat/confirm`, `/session/{session_id}`).
- Mask/reject full card numbers or CVVs in chat input **before** reaching LLM, logs, or checkpointer.
- Integration tests with `TestClient` / `httpx`.

## Step 7 — Documentation *(Pending)*
- `README.md` with setup instructions, API docs, demo credentials, and Mermaid architecture + workflow diagrams.

## Step 8 — Optional Demo UI *(Pending)*
- Lightweight Streamlit app (`streamlit_app.py`) for interactive demo.
