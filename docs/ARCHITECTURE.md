# System Architecture

`SECURE_DATABASE` is structured as a modular, MCP-first Python package under `src/secure_database/` with strict separation between **MCP transport/tools**, **in-memory session management**, **SQL security enforcement**, and **PostgreSQL execution**.

---

## 1. High-Level Component Map

| Module | Responsibility |
| :--- | :--- |
| `secure_database.server` | Creates the `FastMCP` instance, registers `/health`, manages server lifespan, and runs `stdio` or `http` transport. |
| `secure_database.mcp.credentials` | Resolves the active session key and runs automatic `ctx.elicit` credential prompting with a clean fallback message. |
| `secure_database.mcp.tools` | Exposes the 7 MCP tools (`connect_database`, `connection_status`, `disconnect_database`, schema tools, `execute_read_query`). |
| `secure_database.session.connection_store` | Thread-safe in-memory store mapping each MCP session to its active SQLAlchemy `Engine` and safe metadata. |
| `secure_database.database.engine` | Defines `DatabaseCredentials` (using `SecretStr`), builds safely escaped `URL.create(...)` engines, and verifies read-only connectivity. |
| `secure_database.database.introspection` | Queries `information_schema` inside `SET TRANSACTION READ ONLY` to inspect tables, columns, and foreign keys. |
| `secure_database.security.sql_validator` | Layer 1 AST parser (`sqlglot`) allowing only a single read-only `SELECT`-rooted statement. |
| `secure_database.security.guardrails` | Layer 2 & 3 execution wrapper enforcing `SET TRANSACTION READ ONLY`, `statement_timeout`, row limits, and byte caps. |

---

## 2. Automatic Credential Prompting Flow

When an AI calls any read tool (`list_tables_tool`, `describe_table_tool`, `get_relationships_tool`, or `execute_read_query`), `ensure_session_engine()` checks whether the current session already has a database connection.

### Flow A: Elicitation-Capable Client (Primary Path)

```mermaid
sequenceDiagram
    actor User
    participant AI as AI Client
    participant MCP as Secure Database MCP
    participant Store as SessionConnectionStore
    participant PG as PostgreSQL

    AI->>MCP: Call list_tables_tool()
    MCP->>Store: get_engine(session_key)
    Store-->>MCP: None (not connected)
    MCP->>AI: ctx.elicit(DatabaseCredentialPrompt)
    AI->>User: Show credential input form
    User-->>AI: Submit host, port, db, user, password
    AI-->>MCP: AcceptedElicitation(data)
    MCP->>PG: Connect + SET TRANSACTION READ ONLY + SELECT 1
    PG-->>MCP: OK
    MCP->>Store: Bind engine to session_key (in memory)
    MCP->>PG: SET TRANSACTION READ ONLY + list tables
    PG-->>MCP: Table list
    MCP-->>AI: {"schema": "public", "tables": [...]}
```

### Flow B: Client Without Elicitation Support (Fallback Path)

```mermaid
sequenceDiagram
    actor User
    participant AI as AI Client
    participant MCP as Secure Database MCP

    AI->>MCP: Call list_tables_tool()
    MCP--xAI: ctx.elicit unsupported -> ToolError("Ask user & call connect_database")
    AI->>User: Ask for PostgreSQL host, port, db, username, password
    User-->>AI: Provide credentials
    AI->>MCP: Call connect_database(...)
    MCP-->>AI: {"status": "connected", ...safe_metadata}
    AI->>MCP: Retry list_tables_tool()
    MCP-->>AI: {"schema": "public", "tables": [...]}
```

---

## 3. Read-Only Query Execution Pipeline

Every call to `execute_read_query(sql)` passes through the following pipeline before returning rows to the AI:

```mermaid
flowchart LR
    A["Raw SQL from AI"] --> B["SQLReadOnlyValidator\n(sqlglot AST check)"]
    B -->|Valid single SELECT| C["Wrap in LIMIT N+1 subquery"]
    B -->|Mutating / Multi-stmt / Lock| X["Reject with ValueError -> ToolError"]
    C --> D["Begin DB Transaction\nSET TRANSACTION READ ONLY\nSET LOCAL statement_timeout"]
    D --> E["Stream fetchmany() batches"]
    E --> F{"Size <= max_result_size_mb?"}
    F -->|Yes| G["Return columns, rows, truncated flag"]
    F -->|No| Y["Abort & raise size-limit error"]
```

---

## 4. Design Decisions

### Why In-Memory Session Connections Instead of a Control Database?
- **Minimal Attack Surface:** Storing database passwords on disk (even encrypted) adds key-management complexity and persistent credential risk. Holding the engine strictly in memory for the session means credentials vanish automatically on `disconnect_database` or process exit.
- **Zero Setup Friction:** Users do not need to run a separate OAuth/JWKS server or SQLite/Supabase control plane before experimenting with their database.

### Why `resolve_session_key()` Checks Transport & Protocol Era
- Over `stdio` or persistent HTTP sessions (`mcp-session-id`), a client keeps a consistent session identifier across tool calls.
- Some newer MCP client transports negotiate per-request connection IDs (`2026-07-28` mode). In local single-user mode (`stdio` or per-request protocol), `resolve_session_key()` maps to `"local-session"` so `connect_database` followed by `execute_read_query` shares the active connection seamlessly.
