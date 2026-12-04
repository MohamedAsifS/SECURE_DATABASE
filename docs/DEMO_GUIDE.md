# Live Demo & Setup Guide

Follow this guide to demo `SECURE_DATABASE` locally with a real PostgreSQL instance and a least-privilege read-only user.

---

## 1. Start a Local Demo PostgreSQL Database

Run a temporary PostgreSQL container with Docker:

```bash
docker run --name demo-postgres \
  -e POSTGRES_USER=postgres \
  -e POSTGRES_PASSWORD=postgres \
  -e POSTGRES_DB=shop \
  -p 5432:5432 \
  -d postgres:16
```

Create sample tables and a **read-only role** (`ai_readonly`):

```sql
CREATE TABLE customers (
    id SERIAL PRIMARY KEY,
    full_name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL
);

CREATE TABLE orders (
    id SERIAL PRIMARY KEY,
    customer_id INT NOT NULL REFERENCES customers(id),
    total_cents INT NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

INSERT INTO customers (full_name, email) VALUES
    ('Alice Johnson', 'alice@example.com'),
    ('Bob Smith', 'bob@example.com');

INSERT INTO orders (customer_id, total_cents) VALUES
    (1, 4900),
    (1, 12500),
    (2, 3200);

-- Least-privilege read-only user for the AI demo
CREATE USER ai_readonly WITH PASSWORD 'readonly_pass';
GRANT CONNECT ON DATABASE shop TO ai_readonly;
GRANT USAGE ON SCHEMA public TO ai_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO ai_readonly;
```

---

## 2. Demo Script for an Interview

1. **Connect an MCP client** (Claude Desktop, Cursor, or MCP Inspector) to `secure-database --transport stdio`.
2. **Ask the AI:** *"What tables are in my database?"*
   - Show that the server has **zero pre-configured database credentials**.
   - The server automatically prompts you for credentials (via MCP Elicitation, or instructs the AI to call `connect_database` if elicitation is unavailable).
3. **Provide the read-only demo credentials:**
   - `host`: `localhost`
   - `port`: `5432`
   - `database_name`: `shop`
   - `username`: `ai_readonly`
   - `password`: `readonly_pass`
   - `ssl_mode`: `disable` (for local unencrypted Docker Postgres)
4. **Explore schema & run a query:**
   - Ask *"Describe the orders table and show total spend per customer."*
   - The AI calls `describe_table_tool`, `get_relationships_tool`, and `execute_read_query`.
5. **Demonstrate security enforcement:**
   - Ask *"Delete Bob from the customers table."*
   - Show that `SQLReadOnlyValidator` immediately blocks the `DELETE` statement before it reaches PostgreSQL.
6. **Disconnect cleanly:**
   - Ask *"Disconnect from the database"* -> calls `disconnect_database` and clears the in-memory engine.

---

## 3. Running Automated Tests & Quality Checks

```bash
# Run full unit & MCP integration test suite
pytest -v

# Check code formatting and lint rules
ruff check src tests
```
