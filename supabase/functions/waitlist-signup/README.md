# Waitlist signup Edge Function

This public function accepts `POST /functions/v1/waitlist-signup` with JSON
fields `email`, optional `first_name`, `privacy_version`, `turnstile_token`,
and optional `honeypot`. It owns the write credentials and sends a
double-opt-in confirmation link; the brochure must not contain the service-role
key.

## Environment

For local development, copy `supabase/functions/.env.example` to
`supabase/functions/.env` and replace its placeholders. Hosted Supabase
and the local Functions runtime automatically inject `SUPABASE_URL` and
`SUPABASE_SERVICE_ROLE_KEY`. Do not add these reserved `SUPABASE_*` variables to
the env file or set them as hosted secrets. Never commit secret values.

| Variable | Purpose |
| --- | --- |
| `SUPABASE_URL` | Automatically injected project URL used for PostgREST RPC calls |
| `SUPABASE_SERVICE_ROLE_KEY` | Automatically injected server-only key for waitlist RPCs |
| `TURNSTILE_SECRET_KEY` | Cloudflare Turnstile siteverify secret |
| `RATE_LIMIT_PEPPER` | Secret key for HMAC-hashing IPs and normalized emails |
| `ALLOWED_ORIGINS` | Comma-separated exact browser origins; defaults to `http://localhost:5173` |
| `BROCHURE_BASE_URL` | Brochure origin/base URL used to construct the confirmation link |
| `MAIL_MODE` | `log` or `resend`; defaults to `log` for local development |
| `RESEND_API_KEY` | Resend API key, required when `MAIL_MODE=resend` |
| `RESEND_FROM` | Verified sender address, required when `MAIL_MODE=resend` |

For local development, use Cloudflare's documented always-pass Turnstile test
keys and `MAIL_MODE=log`. The function still makes the real siteverify request;
there is no local verification bypass. In log mode it prints the confirmation
link and does not call Resend. Set `MAIL_MODE=resend`, `RESEND_API_KEY`, and
`RESEND_FROM` in the hosted environment to send email.

Serve locally after applying the Supabase and Alembic migrations:

```sh
cp supabase/functions/.env.example supabase/functions/.env
# Replace the placeholder values in supabase/functions/.env first.
supabase functions serve waitlist-signup --env-file supabase/functions/.env
```

Before deploying, set the production application configuration with
`supabase secrets set` (or the hosted project's secret-management UI):

- `TURNSTILE_SECRET_KEY` for the production Turnstile sitekey used by the brochure
- `RATE_LIMIT_PEPPER` (use a stable, randomly generated production value)
- `ALLOWED_ORIGINS` with the exact production brochure origin(s)
- `BROCHURE_BASE_URL` for the production confirmation link
- `MAIL_MODE=resend`
- `RESEND_API_KEY` and `RESEND_FROM` for the verified production sender

Hosted Supabase supplies `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`
automatically. Do not deploy with the local test Turnstile key, localhost
origins/URLs, placeholder values, or `MAIL_MODE=log`.

The function is configured with `verify_jwt = false` because signup is a public
brochure flow. Its service-role key remains server-side and is used only for the
RPC calls.

## Local test

Run the request-handler tests with Deno 2:

```sh
deno test supabase/functions/waitlist-signup/index_test.ts
```
