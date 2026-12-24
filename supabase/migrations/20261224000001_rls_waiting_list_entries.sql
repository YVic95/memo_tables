-- Admin-only RLS for waiting_list_entries: emails are PII, so unlike most
-- application tables there is no read-for-authenticated policy and anon gets
-- no table privileges at all (the brochure site writes via the SECURITY
-- DEFINER signup_waiting_list_entry RPC, not direct table access).
-- On a fresh local stack Alembic has not created the table yet when this
-- runs (see scripts/migrate.sh ordering); the Alembic migration carries an
-- idempotent backstop applying the same policies after schema creation.
DO $$
BEGIN
    IF to_regclass('public.waiting_list_entries') IS NULL THEN
        RAISE NOTICE 'Skipping RLS for public.waiting_list_entries: Alembic has not created it yet';
        RETURN;
    END IF;

    ALTER TABLE public.waiting_list_entries ENABLE ROW LEVEL SECURITY;

    -- Supabase default privileges grant anon on public tables created by
    -- postgres; revoke so anon ends up with no table access.
    EXECUTE 'REVOKE ALL ON TABLE public.waiting_list_entries FROM anon';

    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public' AND tablename = 'waiting_list_entries'
          AND policyname = 'memo_tables_read_admin_waiting_list_entries'
    ) THEN
        EXECUTE 'CREATE POLICY memo_tables_read_admin_waiting_list_entries
            ON public.waiting_list_entries
            FOR SELECT TO authenticated
            USING (auth.jwt() ->> ''role'' = ''admin'')';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public' AND tablename = 'waiting_list_entries'
          AND policyname = 'memo_tables_write_admin_waiting_list_entries'
    ) THEN
        EXECUTE 'CREATE POLICY memo_tables_write_admin_waiting_list_entries
            ON public.waiting_list_entries
            FOR ALL TO authenticated
            USING (auth.jwt() ->> ''role'' = ''admin'')
            WITH CHECK (auth.jwt() ->> ''role'' = ''admin'')';
    END IF;
END $$;
