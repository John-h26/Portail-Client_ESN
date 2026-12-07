"""Accès PostgreSQL (pool psycopg3)."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from . import config

_pool: ConnectionPool | None = None


def open_pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        if not config.DATABASE_URL:
            raise RuntimeError(
                "DATABASE_URL absente. Lancez `python manage.py initdb` puis "
                "`python manage.py run`."
            )
        _pool = ConnectionPool(
            conninfo=config.DATABASE_URL,
            min_size=1,
            max_size=12,
            kwargs={"row_factory": dict_row, "autocommit": False},
            open=False,
        )
        _pool.open()
        _pool.wait(timeout=10)
    return _pool


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


def get_db() -> Iterator[psycopg.Connection]:
    """Dépendance FastAPI : transaction par requête."""
    pool = open_pool()
    with pool.connection() as conn:
        yield conn


@contextmanager
def db_connection() -> Iterator[psycopg.Connection]:
    pool = open_pool()
    with pool.connection() as conn:
        yield conn
