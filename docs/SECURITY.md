# Security Model & Interview Guide

This project is built around **defense-in-depth**: no single check is trusted on its own. Even if an AI model is tricked via prompt injection into generating destructive SQL, multiple independent layers stop it before data can be altered or exfiltrated at scale.

---

## 1. Four-Layer Read-Only Defense

### Layer 1: AST-Level SQL Validation (`sqlglot`)
Implemented in [sql_validator.py](../src/secure_database/security/sql_validator.py).

- Parses the SQL string using PostgreSQL grammar (`sqlglot.parse(sql, read="postgres")`).
- Rejects empty strings, unparseable SQL, and **multiple statements** (`SELECT 1; DROP TABLE users;`).
- Allows only read-only root nodes (`Select`, `Union`, `With`, `Subquery`, `Values`, `Paren`).
- Walks the **entire syntax tree** (`parsed.walk()`) to block hidden mutations or side effects:
  - DML & DDL: `INSERT`, `UPDATE`, `DELETE`, `MERGE`, `CREATE`, `ALTER`, `DROP`, `TRUNCATE`, `GRANT`, `REVOKE`
  - Data-modifying CTEs: `WITH d AS (DELETE FROM users RETURNING *) SELECT * FROM d`
  - Table creation via SELECT: `SELECT * INTO backup_users FROM users` (`exp.Into`)
  - Row locking: `SELECT * FROM users FOR UPDATE` / `FOR SHARE` (`exp.Lock`)
  - Administrative/session commands: `SET`, `COPY`, `CALL`, `EXECUTE`, `VACUUM`, `ANALYZE`, `Command`

### Layer 2: Database-Engine Transaction Lock
Implemented in [guardrails.py](../src/secure_database/security/guardrails.py) and [introspection.py](../src/secure_database/database/introspection.py).

- Every database connection starts a transaction and executes:
  ```sql
  SET TRANSACTION READ ONLY
  ```
- Even if a query somehow passed Layer 1 (for example, calling a custom PostgreSQL function that attempts an `INSERT` internally), PostgreSQL itself rejects any write operation inside a `READ ONLY` transaction.

### Layer 3: Resource & Denial-of-Service Guardrails
Implemented in [guardrails.py](../src/secure_database/security/guardrails.py).

- **Row Cap (`MAX_QUERY_ROWS`, default `500`):** Wraps the validated query in `SELECT * FROM (...) AS mcp_read_query LIMIT N + 1` to cap output size and report `"truncated": true` accurately.
- **Execution Timeout (`QUERY_TIMEOUT_SECONDS`, default `5`s):** Sets `SET LOCAL statement_timeout` per transaction plus `connect_timeout` on engine creation.
- **Memory & Payload Cap (`MAX_RESULT_SIZE_MB`, default `5` MB):** Streams rows with `fetchmany()` and checks cumulative JSON byte size on every batch so a wide `TEXT`/`BYTEA` column cannot crash the server or overflow the AI context window.

### Layer 4: Least-Privilege Database Role & Transport Security
- Connect using a dedicated PostgreSQL read-only user (`GRANT USAGE ON SCHEMA public`, `GRANT SELECT ON ALL TABLES`) so the database permissions independently enforce read-only access.
- `ssl_mode` defaults to `"require"` (configurable to `"prefer"` or `"disable"` for local Docker Postgres).

---

## 2. Credential & Secret Protection

| Threat | Mitigation |
| :--- | :--- |
| **Passwords leaked in LLM context** | Uses MCP Elicitation (`ctx.elicit`) first so the MCP client renders a direct user prompt rather than routing the password through chat messages. |
| **Passwords leaked in logs or tracebacks** | `DatabaseCredentials.password` uses Pydantic `SecretStr`, and `SQLAlchemyError` exceptions are caught and replaced with sanitized error messages. |
| **Passwords leaked via MCP tools** | `connect_database` and `connection_status` return only `safe_metadata()` (`host`, `port`, `database_name`, `username`, `ssl_mode`, `access_mode`). |
| **Stale credentials left on disk** | No database file or `.env` credential persistence—connections live only in memory and are disposed on `disconnect_database` or server shutdown. |
| **Special characters in passwords** | Uses `sqlalchemy.engine.URL.create(...)` instead of raw string interpolation so `@`, `:`, `/`, or `?` in passwords cannot corrupt the connection URL. |

---

## 3. Threat Matrix (What Gets Blocked)

| Attack / Edge Case | Blocked By |
| :--- | :--- |
| `DELETE FROM users` | Layer 1 (`exp.Delete`) + Layer 2 (`READ ONLY`) |
| `SELECT 1; DROP TABLE users;` | Layer 1 (`len(parsed_statements) != 1`) |
| `WITH x AS (UPDATE accounts SET balance = 0 RETURNING *) SELECT * FROM x` | Layer 1 (`parsed.walk()` detects `exp.Update` and `exp.Returning`) |
| `SELECT * INTO stolen_copy FROM users` | Layer 1 (`exp.Into`) + Layer 2 (`READ ONLY`) |
| `SELECT * FROM users FOR UPDATE` | Layer 1 (`exp.Lock`) |
| `SELECT pg_sleep(60)` | Layer 3 (`SET LOCAL statement_timeout`) |
| `SELECT repeat('a', 10000000) FROM big_table` | Layer 3 (streaming `max_result_size_mb` check) |

---

## 4. Interview Talking Points & Q&A

**Q: Why use `sqlglot` instead of regex or checking if the string starts with `SELECT`?**
> Regex and prefix checks are easily bypassed by comments, CTEs (`WITH ... DELETE ...`), `SELECT ... INTO`, or stacked statements (`SELECT 1; DROP TABLE ...`). `sqlglot` builds a full PostgreSQL Abstract Syntax Tree so we inspect the actual structure of every clause and subquery.

**Q: Why use both `sqlglot` AND `SET TRANSACTION READ ONLY`?**
> Defense-in-depth. AST validation catches unsafe queries early with clear feedback before hitting the database, while `SET TRANSACTION READ ONLY` delegates enforcement to PostgreSQL's own execution engine—even against stored functions with hidden side effects.

**Q: How do you protect the user's database password when an AI is in the loop?**
> First, I use MCP Elicitation (`ctx.elicit`) so the client collects credentials directly from the user without placing the password in the LLM conversation when supported. Second, passwords are wrapped in `SecretStr`, never persisted to disk, never logged, and cleared from memory on disconnect.

**Q: What happens if an MCP client doesn't support elicitation yet?**
> `ensure_session_engine()` catches the unsupported-elicitation error and returns an explicit `ToolError` guiding the AI to ask the user for connection details and invoke `connect_database`. That keeps the server compatible across all MCP clients.
