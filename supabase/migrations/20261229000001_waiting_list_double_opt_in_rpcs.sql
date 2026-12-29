-- Double-opt-in and fixed-window rate-limit write paths for the waitlist.
--
-- The original signup RPC had three parameters. Drop that overload so calls
-- with omitted optional arguments resolve to the four-parameter function.
-- The replacement keeps anon EXECUTE during Edge Function development.
DROP FUNCTION IF EXISTS public.signup_waiting_list_entry(text, text, text);

CREATE OR REPLACE FUNCTION public.signup_waiting_list_entry(
    p_email text,
    p_first_name text DEFAULT NULL,
    p_privacy_version text DEFAULT NULL,
    p_confirmation_token_hash text DEFAULT NULL
)
RETURNS TABLE (id uuid, status text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_email text := pg_catalog.btrim(coalesce(p_email, ''));
    v_first_name text := nullif(pg_catalog.btrim(coalesce(p_first_name, '')), '');
    v_privacy_version text := pg_catalog.btrim(coalesce(p_privacy_version, ''));
    v_existing_id uuid;
    v_was_unsubscribed boolean;
    v_confirmed_at timestamptz;
    v_token_expires_at timestamptz;
BEGIN
    -- Keep all signup validation failures indistinguishable.
    IF v_email = ''
        OR pg_catalog.length(v_email) > 254
        OR v_email ~ '\s'
        OR position('@' in v_email) = 0
        OR (v_first_name IS NOT NULL AND pg_catalog.length(v_first_name) > 100)
        OR v_privacy_version !~ '^\d{4}-\d{2}-\d{2}$'
        OR (
            p_confirmation_token_hash IS NOT NULL
            AND p_confirmation_token_hash !~ '^[0-9a-f]{64}$'
        )
    THEN
        RAISE EXCEPTION 'invalid signup input'
            USING ERRCODE = '22023';
    END IF;

    -- Serialize concurrent signups for the same normalized email.
    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtext(pg_catalog.lower(v_email))
    );

    SELECT waiting_list_entry.id,
           waiting_list_entry.unsubscribed_at IS NOT NULL,
           waiting_list_entry.confirmed_at
      INTO v_existing_id, v_was_unsubscribed, v_confirmed_at
      FROM public.waiting_list_entries AS waiting_list_entry
     WHERE pg_catalog.lower(pg_catalog.btrim(waiting_list_entry.email)) =
           pg_catalog.lower(v_email)
     FOR UPDATE;

    v_token_expires_at := CASE
        WHEN p_confirmation_token_hash IS NOT NULL
            THEN pg_catalog.now() + interval '24 hours'
        ELSE NULL
    END;

    IF v_existing_id IS NULL THEN
        INSERT INTO public.waiting_list_entries (
            id,
            email,
            first_name,
            privacy_version,
            confirmation_token_hash,
            token_expires_at
        )
        VALUES (
            pg_catalog.gen_random_uuid(),
            v_email,
            v_first_name,
            v_privacy_version,
            p_confirmation_token_hash,
            v_token_expires_at
        )
        RETURNING waiting_list_entries.id INTO id;

        status := 'pending_created';
        RETURN NEXT;
        RETURN;
    END IF;

    id := v_existing_id;

    IF v_was_unsubscribed THEN
        status := 'resubscribe_pending';
    ELSIF v_confirmed_at IS NOT NULL THEN
        -- Do not mutate confirmed, subscribed rows, including updated_at.
        status := 'already_confirmed';
    ELSE
        status := 'pending_resent';
    END IF;

    IF v_was_unsubscribed OR v_confirmed_at IS NULL THEN
        -- The legacy anon path may omit the token while Edge Functions are
        -- being brought online. Keep any already-issued link valid.
        UPDATE public.waiting_list_entries AS waiting_list_entry
           SET privacy_version = v_privacy_version,
               first_name = coalesce(v_first_name, waiting_list_entry.first_name),
               confirmation_token_hash = coalesce(
                   p_confirmation_token_hash,
                   waiting_list_entry.confirmation_token_hash
               ),
               token_expires_at = coalesce(
                   v_token_expires_at,
                   waiting_list_entry.token_expires_at
               )
         WHERE waiting_list_entry.id = v_existing_id;
    END IF;

    RETURN NEXT;
END;
$$;

COMMENT ON FUNCTION public.signup_waiting_list_entry(text, text, text, text) IS
    'Creates or refreshes a pending waitlist signup. Confirmed subscribed rows are untouched; '
    'unsubscribed rows become pending until confirmed. The optional token hash is 64 lowercase '
    'hex characters. If omitted during a refresh, an existing token and expiry are preserved. '
    'Returns pending_created, pending_resent, already_confirmed, or resubscribe_pending.';

CREATE OR REPLACE FUNCTION public.confirm_waiting_list_entry(
    p_confirmation_token_hash text
)
RETURNS TABLE (status text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_id uuid;
    v_token_expires_at timestamptz;
BEGIN
    IF p_confirmation_token_hash IS NULL
        OR p_confirmation_token_hash !~ '^[0-9a-f]{64}$'
    THEN
        status := 'invalid_or_expired';
        RETURN NEXT;
        RETURN;
    END IF;

    SELECT waiting_list_entry.id, waiting_list_entry.token_expires_at
      INTO v_id, v_token_expires_at
      FROM public.waiting_list_entries AS waiting_list_entry
     WHERE waiting_list_entry.confirmation_token_hash =
           p_confirmation_token_hash
     FOR UPDATE;

    IF v_id IS NULL
        OR v_token_expires_at IS NULL
        OR v_token_expires_at <= pg_catalog.now()
    THEN
        status := 'invalid_or_expired';
        RETURN NEXT;
        RETURN;
    END IF;

    UPDATE public.waiting_list_entries AS waiting_list_entry
       SET confirmed_at = coalesce(
               waiting_list_entry.confirmed_at,
               pg_catalog.now()
           ),
           unsubscribed_at = NULL,
           confirmation_token_hash = NULL,
           token_expires_at = NULL
     WHERE waiting_list_entry.id = v_id;

    status := 'confirmed';
    RETURN NEXT;
END;
$$;

COMMENT ON FUNCTION public.confirm_waiting_list_entry(text) IS
    'Confirms a waitlist entry with an unexpired token hash. Unknown, malformed, and expired '
    'hashes all return invalid_or_expired.';

CREATE OR REPLACE FUNCTION public.check_and_increment_waiting_list_rate_limit(
    p_subject_hash text,
    p_kind text,
    p_limit integer,
    p_window_start timestamptz
)
RETURNS TABLE (allowed boolean, current_count integer)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_current_count integer;
BEGIN
    IF p_subject_hash IS NULL
        OR p_subject_hash !~ '^[0-9a-f]{64}$'
        OR p_kind IS NULL
        OR p_kind NOT IN ('ip', 'email')
        OR p_limit IS NULL
        OR p_limit <= 0
        OR (p_kind = 'ip' AND p_limit > 5)
        OR (p_kind = 'email' AND p_limit > 3)
        OR p_window_start IS NULL
    THEN
        RAISE EXCEPTION 'invalid rate limit input'
            USING ERRCODE = '22023';
    END IF;

    INSERT INTO public.waiting_list_rate_limit_counters AS counter (
        subject_hash,
        kind,
        window_start,
        count
    )
    VALUES (p_subject_hash, p_kind, p_window_start, 1)
    ON CONFLICT (subject_hash, kind, window_start)
    DO UPDATE SET count = counter.count + 1
    RETURNING counter.count INTO v_current_count;

    allowed := v_current_count <= p_limit;
    current_count := v_current_count;

    DELETE FROM public.waiting_list_rate_limit_counters AS counter
     WHERE counter.window_start <
           pg_catalog.date_trunc('hour', pg_catalog.now()) - interval '2 days';

    RETURN NEXT;
END;
$$;

COMMENT ON FUNCTION public.check_and_increment_waiting_list_rate_limit(
    text, text, integer, timestamptz
) IS
    'Atomically increments a hashed subject counter and reports whether the resulting count '
    'is within its limit. Accepts limits up to 5 for ip and 3 for email. Opportunistically '
    'prunes windows older than two days.';

-- Explicitly replace default privileges with the intended RPC-only surface.
REVOKE ALL ON FUNCTION public.signup_waiting_list_entry(text, text, text, text)
    FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.signup_waiting_list_entry(text, text, text, text)
    TO anon, service_role;

REVOKE ALL ON FUNCTION public.confirm_waiting_list_entry(text)
    FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.confirm_waiting_list_entry(text)
    TO service_role;

REVOKE ALL ON FUNCTION public.check_and_increment_waiting_list_rate_limit(
    text, text, integer, timestamptz
) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.check_and_increment_waiting_list_rate_limit(
    text, text, integer, timestamptz
) TO service_role;
