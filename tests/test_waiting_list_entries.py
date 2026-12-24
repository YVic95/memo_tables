import pytest
from sqlalchemy.exc import IntegrityError

from models.waiting_list_entries import WaitingListEntry


def test_waiting_list_entry_persists_with_defaults(db_session):
    entry = WaitingListEntry(
        email="Alice@Example.com",
        privacy_version="2026-12-23",
    )

    db_session.add(entry)
    db_session.commit()
    db_session.refresh(entry)

    assert entry.id is not None
    # Stored as-entered, not normalized.
    assert entry.email == "Alice@Example.com"
    assert entry.first_name is None
    assert entry.privacy_version == "2026-12-23"
    assert entry.created_at is not None
    assert entry.updated_at is not None
    assert entry.unsubscribed_at is None
    assert db_session.query(WaitingListEntry).count() == 1


@pytest.mark.parametrize("email", ["", "   ", "alice.example.com"])
def test_invalid_email_is_rejected(db_session, email):
    db_session.add(
        WaitingListEntry(email=email, privacy_version="2026-12-23")
    )

    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


@pytest.mark.parametrize("first_name", ["", "   "])
def test_blank_first_name_is_rejected(db_session, first_name):
    db_session.add(
        WaitingListEntry(
            email="alice@example.com",
            first_name=first_name,
            privacy_version="2026-12-23",
        )
    )

    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


@pytest.mark.parametrize(
    "privacy_version", ["2026-12-2", "2026-12-023", "          "]
)
def test_privacy_version_must_have_trimmed_length_10(db_session, privacy_version):
    db_session.add(
        WaitingListEntry(
            email="alice@example.com",
            privacy_version=privacy_version,
        )
    )

    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


@pytest.mark.parametrize(
    "duplicate_email",
    ["Alice@Example.com", "ALICE@EXAMPLE.COM", " alice@example.com ", "alice@example.com"],
)
def test_duplicate_normalized_email_is_rejected(db_session, duplicate_email):
    db_session.add(
        WaitingListEntry(
            email="alice@example.com",
            privacy_version="2026-12-23",
        )
    )
    db_session.commit()

    db_session.add(
        WaitingListEntry(
            email=duplicate_email,
            privacy_version="2026-12-23",
        )
    )

    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()
