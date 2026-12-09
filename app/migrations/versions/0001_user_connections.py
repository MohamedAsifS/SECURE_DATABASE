"""Create private user-owned connection storage; adopt prior manual installations."""

from alembic import op

revision = "0001_user_connections"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE SCHEMA IF NOT EXISTS private""")
    op.execute("""REVOKE ALL ON SCHEMA private FROM PUBLIC, anon, authenticated""")
    op.execute(
        """CREATE TABLE IF NOT EXISTS private.database_connections (
 user_id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
 encrypted_credentials text NOT NULL,
 updated_at timestamptz NOT NULL DEFAULT now()
)"""
    )
    op.execute("""ALTER TABLE private.database_connections ENABLE ROW LEVEL SECURITY""")
    op.execute("""REVOKE ALL ON private.database_connections FROM PUBLIC, anon, authenticated""")
    op.execute(
        """DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='mcp_backend') THEN
  CREATE ROLE mcp_backend LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
 END IF;
END $$"""
    )
    op.execute("""GRANT USAGE ON SCHEMA private TO mcp_backend""")
    op.execute(
        """GRANT SELECT, INSERT, UPDATE, DELETE ON private.database_connections TO mcp_backend"""
    )
    op.execute(
        """DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='private'
   AND tablename='database_connections' AND policyname='backend_access') THEN
  CREATE POLICY backend_access ON private.database_connections TO mcp_backend
   USING (true) WITH CHECK (true);
 END IF;
END $$"""
    )


def downgrade():
    # Keep the shared private schema, global backend role and old session table.
    op.drop_table("database_connections", schema="private")
