from logging.config import fileConfig

from sqlalchemy import engine_from_config
from sqlalchemy import pool

from alembic import context

import os
from dotenv import load_dotenv
from pgvector.sqlalchemy import Vector
from database import Base

# Alembic models
from models.language import Language
from models.canonical_rules import CanonicalRule
from models.entity_embeddings import EntityEmbedding
from models.expressions import Expression
from models.topics import Topic
from models.word_categories import WordCategory
from models.base_words import BaseWord
from models.grammar_rules import GrammarRule
from models.sentences import Sentence
from models.expression_translations import ExpressionTranslation
from models.expression_topics import ExpressionTopic
from models.sentence_translations import SentenceTranslation
from models.topic_translations import TopicTranslation
from models.base_word_topics import BaseWordTopic
from models.word_translations import WordTranslation
from models.grammar_rule_translations import GrammarRuleTranslation
from models.word_rule_assignments import WordRuleAssignment
from models.grammar_rule_rows import GrammarRuleRow
from models.grammar_rule_row_translations import GrammarRuleRowTranslation
from models.word_forms import WordForm
from models.word_form_translations import WordFormTranslation
from models.word_form_sentences import WordFormSentence
from models.language_pairs import LanguagePair
from models.chat_sessions import ChatSession
from models.chat_messages import ChatMessage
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

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config


load_dotenv()
config.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL_LOCAL"])

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# add your model's MetaData object here
# for 'autogenerate' support
# from myapp import mymodel
# target_metadata = mymodel.Base.metadata
target_metadata = Base.metadata

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
