-- Run as the Supabase database administrator, once before starting the app.
-- Existing public.mcp_sessions records are intentionally left untouched.
BEGIN;
CREATE SCHEMA IF NOT EXISTS private;
REVOKE ALL ON SCHEMA private FROM PUBLIC, anon, authenticated;
CREATE TABLE IF NOT EXISTS private.database_connections (
 user_id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
 encrypted_credentials text NOT NULL,
 updated_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE private.database_connections ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON private.database_connections FROM PUBLIC, anon, authenticated;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='mcp_backend') THEN
  CREATE ROLE mcp_backend LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
 END IF;
END $$;
GRANT USAGE ON SCHEMA private TO mcp_backend;
GRANT SELECT, INSERT, UPDATE, DELETE ON private.database_connections TO mcp_backend;
DROP POLICY IF EXISTS backend_access ON private.database_connections;
CREATE POLICY backend_access ON private.database_connections TO mcp_backend
 USING (true) WITH CHECK (true);
COMMIT;
-- Set mcp_backend's password separately through a secure administrator connection.
-- Never use this role in the browser. The backend enforces verified user ownership.
