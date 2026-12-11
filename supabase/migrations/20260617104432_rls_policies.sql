-- Alembic owns the application schema and runs after `supabase start`. On a
-- fresh local stack these tables do not exist yet, so defer their RLS setup to
-- the Alembic RLS migration. On existing databases, preserve the original
-- Supabase migration behavior.
DO $$
DECLARE
    t text;
    tables text[] := ARRAY[
        'languages', 'base_words', 'base_word_topics', 'topics', 'topic_translations',
        'word_categories', 'word_translations', 'word_rule_assignments', 'word_forms',
        'word_form_translations', 'word_form_sentences', 'grammar_rules',
        'grammar_rule_translations', 'grammar_rule_rows', 'grammar_rule_row_translations',
        'expressions', 'expression_translations', 'expression_topics',
        'sentences', 'sentence_translations', 'entity_embeddings'
    ];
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
