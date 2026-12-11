"""apply application table RLS after Alembic creates the schema

Revision ID: c9a42d61e7b0
Revises: f3a2b7c9d1e4
Create Date: 2026-12-11

"""
from typing import Sequence, Union

from alembic import op


revision: str = "c9a42d61e7b0"
down_revision: Union[str, Sequence[str], None] = "f3a2b7c9d1e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


TABLES = (
    "languages",
    "base_words",
    "base_word_topics",
    "topics",
    "topic_translations",
    "word_categories",
    "word_translations",
    "word_rule_assignments",
    "word_forms",
    "word_form_translations",
    "word_form_sentences",
    "grammar_rules",
    "grammar_rule_translations",
    "grammar_rule_rows",
    "grammar_rule_row_translations",
    "expressions",
    "expression_translations",
    "expression_topics",
    "sentences",
    "sentence_translations",
    "entity_embeddings",
    "language_pairs",
    "chat_sessions",
    "chat_messages",
)


def upgrade() -> None:
    for table in TABLES:
        read_policy = f"memo_tables_read_authenticated_{table}"
        write_policy = f"memo_tables_write_admin_{table}"
        legacy_read_policy = f"allow_read_authenticated_{table}"
        legacy_write_policy = f"allow_write_admin_{table}"

        op.execute(
            f"""
            DO $$
            BEGIN
                ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;

                IF NOT EXISTS (
                    SELECT 1 FROM pg_policies
                    WHERE schemaname = 'public' AND tablename = '{table}'
                      AND policyname IN ('{legacy_read_policy}', '{read_policy}')
                ) THEN
                    EXECUTE 'CREATE POLICY {read_policy} ON public.{table}
                        FOR SELECT TO authenticated USING (true)';
                END IF;

                IF NOT EXISTS (
                    SELECT 1 FROM pg_policies
                    WHERE schemaname = 'public' AND tablename = '{table}'
                      AND policyname IN ('{legacy_write_policy}', '{write_policy}')
                ) THEN
                    EXECUTE 'CREATE POLICY {write_policy} ON public.{table}
                        FOR ALL TO authenticated
                        USING (auth.jwt() ->> ''role'' = ''admin'')
                        WITH CHECK (auth.jwt() ->> ''role'' = ''admin'')';
                END IF;
            END $$;
            """
        )


def downgrade() -> None:
    for table in reversed(TABLES):
        read_policy = f"memo_tables_read_authenticated_{table}"
        write_policy = f"memo_tables_write_admin_{table}"

        op.execute(
            f"""
            DO $$
            BEGIN
                EXECUTE 'DROP POLICY IF EXISTS {write_policy} ON public.{table}';
                EXECUTE 'DROP POLICY IF EXISTS {read_policy} ON public.{table}';

                IF NOT EXISTS (
                    SELECT 1 FROM pg_policies
                    WHERE schemaname = 'public' AND tablename = '{table}'
                ) THEN
                    ALTER TABLE public.{table} DISABLE ROW LEVEL SECURITY;
                END IF;
            END $$;
            """
        )
