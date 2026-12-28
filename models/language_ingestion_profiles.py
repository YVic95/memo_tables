"""Per-target-language settings used by the word-ingestion pipeline."""

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, JSON, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID

from database import Base


def _json_column(**kwargs):
    return Column(JSON().with_variant(JSONB, "postgresql"), nullable=False, **kwargs)


class LanguageIngestionProfile(Base):
    __tablename__ = "language_ingestion_profiles"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    language_id = Column(
        UUID(as_uuid=True),
        ForeignKey("languages.id", name="fk_language_ingestion_profiles_language", ondelete="CASCADE"),
        nullable=False,
    )
    seed_inventories = _json_column()
    auxiliary_words = _json_column()
    person_aliases = _json_column()
    reflexive_pronoun_by_person = _json_column()
    reflexive_lemma_suffixes = _json_column()
    pattern_guidance = _json_column()
    word_subtypes = _json_column()
    light_categories = _json_column()
    stub_morphology_rules = _json_column(default=dict)
    lemma_form_note = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("language_id", name="uq_language_ingestion_profiles_language"),
    )
