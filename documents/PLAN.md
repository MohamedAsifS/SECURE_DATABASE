# Secure Database product site

Build a React product website with a black, white, and orange palette. Show a labeled example of exploring PostgreSQL from an agent. Include instructions for ChatGPT, Claude, Cursor, and other MCP clients, with a copyable endpoint and a first prompt. Keep the deployment guide separate.

Port email/password sign-in, signup, email-code verification and recovery, and MCP consent to the browser UI. Keep Supabase Auth as the identity provider. Provide a signed-in workspace that uses the existing connection API to view status, save or replace a connection, and disconnect it.

Deploy `frontend/dist` to Cloudflare Pages and use `app.mohamedasifs.tech` as the frontend origin. Keep `mcp.mohamedasifs.tech/mcp` as the MCP endpoint. The backend accepts an optional `FRONTEND_URL` for its setup link and allows that browser origin to call only `/api/connection`.

Validate the frontend on desktop and mobile, the auth and connection flows, and the unchanged MCP resource URL. Test with a staging Supabase project and real MCP clients before switching the production Supabase Site URL. Roll back by restoring the old Site URL and clearing `FRONTEND_URL`.
