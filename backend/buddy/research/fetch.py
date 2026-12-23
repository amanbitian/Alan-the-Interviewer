"""Read one public web page as plain text, safely.

* Only inside the live window (`require_live`).
* Only http(s) to public addresses: a search result that points at
  localhost, a LAN address or a cloud metadata IP is refused, and so is a
  redirect to one (redirects are followed by hand and re-checked).
* Size and time limits; HTML and plain text only.
* Sites that need a login or forbid automated reading are skipped up front.
"""
from __future__ import annotations

import ipaddress
import re
import socket
from html.parser import HTMLParser
from typing import Optional
from urllib.parse import urljoin, urlparse

import httpx

from buddy.research.live import require_live

MAX_BYTES = 1_500_000
MAX_TEXT_CHARS = 60_000
MAX_REDIRECTS = 4
USER_AGENT = "Mozilla/5.0 (compatible; BuddyInterviewResearch/1.0; +local)"

# Behind a login or paywall, or their terms forbid scraping: not read.
SKIP_DOMAINS = (
    "glassdoor.", "linkedin.com", "teamblind.com", "indeed.com", "facebook.com",
    "instagram.com", "x.com", "twitter.com", "tiktok.com", "youtube.com", "leetcode.com",
)


class FetchRefused(RuntimeError):
    pass


def skip_reason(url: str) -> Optional[str]:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return "not an http(s) address"
    host = parsed.hostname.lower()
    for d in SKIP_DOMAINS:
        # "glassdoor." matches any glassdoor.<tld>; "linkedin.com" the domain and its subdomains.
        hit = ("." + host).find("." + d) >= 0 if d.endswith(".") else host == d or host.endswith("." + d)
        if hit:
            return f"{host} needs a login or does not allow automated reading"
    return None


def _public_host(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return False
    return True


class _TextExtractor(HTMLParser):
    _SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form", "iframe", "button"}
    _BLOCK = {"p", "div", "li", "br", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "pre", "blockquote", "section", "article"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):  # noqa: ANN001
        if tag in self._SKIP:
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag in self._BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):  # noqa: ANN001
        if tag in self._SKIP and self._skip:
            self._skip -= 1
        elif tag == "title":
            self._in_title = False
        elif tag in self._BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):  # noqa: ANN001
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> tuple[str, str]:
    """(title, text) from an HTML page."""
    parser = _TextExtractor()
    try:
        parser.feed(html)
    except Exception:  # noqa: BLE001 - a broken page still yields what was parsed
        pass
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return " ".join(parser.title.split()), text[:MAX_TEXT_CHARS]


def fetch_text(url: str, timeout_s: float = 15.0) -> tuple[str, str, str]:
    """(final_url, title, text). Raises FetchRefused or httpx errors."""
    require_live()
    reason = skip_reason(url)
    if reason:
        raise FetchRefused(reason)
    with httpx.Client(follow_redirects=False, timeout=timeout_s, headers={"User-Agent": USER_AGENT}) as client:
        for _ in range(MAX_REDIRECTS + 1):
            host = urlparse(url).hostname or ""
            if not _public_host(host):
                raise FetchRefused(f"{host} is not a public address")
            with client.stream("GET", url) as resp:
                if resp.is_redirect:
                    nxt = urljoin(url, resp.headers.get("location", ""))
                    reason = skip_reason(nxt)
                    if reason:
                        raise FetchRefused(reason)
                    url = nxt
                    continue
                resp.raise_for_status()
                ctype = resp.headers.get("content-type", "").lower()
                if "html" not in ctype and "text/plain" not in ctype:
                    raise FetchRefused(f"not a text page ({ctype or 'unknown type'})")
                body = bytearray()
                for chunk in resp.iter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_BYTES:
                        break
                raw = body.decode(resp.encoding or "utf-8", "replace")
            if "html" in ctype:
                title, text = html_to_text(raw)
            else:
                title, text = "", raw[:MAX_TEXT_CHARS]
            return url, title, text
    raise FetchRefused("too many redirects")
