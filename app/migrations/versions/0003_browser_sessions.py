"""Keep Supabase browser credentials in private, encrypted sessions."""

from alembic import op

revision = "0003_browser_sessions"
down_revision = "0002_verified_accounts"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE private.browser_sessions (
            id_hash text PRIMARY KEY,
            user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
            email text NOT NULL,
            purpose text NOT NULL CHECK (purpose IN ('account', 'recovery')),
            encrypted_tokens text NOT NULL,
            access_expires_at bigint NOT NULL,
            expires_at bigint NOT NULL
        )
    """)
    op.execute("CREATE INDEX ON private.browser_sessions (expires_at)")
    op.execute("ALTER TABLE private.browser_sessions ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON private.browser_sessions FROM PUBLIC, anon, authenticated")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON private.browser_sessions TO mcp_backend")
    op.execute("""
        CREATE POLICY backend_access ON private.browser_sessions TO mcp_backend
        USING (true) WITH CHECK (true)
    """)


def downgrade():
    op.execute("DROP TABLE private.browser_sessions")
