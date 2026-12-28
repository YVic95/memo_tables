from datetime import datetime, timezone

import pytest
from sqlalchemy.exc import IntegrityError

from models.waiting_list_rate_limit_counters import WaitingListRateLimitCounter


def test_rate_limit_counter_persists_hashed_subject_and_default_count(db_session):
    counter = WaitingListRateLimitCounter(
        subject_hash="a" * 64,
        kind="ip",
        window_start=datetime(2026, 12, 25, tzinfo=timezone.utc),
    )

    db_session.add(counter)
    db_session.commit()
    db_session.refresh(counter)

    assert counter.subject_hash == "a" * 64
    assert counter.kind == "ip"
    # SQLite drops timezone metadata from DateTime(timezone=True) values.
    assert counter.window_start == datetime(2026, 12, 25)
    assert counter.count == 0


def test_rate_limit_counter_rejects_unknown_kind(db_session):
    db_session.add(
        WaitingListRateLimitCounter(
            subject_hash="a" * 64,
            kind="device",
            window_start=datetime(2026, 12, 25, tzinfo=timezone.utc),
        )
    )

    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_rate_limit_counter_rejects_negative_count(db_session):
    db_session.add(
        WaitingListRateLimitCounter(
            subject_hash="a" * 64,
            kind="ip",
            window_start=datetime(2026, 12, 25, tzinfo=timezone.utc),
            count=-1,
        )
    )

    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_rate_limit_counter_rejects_duplicate_window_key(db_session):
    window_start = datetime(2026, 12, 25, tzinfo=timezone.utc)
    db_session.add_all(
        [
            WaitingListRateLimitCounter(
                subject_hash="a" * 64,
                kind="ip",
                window_start=window_start,
            ),
            WaitingListRateLimitCounter(
                subject_hash="a" * 64,
                kind="ip",
                window_start=window_start,
            ),
        ]
    )

    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_rate_limit_counter_allows_same_subject_in_different_windows(db_session):
    db_session.add_all(
        [
            WaitingListRateLimitCounter(
                subject_hash="a" * 64,
                kind="ip",
                window_start=datetime(2026, 12, 25, tzinfo=timezone.utc),
            ),
            WaitingListRateLimitCounter(
                subject_hash="a" * 64,
                kind="ip",
                window_start=datetime(2026, 12, 26, tzinfo=timezone.utc),
            ),
        ]
    )

    db_session.commit()

    assert db_session.query(WaitingListRateLimitCounter).count() == 2
