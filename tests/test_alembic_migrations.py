"""Migration tests against a real Postgres.

Every other test in this suite builds its schema from `Base.metadata` on
SQLite, so nothing here can tell you whether a migration produced the schema it
claims to — only the migrations can. These tests run `alembic upgrade` against a
disposable database on the local Supabase Postgres and use the resulting tables.

Opt in with `ALEMBIC_LIVE_CHECK=1`. Skipped when that is unset or when the local
Postgres is unreachable. The disposable database is dropped on the way out, so
nothing the dev stack owns is read or written.
"""

import os
import uuid
from dataclasses import dataclass

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from tests._live_postgres import disposable_postgres, leaving_host_logging_alone

ALEMBIC_INI = "alembic.ini"
DISPOSABLE_DATABASE = "memo_tables_alembic_test"

# The revision that gave `grammar_rules.canonical_rule_id` a UNIQUE constraint.
# Pinning it is what makes the first test a test of the migration rather than a
# snapshot of the current schema.
CONSTRAINT_ADDED_AT = "99012e1bc634"


@dataclass
class CatalogSeed:
    canonical_rule_id: uuid.UUID
    language_id: uuid.UUID
    word_category_id: uuid.UUID


@dataclass
class MigratedPostgres:
    """An empty database that migrations can be run against, then used."""

    engine: Engine
    config: Config

    def upgrade(self, revision: str) -> None:
        with leaving_host_logging_alone():
            command.upgrade(self.config, revision)

    def insert(self, statement: str, **parameters) -> None:
        with self.engine.begin() as connection:
            connection.execute(text(statement), parameters)

    def seed_catalog_entry(self) -> CatalogSeed:
        """Insert the rows a grammar rule needs, and return their ids."""
        language_id = uuid.uuid4()
        word_category_id = uuid.uuid4()
        canonical_rule_id = uuid.uuid4()
        self.insert(
            "insert into languages (id, code, name) values (:id, 'es', 'Spanish')",
            id=language_id,
        )
        self.insert(
            "insert into word_categories (id, name, slug)"
            " values (:id, 'Migration Test', 'migration-test-category')",
            id=word_category_id,
        )
        self.insert(
            "insert into canonical_rules (id, native_language_id, target_language_id,"
            " word_category_id, level, name, description, position, slug, is_active)"
            " values (:id, :language_id, :language_id, :word_category_id, 'B1',"
            " 'Ser vs. estar', 'd', 1, 'ser-vs-estar', true)",
            id=canonical_rule_id,
            language_id=language_id,
            word_category_id=word_category_id,
        )
        return CatalogSeed(canonical_rule_id, language_id, word_category_id)

    def insert_rule(self, name: str, catalog: CatalogSeed) -> None:
        self.insert(
            "insert into grammar_rules (id, name, description, language_id,"
            " word_category_id, canonical_rule_id) values (:id, :name, 'd',"
            " :language_id, :word_category_id, :canonical_rule_id)",
            id=uuid.uuid4(),
            name=name,
            language_id=catalog.language_id,
            word_category_id=catalog.word_category_id,
            canonical_rule_id=catalog.canonical_rule_id,
        )

    def rule_names_for(self, canonical_rule_id: uuid.UUID) -> list[str]:
        with self.engine.connect() as connection:
            return list(
                connection.execute(
                    text(
                        "select name from grammar_rules"
                        " where canonical_rule_id = :id order by name"
                    ),
                    {"id": canonical_rule_id},
                ).scalars()
            )


@pytest.fixture()
def migrated_postgres():
    """An empty database on the local Postgres, with no migrations applied yet."""
    if os.environ.get("ALEMBIC_LIVE_CHECK") != "1":
        pytest.skip("set ALEMBIC_LIVE_CHECK=1 to run migrations against local Postgres")

    with disposable_postgres(
        DISPOSABLE_DATABASE,
        auth_statements=(
            "create or replace function auth.jwt() returns jsonb "
            "language sql stable as $$ select '{}'::jsonb $$",
        ),
    ) as engine:
        yield MigratedPostgres(engine=engine, config=Config(ALEMBIC_INI))


class TestLanguageIngestionProfileMigration:
    def test_existing_spanish_language_migrates_with_stub_morphology_rules(
        self, migrated_postgres
    ):
        migrated_postgres.upgrade("f5a6b7c8d9e0")
        language_id = uuid.uuid4()
        migrated_postgres.insert(
            "insert into languages (id, code, name)"
            " values (:id, 'es', 'Spanish')",
            id=language_id,
        )

        migrated_postgres.upgrade("head")

        with migrated_postgres.engine.connect() as connection:
            profile = connection.execute(
                text(
                    "select stub_morphology_rules from language_ingestion_profiles "
                    "where language_id = :language_id"
                ),
                {"language_id": language_id},
            ).scalar_one()

        assert profile["explicit_words"]["ser"] == "verb"
        assert profile["rules"]


class TestCanonicalRuleIdIsNotUnique:
    def test_a_second_rule_sharing_a_catalog_entry_is_rejected_before_the_drop(
        self, migrated_postgres
    ):
        migrated_postgres.upgrade(CONSTRAINT_ADDED_AT)
        catalog = migrated_postgres.seed_catalog_entry()

        migrated_postgres.insert_rule("Ser vs. estar", catalog)

        with pytest.raises(IntegrityError):
            migrated_postgres.insert_rule("Ser frente a estar", catalog)

    def test_two_rules_can_share_a_catalog_entry(self, migrated_postgres):
        migrated_postgres.upgrade("head")
        catalog = migrated_postgres.seed_catalog_entry()

        migrated_postgres.insert_rule("Ser vs. estar", catalog)
        migrated_postgres.insert_rule("Ser frente a estar", catalog)

        assert migrated_postgres.rule_names_for(catalog.canonical_rule_id) == [
            "Ser frente a estar",
            "Ser vs. estar",
        ]

    def test_application_tables_have_rls_after_upgrade(self, migrated_postgres):
        migrated_postgres.upgrade("head")

        with migrated_postgres.engine.connect() as connection:
            assert connection.execute(
                text(
                    "select relrowsecurity from pg_class "
                    "where oid = 'public.languages'::regclass"
                )
            ).scalar_one()
            assert connection.execute(
                text(
                    "select count(*) from pg_policies "
                    "where schemaname = 'public' and tablename = 'languages' "
                    "and policyname in ("
                    "'memo_tables_read_authenticated_languages', "
                    "'memo_tables_write_admin_languages')"
                )
            ).scalar_one() == 2

    def test_video_content_tables_have_rls_after_upgrade(self, migrated_postgres):
        migrated_postgres.upgrade("head")

        with migrated_postgres.engine.connect() as connection:
            assert connection.execute(
                text(
                    "select relrowsecurity from pg_class "
                    "where oid = 'public.video_scenario_assets'::regclass"
                )
            ).scalar_one()
            assert connection.execute(
                text(
                    "select count(*) from pg_policies "
                    "where schemaname = 'public' and tablename = 'video_scenario_assets' "
                    "and policyname in ("
                    "'memo_tables_read_authenticated_video_scenario_assets', "
                    "'memo_tables_write_admin_video_scenario_assets')"
                )
            ).scalar_one() == 2

    def test_exercise_schema_tables_have_rls_after_upgrade(self, migrated_postgres):
        migrated_postgres.upgrade("head")
        tables = (
            "sentence_segments",
            "sentence_segment_translations",
            "sentence_wrong_variants",
            "exercises",
            "exercise_items",
            "exercise_item_options",
            "exercise_pairs",
            "exercise_axes",
            "exercise_table_cells",
            "exercise_table_cell_parts",
            "exercise_cell_part_options",
            "exercise_table_cell_sentences",
            "exercise_table_cell_blanks",
        )

        with migrated_postgres.engine.connect() as connection:
            for table in tables:
                assert connection.execute(
                    text(
                        "select relrowsecurity from pg_class "
                        "where oid = (:table)::regclass"
                    ),
                    {"table": f"public.{table}"},
                ).scalar_one(), table
                assert connection.execute(
                    text(
                        "select count(*) from pg_policies "
                        "where schemaname = 'public' and tablename = :table "
                        "and policyname in (:read_policy, :write_policy)"
                    ),
                    {
                        "table": table,
                        "read_policy": f"memo_tables_read_authenticated_{table}",
                        "write_policy": f"memo_tables_write_admin_{table}",
                    },
                ).scalar_one() == 2, table

            exercise_constraints = set(
                connection.execute(
                    text(
                        "select conname from pg_constraint "
                        "where conname in ("
                        "'uq_base_words_language_text_category_sense', "
                        "'uq_word_rule_assignments_word_rule', "
                        "'uq_word_forms_assignment_row', "
                        "'ck_word_forms_single_token')"
                    )
                ).scalars()
            )
            assert exercise_constraints == {
                "uq_base_words_language_text_category_sense",
                "uq_word_rule_assignments_word_rule",
                "uq_word_forms_assignment_row",
                "ck_word_forms_single_token",
            }
