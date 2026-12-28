"""Idempotently seed the bundled Spanish ingestion profile after languages exist."""

import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy.orm import Session

from database import SessionLocal
from models.language import Language
from models.language_ingestion_profiles import LanguageIngestionProfile


def seed(db: Session) -> bool:
    languages = db.query(Language).filter_by(code="es").all()
    if not languages:
        return False
    if len(languages) != 1:
        raise RuntimeError(f"Expected at most one Spanish language row, found {len(languages)}")
    if db.query(LanguageIngestionProfile).filter_by(language_id=languages[0].id).first():
        return False
    source = Path(__file__).resolve().parents[1] / "data" / "language-ingestion-profile-es.json"
    payload = json.loads(source.read_text(encoding="utf-8"))
    db.add(LanguageIngestionProfile(language_id=languages[0].id, **payload))
    db.commit()
    return True


if __name__ == "__main__":
    with SessionLocal() as session:
        print("Seeded Spanish ingestion profile" if seed(session) else "Spanish profile already exists")
