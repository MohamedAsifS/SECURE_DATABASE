# AWS deployment plan

1. Deploy `foundation.yaml` in Mumbai (`ap-south-1`). It creates the VPC and subnet, ECS cluster, private ECR repository, seven-day log group, Secrets Manager entries, $10 and $20 monthly budget alerts, and GitHub's IAM OIDC provider and role.
2. Route `mcpb.mohamedasifs.tech` through a named Cloudflare Tunnel to `http://127.0.0.1:8000`. Serve React at `https://mcp.mohamedasifs.tech` through Cloudflare Pages. Set the existing Supabase project's Site URL to the React origin and keep `/oauth/consent` and dynamic registration enabled.
3. Configure GitHub Actions with the stack's role ARN and the public settings below. On `main`, GitHub tests the code, pushes an immutable image to ECR, then runs Alembic once with the owner URL. A failed migration stops the release. The serving task starts with the restricted storage URL and encryption key. The tunnel token goes to the `cloudflared` container.
4. Use ECS to set the service desired count to **1** when needed and **0** afterward. The initial release creates it at **0**. Each running task uses 0.25 vCPU, 1 GB RAM and a temporary outbound IPv4 address, with zero security-group ingress rules.

## One-time setup

```powershell
aws cloudformation deploy --region ap-south-1 --stack-name secure-database-showcase `
  --template-file deploy/showcase/foundation.yaml --capabilities CAPABILITY_IAM `
  --parameter-overrides "BudgetEmail=<alert-email>"
```

Set `ReuseGitHubProvider=true` if the AWS account already has the GitHub OIDC provider. The template binds the role to this repository's immutable `main` subject. [GitHub OIDC subject format](https://docs.github.com/en/actions/reference/security/oidc#immutable-subject-claims)

Fill the existing entries in Secrets Manager in Mumbai.

| Secret | Value |
| --- | --- |
| `secure-database-showcase/app` | JSON with `SESSION_DATABASE_URL` and `SESSION_ENCRYPTION_SECRET` from the current deployment |
| `secure-database-showcase/migration` | Plaintext TLS `MIGRATION_DATABASE_URL` for the database owner |
| `secure-database-showcase/tunnel` | Plaintext Cloudflare named-tunnel token |

Set these GitHub Actions repository variables. Set `AWS_ROLE_ARN` once the other settings and secrets are ready, then run **Secure Database showcase** from `main`.

| Variable | Value |
| --- | --- |
| `BASE_URL` | `https://mcpb.mohamedasifs.tech` |
| `FRONTEND_URL` | `https://mcp.mohamedasifs.tech` |
| `SUPABASE_PROJECT_URL` | Existing Supabase API origin |
| `SUPABASE_PUBLISHABLE_KEY` | Existing public publishable key |
| `AWS_ROLE_ARN` | Foundation stack's `RoleArn` output |

Set `SUPABASE_JWT_ALGORITHM=RS256` if the project uses RS256. The default is ES256. The service template pins the official Linux AMD64 image for cloudflared 2026.12.0.

After starting the service, wait for `https://mcpb.mohamedasifs.tech/ready` and connect using `https://mcpb.mohamedasifs.tech/mcp`. ECR retains the prior images under their commit tags. For an image rollback, update the service stack's `AppImage` parameter to the previous digest after confirming that image supports the current database schema.
