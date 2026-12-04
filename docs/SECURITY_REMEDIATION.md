# Security remediation setup

## Environment configuration

Production must provide `NOURAI_SECRET_KEY` with at least 32 bytes of high entropy. Render already creates this value through `generateValue`; keep it stable across deploys and do not print or rotate it without planning token invalidation. Local development can use `.env.example` as a template; never commit `.env`.

Production startup also requires an absolute `NOURAI_DATABASE_PATH`. Point it at a durable mounted SQLite volume. The `render.yaml` entry is intentionally unset so startup fails until that path is configured; the current blueprint does not create a disk. SQLite supports multiple processes sharing one local file, but it is not the multi-host session store. Use a shared transactional database and migrate the runtime stores before horizontally scaling.

## Browser session migration

Existing clients can continue using `Authorization: Bearer …`; login and guest endpoints retain that response by default. New browser clients send `X-NourAI-Auth-Mode: cookie` to `/api/v1/auth/token` or `/api/v1/auth/guest`. In this mode the response omits `access_token`; the server sets an `HttpOnly` cookie and returns a CSRF token for the page to hold in memory. Browser requests must use `credentials: "include"`. For unsafe methods, send `X-CSRF-Token`; the API checks the Origin or Referer against the explicit Firebase and local-origin allowlist. Production cookies use `Secure; SameSite=None` because Firebase Hosting and Render are separate sites. Local HTTP uses `SameSite=Lax`.

`GET /api/v1/auth/csrf` restores the CSRF token after a page reload. `POST /api/v1/auth/refresh` rotates an active session or a still-refreshable cookie after its one-hour access token expires. The HttpOnly cookie lasts 30 days, while signed access tokens remain short lived. Logout, password changes, and password recovery revoke the session in SQLite. Old stateless tokens that do not have a session row must sign in again once after deployment; user records are not reset.

Password recovery is disabled by default. Configure `NOURAI_SMTP_HOST`, `NOURAI_SMTP_PORT` (587 with STARTTLS; 465 uses implicit TLS), `NOURAI_SMTP_USER`, `NOURAI_SMTP_PASSWORD`, and `NOURAI_EMAIL_FROM` in Render's private environment settings. An admin can call `POST /api/v4/admin/email/check-smtp` to test connection/TLS/authentication. A signed-in user can call `POST /api/v4/auth/email/test-delivery` to send a fixed test message only to their verified address. Set `NOURAI_EMAIL_DELIVERY_VERIFIED=true` only after a real message is received and confirmed. Set it back to `false` if delivery is interrupted. The app stores only hashes of expiring codes and never returns reset codes from the API. No external SMTP account was available during this local remediation, so no real delivery was attempted.

## Hosting

Firebase Hosting keeps its compatibility CSP in enforcement mode because both HTML pages and generated preview widgets still contain inline scripts/styles and event attributes. A stricter CSP is also sent as `Content-Security-Policy-Report-Only`; reports are reduced to directive and source origin before being written to the security-event table. Review reports and move inline blocks to external assets or hashes before removing `unsafe-inline`. No strict-policy browser pass was performed. HSTS is configured on Firebase Hosting; Render terminates TLS at its proxy, so production behavior must be checked on the deployed host.

## Current limitations

The default API still returns bearer tokens for backward compatibility. The NourAI main UI and Control Center now request cookie mode for local sessions and hold only the CSRF value in memory; Firebase ID tokens remain in memory for Firebase-authenticated sessions. Cookie behavior with third-party-cookie restrictions was not browser-tested; a shared custom domain is preferable for the Firebase-to-Render deployment.

API PDF/DOCX extraction now runs in a standalone short-lived Python worker with isolated mode, no site packages, a minimal environment, a 10-second wall-clock timeout, a 512 MiB default memory limit, at most two active workers per server process, and 5 MiB upload/output bounds. The parser receives bytes rather than a user-controlled path and does not invoke external commands. OS-level filesystem access restrictions were not configured, and the Windows memory Job Object and deployment resource envelope still need verification in the target host.

Persistent session rows are in SQLite and are shared by processes only when they point at the same database file. The checked-in `render.yaml` does not configure a persistent disk or shared database, so Render restart durability and multi-host scaling remain configuration gates. SQLite is suitable for processes on one host with the same durable file; a multi-host deployment needs a shared transactional database and a migration before scaling out.

The repository SQLite scan covered the API/auth, V4, gateway/quota, production backup, memory/RAG, and local dataset/metadata consumers. API paths use parameterized statements and context-managed connections; backup/restore paths close both handles; dataset stores with long-lived connections expose `close()`. WAL is enabled for the runtime stores and database restart behavior is exercised by session tests. This was a source review plus targeted tests, not a concurrent load test of every data pipeline.
