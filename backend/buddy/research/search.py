"""Web search without API keys: SearXNG first, DuckDuckGo (`ddgs`) as backup.

SearXNG runs in a Docker container that is started when a live run begins and
stopped when it ends (`SearxngContainer`). If `BUDDY_SEARXNG_URL` points at a
SearXNG you already run, that one is used and nothing is started or stopped.
The image is pulled from Docker Hub the first time, which happens inside the
live window like every other request.
"""
from __future__ import annotations

import logging
import os
import secrets
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import httpx

from buddy.research.live import require_live

logger = logging.getLogger("buddy.research.search")

SEARXNG_IMAGE = os.environ.get("BUDDY_SEARXNG_IMAGE", "searxng/searxng:latest")
SEARXNG_PORT = int(os.environ.get("BUDDY_SEARXNG_PORT", "18888"))
CONTAINER_NAME = "alan-searxng"

# JSON output is off in SearXNG's defaults; the limiter is for public servers.
SEARXNG_SETTINGS = """\
use_default_settings: true
server:
  limiter: false
  image_proxy: false
  public_instance: false
search:
  safe_search: 1
  formats:
    - html
    - json
"""


@dataclass
class SearchHit:
    url: str
    title: str
    snippet: str
    engine: str


class SearchUnavailable(RuntimeError):
    pass


def _external_url() -> Optional[str]:
    url = (os.environ.get("BUDDY_SEARXNG_URL") or "").strip().rstrip("/")
    return url or None


class SearxngContainer:
    """Start / stop the run's SearXNG. Safe to call stop() more than once."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir / "searxng"
        self.started = False
        self.url = _external_url() or f"http://127.0.0.1:{SEARXNG_PORT}"

    def start(self, timeout_s: float = 180.0) -> None:
        require_live()
        if _external_url():
            self._wait_ready(30.0)
            return
        if not shutil.which("docker"):
            raise SearchUnavailable("Docker is not installed")
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "settings.yml").write_text(SEARXNG_SETTINGS, encoding="utf-8")
        subprocess.run(["docker", "rm", "-f", CONTAINER_NAME], capture_output=True, timeout=20)
        cmd = [
            "docker", "run", "-d", "--rm", "--name", CONTAINER_NAME,
            # Loopback only: the search page is for Buddy, not the network.
            "-p", f"127.0.0.1:{SEARXNG_PORT}:8080",
            "-v", f"{self.data_dir.resolve()}:/etc/searxng",
            "-e", f"SEARXNG_SECRET={secrets.token_hex(24)}",
            SEARXNG_IMAGE,
        ]
        # The first run pulls the image, which can take a few minutes.
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
        if proc.returncode != 0:
            raise SearchUnavailable(f"could not start SearXNG: {(proc.stderr or proc.stdout).strip()[-300:]}")
        self.started = True
        self._wait_ready(60.0)

    def _wait_ready(self, timeout_s: float) -> None:
        deadline = time.monotonic() + timeout_s
        last = ""
        while time.monotonic() < deadline:
            try:
                r = httpx.get(f"{self.url}/search", params={"q": "test", "format": "json"}, timeout=5, trust_env=False)
                if r.status_code == 200:
                    return
                last = f"HTTP {r.status_code}"
            except httpx.HTTPError as err:
                last = type(err).__name__
            time.sleep(1.0)
        raise SearchUnavailable(f"SearXNG did not become ready ({last})")

    def stop(self) -> None:
        if not self.started:
            return
        self.started = False
        try:
            subprocess.run(["docker", "stop", "-t", "3", CONTAINER_NAME], capture_output=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            logger.warning("[research] could not stop the SearXNG container")

    def search(self, query: str, limit: int = 10) -> list[SearchHit]:
        require_live()
        r = httpx.get(
            f"{self.url}/search",
            params={"q": query, "format": "json", "language": "en"},
            timeout=20, trust_env=False,  # loopback: never through a proxy
        )
        r.raise_for_status()
        out = []
        for item in (r.json().get("results") or [])[:limit]:
            url = str(item.get("url") or "")
            if url.startswith(("http://", "https://")):
                out.append(SearchHit(url, str(item.get("title") or ""), str(item.get("content") or ""), "searxng"))
        return out


def ddgs_available() -> bool:
    try:
        import ddgs  # noqa: F401
        return True
    except ImportError:
        try:
            import duckduckgo_search  # noqa: F401
            return True
        except ImportError:
            return False


def ddgs_search(query: str, limit: int = 10) -> list[SearchHit]:
    """DuckDuckGo through the `ddgs` package (no key; rate-limited, best effort)."""
    require_live()
    try:
        from ddgs import DDGS
    except ImportError:
        try:
            from duckduckgo_search import DDGS  # older package name
        except ImportError as err:
            raise SearchUnavailable("the ddgs package is not installed (pip install ddgs)") from err
    with DDGS() as client:
        rows = list(client.text(query, max_results=limit) or [])
    out = []
    for row in rows:
        url = str(row.get("href") or row.get("url") or "")
        if url.startswith(("http://", "https://")):
            out.append(SearchHit(url, str(row.get("title") or ""), str(row.get("body") or ""), "ddgs"))
    return out
