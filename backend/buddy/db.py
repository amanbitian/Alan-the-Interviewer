"""Database engine + unit-of-work helpers (replaces TypeORM connection setup).

Services follow the TypeORM habit of "each repository call commits":

    with db_session() as s:
        session = s.get(BuddyInterviewSession, session_id)
        session.status = SessionStatus.IN_PROGRESS.value

`db_session()` commits on success and rolls back on error. Objects stay usable
after the block (expire_on_commit=False), the way TypeORM entities do.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from buddy.config import get_properties


class Base(DeclarativeBase):
    pass


_props = get_properties()
_is_sqlite = _props.database_url.startswith("sqlite")

engine = create_engine(
    _props.database_url,
    future=True,
    pool_pre_ping=True,
    connect_args={"check_same_thread": False, "timeout": 30} if _is_sqlite else {},
)

if _is_sqlite:

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _record):  # pragma: no cover - driver hook
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.close()


SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False, future=True)


@contextmanager
def db_session() -> Iterator[Session]:
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_db() -> None:
    """Create every table (the hosted build applies manual SQL migrations)."""
    import buddy.models  # noqa: F401  (registers all mappers on Base.metadata)
    import buddy.models.resume  # noqa: F401  (private resume workspace)
    import buddy.tech.models  # noqa: F401  (Buddy Tech tables)
    import buddy.research.models  # noqa: F401  (live question research)

    Base.metadata.create_all(engine)
    _add_missing_columns()
    _add_missing_unique_indexes()


def _add_missing_unique_indexes() -> None:
    """Create a UNIQUE index a later build declared on an existing table.
    If rows already break it, the index is skipped with a warning (the data is
    never changed); the code paths that write those rows still serialise."""
    import logging

    from sqlalchemy import inspect
    from sqlalchemy.exc import DBAPIError

    log = logging.getLogger("buddy.db")
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    for table in Base.metadata.sorted_tables:
        if table.name not in existing_tables:
            continue
        have = {ix["name"] for ix in inspector.get_indexes(table.name)}
        for index in table.indexes:
            if not index.unique or index.name in have:
                continue
            try:
                index.create(engine)
                log.info("[db] added unique index %s", index.name)
            except DBAPIError as exc:
                log.warning("[db] could not add unique index %s (existing duplicates?): %s", index.name, exc)


def _add_missing_columns() -> None:
    """`create_all` creates missing TABLES but never alters an existing one, so
    a database made by an older build of this port lacks any column a later
    port pass added (e.g. `developer_detail.country`) and every query on that
    table would fail. Add such columns in place. Additive only: nullable
    columns (or ones with a server default), never a drop / rename / retype —
    the hosted build does the equivalent with hand-written SQL migrations."""
    import logging

    from sqlalchemy import inspect, text
    from sqlalchemy.schema import CreateColumn

    log = logging.getLogger("buddy.db")
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    for table in Base.metadata.sorted_tables:
        if table.name not in existing_tables:
            continue
        have = {c["name"] for c in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in have:
                continue
            if not column.nullable and column.server_default is None:
                log.warning(
                    "[db] %s.%s is missing and cannot be added automatically (NOT NULL without a default)",
                    table.name,
                    column.name,
                )
                continue
            ddl = str(CreateColumn(column).compile(dialect=engine.dialect)).strip()
            with engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {ddl}"))
            log.info("[db] added column %s.%s", table.name, column.name)
