"""Port of server/services/alan/brain/DomainCandidateContext.ts."""
from __future__ import annotations

import json
import math
import re
from typing import Any, Literal, Optional, TypedDict

from buddy.services.buddy.brain.types._zod import js_number_to_string

# Upper bound on the `candidate_context` string for a domain plan.
#
# The lean projection below is normally a couple of KB, so this is a guard
# rather than a working limit — `experiences[].description` is unbounded and
# one pathological résumé should not push the M1 domain call (already a ~20k
# token prompt) toward its input ceiling.
DOMAIN_CONTEXT_MAX_CHARS = 40_000

# Stand-in for JS `undefined`: keys whose source value is absent are dropped by
# `JSON.stringify`, while an explicit null is kept. We reproduce that by only
# copying keys that are actually present.
_MISSING = object()


class DomainCandidateContextResult(TypedDict):
    text: Optional[str]
    source: Literal["parsedResume", "paragraph"]


def _as_array(value: Any) -> list:
    return value if isinstance(value, list) else []


def _pick(source: Any, keys: tuple[str, ...]) -> dict:
    """Project `keys` from `source` (non-objects read as `{}`), dropping absent keys."""
    obj = source if isinstance(source, dict) else {}
    out: dict = {}
    for k in keys:
        v = obj.get(k, _MISSING)
        if v is not _MISSING:
            out[k] = v
    return out


_JS_WS_CHARS = (
    "\t\n\x0b\x0c\r \xa0\u1680"
    + "".join(chr(c) for c in range(0x2000, 0x200B))
    + "\u2028\u2029\u202f\u205f\u3000\ufeff"
)


def js_trim(s: str) -> str:
    """`String.prototype.trim` — JS whitespace + line terminators only (Python's
    `strip()` also removes \x1c-\x1f / \x85 and keeps \ufeff)."""
    return s.strip(_JS_WS_CHARS)


def js_len(s: str) -> int:
    """`str.length` — UTF-16 code units (an emoji counts 2)."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2


def js_slice(s: str, start: int, end: int) -> str:
    """`str.slice(start, end)` for non-negative bounds, on UTF-16 code units."""
    return s.encode("utf-16-le", "surrogatepass")[2 * start : 2 * end].decode("utf-16-le", "surrogatepass")


_ARRAY_INDEX = re.compile(r"(?:0|[1-9][0-9]*)")


def _is_array_index(key: str) -> bool:
    return bool(_ARRAY_INDEX.fullmatch(key)) and int(key) < 4294967295


def _js_string_literal(s: str) -> str:
    # json.dumps(ensure_ascii=False) matches JSON.stringify's escaping (\b \f \n \r
    # \t, other C0 controls as lowercase \u00xx) except lone surrogates, which
    # well-formed JSON.stringify writes as \udxxx escapes.
    out = json.dumps(s, ensure_ascii=False)
    if any("\ud800" <= ch <= "\udfff" for ch in out):
        out = "".join(f"\\u{ord(ch):04x}" if "\ud800" <= ch <= "\udfff" else ch for ch in out)
    return out


def _js_encode(v: Any, gap: str, indent: str, in_array: bool) -> Optional[str]:
    """One value as JSON.stringify writes it; None means "omit" (undefined)."""
    if v is _MISSING:
        return "null" if in_array else None
    if v is None:
        return "null"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, str):
        return _js_string_literal(v)
    if isinstance(v, (int, float)):
        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
            return "null"
        return js_number_to_string(v)
    inner_indent = indent + gap
    if isinstance(v, dict):
        # Object.keys order: array-index keys ascending first, then insertion order.
        keys = [str(k) for k in v.keys()]
        idx = sorted((k for k in keys if _is_array_index(k)), key=int)
        ordered = idx + [k for k in keys if not _is_array_index(k)]
        lookup = {str(k): val for k, val in v.items()}
        parts: list[str] = []
        for k in ordered:
            enc = _js_encode(lookup[k], gap, inner_indent, False)
            if enc is None:
                continue
            parts.append(f"{_js_string_literal(k)}:{' ' if gap else ''}{enc}")
        if not parts:
            return "{}"
        if not gap:
            return "{" + ",".join(parts) + "}"
        return "{\n" + inner_indent + (",\n" + inner_indent).join(parts) + "\n" + indent + "}"
    if isinstance(v, (list, tuple)):
        items = [_js_encode(x, gap, inner_indent, True) for x in v]
        if not items:
            return "[]"
        if not gap:
            return "[" + ",".join(items) + "]"  # type: ignore[arg-type]
        return "[\n" + inner_indent + (",\n" + inner_indent).join(items) + "\n" + indent + "]"  # type: ignore[arg-type]
    raise TypeError(f"Do not know how to serialize a {type(v).__name__}")


def js_json_stringify(value: Any, indent: Optional[int] = None) -> str:
    """`JSON.stringify(value)` / `JSON.stringify(value, null, indent)` byte-for-byte
    for JSON-shaped data: JS number printing (`2.0` → `2`, `1e-7`), NaN/Infinity →
    `null`, `_MISSING` (JS `undefined`) dropped from objects, Object.keys order,
    non-ASCII unescaped. Raises like JSON.stringify on unserialisable input."""
    out = _js_encode(value, " " * indent if indent else "", "", False)
    return out if out is not None else "null"


def _js_stringify(value: Any, indent: Optional[int] = None) -> str:
    return js_json_stringify(value, indent)


def domain_candidate_context(
    profile_snapshot: Optional[dict[str, Any]], claims: dict[str, Any]
) -> DomainCandidateContextResult:
    """`candidate_context` for the DOMAIN path: a lean projection of the parsed
    résumé, not the short prose paragraph the general path sends.

    Why the domain path needs this at all (Shahriar, 2026-09-24): M1 domain mines
    this string for tool names to fill `resumeAlternatives` on every hands_on
    stage — the pool the orchestrator draws from when the candidate rules out a
    JD tool. `candidate_context_paragraph` emits only role titles, companies, dates
    and education (~340 chars), so the skills — the one place a tool like "Oracle
    Manufacturing" or "NetSuite" is actually named — never reached M1 and
    `resumeAlternatives` came back empty.

    Why only these fields (Shahriar, 2026-09-26): stringifying the whole snapshot
    was ~10 KB, most of it personal identifiers, label fields ("industry",
    "current_seniority"), empty arrays and phrase lists ("workflows", "key_tasks")
    — none of which can name a tool. Projecting the tool-bearing fields is ~4x
    smaller for the same signal, with less noise competing for attention on M1's
    tool-mining pass. M1 reads this as free text (Rule M8c), so the shape is ours
    to choose and no prompt change is needed.

    Two outcomes only: the projection, or the general path's prose paragraph when
    there is no usable `parsedResume`. The general M1 path is deliberately NOT
    changed — it feeds the full claim graph separately and its prompt is tuned
    around that.
    """
    fallback: DomainCandidateContextResult = {
        "text": candidate_context_paragraph(claims),
        "source": "paragraph",
    }
    if not isinstance(profile_snapshot, dict):
        return fallback

    parsed = profile_snapshot.get("parsedResume")
    if not isinstance(parsed, dict):
        return fallback

    lean: dict[str, Any] = {}
    # `skills` is NOT in the 2026-09-26 spec's keep list, but it is also not in
    # its drop list — and the 2026-09-24 doc that started this work named it
    # first as the field carrying "Oracle Manufacturing", "NetSuite",
    # "Anaplan". It is a short array of bare tool names: the densest tool
    # signal in the profile for the fewest bytes. Dropping it on a snapshot
    # whose `skills_with_yoe` is empty would undo the whole point of sending a
    # résumé at all, so it is kept.
    lean.update(_pick(parsed, ("skills", "skills_with_yoe")))
    lean["experiences"] = [
        _pick(entry, ("title", "company", "skills", "description", "is_current"))
        for entry in _as_array(parsed.get("experiences"))
    ]
    lean["accomplishment_projects"] = [
        _pick(entry, ("title", "description")) for entry in _as_array(parsed.get("accomplishment_projects"))
    ]
    lean.update(_pick(parsed, ("summary",)))

    try:
        text = _js_stringify(lean)
    except (TypeError, ValueError, RecursionError):
        # A circular or otherwise unserialisable blob must not take plan
        # generation down with it.
        return fallback
    # Absent source values are dropped (as `JSON.stringify` drops undefined), so
    # a parsedResume carrying none of these fields collapses to the empty-ish
    # projection below rather than to something M1 could mine.
    if not text or text == "{}" or text == LEAN_EMPTY:
        return fallback
    if js_len(text) > DOMAIN_CONTEXT_MAX_CHARS:
        return fallback
    return {"text": text, "source": "parsedResume"}


# What the projection stringifies to when every tool-bearing field is absent.
LEAN_EMPTY = _js_stringify({"experiences": [], "accomplishment_projects": []})


def _nn(value: Any, default: Any) -> Any:
    """JS `value ?? default`."""
    return default if value is None else value


def candidate_context_paragraph(claims: dict[str, Any]) -> Optional[str]:
    parts: list[str] = []
    if claims.get("appliedRole"):
        parts.append(f"Applied role: {claims['appliedRole']}.")
    roles: list[str] = []
    for e in (_nn(claims.get("employment"), []))[:3]:
        line = " at ".join(str(x) for x in (e.get("title"), e.get("company")) if x)
        if e.get("startDate") or e.get("endDate"):
            line += f" ({_nn(e.get('startDate'), '?')} – {_nn(e.get('endDate'), 'present')})"
        if len(js_trim(line)) > 0:
            roles.append(line)
    if len(roles) > 0:
        parts.append(f"Recent roles: {'; '.join(roles)}.")
    education: list[str] = []
    for e in (_nn(claims.get("education"), []))[:2]:
        line = ", ".join(str(x) for x in (e.get("degree"), e.get("institution")) if x)
        if len(js_trim(line)) > 0:
            education.append(line)
    if len(education) > 0:
        parts.append(f"Education: {'; '.join(education)}.")
    text = js_trim(" ".join(parts))
    return text if len(text) > 0 else None


# ── Local addition (not in DomainCandidateContext.ts) ───────────────────────
#
# On the hosted platform every candidate has a structured `parsedResume` (the
# supply-flow parser), so the paragraph fallback above is a rare edge. Locally
# the normal way to add a résumé is to upload a PDF / text file, which stores
# only `parsedResume.resume_text`: no `skills`, no `experiences`. The lean
# projection is then empty and M1 domain received the paragraph alone — role
# titles, companies and dates at best — so the skills, tools and project
# descriptions the candidate wrote never reached the question planner and
# `resumeAlternatives` came back empty (the very bug the projection was added
# upstream to fix, re-opened by the local résumé shape).
#
# `local_domain_candidate_context` keeps the ported function untouched and
# only upgrades its paragraph fallback: when the snapshot carries résumé text,
# that text (contact details scrubbed, capped) is what M1 reads. M1 treats
# `candidate_context` as free text, so no prompt change is needed.

# ~3k tokens. A résumé is normally 3-8k characters; the cap keeps a pasted
# portfolio from crowding the 17-stage plan out of a local context window.
RESUME_TEXT_CONTEXT_MAX_CHARS = 12_000

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}")
# Links with a scheme, and scheme-less links to the profile sites a résumé
# usually carries. NOT a generic "word.tld/..." pattern: that would delete
# skills such as "ASP.NET/C#".
_PROFILE_HOSTS = (
    r"linkedin|github|gitlab|bitbucket|kaggle|medium|stackoverflow|twitter|facebook|instagram|behance|dribbble|"
    r"hackerrank|leetcode|codepen|x"
)
_URL_RE = re.compile(
    rf"(?:https?://|www\.)\S+|(?<![\w.@-])(?:[\w-]+\.)*(?:{_PROFILE_HOSTS})\.(?:com|org|io)/\S*", re.I
)
# A phone number: 9-15 digits with the usual separators (PDF text often uses
# non-breaking spaces and en dashes), on one line.
_PHONE_RE = re.compile(r"(?<![\w.])\+?\(?\d[\d \t ().–-]{7,}\d(?!\w)")
_YEAR_TOKEN_RE = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
_IPV4_RE = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}")
_BLANK_LINES_RE = re.compile(r"\n\s*\n+")
_SPACES_RE = re.compile(r"[ \t ]+")
# How much of a separately entered Summary is put in front of the résumé text.
SUMMARY_PREFIX_MAX_CHARS = 1_000


def _scrub_phone(match: "re.Match[str]") -> str:
    """Blank a phone-shaped run of digits, but keep what only looks like one:
    a date range ("2019 - 2021 (2 years)", "2019-03 - 2021-08",
    "03.2019 - 08.2021" — two year-like groups), a "2018 - 2021" pair (8
    digits) and an IP address."""
    run = match.group(0)
    digits = sum(ch.isdigit() for ch in run)
    if not 9 <= digits <= 15:
        return run
    if len(_YEAR_TOKEN_RE.findall(run)) >= 2 or _IPV4_RE.fullmatch(run.strip()):
        return run
    return " "


def _scrub_contact_details(raw: str) -> str:
    text = _EMAIL_RE.sub(" ", raw)
    text = _URL_RE.sub(" ", text)
    return _PHONE_RE.sub(_scrub_phone, text)


def _tidy(text: str) -> str:
    lines = [_SPACES_RE.sub(" ", line).strip(" |,;·•-\t") for line in text.replace("\r", "\n").split("\n")]
    return _BLANK_LINES_RE.sub("\n", "\n".join(lines)).strip()


def resume_text_context(profile_snapshot: Optional[dict[str, Any]]) -> Optional[str]:
    """The uploaded résumé's text as a `candidate_context` string: e-mail
    addresses, phone numbers and profile links removed (the lean projection
    never carried personal identifiers either), whitespace collapsed, cut at a
    line break under `RESUME_TEXT_CONTEXT_MAX_CHARS`. None when there is no
    usable text. Street addresses and dates of birth are NOT detected."""
    parsed = profile_snapshot.get("parsedResume") if isinstance(profile_snapshot, dict) else None
    raw = parsed.get("resume_text") if isinstance(parsed, dict) else None
    if not isinstance(raw, str):
        return None
    text = _tidy(_scrub_contact_details(raw))
    if not text:
        return None
    # A Summary typed on the Candidates page is stored next to the résumé text;
    # keep it, in front, unless the résumé already says the same thing.
    summary = parsed.get("summary")
    if isinstance(summary, str):
        summary = _tidy(_scrub_contact_details(summary))[:SUMMARY_PREFIX_MAX_CHARS].strip()
        if summary and summary not in text:
            text = f"Summary: {summary}\n{text}"
    if len(text) > RESUME_TEXT_CONTEXT_MAX_CHARS:
        cut = text.rfind("\n", 0, RESUME_TEXT_CONTEXT_MAX_CHARS)
        text = text[: cut if cut > RESUME_TEXT_CONTEXT_MAX_CHARS // 2 else RESUME_TEXT_CONTEXT_MAX_CHARS].rstrip()
    return text or None


def _has_structured_resume(profile_snapshot: Optional[dict[str, Any]]) -> bool:
    """Whether the snapshot carries any of the fields that can name a tool:
    skills, roles or projects. A snapshot with only a `summary` (the Candidates
    page copies its Summary field there) does not count — its projection is a
    summary and two empty lists, which would hide the uploaded résumé."""
    parsed = profile_snapshot.get("parsedResume") if isinstance(profile_snapshot, dict) else None
    if not isinstance(parsed, dict):
        return False
    return any(
        isinstance(parsed.get(key), list) and len(parsed[key]) > 0
        for key in ("skills", "skills_with_yoe", "experiences", "accomplishment_projects")
    )


def local_domain_candidate_context(
    profile_snapshot: Optional[dict[str, Any]], claims: dict[str, Any]
) -> dict[str, Any]:
    """`domain_candidate_context`, with the uploaded résumé text standing in
    when the snapshot has text but no structured résumé (no skills, roles or
    projects) — whether the ported function fell back to the paragraph or
    projected a summary alone. `source` is then `resumeText`."""
    ctx = domain_candidate_context(profile_snapshot, claims)
    if ctx["source"] != "paragraph" and _has_structured_resume(profile_snapshot):
        return dict(ctx)
    text = resume_text_context(profile_snapshot)
    if text is None:
        return dict(ctx)
    return {"text": text, "source": "resumeText"}
