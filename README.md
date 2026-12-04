# Secure Database MCP

A read-only **Model Context Protocol (MCP)** server for PostgreSQL built with Python, **FastMCP**, **SQLAlchemy**, and **sqlglot**.

When an AI client connects and attempts to inspect or query a database, the server **automatically prompts the user for PostgreSQL credentials** (via MCP elicitation, with a `connect_database` tool fallback), connects in memory for the active session, and strictly enforces **read-only execution** across every query.

---

## Key Capabilities

- **Automatic Credential Prompting (`ctx.elicit` + Fallback):**
  - If no database is connected for the session, any read tool automatically triggers an interactive MCP elicitation form asking the user for PostgreSQL credentials—keeping passwords out of the LLM's chat context on elicitation-capable clients.
  - Clients without elicitation support receive a clear instruction to collect credentials and call `connect_database`.
- **Ephemeral, Session-Scoped Connections:**
  - Credentials and SQLAlchemy engines live **strictly in memory** inside `SessionConnectionStore`—never written to disk, never logged, and never returned by any MCP tool.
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
├── docs/
│   ├── ARCHITECTURE.md          # Component design, request flows, and Mermaid diagrams
│   ├── SECURITY.md              # 4-layer read-only defense, threat model, and interview Q&A
│   └── DEMO_GUIDE.md            # Live demo setup with PostgreSQL + read-only user
├── src/
│   └── secure_database/
│       ├── __init__.py
│       ├── __main__.py          # `python -m secure_database` entrypoint
│       ├── config.py            # Environment settings (`Settings`)
│       ├── server.py            # FastMCP server (stdio + Streamable HTTP + `/health`)
│       ├── database/
│       │   ├── engine.py        # `DatabaseCredentials` (SecretStr), engine factory, ping
│       │   └── introspection.py # Read-only schema helpers (`list_tables`, `describe_table`, `get_relationships`)
│       ├── mcp/
│       │   ├── credentials.py   # Session resolution & automatic `ctx.elicit` credential flow
│       │   └── tools.py         # All 7 MCP tools exposed to AI clients
│       ├── security/
│       │   ├── sql_validator.py # Layer 1: `sqlglot` AST read-only validator
│       │   └── guardrails.py    # Layer 2 & 3: read-only tx, timeout, row & byte caps
│       └── session/
│           └── connection_store.py # Thread-safe in-memory per-session engine store
└── tests/
    ├── test_connection_store.py
    ├── test_guardrails.py
    ├── test_introspection.py
    ├── test_mcp_tools.py
    └── test_sql_validator.py
```

---

## Quick Start

### 1. Create a virtual environment and install

```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -e ".[dev]"
```

### 2. Configure optional environment settings

```bash
cp .env.example .env
```

All defaults work out of the box for local development (`MCP_TRANSPORT=stdio`, `MAX_QUERY_ROWS=500`, `QUERY_TIMEOUT_SECONDS=5`, `MAX_RESULT_SIZE_MB=5`).

### 3. Run the MCP server

**Stdio mode (for Claude Desktop, Cursor, Antigravity, MCP Inspector):**

```bash
secure-database --transport stdio
# or:
python -m secure_database --transport stdio
```

**Streamable HTTP mode (exposes `/mcp` and `GET /health`):**

```bash
secure-database --transport http --host 127.0.0.1 --port 8000
```

**Docker:**

```bash
docker compose up --build
```

---

## MCP Client Configuration Example

Add this entry to an MCP client config (such as Claude Desktop or Cursor):

```json
{
  "mcpServers": {
    "secure-database": {
      "command": "C:/path/to/SECURE_DATABASE/.venv/Scripts/python.exe",
      "args": ["-m", "secure_database", "--transport", "stdio"]
    }
  }
}
```

---

## Available MCP Tools

| Tool | Purpose | Mutates DB? |
| :--- | :--- | :--- |
| `connect_database` | Fallback connection tool if client lacks MCP elicitation | No |
| `connection_status` | Shows safe metadata (`host`, `port`, `database_name`, `username`, `ssl_mode`) | No |
| `disconnect_database` | Closes the session engine and clears credentials from memory | No |
| `list_tables_tool` | Lists base tables in the target schema (auto-prompts if disconnected) | No |
| `describe_table_tool` | Returns columns, types, PKs, and FKs for a table (auto-prompts if disconnected) | No |
| `get_relationships_tool` | Returns foreign-key relationships across the schema (auto-prompts if disconnected) | No |
| `execute_read_query` | Validates and runs a single `SELECT` query with row/time/size caps | No |

---

## Testing & Linting

```bash
pytest -v
ruff check src tests
```

---

## Detailed Documentation

- [Architecture & Request Flows](docs/ARCHITECTURE.md)
- [Security Model & Interview Q&A](docs/SECURITY.md)
- [Live Demo Setup Guide](docs/DEMO_GUIDE.md)
