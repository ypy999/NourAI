# NourAI — REST API Reference (`v1.2.0` — Phase 0 Hardened)

## Public Endpoints
- `GET /api/v1/health` — System health, supported languages (`arabic`, `english`, `french`), and inference engine memory status.
- `GET /api/v1/openapi.json` — OpenAPI `3.1.0` specification covering all active `/api/v1/*` endpoints.
- `POST /api/v1/users/register` — Register a standard user account (`role="user"` enforced server-side, PBKDF2-HMAC-SHA256, rate-limited per IP).
- `POST /api/v1/auth/token` — Authenticate credentials and issue an HMAC-SHA256 Bearer token + `HttpOnly; SameSite=Lax` cookie (rate-limited per IP).
- `POST /api/v1/auth/guest` — Issue a guest Bearer token + `HttpOnly` cookie (rate-limited per IP).

## Authenticated Endpoints (`Authorization: Bearer <token>` or Same-Origin Cookie with CSRF Verification)
- `POST /api/v1/auth/logout` — Immediately revoke the active token and expire the `nourai_token` cookie.
- `GET /api/v1/users/me/export` — Export authenticated user's profile, sessions, messages, saved memories, and uploaded RAG document metadata (GDPR Right of Access / Portability).
- `DELETE /api/v1/users/me` — Delete authenticated user's account, sessions, messages, long-term memories, and RAG documents, and revoke all active tokens (Right to Erasure).
- `GET /api/v1/sessions` / `POST /api/v1/sessions` — List or create persistent multi-turn chat sessions.
- `GET /api/v1/sessions/{session_id}` / `PATCH /api/v1/sessions/{session_id}` / `DELETE /api/v1/sessions/{session_id}` — Retrieve, rename, or delete a session owned by the user.
- `POST /api/v1/sessions/{session_id}/rename` — Rename a chat session owned by the user.
- `GET /api/v1/memories` / `POST /api/v1/memories` / `DELETE /api/v1/memories` — List, add, or clear persistent user memory facts.
- `GET /api/v1/documents` / `POST /api/v1/documents` — List or ingest (`<= 2 MiB`, XXE/Zip-bomb protected) text, `.pdf`, or `.docx` documents into the user's isolated local RAG store.
- `DELETE /api/v1/documents/{doc_id}` — Delete a specific uploaded RAG document and its chunks.
- `POST /api/v1/chat` — Synchronous multilingual chat generation with unified prompt-injection guard across neural, fallback, and web modes.
- `POST /api/v1/chat/stream` — Chunked/progressive chat generation with per-user isolated `stream_id` cancellation.
- `POST /api/v1/chat/stop` — Cancel active streaming generation(s) belonging strictly to the authenticated user.
- `POST /api/v1/code/run` — **Disabled (`403 Forbidden`)**; arbitrary server-side code execution is permanently disabled for security.

## Admin Endpoints (`role="admin"` Required)
- `GET /api/v1/admin/users` — List registered user accounts (provisioned exclusively via trusted internal `UserManager`, never via public registration).
