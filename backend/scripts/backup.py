"""Back up the local Buddy database and media (roadmap P5.2).

Usage (from `backend/`):

    ../.venv/bin/python -m scripts.backup [--dest DIR] [--retention-days N] [--no-media]

Writes into `<BUDDY_DATA_DIR>/backups/` (or `--dest`):

* `buddy-<UTC timestamp>.db` — a consistent copy of the SQLite database made
  with SQLite's online backup API (`.backup`), safe while the server runs
  (WAL mode included);
* `media-<UTC timestamp>.tar.gz` — the `data/media` tree (recordings, TTS,
  face snapshots, uploaded resumes).

Backups older than `--retention-days` (default `BUDDY_BACKUP_RETENTION_DAYS`,
14) are pruned. Run it nightly, e.g. with cron:

    15 3 * * *  cd /path/to/Alan_tech/backend && ../.venv/bin/python -m scripts.backup

A MySQL `BUDDY_DATABASE_URL` is not handled here — use `mysqldump`.
"""
from __future__ import annotations

import argparse
import re
import sqlite3
import sys
import tarfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import unquote

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

_BACKUP_NAME_RE = re.compile(r"^(buddy|media)-\d{8}T\d{6}Z(?:-\d+)?\.(db|tar\.gz)$")


def sqlite_path_from_url(url: str) -> Optional[Path]:
    """`sqlite:///abs/path.db` / `sqlite:///rel.db` → Path; None for other DBs
    or an in-memory database."""
    if not url.startswith("sqlite:"):
        return None
    path = url.split("sqlite:///", 1)[1] if "sqlite:///" in url else ""
    path = unquote(path.split("?", 1)[0])
    if not path or path == ":memory:":
        return None
    return Path(path)


def backup_sqlite(src: Path, dest: Path) -> Path:
    """Online backup (the sqlite3 `.backup` command) of `src` into `dest`."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    source = sqlite3.connect(str(src), timeout=30)
    try:
        target = sqlite3.connect(tmp)
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()
    tmp.replace(dest)
    return dest


# Local fix: file stores outside media/ that a restore needs (arcname -> data_dir subfolder).
# Resume Scorer keeps uploaded originals in resume-originals/ (services/resume/workspace.py).
EXTRA_FILE_DIRS = {"resume-originals": "resume-originals"}


def backup_media(media_dir: Path, dest: Path, extra_dirs: Optional[dict[str, Path]] = None) -> Path:
    """media/ plus any `extra_dirs` ({name in the archive: folder}) in one tarball."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    with tarfile.open(tmp, "w:gz") as tar:
        if media_dir.is_dir():
            tar.add(media_dir, arcname="media")
        for arcname, folder in (extra_dirs or {}).items():
            if Path(folder).is_dir():
                tar.add(folder, arcname=arcname)
    tmp.replace(dest)
    return dest


def prune(dest_dir: Path, retention_days: int, now: Optional[float] = None) -> list[Path]:
    """Delete backup files (only names this script writes) older than the
    retention window. Returns the removed paths."""
    if retention_days <= 0 or not dest_dir.is_dir():
        return []
    cutoff = (now if now is not None else time.time()) - retention_days * 86400
    removed: list[Path] = []
    for f in dest_dir.iterdir():
        if f.is_file() and _BACKUP_NAME_RE.match(f.name) and f.stat().st_mtime < cutoff:
            f.unlink()
            removed.append(f)
    return removed


def _unique(dest_dir: Path, stem: str, suffix: str) -> Path:
    candidate = dest_dir / f"{stem}{suffix}"
    n = 1
    while candidate.exists():
        candidate = dest_dir / f"{stem}-{n}{suffix}"
        n += 1
    return candidate


def run_backup(
    dest_dir: Optional[Path] = None,
    retention_days: Optional[int] = None,
    include_media: bool = True,
    now: Optional[datetime] = None,
) -> dict:
    from buddy.config import get_properties

    props = get_properties()
    dest_dir = Path(dest_dir) if dest_dir is not None else props.data_dir / "backups"
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    out: dict = {"dest": str(dest_dir), "database": None, "media": None, "pruned": []}

    db_path = sqlite_path_from_url(props.database_url)
    if db_path is None:
        out["databaseSkipped"] = "not a file-backed SQLite database (use mysqldump for MySQL)"
    elif not db_path.is_file():
        out["databaseSkipped"] = f"{db_path} does not exist"
    else:
        out["database"] = str(backup_sqlite(db_path, _unique(dest_dir, f"buddy-{stamp}", ".db")))
    if include_media:
        extra = {name: props.data_dir / sub for name, sub in EXTRA_FILE_DIRS.items()}
        out["media"] = str(backup_media(props.data_dir / "media", _unique(dest_dir, f"media-{stamp}", ".tar.gz"), extra))
    days = props.backup_retention_days if retention_days is None else retention_days
    out["pruned"] = [str(p) for p in prune(dest_dir, days)]
    return out


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Back up the Buddy SQLite DB and media directory.")
    parser.add_argument("--dest", type=Path, default=None, help="backup directory (default: <data>/backups)")
    parser.add_argument("--retention-days", type=int, default=None, help="prune backups older than N days")
    parser.add_argument("--no-media", action="store_true", help="skip the media tarball")
    args = parser.parse_args(argv)
    result = run_backup(args.dest, args.retention_days, include_media=not args.no_media)
    for key in ("database", "media"):
        if result.get(key):
            print(f"{key}: {result[key]}")
    if result.get("databaseSkipped"):
        print(f"database skipped: {result['databaseSkipped']}")
    for p in result["pruned"]:
        print(f"pruned: {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
