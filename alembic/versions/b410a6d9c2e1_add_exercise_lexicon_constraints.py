"""add uniqueness and token constraints for exercise source data

Revision ID: b410a6d9c2e1
Revises: 5c2a8e7d4b19
Create Date: 2026-12-22
"""

from typing import Sequence, Union

from alembic import op


revision: str = "b410a6d9c2e1"
down_revision: Union[str, Sequence[str], None] = "5c2a8e7d4b19"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_base_words_language_text_category",
        "base_words",
        ["language_id", "text", "word_category_id"],
    )
    op.create_unique_constraint(
        "uq_word_rule_assignments_word_rule",
        "word_rule_assignments",
        ["base_word_id", "grammar_rule_id"],
    )
    op.create_unique_constraint(
        "uq_word_forms_assignment_row",
        "word_forms",
        ["word_rule_assignment_id", "grammar_rule_row_id"],
    )
    op.create_check_constraint(
        "ck_word_forms_single_token",
        "word_forms",
        "position(' ' in form) = 0",
    )

    op.create_index(
        "ix_word_translations_word_language",
        "word_translations",
        ["base_word_id", "language_id"],
    )
    op.create_index(
        "ix_word_form_translations_form_language",
        "word_form_translations",
        ["word_form_id", "language_id"],
    )
    op.create_index(
        "ix_sentence_translations_sentence_language",
        "sentence_translations",
        ["sentence_id", "language_id"],
    )
    op.create_index(
        "ix_word_form_sentences_word_form_id",
        "word_form_sentences",
        ["word_form_id"],
    )
    op.create_index(
        "ix_word_form_sentences_sentence_id",
        "word_form_sentences",
        ["sentence_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_word_form_sentences_sentence_id", table_name="word_form_sentences")
    op.drop_index("ix_word_form_sentences_word_form_id", table_name="word_form_sentences")
    op.drop_index(
        "ix_sentence_translations_sentence_language", table_name="sentence_translations"
    )
    op.drop_index(
        "ix_word_form_translations_form_language", table_name="word_form_translations"
    )
    op.drop_index("ix_word_translations_word_language", table_name="word_translations")
    op.drop_constraint("ck_word_forms_single_token", "word_forms", type_="check")
    op.drop_constraint("uq_word_forms_assignment_row", "word_forms", type_="unique")
    op.drop_constraint(
        "uq_word_rule_assignments_word_rule", "word_rule_assignments", type_="unique"
    )
    op.drop_constraint("uq_base_words_language_text_category", "base_words", type_="unique")
