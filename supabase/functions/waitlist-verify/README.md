# Waitlist verify Edge Function

The public brochure confirmation page calls
`POST /functions/v1/waitlist-verify` with JSON `{ "token": "…" }`. Only a
POST confirms an address; link scanners and prefetchers using GET cannot
confirm a signup. The function hashes the token with SHA-256 and calls
`confirm_waiting_list_entry` using the server-only service-role key.

## Environment

| Variable | Purpose |
| --- | --- |
| `SUPABASE_URL` | Automatically injected project URL used for the PostgREST RPC |
| `SUPABASE_SERVICE_ROLE_KEY` | Automatically injected server-only key for the confirmation RPC |
| `ALLOWED_ORIGINS` | Comma-separated exact browser origins; defaults to `http://localhost:5173` |

Use the local Edge Functions env file described in
[`../waitlist-signup/README.md`](../waitlist-signup/README.md) to provide
`ALLOWED_ORIGINS`. Supabase supplies `SUPABASE_URL` and
`SUPABASE_SERVICE_ROLE_KEY`; never commit these credentials.

Serve locally after applying the Supabase and Alembic migrations:

```sh
supabase functions serve waitlist-verify --env-file supabase/functions/.env
```

The function is configured with `verify_jwt = false` because the brochure
confirmation page is public. Its service-role key stays server-side.

Responses:

- `200 {"status":"confirmed"}` when the RPC confirms the pending entry.
- `400 {"status":"invalid_or_expired"}` for missing, malformed, unknown,
  replayed, or expired tokens.
- `405` for methods other than POST (allowed CORS preflight requests return
  `204`).
- `403` for a disallowed browser origin.
