"""Expose only the verified-account decision to the runtime role."""

from alembic import op

revision = "0002_verified_accounts"
down_revision = "0001_user_connections"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE FUNCTION private.account_is_verified(account_id uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = ''
        AS $$
            SELECT EXISTS (
                SELECT 1 FROM auth.users AS account
                WHERE account.id = account_id
                  AND account.is_anonymous IS FALSE
                  AND account.email <> ''
                  AND account.email_confirmed_at IS NOT NULL
                  AND (account.banned_until IS NULL OR account.banned_until <= now())
                  AND account.deleted_at IS NULL
            )
        $$
    """)
    op.execute("""
        REVOKE ALL ON FUNCTION private.account_is_verified(uuid)
        FROM PUBLIC, anon, authenticated
    """)
    op.execute("GRANT EXECUTE ON FUNCTION private.account_is_verified(uuid) TO mcp_backend")


def downgrade():
    op.execute("DROP FUNCTION private.account_is_verified(uuid)")
