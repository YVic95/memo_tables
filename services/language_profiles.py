"""Load and validate target-language ingestion settings."""

from dataclasses import dataclass
from typing import Any
import re

from sqlalchemy.orm import Session

from models.language_ingestion_profiles import LanguageIngestionProfile as ProfileRow


@dataclass(frozen=True)
class LanguageProfile:
    language_id: Any
    seed_inventories: dict[str, tuple[str, ...]]
    auxiliary_words: frozenset[str]
    person_aliases: dict[str, str]
    reflexive_pronoun_by_person: dict[str, str]
    reflexive_lemma_suffixes: tuple[str, ...]
    pattern_guidance: dict[str, str]
    word_subtypes: dict[str, frozenset[str]]
    light_categories: tuple[str, ...]
    stub_morphology_rules: dict[str, Any]
    lemma_form_note: str | None = None

    @property
    def reflexive_pronouns(self) -> frozenset[str]:
        return frozenset(self.reflexive_pronoun_by_person.values())

    @property
    def articles(self) -> frozenset[str]:
        return frozenset(self.seed_inventories.get("article", ()))


def _normalized(row: ProfileRow | None, language_id: Any) -> LanguageProfile:
    if row is None:
        return LanguageProfile(
            language_id=language_id,
            seed_inventories={},
            auxiliary_words=frozenset(),
            person_aliases={},
            reflexive_pronoun_by_person={},
            reflexive_lemma_suffixes=(),
            pattern_guidance={},
            word_subtypes={},
            light_categories=(),
            stub_morphology_rules={"explicit_words": {}, "rules": ()},
        )

    seeds = row.seed_inventories or {}
    aliases = row.person_aliases or {}
    by_person = row.reflexive_pronoun_by_person or {}
    reflexive_suffixes = row.reflexive_lemma_suffixes or []
    guidance = row.pattern_guidance or {}
    subtypes = row.word_subtypes or {}
    categories = row.light_categories or []
    stub_rules = row.stub_morphology_rules or {}
    from graphs.category_table_config import (
        FULL_CLASS_SLUGS,
        LIGHT_CLASS_SLUGS,
        STUB_CLASS_SLUGS,
        is_light_class_slug,
    )

    if not isinstance(seeds, dict) or not all(
        isinstance(k, str) and isinstance(v, list) and all(isinstance(x, str) for x in v)
        for k, v in seeds.items()
    ):
        raise ValueError("Invalid seed_inventories profile data")
    if any(not is_light_class_slug(slug) for slug in seeds):
        raise ValueError("seed_inventories may contain only light-pipeline category slugs")
    if not isinstance(aliases, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in aliases.items()
    ):
        raise ValueError("Invalid person_aliases profile data")
    if any(aliases.get(canonical) != canonical for canonical in set(aliases.values())):
        raise ValueError("Every canonical person alias must map to itself")
    if not isinstance(by_person, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in by_person.items()
    ):
        raise ValueError("Invalid reflexive_pronoun_by_person profile data")
    if not isinstance(reflexive_suffixes, list) or not all(
        isinstance(x, str) and x for x in reflexive_suffixes
    ):
        raise ValueError("Invalid reflexive_lemma_suffixes profile data")
    if not isinstance(guidance, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in guidance.items()
    ):
        raise ValueError("Invalid pattern_guidance profile data")
    if not isinstance(subtypes, dict) or not all(
        isinstance(k, str) and isinstance(v, list)
        and all(isinstance(tag, str) and re.fullmatch(r"[a-z0-9_]+", tag) for tag in v)
        for k, v in subtypes.items()
    ):
        raise ValueError("Invalid word_subtypes profile data")
    if not isinstance(categories, list) or not all(isinstance(x, str) for x in categories):
        raise ValueError("Invalid light_categories profile data")
    if any(not is_light_class_slug(slug) for slug in categories):
        raise ValueError("light_categories may contain only light-pipeline category slugs")
    auxiliary = row.auxiliary_words or []
    if not isinstance(auxiliary, list) or not all(isinstance(x, str) for x in auxiliary):
        raise ValueError("Invalid auxiliary_words profile data")
    if row.lemma_form_note is not None and not isinstance(row.lemma_form_note, str):
        raise ValueError("Invalid lemma_form_note profile data")
    known_slugs = FULL_CLASS_SLUGS | LIGHT_CLASS_SLUGS | STUB_CLASS_SLUGS
    if (
        not isinstance(stub_rules, dict)
        or set(stub_rules) - {"explicit_words", "rules"}
        or not isinstance(stub_rules.get("explicit_words", {}), dict)
        or not all(
            isinstance(k, str) and isinstance(v, str) and v in known_slugs
            for k, v in (stub_rules.get("explicit_words") or {}).items()
        )
        or not isinstance(stub_rules.get("rules", []), list)
    ):
        raise ValueError("Invalid stub_morphology_rules profile data")
    normalized_rules = []
    for rule in stub_rules.get("rules") or []:
        if (
            not isinstance(rule, dict)
            or set(rule) - {"slug", "suffixes", "min_length"}
            or rule.get("slug") not in known_slugs
            or not isinstance(rule.get("suffixes"), list)
            or not rule["suffixes"]
            or not all(isinstance(s, str) and s for s in rule["suffixes"])
            or not isinstance(rule.get("min_length", 0), int)
            or isinstance(rule.get("min_length", 0), bool)
            or rule.get("min_length", 0) < 0
        ):
            raise ValueError("Invalid stub_morphology_rules profile data")
        normalized_rules.append({
            "slug": rule["slug"],
            "suffixes": tuple(s.casefold() for s in rule["suffixes"]),
            "min_length": rule.get("min_length", 0),
        })
    normalized_stub_rules = {
        "explicit_words": {
            k.casefold(): v for k, v in (stub_rules.get("explicit_words") or {}).items()
        },
        "rules": tuple(normalized_rules),
    }

    folded_seeds = {slug: tuple(x.casefold() for x in words) for slug, words in seeds.items()}
    ownership: dict[str, str] = {}
    for slug, words in folded_seeds.items():
        for word in words:
            if word in ownership and ownership[word] != slug:
                raise ValueError(f"Seed {word!r} belongs to both {ownership[word]!r} and {slug!r}")
            ownership[word] = slug
    return LanguageProfile(
        language_id=language_id,
        seed_inventories=folded_seeds,
        auxiliary_words=frozenset(x.casefold() for x in auxiliary),
        person_aliases={k.casefold(): v.casefold() for k, v in aliases.items()},
        reflexive_pronoun_by_person={k.casefold(): v.casefold() for k, v in by_person.items()},
        reflexive_lemma_suffixes=tuple(x.casefold() for x in reflexive_suffixes),
        pattern_guidance=guidance,
        word_subtypes={k: frozenset(v) for k, v in subtypes.items()},
        light_categories=tuple(categories),
        stub_morphology_rules=normalized_stub_rules,
        lemma_form_note=row.lemma_form_note,
    )


def get_profile(db: Session, language_id: Any) -> LanguageProfile:
    """Return the normalized profile; an absent row has only generic defaults."""
    cache = db.info.setdefault("language_ingestion_profiles", {})
    cache_key = str(language_id)
    if cache_key in cache:
        return cache[cache_key]
    row = db.query(ProfileRow).filter_by(language_id=language_id).one_or_none()
    profile = _normalized(row, language_id)
    cache[cache_key] = profile
    return profile


def validate_blueprint_profile_parts(blueprint: Any, profile: LanguageProfile) -> None:
    """Validate configured dependent-pronoun parts with language context.

    Pydantic remains language-neutral. This service-level check uses only
    explicit part roles, row labels, and profile mappings; it never guesses
    from a rule name or a Spanish suffix.
    """
    example = getattr(blueprint, "example", None)
    table = example.get("table") if isinstance(example, dict) else None
    if not isinstance(table, dict):
        return
    row_items = table.get("rows") or []
    rows = {
        row.get("id"): str(row.get("label") or "")
        for row in row_items if isinstance(row, dict)
    }
    bases = table.get("baseWords") or []
    cells = table.get("cells") or []
    if not isinstance(cells, list):
        return

    for row_index, row_cells in enumerate(cells):
        if not isinstance(row_cells, list):
            continue
        for cell in row_cells:
            if not isinstance(cell, dict):
                continue
            for slot in cell.get("slots") or []:
                if not isinstance(slot, dict):
                    continue
                parts = slot.get("parts") or []
                if not parts or not isinstance(parts[0], dict) or parts[0].get("role") != "pronoun":
                    continue
                row_label = (
                    str(row_items[row_index].get("label") or "")
                    if row_index < len(row_items) and isinstance(row_items[row_index], dict)
                    else rows.get(slot.get("rowId") or cell.get("rowId"), "")
                )
                label_key = row_label.casefold().split(",", 1)[0].strip()
                segments: list[str] = []
                for segment in label_key.split("/"):
                    segment = profile.person_aliases.get(segment.strip(), segment.strip())
                    if segment and segment not in segments:
                        segments.append(segment)
                expected = profile.reflexive_pronoun_by_person.get("/".join(segments))
                actual = str(parts[0].get("value") or "").casefold()
                if expected and actual != expected:
                    raise ValueError(
                        f"Dependent token {actual!r} does not match row label "
                        f"{row_label!r}; expected {expected!r}"
                    )
                base_index = slot.get("baseWordIndex")
                base = bases[base_index] if isinstance(base_index, int) and 0 <= base_index < len(bases) else None
                if expected and profile.reflexive_lemma_suffixes and isinstance(base, str):
                    if not any(base.casefold().endswith(suffix) for suffix in profile.reflexive_lemma_suffixes):
                        raise ValueError(
                            f"Multi-part dependent form base {base!r} does not use a configured lemma suffix"
                        )


def validate_profile_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate API/admin writes with the same checks as reads."""
    allowed = {
        "seed_inventories", "auxiliary_words", "person_aliases",
        "reflexive_pronoun_by_person", "reflexive_lemma_suffixes",
        "pattern_guidance", "word_subtypes", "light_categories", "lemma_form_note",
        "stub_morphology_rules",
    }
    unknown = set(payload) - allowed
    if unknown:
        raise ValueError(f"Unknown profile fields: {', '.join(sorted(unknown))}")
    defaults = {
        "seed_inventories": {}, "auxiliary_words": [], "person_aliases": {},
        "reflexive_pronoun_by_person": {}, "reflexive_lemma_suffixes": [],
        "pattern_guidance": {}, "word_subtypes": {}, "light_categories": [],
        "lemma_form_note": None, "stub_morphology_rules": {},
    }
    merged = defaults | payload
    class _Probe:
        pass
    probe = _Probe()
    for key, value in merged.items():
        setattr(probe, key, value)
    _normalized(probe, None)  # type: ignore[arg-type]
    return merged
