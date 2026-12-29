import uuid
import json
from pathlib import Path
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.dialects.postgresql import UUID as PG_UUID

from tests.pg_trgm import greatest, similarity

from database import Base
from models.language import Language
from models.canonical_rules import CanonicalRule
from models.word_categories import WordCategory
from models.grammar_rules import GrammarRule
from models.base_words import BaseWord
from models.word_translations import WordTranslation
from models.word_rule_assignments import WordRuleAssignment
from models.grammar_rule_rows import GrammarRuleRow
from models.grammar_rule_row_translations import GrammarRuleRowTranslation
from models.word_forms import WordForm
from models.word_form_translations import WordFormTranslation
from models.sentences import Sentence
from models.sentence_translations import SentenceTranslation
from models.word_form_sentences import WordFormSentence
from models.language_pairs import LanguagePair
from models.video_scenarios import VideoScenario
from models.video_scenario_steps import VideoScenarioStep
from models.video_scenario_step_timings import VideoScenarioStepTiming
from models.video_scenario_assets import VideoScenarioAsset
from models.video_scenario_subtitle_tracks import VideoScenarioSubtitleTrack
from models.grammar_rule_video_scenario_steps import GrammarRuleVideoScenarioStep
from models.ai_settings import AiSettings
from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
from models.exercises import Exercise
from models.exercise_axes import ExerciseAxis
from models.exercise_table_cells import ExerciseTableCell
from models.exercise_table_cell_parts import ExerciseTableCellPart
from models.exercise_cell_part_options import ExerciseCellPartOption
from models.exercise_table_cell_sentences import ExerciseTableCellSentence
from models.exercise_table_cell_blanks import ExerciseTableCellBlank
from models.exercise_items import ExerciseItem
from models.exercise_item_options import ExerciseItemOption
from models.exercise_pairs import ExercisePair
from models.sentence_segments import SentenceSegment
from models.sentence_segment_translations import SentenceSegmentTranslation
from models.sentence_wrong_variants import SentenceWrongVariant
from models.waiting_list_entries import WaitingListEntry
from models.waiting_list_rate_limit_counters import WaitingListRateLimitCounter
from models.word_tasks import WordTask
from models.word_ingestion_decisions import WordIngestionDecision
from models.word_ingestion_sequence_steps import WordIngestionSequenceStep
from models.closed_class_inventories import ClosedClassInventory, ClosedClassInventoryItem
from models.language_ingestion_profiles import LanguageIngestionProfile

# Register a SQLite-compatible compilation for the PostgreSQL UUID type
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler

orig_visit_UUID = SQLiteTypeCompiler.visit_UUID

def _visit_UUID(self, type_, **kw):
    return "VARCHAR"

SQLiteTypeCompiler.visit_UUID = _visit_UUID


def _visit_JSONB(self, type_, **kw):
    return "JSON"


SQLiteTypeCompiler.visit_JSONB = _visit_JSONB


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:")

    # Enable foreign key support for SQLite
    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
        dbapi_connection.create_function("similarity", 2, similarity)
        dbapi_connection.create_function("greatest", -1, greatest)

    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()
    Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def language_es(db_session):
    lang = Language(code="es", name="Spanish")
    db_session.add(lang)
    db_session.commit()
    db_session.refresh(lang)
    profile_data = json.loads(
        (Path(__file__).resolve().parents[1] / "data" / "language-ingestion-profile-es.json")
        .read_text(encoding="utf-8")
    )
    db_session.add(LanguageIngestionProfile(language_id=lang.id, **profile_data))
    db_session.commit()
    return lang


@pytest.fixture()
def language_en(db_session):
    lang = Language(code="en", name="English")
    db_session.add(lang)
    db_session.commit()
    db_session.refresh(lang)
    return lang


@pytest.fixture()
def word_category(db_session):
    cat = WordCategory(name="Nouns", slug="noun")
    db_session.add(cat)
    db_session.commit()
    db_session.refresh(cat)
    return cat


@pytest.fixture()
def canonical_rule(db_session, language_es, language_en, word_category):
    canon = CanonicalRule(
        native_language_id=language_en.id,
        target_language_id=language_es.id,
        word_category_id=word_category.id,
        level="A1",
        name="Noun Gender",
        description="Masculine vs feminine",
        position=1,
        slug="noun-gender",
        is_active=True,
    )
    db_session.add(canon)
    db_session.commit()
    db_session.refresh(canon)
    return canon


@pytest.fixture()
def grammar_rule(db_session, language_es, word_category, canonical_rule):
    rule = GrammarRule(
        name="Noun Gender",
        description="Masculine vs feminine",
        language_id=language_es.id,
        word_category_id=word_category.id,
        canonical_rule_id=canonical_rule.id,
    )
    db_session.add(rule)
    db_session.commit()
    db_session.refresh(rule)
    return rule
