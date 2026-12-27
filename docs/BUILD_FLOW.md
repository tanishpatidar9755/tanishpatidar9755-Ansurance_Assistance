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

## Step 6 — `api` Layer & Tests *(Done)*
**Files created / updated:**
- `app/services/billing_service.py` — Added `get_pending_confirmation_for_session` helper.
- `app/agent/graph.py` — Added `get_pending_interrupt` helper on `BillingAgentRunner`.
- `app/api/__init__.py`
- `app/api/schemas.py` — Pydantic request/response schemas (`HealthResponse`, `LoginRequest`, `LoginResponse`, `ChatRequest`, `ConfirmRequest`, `ChatResponse`, `SessionMenuResponse`).
- `app/api/routes.py` — `GET /health`, `POST /auth/login`, `GET /session/{session_id}`, `POST /chat` (masks full card numbers & CVVs before LLM/logs/checkpointer, aur pending confirmation hone par normal chat ko block karta hai), `POST /chat/confirm` (approve/cancel with session ownership check).
- `app/api/main.py` — FastAPI app factory with lifespan DB init/seed + global exception handlers (`401`, `404`, `422`, `503`, no stack traces).
- `tests/test_api.py` — 4 integration tests with `TestClient` + `FakeApiLLM`.

**Verified:** `31 passed` (Step 1 to Step 6)

## Step 7 — Test Coverage Review & Gap-Fill *(Done)*
**Files updated:**
- `tests/test_services.py` — Added `test_request_payment_fails_when_no_payment_method_exists` (missing payment method).
- `tests/test_api.py` — Added `test_api_payment_cancel_and_duplicate_confirm_rejected` aur `test_api_invalid_amount_and_llm_failure_return_clean_responses`.

**Verified:** `35 passed` (offline, fake LLM)

## Step 8 — Documentation (`README.md`) *(Done)*
**Files created:**
- `README.md` — Project overview, Windows setup, `.env` variables, synthetic demo login accounts, API docs with request/response examples, Mermaid architecture & two-step confirmation sequence diagrams, 35-case test table, design decisions, limitations, and future scope.

## Step 9 — Streamlit Demo UI & Execution Trace *(Done)*
**Files created / updated:**
- `app/agent/graph.py` — `BillingAgentRunner` ab actual turn messages/state se sanitized `trace` list build karta hai (`tool_call`, `args`, `status`, `waiting_for_confirmation`, `executed`, `cancelled`, `error`), bina kisi `customer_id`, `session_id`, card data, secret, ya stack trace ke.
- `app/api/schemas.py` & `app/api/routes.py` — `TraceStep` model aur `ChatResponse.trace` field add kiya.
- `streamlit_app.py` — Demo login sidebar, chat interface, har bot reply ke neeche **"Behind the scenes"** expander (`trace` render karta hai), aur Approve/Cancel confirmation buttons.
- `tests/test_agent.py` & `tests/test_api.py` — Trace assertions aur `test_trace_never_exposes_sensitive_ids_or_secrets` add kiya.

**Verified:** `36 passed` (offline, fake LLM)

## Step 10 — Free Deployment Configs *(Done)*
- `render.yaml` — Render.com free web service blueprint for the FastAPI backend.
- `Dockerfile` & `start.sh` — Hugging Face Spaces (Docker) single-URL deployment running FastAPI (`8080`) + Streamlit (`7860`).
- `streamlit_app.py` — Reads optional `API_BASE_URL` env var for seamless cloud deployment.
- `README.md` with setup instructions, API docs, demo credentials, and Mermaid architecture + workflow diagrams.

## Step 8 — Optional Demo UI *(Pending)*
- Lightweight Streamlit app (`streamlit_app.py`) for interactive demo.
