# Project Folder Structure — Agentic AI Insurance Billing Assistant

```text
Ansurance_Assistance/
├── .devcontainer/
│   └── devcontainer.json          # Dev container setup configuration
├── app/                           # Core backend package (strict downward layers)
│   ├── __init__.py
│   ├── config.py                  # Typed runtime settings loaded from .env (pydantic-settings)
│   ├── logging_config.py          # Structured logging + sensitive-data redaction filter
│   │
│   ├── api/                       # Layer 1: FastAPI HTTP interface
│   │   ├── __init__.py
│   │   ├── main.py                # FastAPI app factory, DB lifespan init/seed, HTTP error handlers
│   │   ├── routes.py              # /health, /auth/login, /session/{id}, /chat, /chat/confirm + masking
│   │   └── schemas.py             # Pydantic request/response & TraceStep schemas
│   │
│   ├── agent/                     # Layer 2: LangGraph orchestration
│   │   ├── __init__.py
│   │   ├── state.py               # Typed AgentState (messages with add_messages)
│   │   └── graph.py               # StateGraph (agent, tools, confirmation + interrupt), trace & fallback
│   │
│   ├── tools/                     # Layer 3: LLM-callable tool wrappers
│   │   ├── __init__.py
│   │   └── billing_tools.py       # 8 Pydantic tools; injects customer_id/session_id via RunnableConfig
│   │
│   ├── services/                  # Layer 4: Business logic & safety enforcement
│   │   ├── __init__.py
│   │   ├── dtos.py                # Service input/output Pydantic DTOs
│   │   ├── exceptions.py          # Domain exceptions (NotFound, Unauthorized, Validation, Duplicate, etc.)
│   │   ├── session_service.py     # Demo login, session lookup, Wrap-up Menu (keeps check_balance)
│   │   ├── payment_method_service.py  # Masked/tokenized payment method add & owner-scoped update
│   │   └── billing_service.py     # Balance, history, two-step confirmation + TTL + idempotency
│   │
│   └── database/                  # Layer 5: SQLite persistence
│       ├── __init__.py
│       ├── db.py                  # SQLite connection, schema creation (7 tables), transaction helper
│       ├── repositories.py        # Pure SQL queries & atomic confirmation claim
│       └── seed.py                # Idempotent synthetic demo customers, policies & cards
│
├── data/
│   └── billing.db                 # Local SQLite database (gitignored, auto-created on startup)
│
├── scripts/
│   └── chat_cli.py                # Interactive terminal CLI for chatting with the agent
│
├── tests/                         # Offline test suite (36 tests, fake LLM)
│   ├── __init__.py
│   ├── test_config_and_logging.py # Config defaults, Groq key fallback, log redaction tests
│   ├── test_database.py           # Schema, seeding, ownership, idempotency constraint tests
│   ├── test_services.py           # Service rules, TTL expiry, parallel safety, atomic rollback tests
│   ├── test_tools.py              # Tool schema isolation & pending-only staging tests
│   ├── test_agent.py              # LangGraph interrupt/resume, trace, wrap-up & fallback tests
│   └── test_api.py                # FastAPI endpoints, card/CVV masking, trace & HTTP status tests
│
├── streamlit_app.py               # Streamlit demo UI with "Behind the scenes" trace & Approve/Cancel
├── requirements.txt               # Python dependencies
├── render.yaml                    # Render.com free deployment blueprint
├── .env.example                   # Environment variable template (safe, no secrets)
├── .env                           # Local environment secrets (gitignored)
├── .gitignore                     # Excludes .env, .venv, caches, and local DB files
├── AGENTS.md                      # Engineering rules and layer constraints
├── requirement.md                 # Assignment specification
├── BUILD_FLOW.md                  # Step-by-step build log
├── FOLDER_STRUCTURE.md            # This file
└── README.md                      # Project documentation, setup, API docs & Mermaid diagrams
```

## Layer Dependency Rule
`api -> agent -> tools -> services -> database`

*(Lower layers never import from higher layers.)*
