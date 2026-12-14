# Secure Database product site

The [product UI preview](https://ui-preview.secure-database-ui-preview.pages.dev/) is a separate Cloudflare Pages project. Account screens are viewable, with sign-in disabled until a staging Supabase project and API are configured.

## Local preview

```powershell
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

Open http://127.0.0.1:5173. The landing and agent guide work without configuration. To exercise auth and database setup, copy `.env.example` to `.env.local` and set the test Supabase URL, public publishable key, and matching FastAPI origin. Set `FRONTEND_URL=http://127.0.0.1:5173` on the test backend and restart it. Use a dedicated test database with TLS. The existing bundled demo UI still handles the loopback PostgreSQL demo.

## Cloudflare Pages settings

In Workers & Pages, create a Pages project from the repository. Use `frontend` as the root, `npm run build` as the build command and `dist` as the output directory. Set Node 22 or later (for Node 22, use 22.12 or later). Use a dedicated project such as `secure-database` and attach `app.mohamedasifs.tech` under Custom domains after validating the preview. Keep the existing MCP tunnel hostname and DNS records in place.

| Build variable | Value |
| --- | --- |
| `VITE_API_ORIGIN` | `https://mcp.mohamedasifs.tech` in production; use a staging backend in preview |
| `VITE_SUPABASE_URL` | The matching Supabase project origin |
| `VITE_SUPABASE_PUBLISHABLE_KEY` | The public publishable key for that project |

`VITE_` variables are embedded in the browser bundle. Database URLs, service-role keys, encryption keys, and tunnel tokens belong in server-side configuration. Cloudflare Pages uses the SPA fallback when there is no top-level `404.html`; `/connect` and `/oauth/consent` must load on a fresh navigation.

## Preview, cutover, and rollback

1. Configure a staging Supabase project and backend. Set its `FRONTEND_URL` and Supabase Site URL to the exact stable preview origin, with `/oauth/consent` as the authorization path. Keep dynamic client registration and the email code templates from the backend guide.
2. In the preview, verify account creation and email confirmation, password recovery, consent approval and denial, saving and removing a test database, and a real read-only tool call with each client you plan to support.
3. Attach and verify the production custom domain. Set the repository Actions variable `FRONTEND_URL=https://app.mohamedasifs.tech` and release the backend. Confirm CORS on `/api/connection` from that origin and confirm the MCP discovery URL still refers to the same server.
4. Update the production Supabase Site URL to `https://app.mohamedasifs.tech`, keeping `/oauth/consent` as its authorization path. Verify a fresh connection in each supported client, including the browser destination returned by `connect_database`.
5. For rollback, restore the former Supabase Site URL and clear the Actions `FRONTEND_URL` variable. Release the previous configuration through the normal pipeline. The old FastAPI browser routes remain available on the MCP host.
