"""Live-Postgres verification for the waitlist table, RPC, and RLS (#98).

This is the gated counterpart to `tests/test_waiting_list_entries.py` (the
SQLite model tests) and follows the opt-in pattern of
`tests/test_alembic_migrations.py`: skipped by default, and with
`WAITING_LIST_LIVE_CHECK=1` it builds a disposable database on the local
Supabase Postgres, runs the Alembic migrations plus the waitlist Supabase
migrations, and exercises the resulting schema as the real `anon`,
`authenticated`, and `service_role` roles. The disposable database is dropped
on the way out, so nothing the dev stack owns is read or written.

The SQLite suite cannot see any of this: row-level security, privilege
grants, the SECURITY DEFINER signup RPC, and the `updated_at` trigger only
exist in Postgres.
"""

import json
import os
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests._live_postgres import disposable_postgres, leaving_host_logging_alone

ALEMBIC_INI = "alembic.ini"
DISPOSABLE_DATABASE = "memo_tables_waiting_list_test"

REPO_ROOT = Path(__file__).resolve().parent.parent
SUPABASE_RLS_MIGRATION = (
    REPO_ROOT / "supabase/migrations/20261224000001_rls_waiting_list_entries.sql"
)
SUPABASE_WAITING_LIST_MIGRATIONS = (
    SUPABASE_RLS_MIGRATION,
    REPO_ROOT / "supabase/migrations/20261224000002_signup_waiting_list_entry.sql",
    REPO_ROOT / "supabase/migrations/20261224000003_waiting_list_signup_origin_guard.sql",
    REPO_ROOT / "supabase/migrations/20261229000001_waiting_list_double_opt_in_rpcs.sql",
    REPO_ROOT / "supabase/migrations/20261230000001_revoke_anon_waiting_list_signup.sql",
)

READ_POLICY = "memo_tables_read_admin_waiting_list_entries"
WRITE_POLICY = "memo_tables_write_admin_waiting_list_entries"
FUNCTION_SIGNATURE = "public.signup_waiting_list_entry(text, text, text, text)"

ADMIN_CLAIMS = {"role": "admin"}
NON_ADMIN_CLAIMS = {"role": "authenticated"}


@dataclass(frozen=True)
class SignupRequest:
    """One signup RPC call's arguments, travelling together through helpers."""

    email: str
    first_name: str | None
    privacy_version: str | None
    confirmation_token_hash: str | None = None

PRIVACY_V1 = "2026-12-23"
PRIVACY_V2 = "2027-01-15"

# `now()` is the transaction timestamp, so updated_at assertions sleep
# briefly between transactions to guarantee the clock has moved.
UPDATED_AT_TICK_SECONDS = 0.02

# The revision the waiting-list migration builds on (its down_revision);
# the fixture upgrades this far before applying the Supabase migrations.
PRE_WAITING_LIST_REVISION = "a5c8e2d7b941"


@pytest.fixture(scope="module")
def waiting_list_postgres():
    """A disposable Postgres with every migration applied, RPC included.

    Module-scoped so the Alembic upgrades run once for the whole file;
    the per-test fixture below truncates the table between tests. The JWT
    stub reads its claims from a transaction-local setting
    (`app.jwt_claims`) so individual tests can act as an admin or as a
    plain authenticated user.
    """
    if os.environ.get("WAITING_LIST_LIVE_CHECK") != "1":
        pytest.skip(
            "set WAITING_LIST_LIVE_CHECK=1 to verify the waitlist against"
            " local Postgres"
        )

    with disposable_postgres(
        DISPOSABLE_DATABASE,
        auth_statements=(
            "create or replace function auth.jwt() returns jsonb "
            "language sql stable as $$ "
            "select coalesce("
            "nullif(current_setting('app.jwt_claims', true), '')::jsonb, "
            "'{}'::jsonb) $$",
        ),
    ) as engine:
        with engine.begin() as connection:
            # The Supabase roles exist cluster-wide, but a fresh database
            # has none of Supabase's schema grants or default privileges.
            # Grant schema usage so role switches fail on table/function
            # privileges (what is under test), not on touching the schema.
            connection.execute(
                text("grant usage on schema public to anon, authenticated")
            )
            connection.execute(
                text("grant usage on schema auth to anon, authenticated")
            )
            # Mirror Supabase's default privileges for tables created by
            # this role: login roles get DML on new public tables. The
            # waiting-list migration then revokes anon again (its
            # backstop), so the admin tests exercise the RLS policies —
            # not missing grants — and a lost revoke would surface as
            # anon table access below.
            connection.execute(
                text(
                    "alter default privileges in schema public"
                    " grant select, insert, update, delete on tables"
                    " to anon, authenticated"
                )
            )

        # Mirror scripts/migrate.sh ordering on a fresh stack: Supabase
        # migrations run before Alembic creates the table. Upgrade to the
        # waiting-list revision's parent, apply the Supabase files (the
        # RLS file guard-skips its table-less stack, and the RPC creates
        # fine because PL/pgSQL bodies are not validated at CREATE time),
        # then upgrade the rest — the Alembic backstop creates the table,
        # policies, and trigger.
        with leaving_host_logging_alone():
            command.upgrade(Config(ALEMBIC_INI), PRE_WAITING_LIST_REVISION)

        # The origin-guard migration registers its function on the
        # cluster-wide `authenticator` role (Postgres roles are not
        # per-database). Capture any pre-existing registration so the
        # teardown can restore it instead of blindly resetting: on a
        # migrated dev stack the guard must stay registered in the dev
        # database, while on an unmigrated one the test's registration
        # (pointing at a function that only exists in the disposable
        # database) must be undone.
        with engine.connect() as connection:
            rolconfig = _authenticator_rolconfig(connection)
        previous_pre_request = next(
            (
                entry.split("=", 1)[1]
                for entry in rolconfig or []
                if entry.startswith("pgrst.db_pre_request=")
            ),
            None,
        )

        with engine.begin() as connection:
            for migration in SUPABASE_WAITING_LIST_MIGRATIONS:
                connection.exec_driver_sql(migration.read_text())

        with leaving_host_logging_alone():
            command.upgrade(Config(ALEMBIC_INI), "head")

        try:
            yield engine
        finally:
            with engine.begin() as connection:
                if previous_pre_request is None:
                    connection.exec_driver_sql(
                        "alter role authenticator reset pgrst.db_pre_request"
                    )
                else:
                    connection.exec_driver_sql(
                        "alter role authenticator set pgrst.db_pre_request"
                        f" = '{previous_pre_request.replace(chr(39), chr(39) * 2)}'"
                    )
                connection.exec_driver_sql("notify pgrst, 'reload config'")


def _authenticator_rolconfig(connection):
    """The `authenticator` role's config entries (PostgREST reads its
    `pgrst.*` settings from here)."""
    return connection.execute(
        text("select rolconfig from pg_roles where rolname = 'authenticator'")
    ).scalar_one()


@pytest.fixture()
def waiting_list_engine(waiting_list_postgres):
    """The migrated engine, with the table emptied for this test."""
    with waiting_list_postgres.begin() as connection:
        connection.execute(text("truncate public.waiting_list_rate_limit_counters"))
        connection.execute(text("truncate public.waiting_list_entries"))
    return waiting_list_postgres


def _signup_as_anon(engine, signup: SignupRequest):
    """Call the signup RPC as `anon` and return its `(id, status)` row."""
    with engine.begin() as connection:
        connection.execute(text("set local role anon"))
        return connection.execute(
            text(
                "select id, status from public.signup_waiting_list_entry("
                ":email, :first_name, :privacy_version, :token_hash)"
            ),
            {
                "email": signup.email,
                "first_name": signup.first_name,
                "privacy_version": signup.privacy_version,
                "token_hash": signup.confirmation_token_hash,
            },
        ).one()


@contextmanager
def _service_role_connection(engine):
    """Yield a transaction executing as `service_role`."""
    with engine.begin() as connection:
        connection.execute(text("set local role service_role"))
        yield connection


def _signup_as_service_role(engine, signup: SignupRequest):
    """Call the signup RPC as `service_role`."""
    with _service_role_connection(engine) as connection:
        return connection.execute(
            text(
                "select id, status from public.signup_waiting_list_entry("
                "p_email => :email, p_first_name => :first_name, "
                "p_privacy_version => :privacy_version, "
                "p_confirmation_token_hash => :token_hash)"
            ),
            {
                "email": signup.email,
                "first_name": signup.first_name,
                "privacy_version": signup.privacy_version,
                "token_hash": signup.confirmation_token_hash,
            },
        ).one()


def _confirm_as_service_role(engine, token_hash):
    """Call the confirmation RPC as `service_role` and return its status."""
    with _service_role_connection(engine) as connection:
        return connection.execute(
            text(
                "select status from public.confirm_waiting_list_entry("
                "p_confirmation_token_hash => :token_hash)"
            ),
            {"token_hash": token_hash},
        ).scalar_one()


def _rate_limit_as_service_role(
    engine, subject_hash, kind, limit, window_start
):
    """Call the rate-limit RPC as `service_role` and return its result."""
    with _service_role_connection(engine) as connection:
        return connection.execute(
            text(
                "select allowed, current_count "
                "from public.check_and_increment_waiting_list_rate_limit("
                "p_subject_hash => :subject_hash, p_kind => :kind, "
                "p_limit => :limit, p_window_start => :window_start)"
            ),
            {
                "subject_hash": subject_hash,
                "kind": kind,
                "limit": limit,
                "window_start": window_start,
            },
        ).one()


def _signup_as_service_role_omitting_first_name(engine, email, privacy_version):
    """Call as `service_role` via `p_first_name` DEFAULT, not an explicit NULL."""
    with engine.begin() as connection:
        connection.execute(text("set local role service_role"))
        return connection.execute(
            text(
                "select id, status from public.signup_waiting_list_entry("
                "p_email => :email, p_privacy_version => :privacy_version)"
            ),
            {"email": email, "privacy_version": privacy_version},
        ).one()


def _stored_entry(engine, email):
    """Read a stored row as the owner, bypassing RLS (verification only)."""
    with engine.connect() as connection:
        return connection.execute(
            text(
                "select id, email, first_name, privacy_version, created_at,"
                " updated_at, unsubscribed_at, confirmation_token_hash,"
                " token_expires_at, confirmed_at"
                " from public.waiting_list_entries"
                " where lower(trim(email)) = lower(trim(:email))"
            ),
            {"email": email},
        ).mappings().one_or_none()


def _seed_entry(engine, email="alice@example.com", first_name="Alice"):
    """Insert one row directly as the owner and return the stored row."""
    with engine.begin() as connection:
        # The migrated table has no id server default (the RPC supplies
        # gen_random_uuid() itself), so direct inserts must provide one.
        connection.execute(
            text(
                "insert into public.waiting_list_entries"
                " (id, email, first_name, privacy_version)"
                " values (:id, :email, :first_name, :privacy_version)"
            ),
            {
                "id": uuid.uuid4(),
                "email": email,
                "first_name": first_name,
                "privacy_version": PRIVACY_V1,
            },
        )
    return _stored_entry(engine, email)


@contextmanager
def _act_as_authenticated(engine, claims):
    """Yield a transaction as `authenticated` carrying the given JWT claims."""
    with engine.begin() as connection:
        connection.execute(text("set local role authenticated"))
        connection.execute(
            text("select set_config('app.jwt_claims', :claims, true)"),
            {"claims": json.dumps(claims)},
        )
        yield connection


def _set_unsubscribed_as_authenticated(engine, entry_id, claims):
    """Unsubscribe one row as `authenticated`; return the UPDATE rowcount."""
    with _act_as_authenticated(engine, claims) as connection:
        result = connection.execute(
            text(
                "update public.waiting_list_entries"
                " set unsubscribed_at = now() where id = :id"
            ),
            {"id": entry_id},
        )
        return result.rowcount


def _policy_definitions(engine):
    """All policies on the table as comparable (name, roles, cmd, expressions)."""
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "select policyname, roles, cmd, qual, with_check"
                " from pg_policies where schemaname = 'public'"
                " and tablename = 'waiting_list_entries'"
            )
        ).all()
    return {
        (row.policyname, tuple(row.roles), row.cmd, row.qual, row.with_check)
        for row in rows
    }


class TestSchemaAndPolicies:
    def test_table_exists_with_rls_and_exactly_the_admin_policies(self, waiting_list_engine):
        with waiting_list_engine.connect() as connection:
            assert connection.execute(
                text("select to_regclass('public.waiting_list_entries')")
            ).scalar_one() is not None
            assert connection.execute(
                text(
                    "select relrowsecurity from pg_class "
                    "where oid = 'public.waiting_list_entries'::regclass"
                )
            ).scalar_one()

            policies = connection.execute(
                text(
                    "select policyname, roles, cmd, qual, with_check"
                    " from pg_policies where schemaname = 'public'"
                    " and tablename = 'waiting_list_entries'"
                )
            ).all()
            by_name = {row.policyname: row for row in policies}

            # Exactly the two admin policies from #96 — no anon policy, and
            # no authenticated-read policy: emails are PII.
            assert set(by_name) == {READ_POLICY, WRITE_POLICY}
            assert by_name[READ_POLICY].roles == ["authenticated"]
            assert by_name[READ_POLICY].cmd == "SELECT"
            assert by_name[WRITE_POLICY].roles == ["authenticated"]
            assert by_name[WRITE_POLICY].cmd == "ALL"
            assert all("anon" not in row.roles for row in policies)

            # Both policies gate on the admin JWT claim, including the
            # write policy's WITH CHECK (behaviorally pinned by the
            # INSERT assertions in TestAdminPolicyPath as well).
            assert "admin" in by_name[READ_POLICY].qual
            assert "admin" in by_name[WRITE_POLICY].qual
            assert "admin" in by_name[WRITE_POLICY].with_check

            # The migration revokes anon despite the harness's Supabase-
            # style default privileges: anon holds no table privilege.
            for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                assert not connection.execute(
                    text(
                        "select has_table_privilege('anon',"
                        " 'public.waiting_list_entries', :privilege)"
                    ),
                    {"privilege": privilege},
                ).scalar_one()

    def test_signup_rpc_is_granted_to_service_role_only(
        self, waiting_list_engine
    ):
        with waiting_list_engine.connect() as connection:
            (
                anon_granted,
                authenticated_granted,
                service_role_granted,
                public_granted,
            ) = connection.execute(
                text(
                    "select has_function_privilege('anon', :signature, 'EXECUTE'),"
                    " has_function_privilege('authenticated', :signature, 'EXECUTE'),"
                    " has_function_privilege('service_role', :signature, 'EXECUTE'),"
                    " has_function_privilege('public', :signature, 'EXECUTE')"
                ),
                {"signature": FUNCTION_SIGNATURE},
            ).one()

        assert not anon_granted
        assert not authenticated_granted
        assert service_role_granted
        assert not public_granted

    @pytest.mark.parametrize(
        "signature",
        [
            "public.confirm_waiting_list_entry(text)",
            "public.check_and_increment_waiting_list_rate_limit(text, text, integer, timestamp with time zone)",
        ],
    )
    def test_new_rpcs_are_service_role_only(self, waiting_list_engine, signature):
        with waiting_list_engine.connect() as connection:
            grants = connection.execute(
                text(
                    "select has_function_privilege('anon', :signature, 'EXECUTE'),"
                    " has_function_privilege('authenticated', :signature, 'EXECUTE'),"
                    " has_function_privilege('service_role', :signature, 'EXECUTE'),"
                    " has_function_privilege('public', :signature, 'EXECUTE')"
                ),
                {"signature": signature},
            ).one()

        anon_granted, authenticated_granted, service_role_granted, public_granted = grants
        assert not anon_granted
        assert not authenticated_granted
        assert service_role_granted
        assert not public_granted

    def test_supabase_rls_migration_creates_the_same_policies(self, waiting_list_engine):
        # The fixture's fresh-stack order guard-skips the Supabase RLS
        # file (the table did not exist yet), so its CREATE POLICY branch
        # never runs there — the Alembic backstop created the policies.
        # Drop them and re-apply the file to prove the two definitions
        # agree exactly; a divergence in either file then fails here.
        before = _policy_definitions(waiting_list_engine)
        assert before

        with waiting_list_engine.begin() as connection:
            connection.execute(
                text(
                    f"drop policy {WRITE_POLICY}"
                    " on public.waiting_list_entries"
                )
            )
            connection.execute(
                text(f"drop policy {READ_POLICY} on public.waiting_list_entries")
            )
            connection.exec_driver_sql(SUPABASE_RLS_MIGRATION.read_text())

        assert _policy_definitions(waiting_list_engine) == before


class TestAnonTableAccessDenied:
    @pytest.mark.parametrize(
        "statement",
        [
            "select id from public.waiting_list_entries",
            "insert into public.waiting_list_entries"
            " (email, privacy_version) values ('mallory@example.com', '2026-12-23')",
            "update public.waiting_list_entries set first_name = 'Mallory'",
            "delete from public.waiting_list_entries",
        ],
        ids=["select", "insert", "update", "delete"],
    )
    def test_anon_has_no_direct_table_access(self, waiting_list_engine, statement):
        _seed_entry(waiting_list_engine)

        with pytest.raises(DBAPIError) as error:
            with waiting_list_engine.begin() as connection:
                connection.execute(text("set local role anon"))
                connection.execute(text(statement))

        assert "permission denied" in str(error.value).lower()


class TestSignupRpcAnonPermission:
    def test_anon_cannot_call_signup_rpc_or_create_entry(self, waiting_list_engine):
        with pytest.raises(DBAPIError) as error:
            _signup_as_anon(
                waiting_list_engine,
                SignupRequest("alice@example.com", "Alice", PRIVACY_V1, "a" * 64),
            )

        assert "permission denied" in str(error.value).lower()
        assert _stored_entry(waiting_list_engine, "alice@example.com") is None


class TestSignupRpcAsServiceRole:
    def test_first_signup_creates_pending_entry(self, waiting_list_engine):
        entry_id, status = _signup_as_service_role(
            waiting_list_engine,
            SignupRequest("Alice@Example.com", "  Alice  ", PRIVACY_V1, "a" * 64),
        )

        assert status == "pending_created"
        assert entry_id is not None

        stored = _stored_entry(waiting_list_engine, "alice@example.com")
        assert stored["id"] == entry_id
        # Email is stored as entered (trimmed, case preserved); the name
        # is stored trimmed.
        assert stored["email"] == "Alice@Example.com"
        assert stored["first_name"] == "Alice"
        assert stored["privacy_version"] == PRIVACY_V1
        assert stored["unsubscribed_at"] is None
        assert stored["confirmation_token_hash"] == "a" * 64
        assert stored["token_expires_at"] is not None
        assert stored["confirmed_at"] is None
        assert stored["created_at"] is not None
        assert stored["updated_at"] >= stored["created_at"]

    @pytest.mark.parametrize(
        "first_name", [None, "", "   "], ids=["null", "empty", "blank"]
    )
    def test_blank_first_name_is_stored_as_null(self, waiting_list_engine, first_name):
        _signup_as_service_role(
            waiting_list_engine,
            SignupRequest("bob@example.com", first_name, PRIVACY_V1),
        )

        assert _stored_entry(waiting_list_engine, "bob@example.com")["first_name"] is None

    def test_omitted_first_name_argument_is_stored_as_null(self, waiting_list_engine):
        # Exercises the p_first_name DEFAULT itself, not an explicit NULL.
        _entry_id, status = _signup_as_service_role_omitting_first_name(
            waiting_list_engine, "bob@example.com", PRIVACY_V1
        )

        assert status == "pending_created"
        assert _stored_entry(waiting_list_engine, "bob@example.com")["first_name"] is None

    def test_duplicate_pending_signup_updates_fields_and_rotates_token(
        self, waiting_list_engine
    ):
        entry_id, status = _signup_as_service_role(
            waiting_list_engine,
            SignupRequest("alice@example.com", "Alice", PRIVACY_V1, "a" * 64),
        )
        assert status == "pending_created"
        initial_entry = _stored_entry(waiting_list_engine, "alice@example.com")

        # Same mailbox with different case/whitespace: privacy_version and
        # token rotate, the blank name preserves the stored name, created_at
        # is untouched, and updated_at advances.
        time.sleep(UPDATED_AT_TICK_SECONDS)
        duplicate_id, status = _signup_as_service_role(
            waiting_list_engine,
            SignupRequest(" ALICE@example.com ", None, PRIVACY_V2, "b" * 64),
        )

        assert status == "pending_resent"
        assert duplicate_id == entry_id
        after_duplicate = _stored_entry(waiting_list_engine, "alice@example.com")
        assert after_duplicate["privacy_version"] == PRIVACY_V2
        assert after_duplicate["first_name"] == "Alice"
        assert after_duplicate["confirmation_token_hash"] == "b" * 64
        assert after_duplicate["token_expires_at"] > initial_entry["token_expires_at"]
        assert after_duplicate["created_at"] == initial_entry["created_at"]
        assert after_duplicate["updated_at"] > initial_entry["updated_at"]

        # A provided name replaces the stored one.
        time.sleep(UPDATED_AT_TICK_SECONDS)
        again_id, status = _signup_as_service_role(
            waiting_list_engine,
            SignupRequest("alice@example.com", " Alicia ", PRIVACY_V2, "c" * 64),
        )

        assert status == "pending_resent"
        assert again_id == entry_id
        after_rename = _stored_entry(waiting_list_engine, "alice@example.com")
        assert after_rename["first_name"] == "Alicia"
        assert after_rename["confirmation_token_hash"] == "c" * 64
        assert after_rename["token_expires_at"] > after_duplicate["updated_at"]
        assert after_rename["created_at"] == initial_entry["created_at"]
        assert after_rename["updated_at"] > after_duplicate["updated_at"]

    def test_confirmed_duplicate_signup_leaves_row_untouched(self, waiting_list_engine):
        entry_id, _status = _signup_as_service_role(
            waiting_list_engine,
            SignupRequest("alice@example.com", "Alice", PRIVACY_V1, "a" * 64),
        )
        assert _confirm_as_service_role(waiting_list_engine, "a" * 64) == "confirmed"
        before = _stored_entry(waiting_list_engine, "alice@example.com")

        duplicate_id, status = _signup_as_service_role(
            waiting_list_engine,
            SignupRequest("alice@example.com", "Changed", PRIVACY_V2, "b" * 64),
        )

        assert duplicate_id == entry_id
        assert status == "already_confirmed"
        assert _stored_entry(waiting_list_engine, "alice@example.com") == before

    def test_pending_signup_without_new_token_preserves_existing_token(
        self, waiting_list_engine
    ):
        entry_id, _status = _signup_as_service_role(
            waiting_list_engine,
            SignupRequest("alice@example.com", "Alice", PRIVACY_V1, "a" * 64),
        )
        before = _stored_entry(waiting_list_engine, "alice@example.com")

        updated_id, status = _signup_as_service_role(
            waiting_list_engine,
            SignupRequest("alice@example.com", None, PRIVACY_V2),
        )

        after = _stored_entry(waiting_list_engine, "alice@example.com")
        assert updated_id == entry_id
        assert status == "pending_resent"
        assert after["confirmation_token_hash"] == before["confirmation_token_hash"]
        assert after["token_expires_at"] == before["token_expires_at"]
        assert after["privacy_version"] == PRIVACY_V2

    def test_signup_after_admin_unsubscribe_resubscribes(self, waiting_list_engine):
        entry_id, status = _signup_as_service_role(
            waiting_list_engine,
            SignupRequest("alice@example.com", "Alice", PRIVACY_V1, "a" * 64),
        )
        assert status == "pending_created"
        initial_entry = _stored_entry(waiting_list_engine, "alice@example.com")
        created_at = initial_entry["created_at"]

        rowcount = _set_unsubscribed_as_authenticated(
            waiting_list_engine, entry_id, ADMIN_CLAIMS
        )
        assert rowcount == 1
        unsubscribed = _stored_entry(waiting_list_engine, "alice@example.com")
        assert unsubscribed["unsubscribed_at"] is not None

        time.sleep(UPDATED_AT_TICK_SECONDS)
        again_id, status = _signup_as_service_role(
            waiting_list_engine,
            SignupRequest("alice@example.com", None, PRIVACY_V2),
        )

        assert status == "resubscribe_pending"
        assert again_id == entry_id
        stored = _stored_entry(waiting_list_engine, "alice@example.com")
        assert stored["unsubscribed_at"] == unsubscribed["unsubscribed_at"]
        assert stored["privacy_version"] == PRIVACY_V2
        assert stored["first_name"] == "Alice"
        assert stored["confirmed_at"] is None
        assert (
            stored["confirmation_token_hash"]
            == initial_entry["confirmation_token_hash"]
        )
        assert stored["token_expires_at"] == initial_entry["token_expires_at"]
        assert stored["created_at"] == created_at
        assert stored["updated_at"] > unsubscribed["updated_at"]

    def test_grandfathered_resubscribe_preserves_confirmed_at(
        self, waiting_list_engine
    ):
        entry_id, _status = _signup_as_service_role(
            waiting_list_engine,
            SignupRequest("alice@example.com", "Alice", PRIVACY_V1, "a" * 64),
        )
        assert _confirm_as_service_role(waiting_list_engine, "a" * 64) == "confirmed"
        confirmed = _stored_entry(waiting_list_engine, "alice@example.com")

        assert _set_unsubscribed_as_authenticated(
            waiting_list_engine, entry_id, ADMIN_CLAIMS
        ) == 1
        unsubscribed = _stored_entry(waiting_list_engine, "alice@example.com")
        assert unsubscribed["unsubscribed_at"] is not None

        again_id, status = _signup_as_service_role(
            waiting_list_engine,
            SignupRequest("alice@example.com", None, PRIVACY_V2, "b" * 64),
        )

        assert again_id == entry_id
        assert status == "resubscribe_pending"
        resubscribe = _stored_entry(waiting_list_engine, "alice@example.com")
        assert resubscribe["confirmed_at"] == confirmed["confirmed_at"]
        assert resubscribe["unsubscribed_at"] == unsubscribed["unsubscribed_at"]
        assert resubscribe["confirmation_token_hash"] == "b" * 64

    @pytest.mark.parametrize(
        "signup",
        [
            SignupRequest("", "Alice", PRIVACY_V1),
            SignupRequest("   ", "Alice", PRIVACY_V1),
            SignupRequest("alice.example.com", "Alice", PRIVACY_V1),
            SignupRequest("alice @example.com", "Alice", PRIVACY_V1),
            SignupRequest(f"{'a' * 243}@example.com", "Alice", PRIVACY_V1),
            SignupRequest("alice@example.com", "Alice", "2026/12/23"),
            SignupRequest("alice@example.com", "Alice", "2026-12-2"),
            SignupRequest("alice@example.com", "Alice", ""),
            SignupRequest("alice@example.com", "Alice", None),
            SignupRequest("alice@example.com", "x" * 101, PRIVACY_V1),
            SignupRequest("alice@example.com", None, PRIVACY_V1, "A" * 64),
            SignupRequest("alice@example.com", None, PRIVACY_V1, "a" * 63),
        ],
        ids=[
            "blank-email",
            "whitespace-email",
            "email-without-at",
            "email-with-whitespace",
            "over-length-email",
            "slash-date-privacy-version",
            "short-privacy-version",
            "blank-privacy-version",
            "null-privacy-version",
            "over-length-first-name",
            "uppercase-confirmation-hash",
            "short-confirmation-hash",
        ],
    )
    def test_invalid_signup_input_is_rejected(self, waiting_list_engine, signup):
        with pytest.raises(DBAPIError) as error:
            _signup_as_service_role(waiting_list_engine, signup)

        assert "invalid signup input" in str(error.value)

        with waiting_list_engine.connect() as connection:
            count = connection.execute(
                text("select count(*) from public.waiting_list_entries")
            ).scalar_one()
        assert count == 0


class TestWaitlistConfirmationRpc:
    def test_confirmation_confirms_entry_and_clears_token(self, waiting_list_engine):
        entry_id, status = _signup_as_service_role(
            waiting_list_engine,
            SignupRequest("alice@example.com", "Alice", PRIVACY_V1, "a" * 64),
        )
        assert status == "pending_created"
        assert _set_unsubscribed_as_authenticated(
            waiting_list_engine, entry_id, ADMIN_CLAIMS
        ) == 1

        assert _confirm_as_service_role(waiting_list_engine, "a" * 64) == "confirmed"

        confirmed = _stored_entry(waiting_list_engine, "alice@example.com")
        assert confirmed["id"] == entry_id
        assert confirmed["confirmed_at"] is not None
        assert confirmed["unsubscribed_at"] is None
        assert confirmed["confirmation_token_hash"] is None
        assert confirmed["token_expires_at"] is None

    def test_unknown_expired_and_malformed_tokens_are_indistinguishable(
        self, waiting_list_engine
    ):
        _signup_as_service_role(
            waiting_list_engine,
            SignupRequest("alice@example.com", "Alice", PRIVACY_V1, "a" * 64),
        )
        with waiting_list_engine.begin() as connection:
            connection.execute(
                text(
                    "update public.waiting_list_entries"
                    " set token_expires_at = now() - interval '1 second'"
                    " where email = 'alice@example.com'"
                )
            )

        assert _confirm_as_service_role(waiting_list_engine, "a" * 64) == (
            "invalid_or_expired"
        )
        assert _confirm_as_service_role(waiting_list_engine, "b" * 64) == (
            "invalid_or_expired"
        )
        assert _confirm_as_service_role(waiting_list_engine, "not-a-hash") == (
            "invalid_or_expired"
        )


class TestWaitlistRateLimitRpc:
    def test_issue_budgets_are_valid_limits(self, waiting_list_engine):
        window_start = datetime.now(timezone.utc).replace(
            minute=0, second=0, microsecond=0
        )

        assert _rate_limit_as_service_role(
            waiting_list_engine, "a" * 64, "ip", 5, window_start
        ) == (True, 1)
        assert _rate_limit_as_service_role(
            waiting_list_engine, "b" * 64, "email", 3, window_start
        ) == (True, 1)

    def test_counter_increments_and_denies_calls_past_limit(self, waiting_list_engine):
        subject_hash = "d" * 64
        window_start = datetime.now(timezone.utc).replace(
            minute=0, second=0, microsecond=0
        )

        assert _rate_limit_as_service_role(
            waiting_list_engine, subject_hash, "ip", 2, window_start
        ) == (True, 1)
        assert _rate_limit_as_service_role(
            waiting_list_engine, subject_hash, "ip", 2, window_start
        ) == (True, 2)
        assert _rate_limit_as_service_role(
            waiting_list_engine, subject_hash, "ip", 2, window_start
        ) == (False, 3)

    @pytest.mark.parametrize(
        "subject_hash,kind,limit",
        [
            ("d" * 64, "phone", 2),
            ("d" * 64, "ip", 0),
            ("d" * 64, "ip", 6),
            ("d" * 64, "email", 4),
            ("bad-hash", "email", 2),
        ],
        ids=[
            "unknown-kind",
            "zero-limit",
            "ip-over-budget",
            "email-over-budget",
            "malformed-hash",
        ],
    )
    def test_invalid_rate_limit_input_uses_generic_error(
        self, waiting_list_engine, subject_hash, kind, limit
    ):
        with pytest.raises(DBAPIError) as error:
            _rate_limit_as_service_role(
                waiting_list_engine,
                subject_hash,
                kind,
                limit,
                datetime.now(timezone.utc),
            )

        assert "invalid rate limit input" in str(error.value)


def _run_signup_origin_guard(engine, *, path, method, headers):
    """Invoke the pre-request guard with PostgREST's request GUCs set.

    PostgREST populates `request.path`, `request.method`, and
    `request.headers` (a JSON object with lowercase header names) on
    every Data API request and then calls the registered pre-request
    function; this helper reproduces that invocation directly.
    """
    with engine.begin() as connection:
        connection.execute(
            text("select set_config('request.path', :value, true)"),
            {"value": path},
        )
        connection.execute(
            text("select set_config('request.method', :value, true)"),
            {"value": method},
        )
        connection.execute(
            text("select set_config('request.headers', :value, true)"),
            {"value": json.dumps(headers)},
        )
        connection.execute(
            text("select public.waiting_list_signup_origin_guard()")
        )


class TestSignupOriginGuard:
    def test_evil_origin_post_to_signup_rpc_is_rejected(self, waiting_list_engine):
        with pytest.raises(DBAPIError) as error:
            _run_signup_origin_guard(
                waiting_list_engine,
                path="/rpc/signup_waiting_list_entry",
                method="POST",
                headers={"origin": "https://evil.example.com"},
            )

        assert "ORIGIN_NOT_ALLOWED" in str(error.value)

    def test_brochure_origin_post_to_signup_rpc_is_allowed(
        self, waiting_list_engine
    ):
        # No exception: the guard lets the brochure dev origin through.
        _run_signup_origin_guard(
            waiting_list_engine,
            path="/rpc/signup_waiting_list_entry",
            method="POST",
            headers={"origin": "http://localhost:5173"},
        )

    def test_absent_origin_post_to_signup_rpc_is_allowed(
        self, waiting_list_engine
    ):
        # Non-browser clients send no Origin header; CORS never
        # constrained them and #95 accepts that residual risk. Other
        # headers being present does not change that.
        _run_signup_origin_guard(
            waiting_list_engine,
            path="/rpc/signup_waiting_list_entry",
            method="POST",
            headers={"content-type": "application/json"},
        )

    @pytest.mark.parametrize(
        "path,method",
        [
            ("/rpc/some_other_function", "POST"),
            ("/waiting_list_entries", "POST"),
        ],
        ids=["other-rpc-post", "table-post"],
    )
    def test_non_signup_requests_are_untouched(self, waiting_list_engine, path, method):
        # The guard is scoped to the signup RPC endpoint; every other
        # Data API request passes through regardless of its Origin, so
        # the admin panel and other clients are unaffected.
        _run_signup_origin_guard(
            waiting_list_engine,
            path=path,
            method=method,
            headers={"origin": "https://evil.example.com"},
        )

    def test_evil_origin_get_to_signup_rpc_is_rejected(self, waiting_list_engine):
        # Scoped by endpoint, not method: today PostgREST refuses GET
        # calls to this volatile function, but if it were ever marked
        # STABLE an evil-origin GET must still be blocked.
        with pytest.raises(DBAPIError) as error:
            _run_signup_origin_guard(
                waiting_list_engine,
                path="/rpc/signup_waiting_list_entry",
                method="GET",
                headers={"origin": "https://evil.example.com"},
            )

        assert "ORIGIN_NOT_ALLOWED" in str(error.value)

    def test_capitalized_origin_header_key_is_rejected(self, waiting_list_engine):
        # HTTP header names are case-insensitive; a gateway that
        # preserves the client's casing must not bypass the guard.
        with pytest.raises(DBAPIError) as error:
            _run_signup_origin_guard(
                waiting_list_engine,
                path="/rpc/signup_waiting_list_entry",
                method="POST",
                headers={"Origin": "https://evil.example.com"},
            )

        assert "ORIGIN_NOT_ALLOWED" in str(error.value)

    def test_guard_execute_grants_and_registration(self, waiting_list_engine):
        with waiting_list_engine.connect() as connection:
            grants = connection.execute(
                text(
                    "select has_function_privilege('anon', :signature, 'EXECUTE'),"
                    " has_function_privilege('authenticated', :signature, 'EXECUTE'),"
                    " has_function_privilege('service_role', :signature, 'EXECUTE'),"
                    " has_function_privilege('public', :signature, 'EXECUTE')"
                ),
                {"signature": "public.waiting_list_signup_origin_guard()"},
            ).one()
            rolconfig = _authenticator_rolconfig(connection)

        # PostgREST invokes the guard as the caller's Data API role, so
        # anon/authenticated/service_role each need EXECUTE; PUBLIC does
        # not get it.
        anon_granted, authenticated_granted, service_role_granted, public_granted = grants
        assert anon_granted
        assert authenticated_granted
        assert service_role_granted
        assert not public_granted

        # The migration registers the guard as PostgREST's pre-request
        # function on the authenticator role.
        assert "pgrst.db_pre_request=public.waiting_list_signup_origin_guard" in (
            rolconfig or ""
        )


class TestAdminPolicyPath:
    def test_admin_claim_can_select_unsubscribe_and_insert(self, waiting_list_engine):
        entry_id, _status = _signup_as_service_role(
            waiting_list_engine,
            SignupRequest("alice@example.com", "Alice", PRIVACY_V1),
        )
        before = _stored_entry(waiting_list_engine, "alice@example.com")

        time.sleep(UPDATED_AT_TICK_SECONDS)
        with _act_as_authenticated(waiting_list_engine, ADMIN_CLAIMS) as connection:
            emails = connection.execute(
                text("select email from public.waiting_list_entries")
            ).scalars().all()
            assert emails == ["alice@example.com"]

        rowcount = _set_unsubscribed_as_authenticated(
            waiting_list_engine, entry_id, ADMIN_CLAIMS
        )
        assert rowcount == 1

        # The write policy's WITH CHECK also admits an admin INSERT.
        with _act_as_authenticated(waiting_list_engine, ADMIN_CLAIMS) as connection:
            inserted = connection.execute(
                text(
                    "insert into public.waiting_list_entries"
                    " (id, email, privacy_version)"
                    " values (:id, 'carol@example.com', :privacy_version)"
                ),
                {"id": uuid.uuid4(), "privacy_version": PRIVACY_V1},
            )
            assert inserted.rowcount == 1

        stored = _stored_entry(waiting_list_engine, "alice@example.com")
        assert stored["unsubscribed_at"] is not None
        # The #96 trigger bumps updated_at for admin writes too.
        assert stored["updated_at"] > before["updated_at"]
        assert stored["created_at"] == before["created_at"]

    def test_without_admin_claim_select_and_update_do_nothing(self, waiting_list_engine):
        entry_id, _status = _signup_as_service_role(
            waiting_list_engine,
            SignupRequest("alice@example.com", "Alice", PRIVACY_V1),
        )

        with _act_as_authenticated(waiting_list_engine, NON_ADMIN_CLAIMS) as connection:
            emails = connection.execute(
                text("select email from public.waiting_list_entries")
            ).scalars().all()
            assert emails == []

        rowcount = _set_unsubscribed_as_authenticated(
            waiting_list_engine, entry_id, NON_ADMIN_CLAIMS
        )
        assert rowcount == 0

        # Without the admin claim the write policy's WITH CHECK also
        # rejects an INSERT outright (an RLS violation, not zero rows).
        with pytest.raises(DBAPIError) as error:
            with _act_as_authenticated(
                waiting_list_engine, NON_ADMIN_CLAIMS
            ) as connection:
                connection.execute(
                    text(
                        "insert into public.waiting_list_entries"
                        " (id, email, privacy_version)"
                        " values (:id, 'mallory@example.com', :privacy_version)"
                    ),
                    {"id": uuid.uuid4(), "privacy_version": PRIVACY_V1},
                )
        assert "row-level security" in str(error.value).lower()

        assert _stored_entry(waiting_list_engine, "alice@example.com")[
            "unsubscribed_at"
        ] is None
