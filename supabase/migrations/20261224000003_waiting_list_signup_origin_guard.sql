-- Browser-origin guard for the public waitlist signup RPC
--
-- enforcement lives at the Data API layer: a db_pre_request function
-- that PostgREST runs before every request.
--
-- The guard is scoped to requests to signup_waiting_list_entry only
-- (any method, so a future STABLE marking cannot open a GET bypass):
--   * no Origin header (non-browser client) -> allowed.
--      Absence of Origin does not prove that the caller is non-browser.
--   * Origin http://localhost:5173 (brochure dev origin, no path) ->
--     allowed.
--   * any other Origin -> rejected with HTTP 403 before the RPC runs,
--     so no waitlist row is created.
-- Every other Data API request passes through untouched. Scoping
-- relies on PostgREST's request.path after gateway prefix-stripping
-- (/rpc/signup_waiting_list_entry; verified on local PostgREST 16.8)
-- and on its lowercase header names in request.headers (with an
-- Origin-cased fallback, since HTTP header names are case-insensitive).
--
-- Production follow-up: when the brochure production domain is
-- finalized, add its exact origin(s) (apex and/or www as applicable)
-- to v_allowed_origins below; do not invent it in advance.
--
-- Note this guard is not CORS itself: Access-Control-Allow-Origin
-- headers still come from the gateway/PostgREST defaults (*), so
-- evil-origin browser JS may be able to read the 403 response -- but
-- the signup is never executed.

CREATE OR REPLACE FUNCTION public.waiting_list_signup_origin_guard()
RETURNS void
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = ''
AS $$
DECLARE
    -- Exact browser origins allowed to call the signup RPC.
    -- Production brochure origin(s) join this list when finalized.
    v_allowed_origins constant text[] := ARRAY['http://localhost:5173'];
    v_origin text;
    v_path text := btrim(coalesce(current_setting('request.path', true), ''), '/');
    v_headers text := nullif(btrim(coalesce(current_setting('request.headers', true), '')), '');
BEGIN
    -- Applies to requests reaching the PostgREST pre-request hook,
    -- regardless of the RPC HTTP method.
    IF v_path <> 'rpc/signup_waiting_list_entry' THEN
        RETURN;
    END IF;

    -- No headers at all: not a browser-origin call.
    IF v_headers IS NULL THEN
        RETURN;
    END IF;

    v_origin := nullif(btrim(coalesce(
        v_headers::jsonb ->> 'origin',
        v_headers::jsonb ->> 'Origin',
        ''
    )), '');

    -- Absent Origin = non-browser client (accepted residual risk).
    IF v_origin IS NULL THEN
        RETURN;
    END IF;

    IF NOT (lower(v_origin) = ANY (v_allowed_origins)) THEN
        RAISE EXCEPTION USING
            ERRCODE = 'PGRST',
            MESSAGE = json_build_object(
                'code', 'ORIGIN_NOT_ALLOWED',
                'message', 'origin not allowed',
                'details', NULL,
                'hint', NULL
            )::text,
            DETAIL = json_build_object(
                'status', 403,
                'headers', json_build_object()
            )::text;
    END IF;
END;
$$;

COMMENT ON FUNCTION public.waiting_list_signup_origin_guard() IS
    'db_pre_request origin guard: allows signup_waiting_list_entry calls '
    'only from http://localhost:5173 (or no Origin header, i.e. a non-browser '
    'client); rejects other browser origins with HTTP 403 before the RPC runs.';

-- PostgREST runs the pre-request function as the caller's Data API role,
-- so every such role needs EXECUTE or all of its requests would fail.
REVOKE ALL ON FUNCTION public.waiting_list_signup_origin_guard()
    FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.waiting_list_signup_origin_guard()
    TO anon, authenticated, service_role;

ALTER ROLE authenticator SET pgrst.db_pre_request = 'public.waiting_list_signup_origin_guard';
NOTIFY pgrst, 'reload config';
