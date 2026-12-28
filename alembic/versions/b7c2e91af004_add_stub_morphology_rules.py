"""Add stub_morphology_rules to language ingestion profiles.

Revision ID: b7c2e91af004
Revises: 71aa9e0bcf42
"""

import json
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "b7c2e91af004"
down_revision = "71aa9e0bcf42"
branch_labels = None
depends_on = None


def upgrade() -> None:
    json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
    op.add_column(
        "language_ingestion_profiles",
        sa.Column(
            "stub_morphology_rules",
            json_type,
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    # Seed the configured rules for installations that already have a
    # Spanish profile row (mirrors the profile-table migration's seeding).
    seed_path = Path(__file__).resolve().parents[2] / "data" / "language-ingestion-profile-es.json"
    rules = json.loads(seed_path.read_text(encoding="utf-8"))["stub_morphology_rules"]
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "UPDATE language_ingestion_profiles SET stub_morphology_rules = :rules "
            "WHERE language_id IN (SELECT id FROM languages WHERE code = 'es')"
        ),
        {"rules": json.dumps(rules)},
    )


def downgrade() -> None:
    op.drop_column("language_ingestion_profiles", "stub_morphology_rules")
