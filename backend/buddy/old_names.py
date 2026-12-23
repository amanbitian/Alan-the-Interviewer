"""This project was called Alan until December 2026. What was saved or set up
under the old name keeps working:

* settings: `ALAN_X` (environment or `.env`) is read as `BUDDY_X`; when both
  are set, `BUDDY_X` wins;
* links: `/api/alan/...` addresses, also the media URLs stored in the database;
* background jobs queued earlier, and the demo challenges already in a database;
* `uvicorn alan.main:app` (backend/alan/main.py).

Database tables, `alan.db`, job queue names and browser storage keys keep the
old name on purpose: they identify data that already exists.
"""
from __future__ import annotations

import os
import re
from typing import MutableMapping, Optional

from starlette.types import ASGIApp, Receive, Scope, Send

OLD_ENV, NEW_ENV = "ALAN_", "BUDDY_"
OLD_MEDIA_PREFIX, NEW_MEDIA_PREFIX = "/api/alan/media/", "/api/buddy/media/"
# Only the fixed part of an address: ids and file names after it are left alone.
_OLD_PATH = re.compile(
    r"^(/api/(?:admin/|challenges?/)?(?:(?:get|create|update|copy)_)?)alan(?=[/_]|$)"
)


def current_env_name(name: str) -> str:
    return NEW_ENV + name[len(OLD_ENV):] if name.startswith(OLD_ENV) else name


def adopt_old_env(env: Optional[MutableMapping[str, str]] = None) -> None:
    env = os.environ if env is None else env
    for name, value in list(env.items()):
        if name.startswith(OLD_ENV):
            env.setdefault(current_env_name(name), value)


def current_path(path: str) -> str:
    return _OLD_PATH.sub(r"\1buddy", path)


def current_dotted(path: str) -> str:
    """The handler of a background job queued before the rename."""
    if not path.startswith("alan."):
        return path
    module, sep, attr = path.partition(":")
    return module.replace("alan", "buddy") + sep + attr


def saved_titles(title: str) -> tuple[str, str]:
    """A demo challenge's title now and the one an existing database may have."""
    return title, title.replace("Buddy", "Alan")


def current_media_url(url: str) -> str:
    """A media URL stored before the rename, with today's address."""
    return NEW_MEDIA_PREFIX + url[len(OLD_MEDIA_PREFIX):] if url.startswith(OLD_MEDIA_PREFIX) else url


class OldPathMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and (path := current_path(scope["path"])) != scope["path"]:
            scope = {**scope, "path": path, "raw_path": current_path(scope.get("raw_path", b"").decode("latin-1")).encode("latin-1")}
        await self.app(scope, receive, send)
