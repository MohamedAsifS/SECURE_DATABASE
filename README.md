# Secure Database MCP

A read-only **Model Context Protocol (MCP)** server for PostgreSQL built with Python, **FastMCP**, **SQLAlchemy**, and **sqlglot**.

When an AI client connects and attempts to inspect or query a database, the server **automatically prompts the user for PostgreSQL credentials** (via MCP elicitation, with a `connect_database` tool fallback), stores the session connection encrypted in a **built-in PostgreSQL session database**, and strictly enforces **read-only execution** across every query.

---

## Key Capabilities

- **Automatic Credential Prompting (`ctx.elicit` + Fallback):**
  - If no database is connected for the session, any read tool automatically triggers an interactive MCP elicitation form asking the user for PostgreSQL credentials—keeping passwords out of the LLM's chat context on elicitation-capable clients.
  - Clients without elicitation support receive a clear instruction to collect credentials and call `connect_database`.
- **Built-In PostgreSQL Session Store (`mcp_sessions`):**
  - Active session connections are persisted in `session-db` (`mcp_sessions` table) with target passwords encrypted at rest via Fernet (`SESSION_ENCRYPTION_SECRET`), while active SQLAlchemy engines are cached in memory for low latency and hydrated automatically across server restarts.
  - Requires strict explicit configuration in `.env` (`SESSION_DATABASE_URL` and `SESSION_ENCRYPTION_SECRET`, failing closed when missing).
- **Defense-in-Depth Read-Only Enforcement:**
  1. **AST SQL Validation (`sqlglot`):** Parses SQL using the PostgreSQL dialect and blocks multiple statements, DML/DDL (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `CREATE`, `TRUNCATE`, `GRANT`), data-modifying CTEs (`WITH ... DELETE ... RETURNING`), `SELECT ... INTO`, `FOR UPDATE` locks, `COPY`, and `SET`.
  2. **PostgreSQL Engine Enforcement:** Runs every introspection call and query inside `SET TRANSACTION READ ONLY`.
  3. **Resource Guardrails:** Enforces `LIMIT`, `SET LOCAL statement_timeout`, and streaming byte-size caps (`max_result_size_mb`).
  4. **Least-Privilege DB Role:** Designed for use with a `SELECT`-only PostgreSQL user (see [docs/DEMO_GUIDE.md](docs/DEMO_GUIDE.md)).

---

## Project Structure

```text
SECURE_DATABASE/
├── README.md
├── pyproject.toml
├── .env.example
├── Dockerfile
├── docker-compose.yml
├── migrations/
│   └── 001_create_session_tables.sql  # Built-in mcp_sessions DDL
├── docker/
│   └── target-init/
│       └── 001_seed_target_database.sql # Idempotent sample shop schema + ai_readonly role
├── scripts/
│   └── smoke_check.py                 # Fast end-to-end live check against Docker DBs
├── docs/
│   ├── ARCHITECTURE.md
│   ├── SECURITY.md
│   └── DEMO_GUIDE.md
├── src/
│   └── secure_database/
│       ├── __init__.py
│       ├── __main__.py
│       ├── config.py
│       ├── server.py
│       ├── database/
│       │   ├── engine.py
│       │   └── introspection.py
│       ├── mcp/
│       │   ├── credentials.py
│       │   └── tools.py
│       ├── security/
│       │   ├── sql_validator.py
│       │   └── guardrails.py
│       └── session/
│           └── connection_store.py
└── tests/
    ├── test_config.py
    ├── test_connection_store.py
    ├── test_guardrails.py
    ├── test_introspection.py
    ├── test_mcp_tools.py
    └── test_sql_validator.py
```

---

## Fast Phase 1 Setup (Docker + Outside Test DB)

### 1. Configure `.env` (strict required config)

```powershell
Copy-Item .env.example .env
```

Set `SESSION_DB_PASSWORD`, `SESSION_DATABASE_URL`, and a 32+ character `SESSION_ENCRYPTION_SECRET` (generate one with `python -c "import secrets; print(secrets.token_urlsafe(32))"`). The server fails closed if either `SESSION_DATABASE_URL` or `SESSION_ENCRYPTION_SECRET` is missing.

### 2. Start the outside testing database (`demo-postgres` on port `5432`)

```powershell
docker start demo-postgres
Get-Content docker\target-init\001_seed_target_database.sql | docker exec -i demo-postgres psql -U postgres -d shop -v ON_ERROR_STOP=1
```

### 3. Start the built-in session DB (`15433`) + MCP server (`8002`)

```powershell
docker compose up --build -d
docker compose ps
```

- `session-db`: Built-in PostgreSQL storing encrypted MCP session rows on `127.0.0.1:15433`.
- `secure-database`: Streamable HTTP MCP server on `http://127.0.0.1:8002/mcp` (mapped to host `8002` to avoid port `8000` conflicts), with `/health` and `/ready`.

### 4. Fast Live Smoke Check & MCP Inspector

```powershell
.venv\Scripts\python.exe scripts\smoke_check.py
```

For interactive testing with **MCP Inspector**:

```powershell
npx @modelcontextprotocol/inspector
```

Connect using **Streamable HTTP** to `http://127.0.0.1:8002/mcp` and connect to the outside `demo-postgres` container using:
- `host`: `host.docker.internal` (when MCP server runs in Docker; use `localhost` when running MCP via host `.venv` stdio)
- `port`: `5432`
- `database_name`: `shop`
- `username`: `ai_readonly`
- `password`: `readonly_pass`
- `ssl_mode`: `disable`

---

## Local Python Development (Stdio / Tests)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

pytest -v
ruff check src tests scripts
```

Stdio launch (with `session-db` running on `127.0.0.1:15433`):

```powershell
secure-database --transport stdio
```

---

## Available MCP Tools

| Tool | Purpose | Mutates DB? |
| :--- | :--- | :--- |
| `connect_database` | Fallback connection tool if client lacks MCP elicitation | No |
| `connection_status` | Shows safe metadata (`host`, `port`, `database_name`, `username`, `ssl_mode`) | No |
| `disconnect_database` | Closes the session engine and clears session row from `mcp_sessions` | No |
| `list_tables_tool` | Lists base tables in the target schema (auto-prompts if disconnected) | No |
| `describe_table_tool` | Returns columns, types, PKs, and FKs for a table (auto-prompts if disconnected) | No |
| `get_relationships_tool` | Returns foreign-key relationships across the schema (auto-prompts if disconnected) | No |
| `execute_read_query` | Validates and runs a single `SELECT` query with row/time/size caps | No |
