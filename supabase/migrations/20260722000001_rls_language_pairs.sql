-- On a fresh local stack Alembic has not created application tables yet. The
-- later Alembic RLS migration applies these policies after schema creation.
DO $$
BEGIN
    IF to_regclass('public.language_pairs') IS NULL THEN
        RAISE NOTICE 'Skipping RLS for public.language_pairs: Alembic has not created it yet';
        RETURN;
    END IF;

    ALTER TABLE public.language_pairs ENABLE ROW LEVEL SECURITY;

    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public' AND tablename = 'language_pairs'
          AND policyname = 'allow_read_authenticated_language_pairs'
    ) THEN
        EXECUTE 'CREATE POLICY "allow_read_authenticated_language_pairs" ON public.language_pairs
            FOR SELECT TO authenticated USING (true)';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public' AND tablename = 'language_pairs'
          AND policyname = 'allow_write_admin_language_pairs'
    ) THEN
        EXECUTE 'CREATE POLICY "allow_write_admin_language_pairs" ON public.language_pairs
            FOR ALL TO authenticated
            USING (auth.jwt() ->> ''role'' = ''admin'')
            WITH CHECK (auth.jwt() ->> ''role'' = ''admin'')';
    END IF;
END $$;
