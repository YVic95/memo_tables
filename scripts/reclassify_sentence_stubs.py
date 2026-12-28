"""Reclassify misfiled sentence-stub words in the local database.

The junk rows were created 2026-12-25/26 when sentence persistence filed
unknown tokens under the parent word's category (verb) — see
services/sentence_persistence.py. For each affected stub this script runs
the Step-2 decider classification in its original sentence context
(stored on the stub task afterwards, so the later full pipeline run
reuses it and skips re-classifying), then renames/re-files the row to the
decided category, merging into an existing correct row when one exists.

Dry-run by default; pass --apply to write. The decider verdict is applied
when available; the curated expectation in JUNK is only a fallback and a
sanity check printed beside it.
"""

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy import inspect, text  # noqa: E402

from database import SessionLocal  # noqa: E402
from models.language import Language  # noqa: E402
import importlib  # noqa: E402
import pkgutil  # noqa: E402

import models as _models_pkg  # noqa: E402,F401

for _m in pkgutil.iter_modules(_models_pkg.__path__):  # register all tables (decision-log FKs)
    importlib.import_module(f"models.{_m.name}")
from models.word_categories import WordCategory  # noqa: E402
from services.word_classification import classify_word  # noqa: E402

# old DB text -> (correct lemma text, expected category slug)
JUNK = {
    "agua": ("agua", "noun"),
    "amigos": ("amigo", "noun"),
    "Aprendo": ("aprender", "verb"),
    "caliente": ("caliente", "adjective"),
    "calma": ("calma", "noun"),
    "Camino": ("camino", "noun"),
    "cuidado": ("cuidado", "noun"),
    "día": ("día", "noun"),
    "días": ("día", "noun"),
    "Entró": ("entrar", "verb"),
    "escuela": ("escuela", "noun"),
    "español": ("español", "noun"),
    "fría": ("frío", "adjective"),
    "jabón": ("jabón", "noun"),
    "música": ("música", "noun"),
    "Pasamos": ("pasar", "verb"),
    "siempre": ("siempre", "adverb"),
}

REPORT_KEYS = ("primary_slug", "status", "candidates", "primary",
               "top_probability", "margin", "language_check")


def _base_word_ref_tables(db):
    inspector = inspect(db.get_bind())
    tables = []
    for table in inspector.get_table_names():
        if table == "base_words":
            continue
        cols = [c["name"] for c in inspector.get_columns(table)]
        if "base_word_id" in cols:
            tables.append(table)
    return tables


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write changes (default: dry-run)")
    args = ap.parse_args()

    db = SessionLocal()
    es = db.query(Language).filter_by(code="es").one()
    es_id = es.id
    cats = {c.slug: c.id for c in db.query(WordCategory).all()}
    ref_tables = _base_word_ref_tables(db)
    en = db.query(Language).filter_by(code="en").first()
    en_id = en.id if en else None

    changed = 0
    for old_text, (new_text, expected_slug) in JUNK.items():
        row = db.execute(
            text("SELECT id, word_category_id, sense_hint FROM base_words "
                 "WHERE language_id=:lang AND text=:t"),
            {"lang": es_id, "t": old_text},
        ).mappings().first()
        if row is None:
            print(f"{old_text}: NOT FOUND (skipped)")
            continue
        task = db.execute(
            text("SELECT id, details, reason FROM word_tasks WHERE base_word_id=:wid "
                 "ORDER BY updated_at DESC LIMIT 1"),
            {"wid": row["id"]},
        ).mappings().first()
        context = task["reason"] if task else None

        verdict_slug, report = expected_slug, None
        try:
            full = classify_word(
                db, new_text, language_id=es_id,
                native_language_id=en_id,
                context_sentence=context, log_decisions=True,
            )
            if full.get("primary_slug") and (
                full.get("status") == "confident" or full["primary_slug"] == expected_slug
            ):
                verdict_slug = full["primary_slug"]
            report = {k: full.get(k) for k in REPORT_KEYS if k in full}
            source = f"decider ({full.get('status')}, p={full.get('top_probability')})"
        except Exception as exc:  # decider unavailable: curated fallback
            db.rollback()
            source = f"curated fallback (decider failed: {type(exc).__name__}: {exc})"
        flag = "" if verdict_slug == expected_slug else f"  [MISMATCH vs expected {expected_slug}]"
        print(f"{old_text} -> {new_text}/{verdict_slug} [{source}]{flag}")

        target = db.execute(
            text("SELECT id FROM base_words WHERE language_id=:lang AND text=:t "
                 "AND word_category_id=:cat AND sense_hint=:sense"),
            {"lang": es_id, "t": new_text, "cat": cats[verdict_slug],
             "sense": row["sense_hint"]},
        ).mappings().first()
        refs = {}
        for t in ref_tables:
            n = db.execute(text(f"SELECT count(*) FROM {t} WHERE base_word_id=:wid"),
                           {"wid": row["id"]}).scalar()
            if n:
                refs[t] = n
        action = "merge into existing" if target else "rename/re-file"
        print(f"    {action}; references: {refs}")
        if not args.apply:
            continue

        if target is not None:
            for t, n in refs.items():
                if t == "word_tasks":
                    has_pending = db.execute(
                        text("SELECT count(*) FROM word_tasks WHERE base_word_id=:wid "
                             "AND trigger='sentence_stub' AND status='pending'"),
                        {"wid": target["id"]},
                    ).scalar()
                    if has_pending:
                        db.execute(text("DELETE FROM word_tasks WHERE base_word_id=:wid"),
                                   {"wid": row["id"]})
                        print("    deleted duplicate pending stub task")
                        continue
                db.execute(text(f"UPDATE {t} SET base_word_id=:new WHERE base_word_id=:old"),
                           {"new": target["id"], "old": row["id"]})
            db.execute(text("DELETE FROM base_words WHERE id=:wid"), {"wid": row["id"]})
        else:
            db.execute(
                text("UPDATE base_words SET text=:t, word_category_id=:cat WHERE id=:wid"),
                {"t": new_text, "cat": cats[verdict_slug], "wid": row["id"]},
            )
            if task is not None:
                details = dict(task["details"] or {})
                details["classification"] = report
                details["category_source"] = "classifier"
                details["reclassified_from"] = old_text
                db.execute(
                    text("UPDATE word_tasks SET suggested_category_id=:cat, details=CAST(:d AS jsonb) "
                         "WHERE id=:iid"),
                    {"cat": cats[verdict_slug], "d": json.dumps(details), "iid": task["id"]},
                )
        db.commit()
        changed += 1

    print(f"\n{'APPLIED' if args.apply else 'DRY-RUN'}: {changed if args.apply else len(JUNK)} entr"
          f"{'ies changed' if args.apply else 'ies would be processed'}")
    db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
