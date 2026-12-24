-- Public waitlist signup write path for the brochure site.
--
-- The brochure calls this via PostgREST with the public anon key:
--   supabase.rpc('signup_waiting_list_entry',
--                { p_email, p_first_name, p_privacy_version })
-- Anon gets EXECUTE on this function only -- no privileges on the
-- waiting_list_entries table itself. The
-- function is SECURITY DEFINER so anon can write without table grants.

-- p_privacy_version also carries DEFAULT NULL (Postgres requires defaults
-- on every parameter after the first defaulted one); a missing/NULL
-- privacy_version is rejected by validation below.
CREATE OR REPLACE FUNCTION public.signup_waiting_list_entry(
    p_email text,
    p_first_name text DEFAULT NULL,
    p_privacy_version text DEFAULT NULL
)
RETURNS TABLE (id uuid, status text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_email text := btrim(coalesce(p_email, ''));
    v_first_name text := nullif(btrim(coalesce(p_first_name, '')), '');
    v_privacy_version text := btrim(coalesce(p_privacy_version, ''));
    v_existing_id uuid;
    v_was_unsubscribed boolean;
BEGIN
    -- Single generic error for every validation failure;
    IF v_email = ''
        OR length(v_email) > 254
        OR v_email ~ '\s'
        OR position('@' in v_email) = 0
        OR (v_first_name IS NOT NULL AND length(v_first_name) > 100)
        OR v_privacy_version !~ '^\d{4}-\d{2}-\d{2}$'
    THEN
        RAISE EXCEPTION 'invalid signup input'
            USING ERRCODE = '22023';  -- invalid_parameter_value
    END IF;

    -- Serialize concurrent signups for the same normalized email so the
    -- read-then-write below cannot race into a uniqueness violation or
    -- misreport the returned status.
    PERFORM pg_advisory_xact_lock(hashtext(lower(v_email)));

    SELECT w.id, w.unsubscribed_at IS NOT NULL
      INTO v_existing_id, v_was_unsubscribed
      FROM public.waiting_list_entries AS w
     WHERE lower(btrim(w.email)) = lower(v_email)
     FOR UPDATE;

    IF v_existing_id IS NOT NULL THEN
        UPDATE public.waiting_list_entries AS w
           SET privacy_version = v_privacy_version,
               first_name = coalesce(v_first_name, w.first_name),
               unsubscribed_at = NULL
         WHERE w.id = v_existing_id;

        id := v_existing_id;
        status := CASE
            WHEN v_was_unsubscribed THEN 'resubscribed'
            ELSE 'already_subscribed'
        END;
    ELSE
        INSERT INTO public.waiting_list_entries (id, email, first_name, privacy_version)
        VALUES (gen_random_uuid(), v_email, v_first_name, v_privacy_version)
        RETURNING waiting_list_entries.id INTO id;

        status := 'subscribed';
    END IF;

    RETURN NEXT;
END;
$$;

COMMENT ON FUNCTION public.signup_waiting_list_entry(text, text, text) IS
    'Public waitlist signup RPC (anon EXECUTE). Args: p_email, p_first_name '
    '(optional, blank becomes NULL), p_privacy_version (YYYY-MM-DD). '
    'Returns (id, status) with status in subscribed|already_subscribed|resubscribed. '
    'Raises 22023 ''invalid signup input'' on validation failure.';

-- Supabase default privileges grant EXECUTE to authenticated/service_role
-- on new public functions; this RPC is anon-only by design, so revoke all.
REVOKE ALL ON FUNCTION public.signup_waiting_list_entry(text, text, text)
    FROM PUBLIC, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.signup_waiting_list_entry(text, text, text) TO anon;
