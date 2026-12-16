# Secure Database MCP

The [React product site](frontend/README.md) has customer onboarding, agent setup,
browser sign-in, and connection management. See the [product site plan](documents/PLAN.md).

## Local AWS deployment guide

The [deployment guide](documents/index.html) explains each service, includes diagrams,
and walks through deployment in the AWS Console. It also includes annotated YAML and
a dated AWS deployment timeline.

```powershell
python -m http.server 8088 --bind 127.0.0.1 --directory documents
```

Open http://127.0.0.1:8088. See [guide maintenance](documents/README.md) to refresh the source excerpts.

A shared, hosted PostgreSQL MCP service. FastAPI serves the React frontend's API and health routes.
FastMCP serves authenticated tools at `/mcp`. Supabase Auth identifies users and Supabase
PostgreSQL stores encrypted connection records. No SQLite or local session DB is required.

## Structure

```text
app/
  main.py           Creates FastAPI and attaches routes and MCP
  lifecycle.py      Shared services and startup/shutdown steps
  dependencies.py   Typed access to shared services
  errors.py         Safe HTTP errors
  config.py         Environment configuration
  auth.py           Supabase token verification
  api/              Health, browser pages and connection endpoints
  mcp/              FastMCP configuration and tools
  services/         Database access, encrypted connections, SQL safety
  schemas/          Browser input schemas
  web/              Sign-in, consent and connection UI
app/migrations/     Alembic revisions applied automatically at startup
alembic.ini         Alembic CLI configuration
scripts/            Hosted smoke check
tests/             Unit and optional PostgreSQL integration tests
```

## Configure Supabase

1. In Supabase Authentication, enable email/password, **Allow new users to sign up**,
   and **Confirm email**. Disable **Allow anonymous sign-ins** and any setting that
   permits unverified email login. Set the password minimum to eight characters.
   The verification form supports Supabase email codes from six to ten digits.
   Configure an SMTP provider for public signup.
   Under Email Templates, update **Confirm signup** and **Reset password** to show the
   code. For example, use this HTML body for each, with its corresponding subject:

   ```html
   <p>Enter this code in Secure Database:</p>
   <p><strong>{{ .Token }}</strong></p>
   <p>If you did not request this code, you can ignore this email.</p>
   ```
2. Enable the OAuth server and dynamic client registration. Set Site URL to the React
   origin (`FRONTEND_URL`) and Authorization Path to `/oauth/consent`.
3. Use asymmetric JWT signing (ES256 by default, or configure RS256).
4. Set `MIGRATION_DATABASE_URL` to a Supabase database-owner connection URL with TLS.
   Use the direct connection or session pooler, not the transaction pooler. Startup runs
   Alembic `upgrade head`, creating the private connection table and `mcp_backend` role.
   Set that role's password separately if using it in `SESSION_DATABASE_URL`.
   Keep migration credentials on the server only. Never expose `private` through the Data API.
5. Copy `.env.example` to `.env` and fill in the project URL, public publishable key,
   backend PostgreSQL URL, public application URL and random encryption secret.
   Generate the secret with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
   Keep this key stable and backed up: changing it makes existing connections unreadable.
   The application does not need a Supabase service-role API key.

Existing `.env` files are not overwritten. Old `mcp_sessions` rows are left untouched;
users must reconnect because those records do not identify authenticated users.

## Run

```powershell
uv sync
uv run uvicorn app.main:app --host 127.0.0.1 --port 8002
# Or:
docker compose up --build -d
```

For the Mumbai ECS deployment and GitHub Actions setup, see the [AWS deployment plan](deploy/showcase/README.md).

Expose the container behind an HTTPS reverse proxy. It binds to localhost port 8002
in Compose. One application instance is the initial deployment target. `/health` checks
process availability and `/ready` checks access to the connection and session tables. Startup
runs pending Alembic revisions before the storage check and fails closed if an upgrade fails.

## Understand startup and routes

Startup follows five logged steps: configuration, Supabase authentication setup,
Alembic migrations, connection-storage check, and ready. Authentication setup configures token verification;
actual user tokens are checked when requests arrive. Shutdown closes storage connections.
`app/main.py` assembles these parts; `app/lifecycle.py` contains their setup and lifecycle.
Routes receive typed services through `app/dependencies.py`.

| Address | Purpose | Implementation |
| --- | --- | --- |
| `/mcp` | Agent tools and MCP protocol | `app/mcp/` |
| `/`, `/connect`, `/oauth/consent` | Redirect browser links to React | `app/api/web.py` |
| `/api/auth/*` | Browser sessions, account actions, and OAuth consent | `app/api/browser_auth.py` |
| GET `/api/connection` | Show the signed-in user's connection | `app/api/connections.py` |
| PUT `/api/connection` | Save or replace that connection | `app/api/connections.py` |
| DELETE `/api/connection` | Remove that connection | `app/api/connections.py` |
| `/health`, `/ready` | Process availability and storage readiness | `app/api/health.py` |

FastMCP is mounted last at `/` so it handles `/mcp` and its OAuth discovery addresses
without hiding the FastAPI routes. `run_database_operation` runs blocking database work
in a thread with a per-process concurrency limit, allowing other requests to proceed.

If startup reports missing settings, edit your existing `.env` using `.env.example`.
For local development set `BASE_URL=http://127.0.0.1:8002` and
`FRONTEND_URL=http://127.0.0.1:5173`. Keep the actual Supabase project URL and key.
Replace the old localhost session-database URL with the Supabase
backend role URL containing `sslmode=require` or `verify-full`. Preserve the encryption
secret. Missing/invalid setting messages list field names and hints without their values.
A migration failure means checking owner permissions and `MIGRATION_DATABASE_URL`.
A storage-check failure after migration means checking `SESSION_DATABASE_URL` and role grants.

## Use

Add `https://YOUR_DOMAIN/mcp` to an MCP client with remote Streamable HTTP and OAuth support.
Sign in, or create an account and verify the code sent to your email. The consent page
opens in the same tab after verification. Review the client and approve or deny access. Call `connect_database` and open the returned URL to save
your database credentials in the browser. Use a dedicated SELECT-only PostgreSQL role.
Hosted connections require a public PostgreSQL host and TLS. For a local Docker demo,
set `LOCAL_POSTGRES_DEMO=true` with a loopback `BASE_URL`, bind Uvicorn to
`127.0.0.1`, and enter `localhost` or `127.0.0.1` as the database host. The app
automatically uses IPv4 loopback without TLS for these demo connections.
One connection belongs to each user
and is shared across their clients. Replacing/removing it affects subsequent tool calls;
already-running queries finish within their configured timeout.

The tools are `connect_database`, `connection_status`, `disconnect_database`,
`list_tables_tool`, `describe_table_tool`, `get_relationships_tool`, and `execute_read_query`.
The connection tool no longer accepts secrets. API routes are GET/PUT/DELETE
`/api/connection` and require a verified bearer token. No user ID is accepted from clients.

## Verification

```powershell
uv run --extra dev pytest -q -p no:cacheprovider
uv run --extra dev ruff check app tests scripts
# Optional: a disposable PostgreSQL instance for the real execution test
$env:TEST_POSTGRES_URL = 'postgresql+psycopg://...'
uv run --extra dev pytest tests/test_postgres_integration.py -q
uv run python scripts/smoke_check.py https://YOUR_DOMAIN/mcp
```

The smoke check opens OAuth sign-in. Validate sign-in, consent denial, database setup,
read-only queries and disconnect in ChatGPT, Claude and Cursor before release. Automated
protocol checks do not certify those external clients. Live Supabase, PostgreSQL and
container checks require credentials/services and are not simulated as passing.

## Security and operational limits

All credential fields are encrypted at rest. The encryption secret stays outside Supabase.
Both the browser API and MCP require a valid token and a permanent account with a confirmed
email address. The backend checks the current account through a private function that returns
only a boolean. The backend authorizes every storage operation by the verified token subject; the private
schema and restricted backend role prevent direct access from anonymous/browser roles.
TLS, DNS address validation and pinned target IPs block connections to internal services.
Use infrastructure egress restrictions as an additional boundary.

SQL AST checks, read-only transactions, statement timeouts and result limits are retained.
Read-only transactions are not a complete sandbox for privileged database functions:
always provide a least-privilege database role. Database operations run in bounded worker
threads with short-lived target engines, avoiding stale shared credential caches.

Supabase's FastMCP provider does not currently guarantee resource-specific token audience
binding (RFC 8707); do not treat project-issued tokens as independently audience-bound to
this MCP service. See https://gofastmcp.com/docs/integrations/supabase.

The React frontend uses an HttpOnly session cookie. FastAPI stores encrypted Supabase
tokens in Postgres and renews them before access-token expiry. Configure email delivery
and production edge request limits before opening public sign-ups. MCP client token
revocation follows Supabase JWT expiry.

## Alembic commands

Startup applies only missing revisions; it does not recreate tables on every launch.
A PostgreSQL transaction advisory lock serializes upgrades from concurrent workers.
Revisions and the Alembic version record commit together; failures roll back and stop startup.
Previously created connection tables are adopted without deleting records.

```powershell
uv run alembic current
uv run alembic upgrade head
uv run alembic revision -m "describe the change"
```

Edit the generated revision's `upgrade()` and `downgrade()` functions before deployment.
Never run downgrade automatically; the initial downgrade removes stored connections.
The old root `migrations/*.sql` files are historical and are not run by Alembic.
If `SESSION_DATABASE_URL` currently uses the postgres owner, move normal requests to
`mcp_backend` after setting its password; keep owner credentials in `MIGRATION_DATABASE_URL`.
