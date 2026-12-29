"""Add per-target-language word-ingestion profiles.

Revision ID: 71aa9e0bcf42
Revises: f5a6b7c8d9e0
"""

import json
from pathlib import Path
import uuid

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "71aa9e0bcf42"
down_revision = "f5a6b7c8d9e0"
branch_labels = None
depends_on = None


def _seed_profile() -> dict:
    seed_path = Path(__file__).resolve().parents[2] / "data" / "language-ingestion-profile-es.json"
    return json.loads(seed_path.read_text(encoding="utf-8"))


def upgrade() -> None:
    json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
    op.create_table(
        "language_ingestion_profiles",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("language_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("seed_inventories", json_type, nullable=False),
        sa.Column("auxiliary_words", json_type, nullable=False),
        sa.Column("person_aliases", json_type, nullable=False),
        sa.Column("reflexive_pronoun_by_person", json_type, nullable=False),
        sa.Column("reflexive_lemma_suffixes", json_type, nullable=False),
        sa.Column("pattern_guidance", json_type, nullable=False),
        sa.Column("word_subtypes", json_type, nullable=False),
        sa.Column("light_categories", json_type, nullable=False),
        sa.Column("lemma_form_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["language_id"], ["languages.id"],
            name="fk_language_ingestion_profiles_language", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("language_id", name="uq_language_ingestion_profiles_language"),
    )

    # Existing installations may already have languages. Empty-database
    # upgrades intentionally skip data seeding; scripts/seed_language_profiles.py
    # can seed later once exactly one Spanish language row exists.
    bind = op.get_bind()
    spanish_ids = list(
        bind.execute(sa.text("SELECT id FROM languages WHERE code = 'es'")).scalars()
    )
    if len(spanish_ids) > 1:
        raise RuntimeError(
            "Cannot seed Spanish ingestion profile: multiple languages.code='es' rows exist"
        )
    if spanish_ids:
        payload = _seed_profile()
        profile_json_columns = (
            "seed_inventories",
            "auxiliary_words",
            "person_aliases",
            "reflexive_pronoun_by_person",
            "reflexive_lemma_suffixes",
            "pattern_guidance",
            "word_subtypes",
            "light_categories",
        )
        profile_columns = (*profile_json_columns, "lemma_form_note")
        # This historical revision owns only these columns. Later profile
        # fields are added and seeded by their own revisions.
        payload = {name: payload[name] for name in profile_columns}
        profile_table = sa.table(
            "language_ingestion_profiles",
            sa.column("id", postgresql.UUID(as_uuid=True)),
            sa.column("language_id", postgresql.UUID(as_uuid=True)),
            *(sa.column(name, json_type) for name in profile_json_columns),
            sa.column("lemma_form_note", sa.Text()),
        )
        bind.execute(sa.insert(profile_table).values(
            id=uuid.uuid4(), language_id=spanish_ids[0], **payload
        ))


def downgrade() -> None:
    op.drop_table("language_ingestion_profiles")
