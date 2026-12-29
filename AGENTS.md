# Agent Configuration

## Agent skills

### Issue tracker

GitHub Issues via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default vocabulary: needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context layout with one `CONTEXT.md` at repo root. See `docs/agents/domain.md`.

## Project overview

Language-learning web app: grammar-rule content generation via LangGraph agents, with a Supabase-backed FastAPI server and HTMX admin panel.

## Stack

- **Python 3.13**, managed with **uv** (see `.python-version`)
- **FastAPI** + **uvicorn** — `serve.py` is the real entrypoint (not `main.py`, which is a stub)
- **SQLAlchemy** ORM (not SQLModel) — models in `models/`, CRUD in `crud/`, DB session from `database.py`
- **Alembic** — app-level migrations (`alembic/`)
- **Supabase** (local) — infrastructure migrations (`supabase/migrations/`), auth, Postgres on port 54322
- **LangGraph** + **LangChain** via selectable OpenCode Go/OpenRouter models — agent graphs in `graphs/`
- **Jinja2** + **HTMX** — server-rendered admin panel, templates in `templates/`
- **LangSmith** tracing is opt-in only (`LANGSMITH_TRACING=true` in env/.env); detached by default due to monthly trace quota — never force-enable it in graph modules

## Dev commands

```sh
# Full stack (Supabase + uvicorn)
./scripts/start.sh
./scripts/stop.sh

# Migrations (starts Supabase if needed, runs Alembic, assigns admin role)
./scripts/migrate.sh

# Just the backend (no Supabase)
uv run uvicorn serve:app --reload    # port 8080

# LangGraph dev server
uv run langgraph dev

# Alembic
uv run alembic revision --autogenerate -m "description"
uv run alembic upgrade head

# Tests
uv run pytest

# Add a dependency
uv add package_name
```

The suite runs against in-memory SQLite, so it never touches your dev database.
Three live-Postgres checks are gated because they need Supabase running:

```sh
# Cross-check the pg_trgm stand-in against the real extension
PG_TRGM_LIVE_CHECK=1 uv run pytest tests/test_pg_trgm.py

# Run the Alembic migrations against a disposable database
ALEMBIC_LIVE_CHECK=1 uv run pytest tests/test_alembic_migrations.py

# Verify the waitlist table/RPC/RLS as anon and admin against Postgres
WAITING_LIST_LIVE_CHECK=1 uv run pytest tests/test_waiting_list_live.py
```

No lint or typecheck commands are configured in this repo.

## Two migration systems

Keep them separate:
- **Supabase migrations** (`supabase/migrations/`) — infrastructure: extensions (pgvector), roles, RLS policies
- **Alembic migrations** (`alembic/versions/`) — application schema: tables, columns, indexes

When adding a new table, create an Alembic migration. When adding RLS or Postgres extensions, create a Supabase migration.

## Architecture

```
serve.py              ← FastAPI app, uvicorn entrypoint
routers/              ← FastAPI routers (auth, admin, CRUD)
  auth.py             ← Supabase JWT auth, require_admin dependency
models/               ← SQLAlchemy models (one file per table)
crud/                 ← Database access functions
  canonical_rules.py  ← Canonical rule catalog read/sync functions
core/                 ← Shared utils (Jinja2 template config, HTMX render helper)
graphs/               ← LangGraph agents
  nodes/              ← Graph node functions
  prompts.py          ← LangChain prompt templates
  models.py           ← Pydantic models for graph I/O
  states.py           ← TypedDict state definitions
  llm.py              ← dynamic OpenCode Go/OpenRouter ChatOpenAI client
  lesson_rule_mapping_graph.py ← proposal-only lesson-to-rule review graph
  suggest_rules_graph.py   ← Proposes 5 grammar rules
  initial_rule_graph.py    ← Categorizes, persists, translates, generates content
services/             ← Lesson Markdown/catalog context and atomic mapping approval
data/canonical_rules/ ← Retired; admin panel is the single authoring path
templates/            ← Jinja2 HTML templates (HTMX admin panel)
static/               ← CSS, JavaScript, FontAwesome icons
supabase/             ← Supabase config + SQL migrations
alembic/              ← Alembic migration scripts
scripts/              ← Shell scripts for dev workflow
```

## Auth model

- Supabase Auth issues JWTs; verified locally via JWKS at `http://127.0.0.1:54321/auth/v1/.well-known/jwks.json`
- `get_current_user()` in `routers/auth.py` validates JWT from cookie (`access_token`) or `Authorization` header
- `require_admin()` checks `app_metadata.role == "admin"` — set via `scripts/migrate.sh`
- 401/403 exceptions outside `/auth` paths redirect to `/login` (see `serve.py` exception handler)

## Key conventions

- DB URL comes from `.env` `DATABASE_URL_LOCAL` (Postgres on port 54322) — `database.py` reads it at import time
- Models use `database.Base` (declarative_base), not SQLModel
- UUIDs are primary keys everywhere, generated with `uuid.uuid4()`
- Templates use a Jinja2 filter `flag` (from `country_flags.py`) for country flag emojis
- HTMX: `core/render.py` renders full pages for direct navigation, fragment templates for HTMX requests (`HX-Request` header)
- `useful_commands.py` is gitignored — contains scratch notes and secrets, do not commit
- `.env` is gitignored — required for runtime, contains API keys and local Supabase credentials

## Clarification Policy

- If any part of a task is ambiguous, underspecified, or could be interpreted multiple ways, you MUST call the `ask` tool before writing code or taking action. Do not guess, assume, or silently pick a default.
- Always use `ask` before:
  - Destructive or irreversible actions (deleting files, dropping tables, force-pushing, overwriting data).
  - Actions with meaningful cost or side effects (deploying, sending emails, making paid API calls, modifying production config).
  - Decisions where multiple reasonable approaches exist and the choice materially changes the outcome (e.g., library choice, schema design, breaking API changes).
  - Missing information required to complete the task (credentials, file paths, target environment, business logic not specified in the request).
- Do NOT use `ask` for:
  - Questions you can answer yourself by reading the codebase, docs, or running a read-only command.
  - Minor stylistic choices already covered by this file's conventions or existing code patterns.
  - Trivial confirmations that don't change the outcome.
- When you do call `ask`, ask one focused question at a time. Prefer offering 2–4 concrete options over an open-ended question when possible.
- If `ask` is unavailable or fails, state your assumption explicitly in your response and proceed with the most conservative/reversible option.
