# AGENTS.md

Project rules for the **Agentic AI Insurance Billing Assistant**. Keep the codebase production-quality, clean, and simple enough to explain end-to-end.

## Architecture & Layers
Follow a strict layered structure:
1. `api` — FastAPI routes, request/response schemas, session resolution, and HTTP error mapping.
2. `agent` — LangGraph workflow, conversation state, intent/tool routing, and guardrails.
3. `tools` — LLM-callable tool wrappers that bind `customer_id` from session/state and delegate to `services`.
4. `services` — Pure business logic, validation, confirmation & idempotency enforcement, and domain errors.
5. `database` — SQLite/SQLAlchemy (or sqlite3) persistence, models, repositories, and synthetic seed data.

Dependencies flow downward (`api -> agent -> tools -> services -> database`). Lower layers must never import from higher layers.

## Code Quality & Validation
- Use Python **type hints** everywhere.
- Use **Pydantic** models for all API payloads, tool inputs/outputs, and service DTOs.
- Use **clear error handling**: explicit domain exceptions in `services` mapped cleanly to tool responses or HTTP status codes in `api`. Never swallow exceptions silently.
- Use structured **logging** (`logging` module) across layers for key actions and errors.

## Security & Session Identity
- **`customer_id` comes from the session, never from the LLM.** Tools must not accept `customer_id` as an LLM-supplied argument; inject it from the server-side session / graph state.
- **No sensitive data in code, logs, or database.** Never hardcode API keys, secrets, or real PII. Never store full card numbers, CVVs, or bank account numbers—only masked/tokenized representations (e.g., `last4`, brand, token/label). Never log sensitive fields or secrets.

## Payments Safety
- **Explicit confirmation enforced in code:** Payment execution must require a two-step confirmation flow enforced by application code/state (e.g., pending confirmation token/record that the user explicitly confirms), not just prompt instructions.
- **Idempotency:** Payments must accept/enforce an idempotency key (or confirmation/request ID) so retries or duplicate confirmations never double-charge.

## Testing
- **Tests for every service**, covering both positive and negative scenarios (minimum 10 test cases total per `requirement.md`).
- All tests must be **runnable without calling the real LLM** (use mocked/fake LLM or deterministic stubs).

## Simplicity
- **No over-engineering.** Prefer straightforward, readable Python modules, minimal abstractions, and free/open-source tools (FastAPI, LangGraph, SQLite, Pydantic, pytest).
