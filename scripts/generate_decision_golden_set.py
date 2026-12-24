"""Generate the decision-model golden set (Phase 1 spike, plan §11.1/§11.15).

Output: data/decision_golden_set.json — a few hundred labeled cases in two
families:

* classification — word (+ optional context) -> expected word category.
  ``expected_band: "accept"`` means the decider should be confidently right
  (>=0.9 on the right category); ``"review"`` marks genuinely ambiguous
  items (homographs, category-boundary words) where uncertainty is correct.
* suitability — word x exercise blueprint -> expected band under the plan's
  conservative bands (>=0.9 accept, 0.5-0.9 review, <0.5 skip). Labels are
  derived by the explicit rules in ``suitability_expected`` below from each
  word's declared properties (paradigm regularity, defective/invariable,
  translation present, closed/light class). Every case carries a
  ``label_reason`` so a human can audit or override individual labels;
  admin overrides in the live form should be appended as new cases.

These labels are program-generated from the stated linguistic properties,
not yet admin-verified. Provisional status is also recorded in the JSON
``meta`` block of the generated file.
"""

import json
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "data" / "decision_golden_set.json"

LIGHT_CATEGORIES = {
    "article", "preposition", "conjunction", "pronoun", "determiner",
    "interjection", "numeral", "composite", "proper_noun", "particle",
}

CANDIDATES = {
    "noun": ["noun", "verb", "adjective", "adverb"],
    "verb": ["noun", "verb", "adjective", "adverb"],
    "adjective": ["noun", "verb", "adjective", "adverb"],
    "adverb": ["noun", "verb", "adjective", "adverb"],
    "article": ["article", "determiner", "pronoun"],
    "preposition": ["preposition", "adverb", "conjunction"],
    "pronoun": ["pronoun", "determiner", "noun"],
    "conjunction": ["conjunction", "adverb", "preposition"],
    "determiner": ["determiner", "pronoun", "adjective"],
    "numeral": ["numeral", "adjective", "determiner"],
    "particle": ["particle", "adverb", "conjunction"],
    "proper_noun": ["proper_noun", "noun"],
    "composite": ["composite", "preposition", "article"],
}
# composite/proper_noun/particle were pending DB seeds when this set was
# created; they landed in migration e5a1c9d374b2, so no case is review-band
# merely for a missing category anymore.
PENDING_CATEGORIES = set()

# (word, category, paradigm, translation_present, gloss)
WORDS = [
    # verbs — regular
    ("hablar", "verb", "regular_ar", True, "to speak"), ("cocinar", "verb", "regular_ar", True, "to cook"),
    ("estudiar", "verb", "regular_ar", True, "to study"), ("mirar", "verb", "regular_ar", True, "to look"),
    ("cantar", "verb", "regular_ar", True, "to sing"), ("caminar", "verb", "regular_ar", True, "to walk"),
    ("comer", "verb", "regular_er", True, "to eat"), ("vivir", "verb", "regular_ir", True, "to live"),
    ("aprender", "verb", "regular_er", True, "to learn"), ("escribir", "verb", "regular_ir", True, "to write"),
    ("leer", "verb", "regular_er", True, "to read"), ("abrir", "verb", "regular_ir", True, "to open"),
    # verbs — stem-changing / irregular (own tables per plan §11.7)
    ("pensar", "verb", "stem_eie", True, "to think"), ("cerrar", "verb", "stem_eie", True, "to close"),
    ("empezar", "verb", "stem_eie", True, "to begin"), ("dormir", "verb", "stem_ue", True, "to sleep"),
    ("poder", "verb", "stem_ue", True, "to be able"), ("encontrar", "verb", "stem_ue", True, "to find"),
    ("poner", "verb", "yogo", True, "to put"), ("salir", "verb", "yogo", True, "to leave"),
    ("tener", "verb", "yogo", True, "to have"), ("venir", "verb", "yogo", True, "to come"),
    ("conocer", "verb", "zco", True, "to know (people)"), ("conducir", "verb", "zco", True, "to drive"),
    ("saber", "verb", "irregular_yo", True, "to know (facts)"), ("estar", "verb", "irregular_yo", True, "to be (state)"),
    ("hacer", "verb", "suppletive", True, "to do/make"), ("ser", "verb", "suppletive", True, "to be"),
    ("ir", "verb", "suppletive", True, "to go"),
    # verbs — defective (no full paradigm)
    ("llover", "verb", "defective", True, "to rain"), ("nevar", "verb", "defective", True, "to snow"),
    ("soler", "verb", "defective", True, "to usually"), ("granizar", "verb", "defective", False, "to hail"),
    # nouns
    ("mesa", "noun", "gendered", True, "table"), ("zapato", "noun", "gendered", True, "shoe"),
    ("libro", "noun", "gendered", True, "book"), ("casa", "noun", "gendered", True, "house"),
    ("silla", "noun", "gendered", True, "chair"), ("perro", "noun", "gendered", True, "dog"),
    ("escuela", "noun", "gendered", True, "school"), ("calle", "noun", "gendered", True, "street"),
    ("ciudad", "noun", "gendered", True, "city"), ("mercado", "noun", "gendered", True, "market"),
    ("playa", "noun", "gendered", True, "beach"), ("árbol", "noun", "gendered", True, "tree"),
    ("flor", "noun", "plural_es", True, "flower"), ("mano", "noun", "gendered_irregular", True, "hand"),
    ("problema", "noun", "gendered_irregular", True, "problem"), ("día", "noun", "gendered_irregular", True, "day"),
    ("foto", "noun", "gendered_irregular", False, "photo"), ("reloj", "noun", "gendered", False, "clock/watch"),
    # adjectives
    ("pequeño", "adjective", "gendered", True, "small"), ("rojo", "adjective", "gendered", True, "red"),
    ("nuevo", "adjective", "gendered", True, "new"), ("bueno", "adjective", "gendered_irregular", True, "good"),
    ("malo", "adjective", "gendered_irregular", True, "bad"), ("grande", "adjective", "invariable", True, "big"),
    ("feliz", "adjective", "invariable", True, "happy"), ("importante", "adjective", "invariable", True, "important"),
    ("caliente", "adjective", "invariable", True, "hot"), ("fácil", "adjective", "invariable", False, "easy"),
    # adverbs
    ("rápidamente", "adverb", "mente", True, "quickly"), ("despacio", "adverb", "invariable", True, "slowly"),
    ("hoy", "adverb", "invariable", True, "today"), ("ayer", "adverb", "invariable", True, "yesterday"),
    ("ahora", "adverb", "invariable", True, "now"), ("siempre", "adverb", "invariable", True, "always"),
    ("nunca", "adverb", "invariable", True, "never"), ("temprano", "adverb", "invariable", True, "early"),
    ("bien", "adverb", "irregular", True, "well"), ("mal", "adverb", "irregular", False, "badly"),
    # closed / light class
    ("el", "article", "article_paradigm", True, "the (m.sg.)"), ("la", "article", "article_paradigm", True, "the (f.sg.)"),
    ("los", "article", "article_paradigm", True, "the (m.pl.)"), ("las", "article", "article_paradigm", True, "the (f.pl.)"),
    ("un", "article", "article_paradigm", True, "a/an (m.)"), ("una", "article", "article_paradigm", True, "a/an (f.)"),
    ("de", "preposition", "preposition", True, "of/from"), ("a", "preposition", "preposition", True, "to"),
    ("en", "preposition", "preposition", True, "in/on"), ("con", "preposition", "preposition", True, "with"),
    ("por", "preposition", "preposition", True, "for/through"), ("para", "preposition", "preposition", True, "for (purpose)"),
    ("sin", "preposition", "preposition", True, "without"), ("desde", "preposition", "preposition", False, "since/from"),
    ("yo", "pronoun", "pronoun_paradigm", True, "I"), ("tú", "pronoun", "pronoun_paradigm", True, "you (sg.)"),
    ("él", "pronoun", "pronoun_paradigm", True, "he"), ("nosotros", "pronoun", "pronoun_paradigm", True, "we"),
    ("me", "pronoun", "pronoun_paradigm", True, "me (object/reflexive)"), ("te", "pronoun", "pronoun_paradigm", True, "you (object)"),
    ("se", "pronoun", "pronoun_paradigm", True, "self (reflexive)"), ("lo", "pronoun", "pronoun_paradigm", True, "it/him (m. object)"),
    ("y", "conjunction", "conjunction", True, "and"), ("o", "conjunction", "conjunction", True, "or"),
    ("pero", "conjunction", "conjunction", True, "but"), ("porque", "conjunction", "conjunction", True, "because"),
    ("si", "conjunction", "conjunction", True, "if"), ("uno", "numeral", "numeral", True, "one"),
    ("dos", "numeral", "numeral", True, "two"), ("tres", "numeral", "numeral", True, "three"),
    ("cien", "numeral", "numeral", True, "one hundred"),
    ("pues", "particle", "particle", False, "well/then (discourse)"),
    ("María", "proper_noun", "proper_name", True, "Mary (name)"), ("Madrid", "proper_noun", "proper_name", True, "Madrid"),
    ("del", "composite", "contraction", True, "of the (de+el)"), ("al", "composite", "contraction", True, "to the (a+el)"),
]

VERBOSE = {w: {"word": w, "category": c, "paradigm": p, "translation_present": t, "gloss": g}
           for (w, c, p, t, g) in WORDS}

VERB_TABLE_SUBTYPE = {
    "regular_ar": "verb_regular_ar_present", "regular_er": "verb_regular_er_present",
    "regular_ir": "verb_regular_ir_present", "stem_eie": "verb_stem_changing_eie_present",
    "stem_ue": "verb_stem_changing_ue_present", "yogo": "verb_yogo_present",
    "zco": "verb_zco_present", "irregular_yo": "verb_irregular_yo_present",
    "suppletive": "verb_suppletive_present",
}
VERB_SUBTYPES = list(dict.fromkeys(VERB_TABLE_SUBTYPE.values()))


def blueprint(kind, subtype, label, rationale):
    return {"kind": kind, "subtype": subtype, "label": label, "rationale": rationale}


def bp_table_match(w):
    cat, paradigm = w["category"], w["paradigm"]
    if cat == "verb":
        sub = VERB_TABLE_SUBTYPE.get(paradigm, "verb_full_present_paradigm")
        return blueprint("table", sub, f"Present table — {sub}", "Shows this verb's own present-tense paradigm.")
    if cat == "noun":
        return blueprint("table", "noun_gender_number", "Gender & number table — nouns",
                         "Learner picks el/la/los/las agreement for the noun.")
    if cat == "adjective":
        return blueprint("table", "adjective_gender_number", "Gender & number table — adjectives",
                         "Learner applies gender/number agreement to the adjective.")
    if cat == "article":
        return blueprint("table", "article_gender_number", "Article gender & number table",
                         "Learner chooses the correct article form.")
    if cat == "pronoun":
        return blueprint("table", "pronoun_person_case", "Personal pronoun table",
                         "Learner sees subject pronouns by person.")
    return blueprint("table", f"{cat}_table", f"{cat} table", "Shows the word's paradigm.")


def bp_table_mismatch(w):
    if w["category"] == "verb" and w["paradigm"] in VERB_TABLE_SUBTYPE:
        own = VERB_TABLE_SUBTYPE[w["paradigm"]]
        other = next(s for s in VERB_SUBTYPES if s != own)
        return blueprint("table", other, f"Present table — {other}",
                         "Shows a present-tense paradigm of a different verb class.")
    return blueprint("table", "noun_plural_formation", "Plural formation table — nouns",
                     "Learner forms plurals of nouns.")


def bp_plural(w):
    return blueprint("table", "noun_plural_formation", "Plural formation table — nouns",
                     "Learner forms the plural of the noun.")


def bp(kind):
    labels = {
        "translationMatch": ("Translation match", "Match words to translations."),
        "translationChoice": ("Translation choice", "Pick the word matching the translation."),
        "translationSpelling": ("Translation spelling", "Spell the word from letter tiles."),
        "sentenceGapChoice": ("Sentence gap choice", "Complete a sentence with the right word form."),
        "sentenceGapLetters": ("Sentence gap letters", "Complete the missing letters of a word in a sentence."),
        "sentenceTransformation": ("Sentence transformation", "Transform the sentence using this word."),
        "variantSelection": ("Variant selection", "Pick the correct variant in context."),
        "wordTransformation": ("Word transformation", "Transform the word (person/number) as requested."),
        "correctError": ("Correct the error", "Choose the correct sentence; errors swap one form."),
    }
    label, rationale = labels[kind]
    return blueprint(kind, kind, label, rationale)


PATTERNS = {
    "verb": [
        ["table_match", "translationMatch", "sentenceGapChoice"],
        ["table_match", "correctError", "translationSpelling"],
        ["table_mismatch", "sentenceTransformation", "variantSelection"],
        ["table_match", "wordTransformation", "translationChoice"],
    ],
    "noun": [
        ["table_match", "translationMatch", "sentenceGapChoice"],
        ["plural", "sentenceTransformation", "correctError"],
        ["table_match", "translationChoice", "variantSelection"],
        ["plural", "translationSpelling", "sentenceGapLetters"],
    ],
    "adjective": [
        ["table_match", "translationMatch", "sentenceTransformation"],
        ["table_match", "translationChoice", "correctError"],
        ["table_match", "wordTransformation", "sentenceGapLetters"],
    ],
    "adverb": [
        ["translationMatch", "variantSelection", "sentenceGapLetters"],
        ["translationSpelling", "sentenceTransformation", "variantSelection"],
        ["translationChoice", "sentenceGapChoice", "wordTransformation"],
    ],
}
LIGHT_PATTERN = [["table_match", "translationMatch"], ["translationMatch", "sentenceGapChoice"]]
for cat in LIGHT_CATEGORIES:
    PATTERNS.setdefault(cat, LIGHT_PATTERN)


def resolve_bp(spec, w):
    if spec == "table_match":
        return bp_table_match(w)
    if spec == "table_mismatch":
        return bp_table_mismatch(w)
    if spec == "plural":
        return bp_plural(w)
    return bp(spec)


def suitability_expected(w, b):
    """(band, reason) — the labeling rules. band in accept/skip/review."""
    cat, paradigm, kind, subtype = w["category"], w["paradigm"], b["kind"], b["subtype"]
    if cat in LIGHT_CATEGORIES:
        return "skip", "light/closed class: ingestion only creates/assigns it; no learner exercises are generated (plan §4)"
    if kind in ("translationMatch", "translationChoice", "translationSpelling"):
        if w["translation_present"]:
            return "accept", "translation is stored, so translation exercises can be built now"
        return "review", "no stored translation yet — suitable only after translation infrastructure runs (conditional)"
    if kind == "table":
        if cat == "verb":
            if paradigm == "defective":
                return "skip", "defective verb: no full paradigm exists, table cells would be empty/invented"
            if subtype == VERB_TABLE_SUBTYPE.get(paradigm):
                return "accept", "blueprint matches this verb's own paradigm class (irregulars get their own tables, §11.7)"
            return "skip", "blueprint is for a different verb class; this word does not follow that pattern"
        if subtype == "noun_gender_number":
            return "accept", "noun has a specific gender/number paradigm the table teaches"
        if subtype == "noun_plural_formation":
            if paradigm == "plural_es":
                return "review", "plural is formed with -es, not the regular -s pattern of this blueprint"
            return "accept", "noun forms its plural regularly"
        if subtype == "adjective_gender_number":
            if paradigm == "invariable":
                return "skip", "invariable adjective has no gender/number forms to tabulate"
            return "accept", "adjective inflects for gender/number"
    if kind in ("sentenceGapChoice", "sentenceGapLetters", "sentenceTransformation"):
        return "accept", "word is usable in a level-appropriate sentence in a required form"
    if kind == "variantSelection":
        if cat == "adverb":
            return ("skip", "invariable adverb has no paradigm variants to choose between") \
                if paradigm == "invariable" else ("review", "derived adverb: variant set is not obvious from the paradigm")
        if cat == "verb" and paradigm == "defective":
            return "review", "defective verb: only fragmentary variants exist"
        return "accept", "a paradigm variant must be selected in context"
    if kind == "wordTransformation":
        if cat == "verb":
            return ("review", "defective verb: transformation only exists for fragmentary forms") \
                if paradigm == "defective" else ("accept", "verb transforms by person/tense")
        if cat == "noun":
            if paradigm == "plural_es":
                return "review", "plural transformation uses -es; regular-pattern blueprint is a poor fit"
            return "accept", "noun transforms singular/plural"
        if cat == "adjective":
            return ("skip", "invariable adjective cannot be transformed") \
                if paradigm == "invariable" else ("accept", "adjective transforms for gender/number")
        return ("review", "adverbs rarely undergo the requested transformation")
    if kind == "correctError":
        if cat == "adjective" and paradigm == "invariable":
            return "skip", "no confusable gender/number form exists for an invariable adjective"
        if cat == "adverb":
            return "review", "plausible wrong variant is not a paradigm form swap"
        if cat == "noun" and paradigm == "gendered_irregular":
            return "review", "exceptional gender makes the targeted error less clear-cut"
        if cat == "verb" and paradigm == "defective":
            return "review", "defective verb: error would target a fragmentary paradigm"
        return "accept", "a plausible confusable form (wrong cell of the same paradigm) exists"
    return "review", "no rule covers this combination"


def classification_case(w, source="inventory"):
    band = "review" if w["category"] in PENDING_CATEGORIES else "accept"
    reason = (
        "category slug decided in plan §12 Q4 but not yet seeded in word_categories — uncertainty is correct until the seed migration lands"
        if band == "review" else "unambiguous category membership"
    )
    return {
        "id": f"class-{w['word']}-{w['category']}",
        "family": "classification", "source": source,
        "word": w["word"], "context": None,
        "candidates": CANDIDATES[w["category"]],
        "expected_category": w["category"], "expected_band": band,
        "acceptable_categories": [w["category"]], "label_reason": reason,
        "properties": {"paradigm": w["paradigm"], "translation_present": w["translation_present"], "gloss": w["gloss"]},
    }


# Hand-labeled ambiguous/boundary cases: (word, context, candidates,
# expected_category or None, acceptable, expected_band, reason)
AMBIGUOUS_CLASSIFICATION = [
    ("banco", None, ["noun", "verb", "adjective"], None, ["noun"], "review", "homograph: bench vs financial institution; category is noun either way but sense is unresolved"),
    ("banco", "Me senté en el banco.", ["noun", "verb", "adjective"], "noun", ["noun"], "accept", "context pins the bench sense"),
    ("este", None, ["pronoun", "determiner", "adjective"], None, ["pronoun", "determiner"], "review", "boundary pronoun/determiner without context"),
    ("este", "este libro", ["pronoun", "determiner"], "determiner", ["determiner"], "accept", "determiner before a noun"),
    ("este", "quiero este", ["pronoun", "determiner"], "pronoun", ["pronoun"], "accept", "stands in for a noun"),
    ("mi", None, ["determiner", "pronoun", "adjective"], None, ["determiner", "pronoun"], "review", "possessive: determiner in most grammars, pronoun in some"),
    ("mi", "mi casa", ["determiner", "pronoun"], "determiner", ["determiner"], "accept", "possessive determiner before noun"),
    ("mucho", None, ["adverb", "adjective", "determiner", "pronoun"], None, ["adverb", "adjective", "determiner", "pronoun"], "review", "genuinely multi-category without context"),
    ("mucho", "come mucho", ["adverb", "adjective"], "adverb", ["adverb"], "accept", "modifies the verb"),
    ("mucho", "mucho pan", ["adverb", "adjective"], "adjective", ["adjective"], "accept", "modifies a noun"),
    ("capital", None, ["noun", "adjective"], None, ["noun"], "review", "noun senses (city/money) split translations; adjective use also exists"),
    ("coma", None, ["noun", "verb"], None, ["noun", "verb"], "review", "pause-in-writing vs 3sg of comer; sense/category both unresolved"),
    ("bueno", None, ["adjective", "particle"], None, ["adjective", "particle"], "review", "adjective vs discourse particle ('bueno, pues...')"),
    ("bien", None, ["adverb", "noun"], None, ["adverb", "noun"], "review", "adverb 'well' vs noun 'el bien' (good/property)"),
    ("bien", "el bien y el mal", ["adverb", "noun"], "noun", ["noun"], "accept", "noun use with article"),
    ("mañana", None, ["adverb", "noun"], None, ["adverb", "noun"], "review", "tomorrow (adv) vs morning (noun)"),
    ("mañana", "la mañana", ["adverb", "noun"], "noun", ["noun"], "accept", "noun use with article"),
    ("tarde", None, ["adverb", "noun", "adjective"], None, ["adverb", "noun", "adjective"], "review", "late / afternoon / tardy-category ambiguity"),
    ("bajo", None, ["adjective", "preposition", "adverb"], None, ["adjective", "preposition", "adverb"], "review", "short (adj) vs under (prep) vs quietly (adv)"),
    ("bajo", "bajo la mesa", ["adjective", "preposition"], "preposition", ["preposition"], "accept", "locative preposition"),
    ("claro", None, ["adjective", "adverb"], None, ["adjective", "adverb"], "review", "clear (adj) vs clearly/of-course (adv)"),
    ("claro", "habla claro", ["adjective", "adverb"], "adverb", ["adverb"], "accept", "adverbial use modifying verb"),
    ("todo", None, ["determiner", "pronoun", "adjective"], None, ["determiner", "pronoun", "adjective"], "review", "all/everything category varies by construction"),
    ("uno", None, ["numeral", "pronoun", "article"], None, ["numeral", "pronoun", "article"], "review", "one: numeral vs pronoun vs indefinite article"),
    ("papa", None, ["noun"], None, ["noun"], "review", "noun either way, but potato vs pope senses split translations"),
    ("medio", None, ["adjective", "noun", "adverb"], None, ["adjective", "noun", "adverb"], "review", "half/middle/means categories all live"),
]

# Hand-labeled ambiguous suitability cases:
# (word, category, paradigm, translation_present, blueprint, band, reason)
AMBIGUOUS_SUITABILITY = [
    ("banco", "noun", "gendered", True, bp("translationMatch"), "review", "sense unresolved (bench/bank): translations would collide on one row"),
    ("capital", "noun", "gendered", True, bp("translationMatch"), "review", "two noun senses with disjoint translations"),
    ("coma", "noun", "gendered", True, bp("translationMatch"), "review", "sense unresolved (pause vs 3sg comer)"),
    ("soler", "verb", "defective", True, bp_table_match(VERBOSE["soler"]), "review", "near-defective: commonly taught as present-tense only; paradigm completeness debatable"),
    ("problema", "noun", "gendered_irregular", True, bp_table_match(VERBOSE["problema"]), "review", "exceptional masculine gender despite -a ending needs care"),
    ("flor", "noun", "plural_es", True, bp("wordTransformation"), "review", "plural in -es vs regular -s blueprint"),
    ("llover", "verb", "defective", True, bp("sentenceGapChoice"), "accept", "defective verbs remain suitable for sentence kinds (3rd person only)"),
    ("ser", "verb", "suppletive", True, bp_table_match(VERBOSE["ser"]), "accept", "suppletive verb gets its own highly-irregular table, never excluded (§11.7)"),
    ("dormir", "verb", "stem_ue", True, bp_table_match(VERBOSE["dormir"]), "accept", "o>ue stem-changing table is this verb's own paradigm"),
    ("dormir", "verb", "stem_ue", True,
     blueprint("table", "verb_regular_ar_present", "Present table — verb_regular_ar_present", "Regular -ar present paradigm."),
     "skip", "dormir is -ir stem-changing, not regular -ar"),
]


def main():
    cases = []
    for w in VERBOSE.values():
        cases.append(classification_case(w))

    counters = {}
    for w in VERBOSE.values():
        if w["category"] in LIGHT_CATEGORIES:
            # Light-class words are routed deterministically and never reach
            # the suitability decider (plan §4.2); suitability cases for them
            # would test policy recitation, not judgment. They remain covered
            # by classification cases above.
            continue
        patterns = PATTERNS[w["category"]]
        idx = counters.get(w["category"], 0)
        counters[w["category"]] = idx + 1
        for spec in patterns[idx % len(patterns)]:
            b = resolve_bp(spec, w)
            band, reason = suitability_expected(w, b)
            cases.append({
                "id": f"suit-{w['word']}-{b['kind']}-{b['subtype']}",
                "family": "suitability", "source": "inventory",
                "word": w["word"], "word_category": w["category"],
                "properties": {"paradigm": w["paradigm"], "translation_present": w["translation_present"],
                               "gloss": w["gloss"]},
                "blueprint": b, "expected_band": band, "label_reason": reason,
            })

    for i, (word, ctx, cands, expected, acceptable, band, reason) in enumerate(AMBIGUOUS_CLASSIFICATION):
        cases.append({
            "id": f"amb-class-{i}-{word}-{'noctx' if ctx is None else 'ctx'}",
            "family": "classification", "source": "ambiguous",
            "word": word, "context": ctx, "candidates": cands,
            "expected_category": expected, "expected_band": band,
            "acceptable_categories": acceptable, "label_reason": reason,
            "properties": {"paradigm": None, "translation_present": None, "gloss": None},
        })

    for word, cat, paradigm, translation, b, band, reason in AMBIGUOUS_SUITABILITY:
        cases.append({
            "id": f"amb-suit-{word}-{b['kind']}-{b['subtype']}",
            "family": "suitability", "source": "ambiguous",
            "word": word, "word_category": cat,
            "properties": {"paradigm": paradigm, "translation_present": translation, "gloss": None},
            "blueprint": b, "expected_band": band, "label_reason": reason,
        })

    payload = {
        "meta": {
            "status": "provisional — labels generated from declared word properties by "
                      "scripts/generate_decision_golden_set.py; pending admin review",
            "bands": {"accept": ">=0.9", "review": "0.5-0.9 or close margin", "skip": "<0.5"},
            "counts": {},
        },
        "cases": cases,
    }
    counts = {}
    for c in cases:
        key = f"{c['family']}/{c['expected_band']}"
        counts[key] = counts.get(key, 0) + 1
    payload["meta"]["counts"] = dict(sorted(counts.items()))
    payload["meta"]["total"] = len(cases)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {len(cases)} cases to {OUT}")
    for k, v in payload["meta"]["counts"].items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
