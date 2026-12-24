"""Shared scaffolding for the gated live-Postgres checks.

`test_alembic_migrations.py` and `test_waiting_list_live.py` both build a
disposable database on the local Supabase Postgres: probe the server, drop
and recreate the database, enable the extensions the Supabase stack ships,
stub `auth.jwt()`, and point `DATABASE_URL_LOCAL` (which `alembic/env.py`
reads) at the disposable database for the duration. That lifecycle lives
here so the two gated suites cannot drift apart; what differs between them
(the JWT stub body, schema grants, which migrations run) stays in each
fixture.
"""

import logging.config
import os
from contextlib import contextmanager
from functools import partial

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url

from database import DATABASE_URL

EXTENSIONS = ("pg_trgm", "vector")


@contextmanager
def leaving_host_logging_alone():
    """Keep `alembic/env.py` from reconfiguring logging process-wide.

    `env.py` calls `logging.config.fileConfig`, which disables every logger
    that already exists unless told otherwise. That is right for a
    command-line run and wrong for a test suite running Alembic in-process.
    """
    configure = logging.config.fileConfig
    logging.config.fileConfig = partial(
        configure, disable_existing_loggers=False
    )
    try:
        yield
    finally:
        logging.config.fileConfig = configure


def drop_database(admin_engine: Engine, name: str) -> None:
    with admin_engine.connect().execution_options(
        isolation_level="AUTOCOMMIT"
    ) as connection:
        connection.execute(
            text(
                "select pg_terminate_backend(pid) from pg_stat_activity"
                " where datname = :name and pid <> pg_backend_pid()"
            ),
            {"name": name},
        )
        connection.execute(text(f'drop database if exists "{name}"'))


@contextmanager
def disposable_postgres(name: str, *, auth_statements=()):
    """Yield an engine on an empty disposable database, dropped on exit.

    Skips the calling test when the local Postgres is unreachable. Creates
    the `auth` schema and runs `auth_statements` there (each suite stubs
    `auth.jwt()` its own way), then swaps `DATABASE_URL_LOCAL` to the
    disposable database for the block's duration.
    """
    admin_url = make_url(DATABASE_URL)
    admin_engine = create_engine(admin_url)
    try:
        with admin_engine.connect() as connection:
            connection.execute(text("select 1"))
    except Exception as error:
        pytest.skip(f"local Postgres is unavailable: {error}")

    database_url = admin_url.set(database=name)
    drop_database(admin_engine, name)
    with admin_engine.connect().execution_options(
        isolation_level="AUTOCOMMIT"
    ) as connection:
        connection.execute(text(f'create database "{name}"'))

    engine = create_engine(database_url)
    try:
        # The migrations assume the extensions the Supabase stack enables,
        # including `pg_trgm`, which the trigram index on rule names needs.
        with engine.connect().execution_options(
            isolation_level="AUTOCOMMIT"
        ) as connection:
            for extension in EXTENSIONS:
                connection.execute(
                    text(f"create extension if not exists {extension}")
                )
        with engine.begin() as connection:
            connection.execute(text("create schema if not exists auth"))
            for statement in auth_statements:
                connection.execute(text(statement))

        # `alembic/env.py` reads the URL from the environment, not the ini.
        previous_url = os.environ["DATABASE_URL_LOCAL"]
        os.environ["DATABASE_URL_LOCAL"] = database_url.render_as_string(
            hide_password=False
        )
        try:
            yield engine
        finally:
            os.environ["DATABASE_URL_LOCAL"] = previous_url
    finally:
        engine.dispose()
        drop_database(admin_engine, name)
        admin_engine.dispose()
