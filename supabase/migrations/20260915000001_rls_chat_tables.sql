-- On a fresh local stack Alembic has not created application tables yet. The
-- later Alembic RLS migration applies these policies after schema creation.
DO $$
DECLARE
    t text;
    tables text[] := ARRAY['chat_sessions', 'chat_messages'];
BEGIN
    FOREACH t IN ARRAY tables LOOP
        IF to_regclass(format('public.%I', t)) IS NULL THEN
            RAISE NOTICE 'Skipping RLS for public.%: Alembic has not created it yet', t;
            CONTINUE;
        END IF;

        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);

        IF NOT EXISTS (
            SELECT 1 FROM pg_policies
            WHERE schemaname = 'public'
              AND tablename = t
              AND policyname = format('allow_read_authenticated_%s', t)
        ) THEN
            EXECUTE format(
                'CREATE POLICY %I ON public.%I FOR SELECT TO authenticated USING (true)',
                format('allow_read_authenticated_%s', t), t
            );
        END IF;

        IF NOT EXISTS (
            SELECT 1 FROM pg_policies
            WHERE schemaname = 'public'
              AND tablename = t
              AND policyname = format('allow_write_admin_%s', t)
        ) THEN
            EXECUTE format(
                'CREATE POLICY %I ON public.%I FOR ALL TO authenticated
                 USING (auth.jwt() ->> ''role'' = ''admin'')
                 WITH CHECK (auth.jwt() ->> ''role'' = ''admin'')',
                format('allow_write_admin_%s', t), t
            );
        END IF;
    END LOOP;
END $$;
