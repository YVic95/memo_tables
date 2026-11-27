from uuid import uuid4
import uuid
from sqlalchemy import Column, String, ForeignKey
from sqlalchemy.orm import Session, declarative_base
from models.language import Language
from models.word_categories import WordCategory
from models.grammar_rules import GrammarRule
from models.grammar_rule_translations import GrammarRuleTranslation

def get_word_categories(db: Session):
    return db.query(WordCategory).all()

def get_word_category_by_id(db: Session, category_id: uuid.UUID) -> WordCategory | None:
    return db.query(WordCategory).filter(WordCategory.id == category_id).first()

def get_word_category_by_slug(db: Session, slug: str) -> WordCategory | None:
    return db.query(WordCategory).filter(WordCategory.slug == slug).first()

def get_secondary_category_refs(
    db: Session, holder: object
) -> tuple[uuid.UUID | None, str | None]:
    """Resolve the nullable secondary word category of a rule object.

    Dual-nature rules (e.g. mucho/mismo -> adjective) carry a nullable
    secondary_word_category_id FK. Returns the (id, slug) pair;
    (None, None) when no secondary is set.
    """
    secondary_id = getattr(holder, "secondary_word_category_id", None)
    if secondary_id is None:
        return None, None
    secondary = get_word_category_by_id(db, secondary_id)
    return secondary_id, (secondary.slug if secondary else None)

def create_grammar_rule(
    db: Session,
    title: str,
    description: str,
    language_id: uuid.UUID,
    word_category_id: uuid.UUID,
    canonical_rule_id: uuid.UUID,
    secondary_word_category_id: uuid.UUID | None = None,
) -> GrammarRule:
    rule = GrammarRule(
        id=uuid4(),
        name=title,
        description=description,
        language_id=language_id,
        word_category_id=word_category_id,
        secondary_word_category_id=secondary_word_category_id,
        canonical_rule_id=canonical_rule_id,
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return rule

def get_grammar_rule_by_id(db: Session, rule_id: uuid.UUID) -> GrammarRule | None:
    return db.query(GrammarRule).filter(GrammarRule.id == rule_id).first()

def append_rule_description(db: Session, rule_id: uuid.UUID, content: str) -> GrammarRule | None:
    rule = get_grammar_rule_by_id(db, rule_id)
    if rule is None:
        return None
    rule.description = (rule.description or "") + "\n\n" + content
    db.commit()
    db.refresh(rule)
    return rule

def get_translation_for_rule(db: Session, rule_id: uuid.UUID) -> GrammarRuleTranslation | None:
    return db.query(GrammarRuleTranslation).filter(GrammarRuleTranslation.grammar_rule_id == rule_id).first()

def append_translation_description(db: Session, rule_id: uuid.UUID, content: str) -> GrammarRuleTranslation | None:
    translation = get_translation_for_rule(db, rule_id)
    if translation is None:
        return None
    translation.description = (translation.description or "") + "\n\n" + content
    db.commit()
    db.refresh(translation)
    return translation

def create_translation(
    db: Session,
    grammar_rule_id: uuid.UUID,
    language_id: uuid.UUID,
    name: str,
    description: str,
) -> GrammarRuleTranslation:
    translation = GrammarRuleTranslation(
        id=uuid4(),
        grammar_rule_id=grammar_rule_id,
        language_id=language_id,
        name=name,
        description=description,
    )
    db.add(translation)
    db.commit()
    db.refresh(translation)
    return translation