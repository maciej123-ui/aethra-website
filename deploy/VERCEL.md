# Deploy Aethra on Vercel

Use the repository root and the **Other** preset. Vercel serves the static site at `/`, the dashboard at `/account`, and the Starlette application through `api/gateway.py`. The build copies only the website and account assets into `public/`. Checkout stays disabled. You can issue keys manually after you enable admin MFA.

## 1. Choose one database

### Turso (libSQL)

1. Use a dedicated empty libSQL database. In the Turso SQL console run [schema.sql](../server/schema.sql) starting at the first CREATE TABLE, skipping the local journal_mode line. Include both audit triggers. Verify nine tables and two triggers. Existing data from other databases is not imported.
2. Generate a database-specific read/write token in Turso. Keep it private. Set TURSO_DATABASE_URL to the full libsql:// hostname and TURSO_AUTH_TOKEN as a sensitive server-side variable. Leave DATABASE_URL unset. Use independent credentials and a separate database for previews.
3. Deploy the branch containing this change. Place the function near the primary database. The adapter requires TLS 1.3 and uses [HTTP pipelines](https://docs.turso.tech/sdk/http/reference) with a single transaction per request. Keep latency low to avoid transaction timeouts. Test registration, sign-in and refresh on staging. Use both Turso variables instead of DATABASE_URL for the audit command below.
4. Database tokens may allow schema changes. Keep audit checkpoints outside Turso. Revoke compromised tokens and redeploy after rotating credentials.

### PostgreSQL

Create a dedicated database in Neon. Use the same region as the Vercel function where possible. Keep production and preview databases separate.

1. Connect as the database owner to the new database. Create a restricted login with `CREATE ROLE aethra_runtime LOGIN;`. Set its password privately, for example with `\password aethra_runtime` from psql. Keep the password in a secrets manager. Avoid creating a privileged Neon Console role for the app.
2. Run [postgres.sql](postgres.sql) as the owner in that database. You can paste the entire file into the Neon SQL editor. It creates the `aethra` schema and grants the runtime role limited permissions. The app cannot create tables or update or delete audit entries.
3. Get the pooled connection string for **aethra_runtime**. Use it as `DATABASE_URL`. Keep the owner URL out of Vercel. The driver requires TLS 1.3, verifies the certificate and hostname, and disables automatic prepared statements for transaction pooling.

This initializes a fresh database. It never imports or deletes SQLite data. If a standalone server has live customers, keep it running until you have a separate, verified data migration plan. Do not copy a SQLite file into a function.

## 2. Prepare email and keys

Verify your sending domain in Resend, create a sending-only API key and choose a From address on the verified domain. Verification and password recovery require email delivery.

From a private terminal in the checkout, run `python3 deploy/keys.py` (Windows: `py -3.12 deploy/keys.py`). It creates a new file named `.aethra-vercel.env` in your home directory containing three independent random keys and refuses to overwrite an existing one. Copy the values into a vault and into the production environment settings below. Keep these keys stable across deployments. Never commit the file or place it in the public directory.

## 3. Import and configure

1. Open [Vercel New Project](https://vercel.com/new), import `maciej123-ui/aethra-website`, and choose `main` as production. Keep the root at `./`. Use **Other** and let [vercel.json](../vercel.json) control the build command and output directory. Do not set a Uvicorn start command.
2. Choose a stable public hostname for accounts and passkeys. If you need the assigned `.vercel.app` hostname first, deploy once without secrets. The public homepage works while the API responds with HTTP 503. Set the variables below under **Project Settings → Environment Variables** for **Production** and redeploy.
3. Use a separate database, keys, mail settings and exact origin for a staging deployment. Never send production secrets to untrusted preview branches. Changing the passkey hostname later can require passkey re-enrollment.

| Variable | Value |
| --- | --- |
| `SITE_ORIGIN` | Exact public HTTPS origin, for example `https://aethra.example`, with no path or trailing slash |
| `TURSO_DATABASE_URL`, `TURSO_AUTH_TOKEN` | Turso only, both required |
| `DATABASE_URL` | PostgreSQL only. Restricted pooled PostgreSQL URL from step 1 |
| `MASTER_KEY`, `FIELD_KEY`, `SIGNING_SEED` | Three separate unpadded base64url values, 32 random bytes each |
| `RESEND_API_KEY`, `MAIL_FROM` | Sending-only key and verified sender |
| `ADMIN_UID` | Leave unset for the first registration |
| `MIN_BUILD` | Minimum numeric client build, default 1 |
| `MAX_SESSIONS`, `RESET_SECONDS` | Optional, default 1 and 86400 |
| `R2_ACCOUNT_ID`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` | Optional as a group until downloads are enabled |

Do not set `DB_PATH`, `TLS_CERT`, `TLS_KEY`, `SMTP_*` or `RELEASE_DIR` on Vercel. Do not put release signing keys or a JAR keystore on the service. Missing required settings or incomplete R2 credentials disable the API. For configuration failures, check function logs for `configuration_error`. A 400 can indicate an origin/host mismatch. Check `server_failure` and database permissions for database errors, and `mail_failed` for rejected emails.

## 4. Set up an administrator

1. Visit `/account` at the configured origin. Register, verify your email, sign in, and add an authenticator or passkey. Sign in again using MFA.
2. Open **Security → Account ID**. Copy your own full ID, set it as `ADMIN_UID` in the production environment and redeploy. A role change requires a fresh login. The service denies admin login without MFA.
3. Sign in again. Open **Manage licenses**, issue one test license and save its key and ID securely. Check redemption, pairing, revocation and password recovery before selling access.

## 5. Enable downloads when the client is ready

Use a private Cloudflare R2 bucket with public access disabled. Use object-read-only S3 credentials scoped to that bucket. Set all four R2 variables, then redeploy. Upload the signed `client.jar`, its signed `manifest`, and `premium.zip` at the bucket root. See the [Java release guide](../client/README.md).

Public update requests return a 303 redirect to a signed GET URL valid for 60 seconds. Premium downloads require a live lease and signed proof. The revised Java library follows one validated R2 redirect with a fresh GET. Its URL is a bearer credential valid for at most 30 seconds, capped by remaining lease lifetime. A copy can still work until its expiry after revocation. Never log the query string or use a public bucket URL. This setup targets the standard R2 account endpoint.

## Before launch

- Vercel handles browser TLS. The application cannot set the platform's minimum TLS version. If you require TLS 1.3 exclusively, enforce it at a compatible edge, block alternate origins and verify the resulting policy. The Java client requires TLS 1.3. The VPS variant remains available for direct control.
- Set up WAF rules, backup retention, restore tests, and off-site audit monitoring. The gateway expects Vercel-provided forwarding headers. An additional proxy can cause callers to share IP rate limits. Do not expose the Vercel entrypoint directly as a standalone ASGI server.
- Run `python -m server.maintenance audit` from a trusted environment with `DATABASE_URL` and `MASTER_KEY` to verify the audit chain. Compare against an independently retained checkpoint. Use the database provider for encrypted backups. The SQLite backup and key rotation commands reject PostgreSQL.
- Static and account assets are independent of secrets. CI runs the local Vercel CLI smoke test, a disposable PostgreSQL cluster, the standard account tests and the HTTPS Java/browser checks. These do not contact your production services. Test the actual deployment and authenticated downloads with your own staging credentials.

References: [Vercel Python](https://vercel.com/docs/functions/runtimes/python), [Neon roles](https://neon.com/docs/manage/roles), [Resend API](https://resend.com/docs/api-reference/emails/send-email), [R2 signed URLs](https://developers.cloudflare.com/r2/api/s3/presigned-urls/).
