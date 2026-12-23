"""Local addition — the ONE place Buddy keeps recorded voices.

Voices used to live in whichever database and media folder a launch of Buddy was
started with (BUDDY_DATABASE_URL / BUDDY_DATA_DIR), so a voice saved under one
launch (e.g. data/my-interview/start_buddy.sh) was invisible under another. Now
every launch uses the same store:

    <repo>/data/voices/voices.db             the voice records (table alan_voice_profiles)
    <repo>/data/voices/recordings/<id>.wav   the recordings used for cloning; never deleted
    <repo>/data/voices/originals/<id>.<ext>  each recording exactly as uploaded
    <repo>/data/voices/clips/<clip id>.wav   previews kept on the Voice page (table alan_voice_clips)
    <repo>/data/voices/backups/              a copy of voices.db made at every start

<repo> is the main checkout even when Buddy runs from a git worktree, so a
worktree does not get an empty store of its own. BUDDY_VOICE_STORE_DIR moves the
store elsewhere.

Nothing is lost:
- deleting a voice only marks it deleted (`deleted_at`); the record and the
  recording stay and the Voice page can restore it;
- at start, voices found in older databases (the app's own database and any
  `data/alan.db`, `data/*/alan.db`) are copied in (`import_legacy`);
- voices.db is copied to backups/ before anything else touches it.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator, Optional

from sqlalchemy import create_engine, event, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

logger = logging.getLogger("buddy.voice_store")

KEEP_BACKUPS = 50
TABLE = "alan_voice_profiles"

_lock = threading.RLock()
_engine: Optional[Engine] = None
_sessions: Optional[sessionmaker] = None


# ── where ────────────────────────────────────────────────────────────────────
def main_repo_root() -> Path:
    """The main checkout's folder, also when this code runs from a git worktree
    (whose `.git` is a file: `gitdir: <main>/.git/worktrees/<name>`)."""
    from buddy.config import PROJECT_ROOT

    git = PROJECT_ROOT / ".git"
    if git.is_file():
        m = re.match(r"gitdir:\s*(.+)", git.read_text(encoding="utf-8", errors="replace").strip())
        if m:
            gitdir = Path(m.group(1).strip())
            if not gitdir.is_absolute():
                gitdir = (PROJECT_ROOT / gitdir).resolve()
            if gitdir.parent.name == "worktrees" and gitdir.parent.parent.name == ".git":
                return gitdir.parent.parent.parent
    return PROJECT_ROOT


def store_dir() -> Path:
    env = os.environ.get("BUDDY_VOICE_STORE_DIR")
    return Path(env).resolve() if env else main_repo_root() / "data" / "voices"


def db_path() -> Path:
    return store_dir() / "voices.db"


def recordings_dir() -> Path:
    return store_dir() / "recordings"


def recording_path(profile_id: str) -> Path:
    return recordings_dir() / f"{profile_id}.wav"


def path_in_store(relative: str) -> Path:
    """A store-relative path (e.g. `originals/<id>.webm`) → absolute, refusing
    anything that leaves the store."""
    root = store_dir().resolve()
    target = (root / relative.lstrip("/\\")).resolve()
    if root not in target.parents:
        raise ValueError(f"path leaves the voice store: {relative}")
    return target


# ── database ─────────────────────────────────────────────────────────────────
def engine() -> Engine:
    """The voice store's engine, opened (and backed up, then filled from older
    databases) on first use in this process."""
    global _engine, _sessions
    with _lock:
        if _engine is not None:
            return _engine
        from buddy.models.buddy.buddy_voice_profile import VoiceStoreBase

        for folder in (recordings_dir(), store_dir() / "originals", store_dir() / "clips"):
            folder.mkdir(parents=True, exist_ok=True)
        backup()
        eng = create_engine(f"sqlite:///{db_path().as_posix()}", future=True,
                            connect_args={"check_same_thread": False, "timeout": 30})

        @event.listens_for(eng, "connect")
        def _pragmas(dbapi_conn, _record):  # pragma: no cover - driver hook
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=30000")
            cur.close()

        VoiceStoreBase.metadata.create_all(eng)
        _add_missing_columns(eng, VoiceStoreBase.metadata)
        _engine = eng
        _sessions = sessionmaker(bind=eng, expire_on_commit=False, autoflush=False, future=True)
        logger.info("[VoiceStore] voices are kept in %s", db_path())
        if os.environ.get("BUDDY_VOICE_IMPORT_LEGACY", "true").lower() not in ("0", "false", "no"):
            try:
                import_legacy()
            except Exception as err:  # noqa: BLE001 - never stop Buddy over an old database
                logger.warning("[VoiceStore] importing older voices failed %s", {"error": str(err)})
        return _engine


@contextmanager
def session() -> Iterator[Session]:
    """Like `buddy.db.db_session`, on the voice store: commits on success."""
    engine()
    s = _sessions()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def reset() -> None:
    """Close the store (tests, or after BUDDY_VOICE_STORE_DIR changes)."""
    global _engine, _sessions
    with _lock:
        if _engine is not None:
            _engine.dispose()
        _engine, _sessions = None, None


def _add_missing_columns(eng: Engine, metadata) -> None:
    """Additive only, like `buddy.db._add_missing_columns`: a store made by an
    older build gets the newer nullable columns."""
    from sqlalchemy.schema import CreateColumn

    have_tables = set(inspect(eng).get_table_names())
    for table in metadata.sorted_tables:
        if table.name not in have_tables:
            continue
        have = {c["name"] for c in inspect(eng).get_columns(table.name)}
        for column in table.columns:
            if column.name in have or (not column.nullable and column.server_default is None):
                continue
            ddl = str(CreateColumn(column).compile(dialect=eng.dialect)).strip()
            with eng.begin() as conn:
                conn.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {ddl}"))


# ── backups ──────────────────────────────────────────────────────────────────
def backup() -> Optional[Path]:
    """Copy voices.db into backups/ (SQLite's online backup, safe while another
    launch has it open). Keeps the newest KEEP_BACKUPS copies."""
    src = db_path()
    if not src.exists() or src.stat().st_size == 0:
        return None
    folder = store_dir() / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"voices-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.db"
    try:
        with sqlite3.connect(str(src), timeout=30) as a, sqlite3.connect(str(target)) as b:
            a.backup(b)
    except Exception as err:  # noqa: BLE001
        logger.warning("[VoiceStore] backup failed %s", {"error": str(err)})
        return None
    for old in sorted(folder.glob("voices-*.db"))[:-KEEP_BACKUPS]:
        try:
            old.unlink()
        except OSError:
            pass
    return target


# ── voices from older databases ──────────────────────────────────────────────
def legacy_sources() -> list[tuple[str, list[Path]]]:
    """(SQLite file, media folders its recordings may be in) for every older
    database that may hold voices: the app's own database (when it is SQLite)
    and `data/alan.db`, `data/*/alan.db` of the main checkout."""
    from buddy.config import get_properties

    props = get_properties()
    out: dict[str, list[Path]] = {}

    def add(db_file: Path, media: list[Path]) -> None:
        if not db_file.is_file():
            return
        key = str(db_file.resolve()).lower()
        out.setdefault(key, [])
        out[key] += [m for m in media if m not in out[key]]

    url = props.database_url
    if url.startswith("sqlite:///"):
        add(Path(url[len("sqlite:///"):]), [Path(props.media_dir)])
    data = main_repo_root() / "data"
    for db_file in [data / "alan.db", *sorted(data.glob("*/alan.db"))]:
        add(db_file, [db_file.parent / "media", db_file.parent / "media" / "media"])
    return [(path, media) for path, media in out.items()]


def _read_rows(db_file: str) -> list[dict[str, Any]]:
    try:
        con = sqlite3.connect(f"file:{Path(db_file).as_posix()}?mode=ro", uri=True, timeout=30)
    except sqlite3.Error:
        return []
    try:
        con.row_factory = sqlite3.Row
        if not con.execute("select 1 from sqlite_master where type='table' and name=?", (TABLE,)).fetchone():
            return []
        return [dict(r) for r in con.execute(f"select * from {TABLE}")]
    except sqlite3.Error:
        return []
    finally:
        con.close()


def _when(value: Any) -> Optional[datetime]:
    if value is None or isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def import_legacy() -> list[str]:
    """Copy into the store every voice an older database has and the store does
    not (record and recording). Returns the names imported. A voice whose
    recording cannot be found is left where it is and logged."""
    from buddy.models.buddy.buddy_voice_profile import BuddyVoiceProfile

    voice_server_copies = main_repo_root() / "voice" / "voices"
    imported: list[str] = []
    with session() as s:
        have = set(s.scalars(select(BuddyVoiceProfile.id)).all())
        store_has_active = s.scalars(select(BuddyVoiceProfile.id).where(
            BuddyVoiceProfile.active.is_(True), BuddyVoiceProfile.deleted_at.is_(None))).first() is not None
        for db_file, media_dirs in legacy_sources():
            if Path(db_file).resolve() == db_path().resolve():
                continue
            for row in _read_rows(db_file):
                pid = row.get("id")
                if not pid or pid in have:
                    continue
                ref = row.get("reference_path") or f"voices/{pid}.wav"
                found = next((p for p in [*(m / ref for m in media_dirs), voice_server_copies / f"{pid}.wav"]
                              if p.is_file()), None)
                if found is None:
                    logger.warning("[VoiceStore] not imported, recording missing %s",
                                   {"profileId": pid, "name": row.get("name"), "database": db_file})
                    continue
                if not recording_path(pid).exists():
                    shutil.copy2(found, recording_path(pid))
                tone = row.get("tone")
                if isinstance(tone, str):
                    try:
                        tone = json.loads(tone)
                    except ValueError:
                        tone = None
                make_active = bool(row.get("active")) and not store_has_active
                s.add(BuddyVoiceProfile(
                    id=pid, name=row.get("name") or "My voice", owner_user_id=row.get("owner_user_id"),
                    consent_text=row.get("consent_text") or "", consented_at=_when(row.get("consented_at")) or datetime.utcnow(),
                    reference_path=f"voices/{pid}.wav", duration_s=row.get("duration_s") or 0.0,
                    guide_match=row.get("guide_match"), quality_notes=row.get("quality_notes"),
                    active=make_active, tone=tone, engine=row.get("engine"), engine_voice_id=row.get("engine_voice_id"),
                    created_at=_when(row.get("created_at")) or datetime.utcnow()))
                store_has_active = store_has_active or make_active
                have.add(pid)
                imported.append(row.get("name") or pid)
                logger.info("[VoiceStore] imported voice %s", {"profileId": pid, "name": row.get("name"), "from": db_file})
    return imported
