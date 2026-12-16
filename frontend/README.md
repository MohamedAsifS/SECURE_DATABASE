# Secure Database product site

React serves the product site and account pages. FastAPI manages browser sessions and calls Supabase Auth.

## Local preview

```powershell
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

Open http://127.0.0.1:5173. Copy `.env.example` to `.env.local` to point React at FastAPI on `http://127.0.0.1:8002`. Set `FRONTEND_URL=http://127.0.0.1:5173` on the test backend. Use `127.0.0.1` for both URLs so the browser sends session cookies across the two ports.

## Cloudflare Pages settings

In Workers & Pages, create a Pages project from the repository. Use `frontend` as the root, `npm run build` as the build command and `dist` as the output directory. Set Node 22 or later (for Node 22, use 22.12 or later). Use a dedicated project such as `secure-database` and attach `app.mohamedasifs.tech` under Custom domains after validating the preview. Keep the existing MCP tunnel hostname and DNS records in place.

| Build variable | Value |
| --- | --- |
| `VITE_API_ORIGIN` | `https://mcp.mohamedasifs.tech` in production |

`VITE_API_ORIGIN` is embedded in the browser bundle. Set Supabase configuration on FastAPI. Cloudflare Pages uses the SPA fallback when there is no top-level `404.html`. Check that `/connect` and `/oauth/consent` load on a fresh navigation.

## Preview, cutover, and rollback

1. Set the repository Actions variable `FRONTEND_URL=https://app.mohamedasifs.tech` and release FastAPI. The deployment applies the browser session migration before serving traffic.
2. Build and publish React through Pages. Test authentication at `https://app.mohamedasifs.tech`. The browser session needs frontend and API hosts under the same site, so use a matching custom domain for staging auth too.
3. Update the Supabase Site URL to the React origin and keep `/oauth/consent` as the authorization path. Test sign-in and reload, recovery, consent approval and denial, and saving and removing a test connection.
4. For rollback, restore the previous FastAPI and React releases along with the Supabase Site URL and Actions `FRONTEND_URL` settings used by those releases.
