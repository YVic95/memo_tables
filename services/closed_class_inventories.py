"""Closed-class inventory collection + light pipeline (plan §4.2, §12 Q10).

Collection is deterministic (no LLM) and category-scoped — admin approves:
sources are (a) tokens from blueprint examples of the category's rules,
(b) frequent lesson-markdown tokens that are in the category's curated
seed inventory for the language (SEED_INVENTORIES) or already found via
(a)/(c) — lesson text is never dumped wholesale into a category,
(c) existing lexicon rows of the category. Provenance is stored per item.
Re-collecting deletes candidate items no longer found by any source
(approved/rejected/imported items are untouched).

Blueprint tokens are harvested ONLY from form-bearing fields — cell/slot
``value`` and ``baseWord(s)`` — never from metadata (kind/mode/role/id/
label/translation), which previously leaked junk like "table", "form",
"you", "r", "c" into inventories. When the language has a seed inventory
for the category, blueprint *values* (surface forms) must be in it;
*baseWord* fields (declared lexemes) always pass. Surface-form ``value``
tokens outside the seed (e.g. ``ciento``, a form of ``cien``) are forms,
not new lexemes, and are excluded.

Seed inventories list one filing per word (disjoint across categories).
They mix surface entries (articles, clitics, demonstrative forms) with
lexemes where that is how the category is inventoried; inflecting
lexemes (ordinals here) list the masculine singular entry only, other
forms belong in WordForms once paradigm rows exist. Adverbs are NOT
light-class: common adverbs (también, solo, apenas, ...) were removed
from ``particle`` and belong to the full pipeline instead; ``particle``
keeps the discourse/focus items (pues, ya).

The light pipeline per approved word: get-or-create BaseWord, translation
if missing (generative, injectable), covering-rule assignment (single
candidate rule deterministically; decision model only when several),
forms at existing rows (generative, injectable). Any gap leaves a
word_tasks entry (trigger=inventory); the word is never silently complete.
"""

import re
import time
import uuid
from collections import Counter
from typing import Callable

from sqlalchemy.orm import Session

from crud.closed_class_inventories import (
    get_or_create_inventory,
    list_items,
    record_item_import,
    upsert_item,
)
from crud.table_data import (
    get_or_create_base_word,
    get_or_create_grammar_rule_row,
    get_or_create_word_form,
    get_or_create_word_rule_assignment,
    get_or_create_word_translation,
)
from crud.word_tasks import get_or_create_task
from graphs.category_table_config import is_light_class_slug
from models.base_words import BaseWord
from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
from models.grammar_rule_rows import GrammarRuleRow
from models.grammar_rules import GrammarRule
from models.language import Language
from models.language_pairs import LanguagePair
from models.video_scenarios import VideoScenario
from models.word_categories import WordCategory
from models.word_forms import WordForm
from models.word_rule_assignments import WordRuleAssignment
from models.word_translations import WordTranslation
from services.lesson_rule_mapping import _read_markdown

_TOKEN_RE = re.compile(r"[^\W\d_]+", re.UNICODE)
LESSON_TOKEN_MIN_COUNT = 3

# Curated seed inventories per language code + light category (plan §4.2
# "known inventory lists"). These gate the lesson-markdown source: a lesson
# token becomes a candidate for a category only if it is in that category's
# seed set. Admin approval remains the final word; seeds only need to be
# the standard closed-class membership for the language. Languages without
# seeds get blueprint/existing sources only.
SEED_INVENTORIES: dict[str, dict[str, tuple[str, ...]]] = {
    "es": {
        # Spanish articles: definite (incl. neuter lo) + indefinite. The
        # indefinite set doubles as forms of numeral uno — filed here once.
        "article": ("el", "la", "los", "las", "un", "una", "unos", "unas", "lo"),
        "preposition": (
            "a", "ante", "bajo", "cabe", "con", "contra", "de", "desde",
            "durante", "en", "entre", "excepto", "hacia", "hasta", "mediante",
            "menos", "para", "por", "salvo", "según", "sin", "sobre", "tras",
            "vía",
        ),
        "pronoun": (
            # Personal (subject + stressed oblique)
            "yo", "tú", "él", "ella", "ello", "nosotros", "nosotras",
            "vosotros", "vosotras", "ellos", "ellas", "usted", "ustedes",
            "mí", "ti", "sí", "conmigo", "contigo", "consigo",
            # Clitics (lo/la/los/las double as articles — filed there, once)
            "me", "te", "se", "nos", "os", "le", "les",
            # Demonstratives (determiners before a noun — filed pronoun, once)
            "este", "ese", "aquel", "esta", "esa", "aquella", "esto", "eso",
            "aquello", "estos", "esos", "aquellos", "estas", "esas",
            "aquellas",
            # Relative (unaccented) + interrogative/exclamative (accented)
            "quien", "quienes", "cual", "cuales", "cuyo", "cuya", "cuyos",
            "cuyas", "qué", "quién", "quiénes", "cuál", "cuáles", "cuánto",
            "cuánta", "cuántos", "cuántas", "cuándo", "dónde", "cómo",
            # Indefinite (algunos/algunas filed as determiners, once)
            "algo", "alguien", "nadie", "nada", "alguno", "ninguno",
            # Possessive pronouns (complete paradigms)
            "mío", "mía", "míos", "mías", "tuyo", "tuya", "tuyos", "tuyas",
            "suyo", "suya", "suyos", "suyas",
        ),
        "determiner": (
            "mi", "tu", "su", "nuestro", "nuestra", "vuestro", "vuestra",
            "mis", "tus", "sus", "nuestros", "nuestras", "vuestros",
            "vuestras", "ningún", "ninguna", "algún", "alguna", "algunos",
            "algunas", "todo", "toda", "todos", "todas", "otro", "otra",
            "otros", "otras", "mismo", "misma", "mismos", "mismas", "cada",
            "cierto", "cierta", "ciertos", "ciertas", "tal", "tales",
            "sendos", "sendas", "ambos", "ambas", "cualquier", "cualquiera",
            "cualesquiera",
        ),
        # Removed: antes/después/así (adverbs), sea (verb form of ser).
        "conjunction": (
            "y", "e", "o", "u", "pero", "mas", "aunque", "porque",
            "como", "cuando", "donde", "si", "mientras", "sino", "ni",
            "que", "luego", "conque",
        ),
        # Lexicalized interjections (incl. imperative conversions like
        # mira/oye/vamos, dictionary interjections); silencio is a noun.
        "interjection": (
            "hola", "gracias", "perdón", "vaya", "vale", "claro", "anda",
            "mira", "oye", "ay", "eh", "oh", "uf", "vamos", "bravo",
            "socorro", "bueno",
        ),
        "numeral": (
            "cero", "uno", "dos", "tres", "cuatro", "cinco", "seis",
            "siete", "ocho", "nueve", "diez", "once", "doce", "trece",
            "catorce", "quince", "dieciséis", "diecisiete", "dieciocho",
            "diecinueve", "veinte", "veintiuno", "veintidós", "veintitrés",
            "veinticuatro", "veinticinco", "veintiséis", "veintisiete",
            "veintiocho", "veintinueve", "treinta", "cuarenta", "cincuenta",
            "sesenta", "setenta", "ochenta", "noventa", "cien",
            "doscientos", "doscientas", "trescientos", "trescientas",
            "cuatrocientos", "cuatrocientas", "quinientos", "quinientas",
            "seiscientos", "seiscientas", "setecientos", "setecientas",
            "ochocientos", "ochocientas", "novecientos", "novecientas",
            "mil", "millón",
            # Ordinals, masculine singular entry (fem./pl. are WordForms)
            "primero", "segundo", "tercero", "cuarto", "quinto", "sexto",
            "séptimo", "octavo", "noveno", "décimo",
        ),
        # Exhaustive Spanish contractions (plan §11.3B). ciento/millones
        # are forms of cien/millón, not separate entries.
        "composite": ("del", "al"),
        # No proper_noun seed: names are an open set, stub-class only
        # (graphs/category_table_config.py) — never an inventory.
        # Discourse/focus particles only; plain adverbs (también, tampoco,
        # solo, solamente, apenas, incluso, bien, aún — and todavía, whose
        # lesson uses are purely temporal "still/yet") belong to the full
        # (adverb) pipeline, not this light inventory. pues is dual in
        # Spanish grammar (ilative conjunction / discourse particle);
        # filed particle for its modern discourse use.
        "particle": ("pues", "ya"),
    },
}
LIGHT_CATEGORY_SLUGS = (
    "article",
    "preposition",
    "pronoun",
    "determiner",
    "conjunction",
    "interjection",
    "numeral",
    "composite",
    "particle",
)


def _tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall((text or "").casefold())


def _category_or_raise(db: Session, slug: str) -> WordCategory:
    if not is_light_class_slug(slug):
        raise ValueError(f"Not a light/closed-class category: {slug!r}")
    category = db.query(WordCategory).filter_by(slug=slug).one_or_none()
    if category is None:
        raise LookupError(f"Word category not seeded: {slug!r}")
    return category


def _rules_for_category(db: Session, category_id: uuid.UUID, language_id: uuid.UUID) -> list[GrammarRule]:
    return (
        db.query(GrammarRule)
        .filter(
            GrammarRule.language_id == language_id,
            (GrammarRule.word_category_id == category_id)
            | (GrammarRule.secondary_word_category_id == category_id),
        )
        .order_by(GrammarRule.name, GrammarRule.id)
        .all()
    )


_BASEWORD_KEYS = ("baseWord", "baseWords")


def _blueprint_tokens(db: Session, rule_id: uuid.UUID) -> tuple[Counter, Counter]:
    """(baseWord tokens, value tokens) from a rule's table-kind blueprints.

    Only form-bearing fields are harvested: ``baseWord``/``baseWords``
    (declared lexemes) and ``value`` (cell/slot/part surface forms, bare
    strings in legacy nested lists). Metadata strings — kind, mode, role,
    id, label, translation — are never read; harvesting them previously
    produced junk candidates ("table", "wordtransformation", "you", "r").
    Tokens keep their original case; the caller casefolds them.
    """
    base_counts: Counter = Counter()
    value_counts: Counter = Counter()
    template_row = (
        db.query(GrammarRuleExerciseTemplate)
        .filter_by(grammar_rule_id=rule_id)
        .one_or_none()
    )
    if template_row is None:
        return base_counts, value_counts

    def walk(node, ctx):
        # ctx: "base" | "value" | None — which counter bare strings feed.
        if isinstance(node, str):
            text = node.strip()
            if not text or " " in text:
                return  # multi-word strings are example phrases — skip
            counter = base_counts if ctx == "base" else value_counts if ctx == "value" else None
            if counter is not None:
                counter.update(_TOKEN_RE.findall(text))
        elif isinstance(node, dict):
            for key, child in node.items():
                if key in _BASEWORD_KEYS:
                    walk(child, "base")
                elif key == "value":
                    walk(child, "value")
                else:
                    walk(child, None)
        elif isinstance(node, list):
            for child in node:
                walk(child, ctx or "value")

    for blueprint in (template_row.template or {}).get("exercise_blueprints") or []:
        # Only paradigm-table kinds carry forms; sentence kinds carry prose.
        if blueprint.get("kind") not in ("table", "wordTransformation", "variantSelection"):
            continue
        example = blueprint.get("example") or {}
        walk((example.get("table") or {}).get("cells") or [], "value")
        walk((example.get("table") or {}).get("baseWords") or [], "base")
    return base_counts, value_counts



_LESSON_COUNTS_CACHE: dict[tuple, tuple[float, tuple]] = {}
_LESSON_COUNTS_TTL_S = 600.0


def _lesson_token_counts(db: Session, language_id: uuid.UUID, native_language_id: uuid.UUID) -> tuple[Counter, dict[str, list[str]]]:
    """Cached wrapper: lesson markdowns live in remote storage (41 fetches
    per cold scan). Counts are reused for 10 minutes per language pair;
    lesson edits are picked up after the TTL."""
    key = (str(language_id), str(native_language_id))
    cached = _LESSON_COUNTS_CACHE.get(key)
    if cached and cached[0] > time.monotonic():
        return cached[1]
    result = _compute_lesson_token_counts(db, language_id, native_language_id)
    _LESSON_COUNTS_CACHE[key] = (time.monotonic() + _LESSON_COUNTS_TTL_S, result)
    return result


def _scenarios_for_pair(db: Session, language_id: uuid.UUID, native_language_id: uuid.UUID) -> list[VideoScenario]:
    pairs = (
        db.query(LanguagePair)
        .filter_by(
            target_language_id=language_id,
            native_language_id=native_language_id,
        )
        .all()
    )
    pair_ids = [p.pair_id for p in pairs]
    if not pair_ids:
        return []
    return db.query(VideoScenario).filter(VideoScenario.language_pair_id.in_(pair_ids)).all()


def _compute_lesson_token_counts(db: Session, language_id: uuid.UUID, native_language_id: uuid.UUID) -> tuple[Counter, dict[str, list[str]]]:
    counts: Counter = Counter()
    lessons_by_token: dict[str, list[str]] = {}
    for scenario in _scenarios_for_pair(db, language_id, native_language_id):
        try:
            markdown = _read_markdown(db, scenario)
        except Exception:
            continue
        for token in _tokens(markdown):
            counts[token] += 1
            lessons = lessons_by_token.setdefault(token, [])
            if scenario.name not in lessons and len(lessons) < 3:
                lessons.append(scenario.name)
    return counts, lessons_by_token


# NOTE: no proper-noun collection here. Names are an open set — lesson
# mining for capitalized tokens produced mostly tense names, sentence-
# initial verbs, and English prose labels. Proper nouns are stub-class
# (graphs/category_table_config.py): BaseWord rows are created on demand
# for sentence segments / manual entries, never via an inventory.


def collect_candidates(
    db: Session,
    *,
    language_id: uuid.UUID,
    native_language_id: uuid.UUID,
    category_slug: str,
    commit: bool = True,
    _lesson_counts=None,
) -> dict:
    """Collect candidate items for one inventory; returns summary + items."""
    category = _category_or_raise(db, category_slug)
    inventory = get_or_create_inventory(
        db,
        language_id=language_id,
        native_language_id=native_language_id,
        word_category_id=category.id,
        commit=commit,
    )
    language = db.get(Language, language_id)
    seed_words = SEED_INVENTORIES.get(language.code if language else "", {}).get(category_slug, ())
    seed_set = set(seed_words)

    def normalize(token: str) -> str:
        return token.casefold()

    provenance: dict[str, list[dict]] = {}

    def add(word: str, source: dict) -> None:
        if word:
            provenance.setdefault(word, []).append(source)

    for rule in _rules_for_category(db, category.id, language_id):
        base_tokens, value_tokens = _blueprint_tokens(db, rule.id)
        # Declared lexemes (baseWord fields) always pass.
        for token, count in base_tokens.items():
            add(normalize(token), {
                "type": "blueprint", "field": "baseWord",
                "rule_name": rule.name, "count": count,
            })
        # Surface forms (value fields) must be seed words when the language
        # has a seed for this category — otherwise forms of known lexemes
        # (ciento of cien) and stray example tokens become fake entries.
        # Languages/categories without seeds accept value tokens as-is.
        for token, count in value_tokens.items():
            if seed_set and token.casefold() not in seed_set:
                continue
            add(normalize(token), {
                "type": "blueprint", "field": "value",
                "rule_name": rule.name, "count": count,
            })

    if _lesson_counts is None:
        lesson_counts, lessons_by_token = _lesson_token_counts(db, language_id, native_language_id)
    else:
        lesson_counts, lessons_by_token = _lesson_counts

    # Category-scoped lesson source: only seed-inventory words (or words
    # already found via this category's blueprints/lexicon) may enter
    # from lesson text. Dumping every frequent lesson token into every
    # category was the old behaviour — prose is mostly open-class.
    for word in seed_words:
        add(word, {"type": "seed_inventory"})
    for token, count in lesson_counts.items():
        if count < LESSON_TOKEN_MIN_COUNT:
            continue
        if token in seed_set or token in provenance:
            add(token, {
                "type": "lesson_markdown",
                "count": count,
                "lessons": lessons_by_token.get(token, []),
            })

    existing_words = (
        db.query(BaseWord)
        .filter_by(language_id=language_id, word_category_id=category.id)
        .all()
    )
    for word in existing_words:
        add(normalize(word.text), {"type": "existing_word", "base_word_id": str(word.id)})

    created = 0
    refreshed = 0
    for word_text in sorted(provenance):
        _, was_created = upsert_item(
            db, inventory.id, word_text, sources=provenance[word_text], commit=False
        )
        created += int(was_created)
        refreshed += int(not was_created)

    # Prune stale candidate items no longer found by any source (e.g. the
    # old category-blind lesson dump). Approved/rejected/imported stay.
    from models.closed_class_inventories import ClosedClassInventoryItem

    removed = 0
    for stale in (
        db.query(ClosedClassInventoryItem)
        .filter_by(inventory_id=inventory.id, status="candidate")
        .all()
    ):
        if stale.word_text not in provenance:
            db.delete(stale)
            removed += 1

    if commit:
        db.commit()

    items = list_items(db, inventory.id)
    return {
        "inventory_id": str(inventory.id),
        "category_slug": category_slug,
        "status": inventory.status,
        "collected_unique": len(provenance),
        "items_created": created,
        "items_refreshed": refreshed,
        "items_removed": removed,
        "items_total": len(items),
        "items": [_item_dict(item) for item in items],
    }


def inventory_gate(db: Session) -> dict:
    """Derived step-2 gate: satisfied when, for one language pair, ALL light
    categories have a closed (exhaustive) inventory and no approved items
    remain un-imported for that pair. Categories are worked one by one;
    each closed category is one checkbox ticked. An empty inventory list
    can never satisfy it.
    """
    from crud.closed_class_inventories import list_inventories

    rows = list_inventories(db)
    by_pair: dict[tuple, list[dict]] = {}
    for row in rows:
        inv = row["inventory"]
        by_pair.setdefault((inv.language_id, inv.native_language_id), []).append(row)

    best = None  # (closed_count, pair_label, missing, pending_approved)
    for (language_id, native_language_id), pair_rows in by_pair.items():
        closed_slugs = {
            r["category_slug"] for r in pair_rows if r["inventory"].status == "closed"
        }
        pending = sum(r["counts"].get("approved", 0) for r in pair_rows)
        target = db.get(Language, language_id)
        native = db.get(Language, native_language_id)
        label = (
            f"{target.name if target else '?'} → {native.name if native else '?'}"
        )
        candidate = (
            len(closed_slugs),
            label,
            [s for s in LIGHT_CATEGORY_SLUGS if s not in closed_slugs],
            pending,
        )
        if best is None or candidate[0] > best[0]:
            best = candidate

    if best is None:
        return {
            "satisfied": False,
            "closed_inventories": 0,
            "categories_closed": 0,
            "pending_approved": 0,
            "missing_categories": list(LIGHT_CATEGORY_SLUGS),
            "blocking_reason": (
                "no closed inventory yet — work each category in turn: "
                f"collect, approve, run the light pipeline, mark closed (0 of {len(LIGHT_CATEGORY_SLUGS)} categories closed)"
            ),
        }

    closed_count, pair_label, missing, pending = best
    satisfied = not missing and pending == 0
    if satisfied:
        reason = None
    elif pending:
        reason = f"{pending} approved item(s) not yet imported"
    else:
        reason = (
            f"{closed_count} of {len(LIGHT_CATEGORY_SLUGS)} categories closed for {pair_label} "
            f"(still open: {', '.join(missing)})"
        )
    return {
        "satisfied": satisfied,
        "closed_inventories": closed_count,
        "categories_closed": closed_count,
        "pending_approved": pending,
        "missing_categories": missing,
        "pair_label": pair_label,
        "blocking_reason": reason,
    }


def _item_dict(item) -> dict:
    return {
        "id": str(item.id),
        "word_text": item.word_text,
        "sense_hint": item.sense_hint,
        "status": item.status,
        "sources": item.sources or [],
        "base_word_id": str(item.base_word_id) if item.base_word_id else None,
        "import_details": item.import_details,
    }


def _covering_rules(db: Session, category_id, language_id) -> list[GrammarRule]:
    return _rules_for_category(db, category_id, language_id)


def _assign_covering_rule(db, word_text, rules, *, decider, state_extra) -> GrammarRule | None:
    if not rules:
        return None
    if len(rules) == 1:
        return rules[0]
    if decider is None:
        return None
    questions = {}
    for index, rule in enumerate(rules):
        questions[f"rule_{index}"] = {
            "type": "noul",
            "instructions": (
                f"Does the word '{word_text}' belong to this grammar rule in its "
                f"intended use: {rule.name}? Rule description: {rule.description or ''}"
            ),
            "criteria": {
                "true": f"The word is covered by the rule '{rule.name}'.",
                "false": f"The word is not covered by the rule '{rule.name}'.",
            },
        }
    result = decider({"word": word_text, **state_extra}, questions)
    answers = result.get("answers") or {}
    best_rule, best_probability = None, None
    for index, rule in enumerate(rules):
        probability = (answers.get(f"rule_{index}") or {}).get("probability")
        if probability is not None and (best_probability is None or probability > best_probability):
            best_rule, best_probability = rule, probability
    return best_rule if best_probability is not None and best_probability >= 0.9 else None


def run_light_pipeline(
    db: Session,
    inventory_id: uuid.UUID,
    *,
    translator: Callable[[str, str], str | None] | None = None,
    forms_generator: Callable[[str, list[dict]], dict] | None = None,
    decider=None,
    item_ids: list[uuid.UUID] | None = None,
    commit: bool = True,
    progress_cb: Callable[[dict, int, int], None] | None = None,
) -> dict:
    """Run the light pipeline for approved items (or item_ids given).

    Per word: BaseWord get-or-create -> translation if missing -> covering
    rule assignment -> forms at existing rows. Gaps queue a word_task
    (trigger=inventory) and are listed in the item's import_details.
    Items are marked imported with their created BaseWord either way.

    Forms contract: the generator returns one entry per row; an EMPTY
    form means "this word has no form in that cell" (e.g. ``el`` in the
    Femenino row) and is neither created nor counted missing. A row the
    generator does not answer for at all is missing. A rule with no rows
    has no forms to ensure (forms_created=0, not a gap).

    Saving/progress: with ``commit=True`` each item commits as its own
    transaction right after processing — a crash mid-batch keeps every
    completed item saved (the rest stay ``approved`` for a rerun), never
    all-or-nothing. ``progress_cb(result, index_1based, total)`` fires
    after each item for streaming UIs. A decider failure for one word is
    isolated to that word (missing ``covering_rule`` + task); other
    unexpected errors still abort the run, with prior items saved.
    """
    from models.closed_class_inventories import ClosedClassInventory

    inventory = db.get(ClosedClassInventory, inventory_id)
    if inventory is None:
        raise LookupError(f"Inventory not found: {inventory_id}")
    if inventory.status == "closed":
        raise ValueError("Inventory is closed; reopen it before running the light pipeline")

    category = db.get(WordCategory, inventory.word_category_id)
    target = db.get(Language, inventory.language_id)
    native = db.get(Language, inventory.native_language_id)
    if translator is None:
        from services.word_light_generation import make_generative_translator

        translator = make_generative_translator(
            target_language_name=(target.name if target else "") or "the target language",
            native_language_name=(native.name if native else "") or "the native language",
        )
    if decider is None:
        from graphs.llm import decide_with_escalation as decider

    items = list_items(db, inventory.id, status="approved")
    if item_ids is not None:
        allowed = set(item_ids)
        items = [item for item in items if item.id in allowed]

    rules = _covering_rules(db, inventory.word_category_id, inventory.language_id)
    results = []
    total = len(items)

    for index, item in enumerate(items, start=1):
        missing: list[str] = []
        word = get_or_create_base_word(
            db,
            item.word_text,
            inventory.language_id,
            inventory.word_category_id,
            commit=False,
            sense_hint=item.sense_hint,
        )
        details: dict = {}

        has_translation = (
            db.query(WordTranslation.id)
            .filter_by(base_word_id=word.id, language_id=inventory.native_language_id)
            .first()
            is not None
        )
        if not has_translation:
            translation = translator(item.word_text, category.slug)
            if translation:
                get_or_create_word_translation(
                    db, word.id, inventory.native_language_id, translation, commit=False
                )
                details["translation"] = translation
            else:
                missing.append("translation")

        try:
            rule = _assign_covering_rule(
                db,
                item.word_text,
                rules,
                decider=decider,
                state_extra={"category": category.slug},
            )
        except Exception as exc:  # one word's decider failure must not abort the batch
            rule = None
            details["covering_rule_error"] = f"{type(exc).__name__}: {exc}"[:300]
        assignment = None
        if rule is not None:
            assignment = get_or_create_word_rule_assignment(
                db, word.id, rule.id, commit=False
            )
            details["grammar_rule_id"] = str(rule.id)
            details["grammar_rule_name"] = rule.name
        else:
            missing.append("covering_rule")

        forms_created = 0
        forms_missing = 0
        forms_no_cell = 0
        if assignment is not None:
            rows = (
                db.query(GrammarRuleRow)
                .filter_by(grammar_rule_id=rule.id)
                .order_by(GrammarRuleRow.table_no, GrammarRuleRow.position)
                .all()
            )
            existing_keys = {
                (f.grammar_rule_row_id)
                for f in db.query(WordForm)
                .join(WordRuleAssignment, WordForm.word_rule_assignment_id == WordRuleAssignment.id)
                .filter(WordRuleAssignment.id == assignment.id)
                .all()
            }
            missing_rows = [r for r in rows if r.id not in existing_keys]
            if missing_rows:
                if forms_generator is None:
                    from services.word_light_generation import make_generative_forms_generator

                    forms_generator = make_generative_forms_generator(
                        target_language_name=(target.name if target else "") or "the target language"
                    )
                generated = forms_generator(
                    item.word_text,
                    [
                        {"table_no": r.table_no, "position": r.position, "label": r.label}
                        for r in missing_rows
                    ],
                ) or {}
                for row in missing_rows:
                    key = (row.table_no, row.position)
                    if key not in generated:
                        forms_missing += 1
                        continue
                    form_text = generated[key]
                    if form_text == "":
                        forms_no_cell += 1  # word legitimately absent in this cell
                    elif form_text and " " not in form_text.strip():
                        get_or_create_word_form(
                            db, assignment.id, row.id, form_text.strip(), commit=False
                        )
                        forms_created += 1
                    else:
                        forms_missing += 1
                if forms_missing:
                    missing.append("forms")
        details["forms_created"] = forms_created
        details["forms_missing"] = forms_missing
        details["forms_no_cell"] = forms_no_cell
        details["missing"] = missing
        details["complete_for_class"] = not missing

        if missing:
            get_or_create_task(
                db,
                word.id,
                "inventory",
                depth=1,
                reason="light pipeline incomplete: " + ", ".join(missing),
                suggested_category_id=inventory.word_category_id,
                suggested_rule_id=rule.id if rule else None,
                details={"inventory_id": str(inventory.id), "missing": missing},
                commit=False,
            )

        record_item_import(
            db, item, base_word_id=word.id, details=details, commit=False
        )
        if commit:
            db.commit()  # per-item transaction: completed items stay saved on later failure
        result = {"item_id": str(item.id), "word_text": item.word_text, **details}
        results.append(result)
        if progress_cb is not None:
            progress_cb(result, index, total)

    if commit:
        db.commit()
    return {
        "inventory_id": str(inventory.id),
        "processed": len(results),
        "complete_for_class": sum(1 for r in results if r["complete_for_class"]),
        "incomplete": sum(1 for r in results if not r["complete_for_class"]),
        "results": results,
    }
