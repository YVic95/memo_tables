"""Read-only queries for the database-backed exercise relationship explorer."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from sqlalchemy import bindparam, func, inspect, or_, select, text
from sqlalchemy.orm import Session

from models.base_words import BaseWord
from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
from models.grammar_rule_rows import GrammarRuleRow
from models.grammar_rule_video_scenario_steps import GrammarRuleVideoScenarioStep
from models.grammar_rules import GrammarRule
from models.sentences import Sentence
from models.video_scenario_steps import VideoScenarioStep
from models.video_scenarios import VideoScenario
from models.word_categories import WordCategory
from models.word_forms import WordForm
from models.word_tasks import WordTask
from models.word_rule_assignments import WordRuleAssignment
from models.word_translations import WordTranslation


EntityMode = Literal["words", "rules", "exercises"]
EXERCISE_STORAGE_TABLES = {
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
}


def _learner_storage_ready(db: Session) -> bool:
    inspector = inspect(db.get_bind())
    return all(inspector.has_table(table) for table in EXERCISE_STORAGE_TABLES)


def _pending_stub_word_ids(db: Session, word_ids: list[UUID]) -> set[UUID]:
    """Words among `word_ids` with a pending sentence_stub task (stub badge
    predicate, plan §7.3/§9). Empty when word_tasks does not exist yet."""
    if not word_ids or not inspect(db.get_bind()).has_table("word_tasks"):
        return set()
    return set(
        db.scalars(
            select(WordTask.base_word_id).where(
                WordTask.base_word_id.in_(word_ids),
                WordTask.trigger == "sentence_stub",
                WordTask.status == "pending",
            )
        ).all()
    )


def _pending_stub_count(db: Session) -> int:
    if not inspect(db.get_bind()).has_table("word_tasks"):
        return 0
    return int(
        db.scalar(
            select(func.count(WordTask.id)).where(
                WordTask.trigger == "sentence_stub",
                WordTask.status == "pending",
            )
        )
        or 0
    )


def _uuid_bind(db: Session, value):
    """Bind value for raw text() queries: SQLite GUID storage is undashed
    hex, Postgres UUID accepts the canonical dashed string (and psycopg
    adapts it). Accepts a UUID or a list of UUIDs (expanding binds)."""
    is_sqlite = db.get_bind().dialect.name == "sqlite"
    convert = (lambda v: v.hex) if is_sqlite else (lambda v: str(v))
    if isinstance(value, list):
        return [convert(v) for v in value]
    return convert(value)


def _blueprints(db: Session) -> list[dict[str, Any]]:
    rows = db.execute(
        select(GrammarRuleExerciseTemplate, GrammarRule, WordCategory)
        .join(GrammarRule, GrammarRule.id == GrammarRuleExerciseTemplate.grammar_rule_id)
        .join(WordCategory, WordCategory.id == GrammarRule.word_category_id)
        .order_by(GrammarRule.name, GrammarRuleExerciseTemplate.id)
    ).all()
    results: list[dict[str, Any]] = []
    for template_row, rule, category in rows:
        payload = template_row.template if isinstance(template_row.template, dict) else {}
        for index, blueprint in enumerate(payload.get("exercise_blueprints", [])):
            if not isinstance(blueprint, dict):
                continue
            kind = str(blueprint.get("kind", "unknown"))
            results.append(
                {
                    "id": f"{rule.id}:{index}",
                    "source": "guidance",
                    "ruleId": str(rule.id),
                    "ruleName": rule.name,
                    "category": category.slug,
                    "categoryName": category.name,
                    "kind": kind,
                    "title": blueprint.get("title") or _humanize_kind(kind),
                    "subtitle": f"Guidance blueprint · {rule.name}",
                    "priority": blueprint.get("priority"),
                    "wordTypes": blueprint.get("word_types", []),
                    "rationale": blueprint.get("rationale", ""),
                    "instructions": blueprint.get("blueprint", ""),
                    "templateVersion": template_row.version,
                    "index": index,
                }
            )
    return results


def _humanize_kind(kind: str) -> str:
    labels = {
        "table": "Table",
        "wordTransformation": "Word transformation",
        "sentenceTransformation": "Sentence transformation",
        "variantSelection": "Variant selection",
        "translationChoice": "Translation choice",
        "translationSpelling": "Translation spelling",
        "translationMatch": "Translation match",
        "sentenceGapChoice": "Sentence gap choice",
        "sentenceGapLetters": "Sentence gap letters",
        "correctError": "Correct the error",
    }
    return labels.get(kind, kind)


def _learner_exercise_count(db: Session) -> int:
    if not _learner_storage_ready(db):
        return 0
    return int(db.execute(text("SELECT count(*) FROM exercises")).scalar_one())


def _learner_exercises(
    db: Session, query: str = "", *, rule_id: UUID | None = None
) -> list[dict[str, Any]]:
    if not _learner_storage_ready(db):
        return []
    # ILIKE is Postgres-only; SQLite's LIKE is ASCII case-insensitive.
    like_op = "ILIKE" if db.get_bind().dialect.name == "postgresql" else "LIKE"
    conditions = [f"(:query = '' OR e.title {like_op} :pattern OR r.name {like_op} :pattern)"]
    params: dict[str, Any] = {"query": query, "pattern": f"%{query}%"}
    if rule_id is not None:
        conditions.append("e.grammar_rule_id = :rule_id")
        params["rule_id"] = _uuid_bind(db, rule_id)
    rows = db.execute(
        text(
            "SELECT e.id, e.grammar_rule_id, e.scenario_step_id, e.kind, e.title, "
            "e.position, e.status, e.source_template_version, r.name AS rule_name, "
            "s.step_key, s.title AS step_title, vs.name AS lesson_name "
            "FROM exercises e "
            "JOIN grammar_rules r ON r.id = e.grammar_rule_id "
            "JOIN video_scenario_steps s ON s.id = e.scenario_step_id "
            "JOIN video_scenarios vs ON vs.id = s.scenario_id "
            f"WHERE {' AND '.join(conditions)} "
            "ORDER BY vs.lesson_order, s.step_number, e.position, e.title"
        ),
        params,
    ).mappings().all()
    return [
        {
            "id": str(row["id"]),
            "source": "learner",
            "ruleId": str(row["grammar_rule_id"]),
            "ruleName": row["rule_name"],
            "kind": row["kind"],
            "title": row["title"],
            "subtitle": f"Learner exercise · {row['rule_name']} · {row['lesson_name']} / {row['step_title']}",
            "status": row["status"],
            "lessonName": row["lesson_name"],
            "stepKey": row["step_key"],
            "stepTitle": row["step_title"],
            "position": row["position"],
            "templateVersion": row["source_template_version"],
        }
        for row in rows
    ]


def explorer_catalog(
    db: Session,
    mode: EntityMode,
    *,
    query: str = "",
    word_type: str = "all",
    exercise_source: str = "all",
    offset: int = 0,
    limit: int = 50,
) -> dict[str, Any]:
    query = query.strip()
    pattern = f"%{query}%"
    word_count = int(db.scalar(select(func.count(BaseWord.id))) or 0)
    rule_count = int(db.scalar(select(func.count(GrammarRule.id))) or 0)
    guidance = _blueprints(db)
    learner_count = _learner_exercise_count(db)
    categories = [
        {"slug": row.slug, "name": row.name}
        for row in db.scalars(select(WordCategory).order_by(WordCategory.name)).all()
    ]

    if mode == "words":
        stmt = (
            select(BaseWord, WordCategory)
            .join(WordCategory, WordCategory.id == BaseWord.word_category_id)
            .where(or_(BaseWord.text.ilike(pattern), WordTranslation.translation.ilike(pattern)))
            .outerjoin(WordTranslation, WordTranslation.base_word_id == BaseWord.id)
            .distinct()
        )
        if word_type != "all":
            stmt = stmt.where(WordCategory.slug == word_type)
        total_stmt = select(func.count()).select_from(stmt.order_by(None).subquery())
        total = int(db.scalar(total_stmt) or 0)
        page = db.execute(
            stmt.order_by(BaseWord.text, BaseWord.id).offset(offset).limit(limit)
        ).all()
        ids = [row[0].id for row in page]
        translations: dict[UUID, list[str]] = {item_id: [] for item_id in ids}
        if ids:
            for item_id, translated in db.execute(
                select(WordTranslation.base_word_id, WordTranslation.translation)
                .where(WordTranslation.base_word_id.in_(ids))
                .order_by(WordTranslation.language_id, WordTranslation.translation)
            ):
                translations[item_id].append(translated)
        stub_ids = _pending_stub_word_ids(db, ids)
        items = [
            {
                "id": str(word.id),
                "type": "word",
                "source": "word",
                "title": word.text,
                "subtitle": category.name,
                "category": category.slug,
                "translations": translations[word.id],
                "isStub": word.id in stub_ids,
                "stubStatus": "pending" if word.id in stub_ids else None,
                "senseHint": word.sense_hint or "",
            }
            for word, category in page
        ]
        filtered_counts = {"all": total}
    elif mode == "rules":
        stmt = (
            select(GrammarRule, WordCategory)
            .join(WordCategory, WordCategory.id == GrammarRule.word_category_id)
            .where(or_(GrammarRule.name.ilike(pattern), GrammarRule.description.ilike(pattern)))
        )
        total = int(db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0)
        page = db.execute(
            stmt.order_by(GrammarRule.name, GrammarRule.id).offset(offset).limit(limit)
        ).all()
        items = []
        for rule, category in page:
            word_total = int(
                db.scalar(
                    select(func.count(WordRuleAssignment.id)).where(
                        WordRuleAssignment.grammar_rule_id == rule.id
                    )
                )
                or 0
            )
            items.append(
                {
                    "id": str(rule.id),
                    "type": "rule",
                    "source": "rule",
                    "title": rule.name,
                    "subtitle": category.name,
                    "category": category.slug,
                    "wordCount": word_total,
                }
            )
        filtered_counts = {"all": total}
    else:
        guidance_items = [
            item for item in guidance
            if not query or query.casefold() in " ".join((item["title"], item["subtitle"], item["kind"])).casefold()
        ]
        learner_items = _learner_exercises(db, query)
        filtered_counts = {"guidance": len(guidance_items), "learner": len(learner_items)}
        if exercise_source == "guidance":
            rows = guidance_items
        elif exercise_source == "learner":
            rows = learner_items
        else:
            rows = guidance_items + learner_items
        rows.sort(key=lambda item: (item["source"], item["subtitle"].casefold(), item["title"].casefold()))
        total = len(rows)
        items = rows[offset:offset + limit]

    return {
        "mode": mode,
        "items": items,
        "total": total,
        "offset": offset,
        "limit": limit,
        "counts": {
            "words": word_count,
            "rules": rule_count,
            "guidance": len(guidance),
            "learnerExercises": learner_count,
            "pendingStubs": _pending_stub_count(db),
        },
        "wordTypes": categories,
        "exerciseStorageReady": _learner_storage_ready(db),
        "filteredCounts": filtered_counts,
    }


def _rule_exercises(db: Session, rule_id: UUID) -> dict[str, Any]:
    guidance = [item for item in _blueprints(db) if item["ruleId"] == str(rule_id)]
    learners = _learner_exercises(db, rule_id=rule_id)
    return {"guidanceBlueprints": guidance, "learnerExercises": learners}


def _word_linked_exercises(db: Session, word_id: UUID, rule_ids: list[UUID]) -> list[dict[str, Any]]:
    if not rule_ids or not _learner_storage_ready(db):
        return []
    query = text(
        "WITH word_forms_for_word AS ("
        " SELECT wf.id FROM word_forms wf JOIN word_rule_assignments a "
        " ON a.id = wf.word_rule_assignment_id WHERE a.base_word_id = :word_id"
        "), exercise_refs AS ("
        " SELECT exercise_id FROM exercise_axes WHERE base_word_id = :word_id"
        " UNION SELECT exercise_id FROM exercise_table_cells WHERE base_word_id = :word_id"
        " UNION SELECT exercise_id FROM exercise_table_cells WHERE word_form_id IN (SELECT id FROM word_forms_for_word)"
        " UNION SELECT c.exercise_id FROM exercise_table_cell_parts p JOIN exercise_table_cells c ON c.id = p.cell_id WHERE p.base_word_id = :word_id"
        " UNION SELECT c.exercise_id FROM exercise_table_cell_parts p JOIN exercise_table_cells c ON c.id = p.cell_id WHERE p.word_form_id IN (SELECT id FROM word_forms_for_word)"
        " UNION SELECT exercise_id FROM exercise_pairs WHERE base_word_id = :word_id"
        " UNION SELECT exercise_id FROM exercise_pairs WHERE word_form_id IN (SELECT id FROM word_forms_for_word)"
        " UNION SELECT i.exercise_id FROM exercise_items i WHERE i.prompt_base_word_id = :word_id"
        " UNION SELECT i.exercise_id FROM exercise_items i WHERE i.prompt_word_form_id IN (SELECT id FROM word_forms_for_word)"
        " UNION SELECT i.exercise_id FROM exercise_items i JOIN exercise_item_options o ON o.item_id = i.id WHERE o.base_word_id = :word_id"
        " UNION SELECT i.exercise_id FROM exercise_items i JOIN exercise_item_options o ON o.item_id = i.id WHERE o.word_form_id IN (SELECT id FROM word_forms_for_word)"
        " UNION SELECT i.exercise_id FROM exercise_items i JOIN sentence_segments ss ON ss.sentence_id = i.prompt_sentence_id WHERE ss.base_word_id = :word_id OR ss.word_form_id IN (SELECT id FROM word_forms_for_word)"
        " UNION SELECT i.exercise_id FROM exercise_items i JOIN sentence_segments ss ON ss.sentence_id = i.correct_sentence_id WHERE ss.base_word_id = :word_id OR ss.word_form_id IN (SELECT id FROM word_forms_for_word)"
        " UNION SELECT i.exercise_id FROM exercise_items i JOIN sentence_wrong_variants wv ON wv.id = i.wrong_variant_id JOIN sentence_segments ss ON ss.sentence_id = wv.sentence_id WHERE ss.base_word_id = :word_id OR ss.word_form_id IN (SELECT id FROM word_forms_for_word)"
        " UNION SELECT c.exercise_id FROM exercise_table_cell_sentences cs JOIN exercise_table_cells c ON c.id = cs.cell_id JOIN sentence_segments ss ON ss.sentence_id = cs.sentence_id WHERE ss.base_word_id = :word_id OR ss.word_form_id IN (SELECT id FROM word_forms_for_word)"
        " UNION SELECT c.exercise_id FROM exercise_table_cell_blanks b JOIN exercise_table_cells c ON c.id = b.cell_id JOIN sentence_segments ss ON ss.id = b.sentence_segment_id WHERE ss.base_word_id = :word_id OR ss.word_form_id IN (SELECT id FROM word_forms_for_word)"
        ") SELECT DISTINCT e.id, e.kind, e.title, e.status, e.position, r.name AS rule_name "
        "FROM exercises e JOIN grammar_rules r ON r.id = e.grammar_rule_id "
        "JOIN exercise_refs refs ON refs.exercise_id = e.id "
        "WHERE e.grammar_rule_id IN :rule_ids ORDER BY r.name, e.position, e.title"
    ).bindparams(bindparam("rule_ids", expanding=True))
    rows = db.execute(
        query,
        {"word_id": _uuid_bind(db, word_id), "rule_ids": _uuid_bind(db, list(rule_ids))},
    ).mappings()
    return [
        {
            "id": str(row["id"]), "type": "exercise", "source": "learner",
            "title": row["title"], "kind": row["kind"], "status": row["status"],
            "subtitle": f"{row['rule_name']} · {row['status']}",
        }
        for row in rows
    ]


def explorer_detail(db: Session, entity_type: str, entity_id: str) -> dict[str, Any] | None:
    try:
        parsed_id = UUID(entity_id)
    except ValueError:
        parsed_id = None

    if entity_type == "word" and parsed_id:
        result = db.execute(
            select(BaseWord, WordCategory)
            .join(WordCategory, WordCategory.id == BaseWord.word_category_id)
            .where(BaseWord.id == parsed_id)
        ).first()
        if not result:
            return None
        word, category = result
        translations = db.scalars(
            select(WordTranslation.translation)
            .where(WordTranslation.base_word_id == word.id)
            .order_by(WordTranslation.language_id, WordTranslation.translation)
        ).all()
        assignment_rows = db.execute(
            select(WordRuleAssignment, GrammarRule, WordCategory)
            .join(GrammarRule, GrammarRule.id == WordRuleAssignment.grammar_rule_id)
            .join(WordCategory, WordCategory.id == GrammarRule.word_category_id)
            .where(WordRuleAssignment.base_word_id == word.id)
            .order_by(GrammarRule.name)
        ).all()
        rules = []
        rule_ids = []
        forms = []
        for assignment, rule, rule_category in assignment_rows:
            rule_ids.append(rule.id)
            rules.append({"id": str(rule.id), "title": rule.name, "category": rule_category.name})
            for form, row in db.execute(
                select(WordForm, GrammarRuleRow)
                .join(GrammarRuleRow, GrammarRuleRow.id == WordForm.grammar_rule_row_id)
                .where(WordForm.word_rule_assignment_id == assignment.id)
                .order_by(GrammarRuleRow.table_no, GrammarRuleRow.position)
            ).all():
                forms.append({"ruleId": str(rule.id), "row": row.label, "value": form.form})
        segments = []
        if inspect(db.get_bind()).has_table("sentence_segments"):
            # Sentences containing this word, then ALL their segments: filtering
            # segment rows to this word alone made every occurrence render as a
            # lone token (the full sentence template was dropped by the WHERE).
            matched_ids = db.execute(
                text(
                    "SELECT DISTINCT ss.sentence_id FROM sentence_segments ss "
                    "WHERE ss.base_word_id = :word_id OR ss.word_form_id IN ("
                    "SELECT wf.id FROM word_forms wf JOIN word_rule_assignments a "
                    "ON a.id = wf.word_rule_assignment_id WHERE a.base_word_id = :word_id) "
                    "ORDER BY ss.sentence_id LIMIT 100"
                ), {"word_id": _uuid_bind(db, word.id)}
            ).scalars().all()
            segment_rows = []
            if matched_ids:
                matched_ids = [v if isinstance(v, UUID) else UUID(str(v)) for v in matched_ids]
                segment_rows = db.execute(
                    text(
                        "SELECT ss.id, ss.text, ss.position, ss.base_word_id, bw.text AS base_word, "
                        "ss.word_form_id, s.id AS sentence_id, s.template, r.id AS rule_id, "
                        "r.name AS rule_name "
                        "FROM sentence_segments ss JOIN sentences s ON s.id = ss.sentence_id "
                        "JOIN base_words bw ON bw.id = ss.base_word_id "
                        "JOIN grammar_rules r ON r.id = s.grammar_rule_id "
                        "WHERE ss.sentence_id IN :sentence_ids "
                        "ORDER BY s.id, ss.position"
                    ).bindparams(bindparam("sentence_ids", expanding=True)),
                    {"sentence_ids": _uuid_bind(db, list(matched_ids))},
                ).mappings().all()
            occurrences: dict[str, dict[str, Any]] = {}
            for segment in segment_rows:
                sentence_id = str(segment["sentence_id"])
                occurrence = occurrences.setdefault(
                    sentence_id,
                    {
                        "id": sentence_id,
                        "template": segment["template"],
                        "ruleId": str(segment["rule_id"]),
                        "ruleName": segment["rule_name"],
                        "segments": [],
                    },
                )
                occurrence["segments"].append(
                    {
                        "id": str(segment["id"]),
                        "text": segment["text"],
                        "baseWordId": str(segment["base_word_id"]),
                        "baseWord": segment["base_word"],
                        "wordFormId": str(segment["word_form_id"]) if segment["word_form_id"] else None,
                    }
                )
            segments = list(occurrences.values())
        exercise_links = _word_linked_exercises(db, word.id, rule_ids)
        # Full content of every linked learner exercise, in the same
        # order, so the word page can render them all inline (scroll)
        # instead of forcing one click per exercise. The per-exercise
        # detail view remains available via the pills.
        exercise_details = []
        for link in exercise_links:
            detail = explorer_detail(db, "exercise", link["id"])
            if detail is not None:
                # The referenced-words list is redundant on the word page
                # (this word is the context); drop it to keep the payload
                # lean.
                detail.pop("words", None)
                exercise_details.append(detail)
        guidance = [
            blueprint
            for rule_id in rule_ids
            for blueprint in _rule_exercises(db, rule_id)["guidanceBlueprints"]
        ]
        is_stub = word.id in _pending_stub_word_ids(db, [word.id])
        return {
            "type": "word", "id": str(word.id), "title": word.text,
            "subtitle": category.name, "category": category.slug,
            "translations": translations, "rules": rules, "forms": forms,
            "guidanceBlueprints": guidance,
            "sentenceSegments": segments, "learnerExercises": exercise_links,
            "learnerExerciseDetails": exercise_details,
            "isStub": is_stub,
            "stubStatus": "pending" if is_stub else None,
            "senseHint": word.sense_hint or "",
        }

    if entity_type == "rule" and parsed_id:
        result = db.execute(
            select(GrammarRule, WordCategory)
            .join(WordCategory, WordCategory.id == GrammarRule.word_category_id)
            .where(GrammarRule.id == parsed_id)
        ).first()
        if not result:
            return None
        rule, category = result
        words = [
            {"id": str(word.id), "title": word.text}
            for word in db.scalars(
                select(BaseWord)
                .join(WordRuleAssignment, WordRuleAssignment.base_word_id == BaseWord.id)
                .where(WordRuleAssignment.grammar_rule_id == rule.id)
                .order_by(BaseWord.text)
            ).all()
        ]
        rows = [
            {"id": str(row.id), "title": row.label, "table": row.table_no, "position": row.position}
            for row in db.scalars(
                select(GrammarRuleRow)
                .where(GrammarRuleRow.grammar_rule_id == rule.id)
                .order_by(GrammarRuleRow.table_no, GrammarRuleRow.position)
            ).all()
        ]
        sentences = [
            {"id": str(sentence.id), "title": sentence.template}
            for sentence in db.scalars(
                select(Sentence).where(Sentence.grammar_rule_id == rule.id).order_by(Sentence.row_position)
            ).all()
        ]
        links = db.execute(
            select(VideoScenarioStep, VideoScenario)
            .join(GrammarRuleVideoScenarioStep, GrammarRuleVideoScenarioStep.step_id == VideoScenarioStep.id)
            .join(VideoScenario, VideoScenario.id == VideoScenarioStep.scenario_id)
            .where(GrammarRuleVideoScenarioStep.grammar_rule_id == rule.id)
            .order_by(VideoScenario.lesson_order, VideoScenarioStep.step_number)
        ).all()
        return {
            "type": "rule", "id": str(rule.id), "title": rule.name,
            "subtitle": category.name, "category": category.slug,
            "description": rule.description, "words": words, "rows": rows,
            "sentences": sentences,
            "lessonSteps": [
                {"id": str(step.id), "title": step.title, "key": step.step_key, "lesson": lesson.name}
                for step, lesson in links
            ],
            **_rule_exercises(db, rule.id),
        }

    if entity_type == "guidance":
        try:
            rule_text, index_text = entity_id.rsplit(":", 1)
            rule_id, index = UUID(rule_text), int(index_text)
        except (ValueError, AttributeError):
            return None
        template_row = db.scalar(
            select(GrammarRuleExerciseTemplate).where(
                GrammarRuleExerciseTemplate.grammar_rule_id == rule_id
            )
        )
        rule = db.get(GrammarRule, rule_id)
        if not template_row or not rule:
            return None
        payload = template_row.template if isinstance(template_row.template, dict) else {}
        blueprints = payload.get("exercise_blueprints", [])
        if not 0 <= index < len(blueprints):
            return None
        blueprint = blueprints[index]
        category = db.get(WordCategory, rule.word_category_id)
        return {
            "type": "guidance", "id": entity_id,
            "title": blueprint.get("title") or _humanize_kind(blueprint.get("kind", "unknown")),
            "subtitle": f"Guidance blueprint · {rule.name}", "kind": blueprint.get("kind"),
            "priority": blueprint.get("priority"), "wordTypes": blueprint.get("word_types", []),
            "rationale": blueprint.get("rationale", ""),
            "instructions": blueprint.get("blueprint", ""),
            "generationInstructions": blueprint.get("generation_instructions", ""),
            "example": blueprint.get("example"), "ruleId": str(rule.id), "ruleName": rule.name,
            "category": category.name if category else "",
            "templateVersion": template_row.version,
            **_rule_exercises(db, rule.id),
        }

    if entity_type == "exercise" and parsed_id and _learner_storage_ready(db):
        row = db.execute(
            text(
                "SELECT e.*, r.name AS rule_name, s.title AS step_title, s.step_key, "
                "vs.name AS lesson_name FROM exercises e "
                "JOIN grammar_rules r ON r.id = e.grammar_rule_id "
                "JOIN video_scenario_steps s ON s.id = e.scenario_step_id "
                "JOIN video_scenarios vs ON vs.id = s.scenario_id WHERE e.id = :id"
            ), {"id": _uuid_bind(db, parsed_id)}
        ).mappings().first()
        if not row:
            return None
        words = db.execute(
            text(
                "WITH referenced_words AS ("
                " SELECT base_word_id FROM exercise_axes WHERE exercise_id = :id AND base_word_id IS NOT NULL"
                " UNION SELECT base_word_id FROM exercise_table_cells WHERE exercise_id = :id AND base_word_id IS NOT NULL"
                " UNION SELECT p.base_word_id FROM exercise_table_cell_parts p JOIN exercise_table_cells c ON c.id=p.cell_id WHERE c.exercise_id=:id AND p.base_word_id IS NOT NULL"
                " UNION SELECT base_word_id FROM exercise_pairs WHERE exercise_id=:id"
                " UNION SELECT prompt_base_word_id FROM exercise_items WHERE exercise_id=:id AND prompt_base_word_id IS NOT NULL"
                " UNION SELECT o.base_word_id FROM exercise_item_options o JOIN exercise_items i ON i.id=o.item_id WHERE i.exercise_id=:id AND o.base_word_id IS NOT NULL"
                " UNION SELECT a.base_word_id FROM exercise_table_cells c JOIN word_forms wf ON wf.id=c.word_form_id JOIN word_rule_assignments a ON a.id=wf.word_rule_assignment_id WHERE c.exercise_id=:id"
                " UNION SELECT a.base_word_id FROM exercise_table_cell_parts p JOIN exercise_table_cells c ON c.id=p.cell_id JOIN word_forms wf ON wf.id=p.word_form_id JOIN word_rule_assignments a ON a.id=wf.word_rule_assignment_id WHERE c.exercise_id=:id"
                " UNION SELECT a.base_word_id FROM exercise_pairs p JOIN word_forms wf ON wf.id=p.word_form_id JOIN word_rule_assignments a ON a.id=wf.word_rule_assignment_id WHERE p.exercise_id=:id"
                " UNION SELECT a.base_word_id FROM exercise_items i JOIN word_forms wf ON wf.id=i.prompt_word_form_id JOIN word_rule_assignments a ON a.id=wf.word_rule_assignment_id WHERE i.exercise_id=:id"
                " UNION SELECT a.base_word_id FROM exercise_items i JOIN exercise_item_options o ON o.item_id=i.id JOIN word_forms wf ON wf.id=o.word_form_id JOIN word_rule_assignments a ON a.id=wf.word_rule_assignment_id WHERE i.exercise_id=:id"
                " UNION SELECT ss.base_word_id FROM exercise_items i JOIN sentence_segments ss ON ss.sentence_id=i.prompt_sentence_id WHERE i.exercise_id=:id"
                " UNION SELECT ss.base_word_id FROM exercise_items i JOIN sentence_segments ss ON ss.sentence_id=i.correct_sentence_id WHERE i.exercise_id=:id"
                " UNION SELECT ss.base_word_id FROM exercise_items i JOIN sentence_wrong_variants wv ON wv.id=i.wrong_variant_id JOIN sentence_segments ss ON ss.sentence_id=wv.sentence_id WHERE i.exercise_id=:id"
                " UNION SELECT ss.base_word_id FROM exercise_table_cell_sentences cs JOIN exercise_table_cells c ON c.id=cs.cell_id JOIN sentence_segments ss ON ss.sentence_id=cs.sentence_id WHERE c.exercise_id=:id"
                ") SELECT bw.id, bw.text FROM referenced_words rw JOIN base_words bw ON bw.id=rw.base_word_id ORDER BY bw.text"
            ), {"id": _uuid_bind(db, parsed_id)}
        ).mappings().all()
        cells = [dict(item) for item in db.execute(
            text(
                "SELECT COALESCE(c.id, wf.id) AS id, COALESCE(c.value, wf.form) AS value, c.translation, "
                "COALESCE(ra.label, rb.text, rax.label) AS row_label, "
                "COALESCE(ca.label, cb.text, cax.label) AS column_label "
                "FROM exercise_axes rax "
                "JOIN exercise_axes cax ON cax.exercise_id=rax.exercise_id "
                " AND rax.side='row' AND cax.side='column' "
                "JOIN exercises e ON e.id=rax.exercise_id "
                "LEFT JOIN grammar_rule_rows ra ON ra.id=rax.grammar_rule_row_id "
                "LEFT JOIN grammar_rule_rows ca ON ca.id=cax.grammar_rule_row_id "
                "LEFT JOIN base_words rb ON rb.id=rax.base_word_id "
                "LEFT JOIN base_words cb ON cb.id=cax.base_word_id "
                "LEFT JOIN word_rule_assignments a ON a.base_word_id=COALESCE(rax.base_word_id, cax.base_word_id) "
                " AND a.grammar_rule_id=e.grammar_rule_id "
                "LEFT JOIN word_forms wf ON wf.word_rule_assignment_id=a.id "
                " AND wf.grammar_rule_row_id=COALESCE(rax.grammar_rule_row_id, cax.grammar_rule_row_id) "
                "LEFT JOIN exercise_table_cells c ON c.exercise_id=e.id "
                " AND c.row_axis_id=rax.id AND c.column_axis_id=cax.id "
                "WHERE e.id=:id AND (c.id IS NOT NULL OR wf.id IS NOT NULL) "
                "ORDER BY rax.position, cax.position"
            ), {"id": _uuid_bind(db, parsed_id)}
        ).mappings().all()]
        cell_parts = db.execute(
            text(
                "SELECT p.id, p.cell_id, p.part_index, p.role, p.mode, p.value, "
                "COALESCE(wf.form, bw.text) AS source_word "
                "FROM exercise_table_cell_parts p JOIN exercise_table_cells c ON c.id=p.cell_id "
                "LEFT JOIN word_forms wf ON wf.id=p.word_form_id "
                "LEFT JOIN base_words bw ON bw.id=p.base_word_id "
                "WHERE c.exercise_id=:id ORDER BY c.id, p.part_index"
            ), {"id": _uuid_bind(db, parsed_id)}
        ).mappings().all()
        part_options = db.execute(
            text(
                "SELECT o.cell_part_id, o.text FROM exercise_cell_part_options o "
                "JOIN exercise_table_cell_parts p ON p.id=o.cell_part_id "
                "JOIN exercise_table_cells c ON c.id=p.cell_id "
                "WHERE c.exercise_id=:id ORDER BY p.part_index, o.position"
            ), {"id": _uuid_bind(db, parsed_id)}
        ).mappings().all()
        options_by_part: dict[str, list[str]] = {}
        for option in part_options:
            options_by_part.setdefault(str(option["cell_part_id"]), []).append(option["text"])
        parts_by_cell: dict[str, list[dict[str, Any]]] = {}
        for part in cell_parts:
            part_data = dict(part)
            part_data["options"] = options_by_part.get(str(part["id"]), [])
            parts_by_cell.setdefault(str(part["cell_id"]), []).append(part_data)
        cell_sentences = db.execute(
            text(
                "SELECT cs.cell_id, s.template FROM exercise_table_cell_sentences cs "
                "JOIN exercise_table_cells c ON c.id=cs.cell_id "
                "JOIN sentences s ON s.id=cs.sentence_id WHERE c.exercise_id=:id"
            ), {"id": _uuid_bind(db, parsed_id)}
        ).mappings().all()
        sentence_by_cell = {str(item["cell_id"]): item["template"] for item in cell_sentences}
        for cell in cells:
            cell["parts"] = parts_by_cell.get(str(cell["id"]), [])
            cell["sentence"] = sentence_by_cell.get(str(cell["id"]))
        items = [dict(item) for item in db.execute(
            text(
                "SELECT i.id, i.position, i.prompt_kind, i.response_kind, i.prompt_text, "
                "i.answer_text, i.correct_option_key, i.target_segment_id, "
                "COALESCE(s.template, cs.template) AS sentence, "
                "ts.text AS target_text, wv.wrong_sentence_text "
                "FROM exercise_items i LEFT JOIN sentences s ON s.id=i.prompt_sentence_id "
                "LEFT JOIN sentences cs ON cs.id=i.correct_sentence_id "
                "LEFT JOIN sentence_segments ts ON ts.id=i.target_segment_id "
                "LEFT JOIN sentence_wrong_variants wv ON wv.id=i.wrong_variant_id "
                "WHERE i.exercise_id=:id ORDER BY i.position"
            ), {"id": _uuid_bind(db, parsed_id)}
        ).mappings().all()]
        item_options = db.execute(
            text(
                "SELECT o.item_id, o.option_key, o.text, o.translation "
                ", COALESCE(wv.wrong_sentence_text, s.template, o.text) AS display_text "
                "FROM exercise_item_options o JOIN exercise_items i ON i.id=o.item_id "
                "LEFT JOIN sentence_wrong_variants wv ON wv.id=o.wrong_variant_id "
                "LEFT JOIN sentences s ON s.id=o.sentence_id "
                "WHERE i.exercise_id=:id ORDER BY i.position, o.position"
            ), {"id": _uuid_bind(db, parsed_id)}
        ).mappings().all()
        options_by_item: dict[str, list[dict[str, Any]]] = {}
        for option in item_options:
            options_by_item.setdefault(str(option["item_id"]), []).append(
                {"key": option["option_key"], "text": option["display_text"], "translation": option["translation"]}
            )
        for item in items:
            item["options"] = options_by_item.get(str(item["id"]), [])
        pairs = db.execute(
            text(
                "SELECT position, word_snapshot, translation_snapshot FROM exercise_pairs "
                "WHERE exercise_id=:id ORDER BY position"
            ), {"id": _uuid_bind(db, parsed_id)}
        ).mappings().all()
        return {
            "type": "exercise", "id": str(row["id"]), "title": row["title"],
            "subtitle": f"Learner exercise · {row['kind']}", "kind": row["kind"],
            "status": row["status"], "position": row["position"],
            "ruleId": str(row["grammar_rule_id"]), "ruleName": row["rule_name"],
            "lessonName": row["lesson_name"], "stepKey": row["step_key"],
            "stepTitle": row["step_title"],
            # JS linkList renders item.title; include it alongside text.
            "words": [
                {
                    "id": str(item["id"] if isinstance(item["id"], UUID) else UUID(str(item["id"]))),
                    "text": item["text"], "title": item["text"],
                }
                for item in words
            ],
            "cells": [dict(item) for item in cells],
            "items": [dict(item) for item in items], "pairs": [dict(item) for item in pairs],
        }

    return None
