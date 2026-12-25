"""Project deep dive: a README, notes and text files become facts, and the facts become an interview.

The interview is an ordinary one with only the section "projects". It gets the lines about the project in the place of the
resume, so every rule that keeps Buddy from inventing a past works here too: each question is about one line that exists
(`builder`), and may only use names and numbers that are written down (`checks.invented`).

Pure rules, no model. Files with keys or passwords are not read, and a line that looks like a secret is left out before
anything else sees it. The files themselves are never stored, only the lines the questions need.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Iterable, Optional

from buddy.errors import UnprocessableEntityError
from buddy.services.buddy.blueprint import inputs, rules, sessions

MAX_FILES = 20
MAX_BYTES = 200 * 1024
MAX_SHOWN = 200                 # facts sent to the page
MIN_WORDS, MAX_WORDS = 6, 45    # of a sentence a question can be built on
NOTES = "Your notes"
MINUTES = (30, 45, 60)

Fact = dict[str, Any]           # {"kind", "text", "file", "line"}
# The best things to ask about, in turns: decisions, what broke, numbers, then how it works.
ASKED_KINDS = ("decision", "problem", "number", "detail")

# ── files that are not read ──────────────────────────────────────────────────
_SECRET_FILE = re.compile(
    r"^\.env|^\.?(?:npmrc|pypirc|netrc|htpasswd|pgpass|git-credentials)$|^id_(?:rsa|dsa|ecdsa|ed25519)"
    r"|\.(?:pem|key|pfx|p12|jks|keystore|kdbx|ppk|asc|crt|cer|env)$"
    r"|^(?:.*[._-])?(?:credentials?|secrets?|passwords?|service[_-]?account[\w-]*)(?:\.\w+)*$", re.I)
_MADE_BY_TOOL = re.compile(r"^(?:package-lock\.json|yarn\.lock|pnpm-lock\.ya?ml|poetry\.lock|uv\.lock|cargo\.lock|composer\.lock)$|\.min\.\w+$|\.map$", re.I)
_CODE = ("py", "js", "jsx", "ts", "tsx", "java", "kt", "go", "rs", "rb", "php", "c", "h", "cpp", "cs", "swift", "scala", "sql", "sh", "ps1", "r", "css", "vue")
_SETTINGS = ("json", "yaml", "yml", "toml", "ini", "cfg", "conf", "xml", "csv", "tf", "gradle", "properties", "lock")
_SETTINGS_NAME = re.compile(r"^(?:requirements.*\.txt|dockerfile.*|makefile|gemfile|pipfile)$", re.I)


def _base(name: str) -> str:
    return re.split(r"[\\/]", name.strip())[-1]


def _ending(name: str) -> str:
    return _base(name).rsplit(".", 1)[-1].lower() if "." in _base(name) else ""


def _refused(name: str, text: str) -> str:
    """Why a file is left out, or ""."""
    if _SECRET_FILE.search(_base(name)):
        return "This kind of file holds keys or passwords, so Buddy did not read it."
    if len(text.encode("utf-8", "ignore")) > MAX_BYTES:
        return "It is larger than 200 KB."
    if "\x00" in text or text.count("\ufffd") > max(3, len(text) // 50):
        return "It is not a text file."
    if _MADE_BY_TOOL.search(_base(name)):
        return "A tool wrote this file, so there is nothing to ask you about it."
    return "" if text.strip() else "It is empty."


# ── lines that look like a secret ────────────────────────────────────────────
_KEY_STARTS, _KEY_ENDS = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY"), re.compile(r"-----END [A-Z ]*PRIVATE KEY")
_TOKEN = re.compile(
    r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b|\bgh[pousr]_\w{20,}|\bgithub_pat_\w{20,}|\bglpat-[\w-]{15,}|\b[sprk]k[-_][\w-]{16,}|\bxox[a-z]-[\w-]{10,}"
    r"|\bAIza[\w-]{30,}|\bhf_\w{20,}|\beyJ[\w-]{10,}\.[\w-]{10,}|\bBearer\s+[\w.~+/-]{16,}|\w://[^\s/:@]+:[^\s/@]+@", re.I)
_LONG = re.compile(r"(?<![\w/])[\w+=-]{32,}(?![\w/])")
_NAMED = re.compile(
    r"(?:pass(?:word|wd|phrase|code)|pwd|secret|token|api[ _-]?key|(?:access|private|secret|account|encryption)[ _-]?key|credentials?)"
    r"[*_`\"'\]]*\s*(:=|=>|=|:)[*_`]*\s*(.+)$", re.I)
_SPOKEN = re.compile(r"\b(?:password|passcode|pin|secret|token|key)\s+is\s+[\"'`]?(?=\S*\d)\S{4,}", re.I)
# The value comes from somewhere else, or there is none.
_NO_VALUE = re.compile(r"^[\"'`]?(?:os\.|process\.env|(?:get)?env\b|\$|<|\{\{|settings\.|config\.|[\w.]+\(|str\b|string\b|none\b|null\b|optional|[\"'`]?[,;)}\]]*$)", re.I)


def is_secret(line: str, code: bool = False) -> bool:
    """A line that seems to hold a key or a password. Hiding one line too many costs nothing. In `code` a value without
    quotes is only another name ("self.token = token")."""
    if _TOKEN.search(line) or _SPOKEN.search(line):
        return True
    if any(re.search(r"\d", x) and re.search(r"[a-z]", x) and re.search(r"[A-Z]", x) for x in _LONG.findall(line)):
        return True
    named = _NAMED.search(line)
    if not named or _NO_VALUE.match(value := named[2].strip()):
        return False
    if value[0] in "\"'`" or code:
        return value[0] in "\"'`"
    # "Token: short-lived, renewed every 15 minutes" is a sentence. "password=x" never is.
    return named[1] != ":" or len(value.split()) <= 4


def _without_secrets(text: str, code: bool) -> tuple[list[str], list[int]]:
    """(lines with the secret ones emptied, their numbers)"""
    lines, hidden, inside = text.replace("\r\n", "\n").replace("\r", "\n").split("\n"), [], False
    for i, line in enumerate(lines):
        inside = inside or bool(_KEY_STARTS.search(line))
        if inside or is_secret(line, code):
            hidden.append(i + 1)
            # A whole paragraph can be one line. Then only the sentence with the secret goes, if the rest is clean.
            rest = "" if inside or code else " ".join(s for s in inputs._SENTENCE.split(line) if not is_secret(s))
            lines[i] = "" if is_secret(rest) else rest
        inside = inside and not _KEY_ENDS.search(line)
    return lines, hidden


# ── text → sentences with their line ─────────────────────────────────────────
Block = tuple[str, int, str]    # (text, line it starts on, heading above it)
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")
_ITEM = re.compile(r"^\s*(?:[-*+•]|\d{1,2}[.)])\s+(?:\[[ xX]\]\s+)?")
_LINK_LIST = re.compile(r"^[*_]*\[[^\]]*\]\([^)]*\)[*_]*\s*(?:$|[:\-–—(])")
# These parts say how to start the project, not what somebody did.
_HOW_TO = re.compile(r"^(?:install\w*|setup|set[- ]up|getting started|quick ?start|usage|how to (?:run|use|install)|run(?:ning)?\b.*|license|contribut\w+|"
                     r"(?:table of )?contents|requirements|prerequisites|commands?|credits|acknowledge?ments|links|badges)\b", re.I)


def _plain(line: str) -> str:
    """Markdown and HTML signs taken out; the words stay as they are."""
    line = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", line)
    line = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line)
    line = re.sub(r"</?[a-zA-Z][^>]*>|<!--.*?-->|https?://\S+", " ", line)
    line = re.sub(r"\*\*|__(?=\w)|(?<=\w)__|`|~~|(?<!\w)\*(?=\w)|(?<=\w)\*(?!\w)", "", line)
    return re.sub(r"\s+", " ", line).strip()


def _document(lines: list[str]) -> tuple[list[Block], list[tuple[str, int]]]:
    """(paragraphs and list items, headings) of a README or notes. Code examples and tables are left out."""
    blocks: list[Block] = []
    headings: list[tuple[str, int]] = []
    parts: list[tuple[str, int]] = []
    fence, heading = "", ""

    def close() -> None:
        if parts:
            blocks.extend(_sentences(parts, heading))
            parts.clear()

    for number, raw in enumerate(lines, 1):
        mark = re.match(r"^\s*(```|~~~)", raw)
        if mark or fence:
            close()
            fence = "" if fence and mark and mark[1] == fence else fence or (mark[1] if mark else "")
            continue
        title = _HEADING.match(raw)
        if not title and re.match(r"^\s*(?:={3,}|-{3,})\s*$", raw) and len(parts) == 1 and len(parts[0][0].split()) <= 10:
            heading = parts.pop()[0]      # "Title" with a line of === under it
            headings.append((heading, number - 1))
            continue
        if title or not raw.strip() or raw.lstrip().startswith("|"):
            close()
            if title and (text := _plain(title[1])):
                heading = text
                headings.append((text, number))
            continue
        if _ITEM.match(raw):
            close()
        item = _ITEM.sub("", raw)
        if _ITEM.match(raw) and _LINK_LIST.match(item):
            continue    # "- [Guide](guide.md): how to start" is a table of contents
        if text := _plain(item):
            parts.append((text, number))
    close()
    return blocks, headings


def _sentences(parts: list[tuple[str, int]], heading: str) -> list[Block]:
    """One paragraph over several lines → its sentences, each with the line it starts on."""
    text, starts = "", []
    for piece, number in parts:
        text += " " if text else ""
        starts.append((len(text), number))
        text += piece
    out, at = [], 0
    for sentence in inputs._SENTENCE.split(text):
        at = text.index(sentence, at)
        out.append((sentence.strip(), next(number for start, number in reversed(starts) if start <= at), heading))
        at += len(sentence)
    return out


_COMMENT = re.compile(r"^\s*(?:#(?!!|include|define|region|endregion)|//+|--|\*(?!/)|/\*+)\s?(.*?)\s*(?:\*/)?\s*$")
_QUOTES = re.compile(r'"""|\'\'\'')
_LOOKS_LIKE_CODE = re.compile(r"[{}();=<>|\\]|\w\(|->|^\s*(?:import|from|return|const|let|var|def|class|TODO|noqa|type:|eslint|@)\b", re.I)
_NAME = re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:public\s+)?(?:abstract\s+)?(?:class|interface|struct|trait|CREATE TABLE(?: IF NOT EXISTS)?)\s+[\"`]?([A-Za-z_]\w{2,})", re.I)


def _code(lines: list[str]) -> list[Block]:
    """The sentences in comments and descriptions. Code itself is not something to read out."""
    blocks: list[Block] = []
    parts: list[tuple[str, int]] = []
    inside = False
    for number, raw in enumerate([*lines, ""], 1):
        marks, comment = len(_QUOTES.findall(raw)), _COMMENT.match(raw)
        text = _QUOTES.sub("", raw).strip() if inside or marks else comment[1].strip() if comment else ""
        if marks % 2:
            inside = not inside
        if text and not _LOOKS_LIKE_CODE.search(text):
            parts.append((text, number))
            continue
        if parts:
            blocks += _sentences(parts, "")
            parts = []
    return blocks


# ── sentences → facts ────────────────────────────────────────────────────────
_DECISION = re.compile(
    r"\b(?:chose|chosen|choose|decid\w+|decision|instead of|rather than|because|so that|trade-?offs?|switched|replaced|migrated|moved (?:from|to|away)|"
    r"in favou?r of|on purpose|deliberately|prefer\w*|the reason|considered|rejected|picked)\b", re.I)
_PROBLEM = re.compile(
    r"\b(?:bugs?|fail(?:s|ed|ure|ures|ing)?|crash\w*|broke|broken|breaks|outages?|incidents?|went wrong|problems?|issues?|slow|timeouts?|timed out|leak\w*|"
    r"race condition|deadlocks?|limitations?|lost|lose|duplicates?|wrong|hard(?:est)? part|struggl\w+|rolled back|does not work|doesn'?t work)\b", re.I)
_DECISION_PART = re.compile(r"^(?:why\b|decisions?|design decisions?|trade-?offs?|alternatives|adr\b|how we chose)", re.I)
_PROBLEM_PART = re.compile(r"^(?:known (?:issues|problems|bugs|limits)|limitations?|problems?|what (?:broke|went wrong)|incidents?|lessons|post-?mortem|challenges)", re.I)


def _kind(text: str, heading: str) -> str:
    if _DECISION.search(text) or _DECISION_PART.match(heading):
        return "decision"
    if _PROBLEM.search(text) or _PROBLEM_PART.match(heading):
        return "problem"
    return "number" if inputs._NUMBER_CLAIM.search(text) else "detail"


def _facts_of(name: str, lines: list[str]) -> list[Fact]:
    settings, code = _ending(name) in _SETTINGS or bool(_SETTINGS_NAME.match(_base(name))), _ending(name) in _CODE
    fact = lambda what, text, line: {"kind": what, "text": text, "file": name, "line": line}  # noqa: E731
    blocks, headings = ([], []) if settings else (_code(lines), []) if code else _document(lines)
    out = [fact("heading", text, line) for text, line in headings]
    for text, line, heading in blocks:
        if MIN_WORDS <= len(text.split()) <= MAX_WORDS and not _HOW_TO.match(heading) and not re.search(r"\b(?:copyright|licen[cs]ed?)\b", text, re.I):
            out.append(fact(_kind(text, heading), text, line))
    for number, line in enumerate(lines, 1):
        out += [fact("tool", tool, number) for tool in inputs.skills_in(line)]
        if code and (found := _NAME.match(line)):
            out.append(fact("name", found[1], number))
    return out


def _order(file: dict[str, str]) -> tuple[bool, bool, bool]:
    """Own notes say most about the person, then the README, then other documents, then code."""
    return file["name"] != NOTES, not _base(file["name"]).lower().startswith("readme"), _ending(file["name"]) in (*_CODE, *_SETTINGS)


def read(files: Iterable[dict[str, str]], notes: str = "", name: str = "", leave_out: Iterable[str] = ()) -> dict[str, Any]:
    """{"name", "facts", "skipped": [{file, reason}], "hidden": [{file, line, reason}], "ready", "problem"}.
    `files` = [{"name", "text"}]; `leave_out` = sentences the person took off the list. A fact with "asked" can become a
    question, the others only tell Buddy which names exist."""
    given = [{"name": str(f["name"]).strip()[:200] or "file", "text": f["text"] or ""} for f in files]
    if len(given) > MAX_FILES:
        raise UnprocessableEntityError(f"That is {len(given)} files. Choose up to {MAX_FILES}.")
    skipped, hidden, facts = [], [], []
    if len(notes.encode("utf-8", "ignore")) > MAX_BYTES:
        raise UnprocessableEntityError("Your notes are longer than 200 KB. Keep the part about your project.")
    for file in sorted([*([{"name": NOTES, "text": notes}] if notes.strip() else []), *given], key=_order):
        if reason := _refused(file["name"], file["text"]):
            skipped.append({"file": file["name"], "reason": reason})
            continue
        lines, secret = _without_secrets(file["text"], _ending(file["name"]) in _CODE)
        hidden += [{"file": file["name"], "line": number, "reason": "It looks like a key or a password."} for number in secret]
        for i, line in enumerate(lines):
            if inputs.is_instruction(line):
                hidden.append({"file": file["name"], "line": i + 1, "reason": "It tells Buddy how to run or score the interview."})
                lines[i] = ""
        facts += _facts_of(file["name"], lines)
    out, seen, dropped = [], set(), {" ".join(text.split()).casefold() for text in leave_out}
    for fact in facts:
        key = (fact["kind"], fact["text"].casefold())
        if key not in seen and fact["text"].casefold() not in dropped:
            seen.add(key)
            out.append(fact)
    title = " ".join(name.split())[:80] or next((f["text"] for f in out if f["kind"] == "heading"), "")[:80] or "your project"
    asked = _asked(out)
    out = [{**fact, "asked": fact["kind"] in ASKED_KINDS and fact["text"] in asked} for fact in out]
    problem = "" if len(asked) >= 2 else (
        "I found too little to ask about. Add at least two full sentences about what you built, why, and what went wrong.")
    return {"name": title, "facts": out, "skipped": skipped, "hidden": hidden, "ready": not problem, "problem": problem}


# ── facts → the text the interview is built from ─────────────────────────────
# "Open the page and click Start" tells a user what to do. It is nothing somebody did.
_FOR_USERS = re.compile(r"\byou(?:r|rs)?\b|^(?:please |then |now |first,? |to )?(?:run|open|click|press|install|load|start|stop|set|see|go|copy|paste|add|use|choose|"
                        r"select|pick|type|enter|create|clone|make sure|check|read|note|visit|download|edit|change|switch|do not|don't|never|always)\b", re.I)
_OWN_WORK = re.compile(r"\b(?:I|we|my|our)\b|\b(?!need|speed|feed|embed|shared|based|used|required|supported|distributed)\w{3,}ed\b|\b(?:built|wrote|chose|led|made|cut|ran|took|broke|lost)\b", re.I)
_ENOUGH = 6


def _asked(facts: list[Fact]) -> list[str]:
    """The sentences for the questions, best first: one of each kind in turns, because the builder starts at the top.
    What somebody did comes before what the program does. Instructions for users only fill up a very short text."""
    usable = sorted((f for f in facts if f["kind"] in ASKED_KINDS), key=lambda f: not _OWN_WORK.search(f["text"]))
    good = [f for f in usable if not _FOR_USERS.search(f["text"])]
    if len(good) < _ENOUGH:
        good += [f for f in usable if f not in good]
    queues = [[f["text"] for f in good if f["kind"] == kind] for kind in ASKED_KINDS]
    mixed = [queue[i] for i in range(max(map(len, queues), default=0)) for queue in queues if i < len(queue)]
    # The builder has its own idea of a usable line, so it decides, one line at a time.
    return [text for text in dict.fromkeys(mixed) if inputs.usable_lines(f"Projects\n- {text}") == [text]][: inputs.MAX_RESUME_LINES]


def interview_text(found: dict[str, Any]) -> str:
    """The project written like a resume. The names under "Skills" are only there so that Buddy may say them."""
    tools = list(dict.fromkeys(f["text"] for f in found["facts"] if f["kind"] in ("tool", "name")))[:60]
    return "\n".join(["Projects", *(f"- {text}" for text in _asked(found["facts"])), "", "Skills", ", ".join(tools), f"Project name: {found['name']}"])


def setup_for(found: dict[str, Any], *, role: str, level: str, minutes: int, mode: str) -> dict[str, Any]:
    if not found["ready"]:
        raise UnprocessableEntityError(found["problem"])
    difficulty = rules.LEVEL_NEEDED[level]
    return {
        "mode": "practice", "inputCase": "resume", "resumeText": interview_text(found), "jdText": "", "role": role, "level": level,
        "roleTitle": f"Project deep dive: {found['name']}", "topic": "", "company": None, "companyName": "", "companyGroup": "",
        "durationMinutes": minutes, "questionSource": "random", "codingTopics": [], "difficulty": difficulty,
        "sections": [{"section": "projects", "difficulty": difficulty, "choice": None}], "interviewMode": mode, "interviewerStyle": "",
        "noMemory": False, "focus": [],
        # Says that the text is about a project, not a resume (what Buddy calls it, and where a fact comes from).
        "projectName": found["name"],
    }


def start(user_id: int, launch_id: str, found: dict[str, Any], start_at: Optional[datetime] = None, **choices: Any) -> str:
    """Creates the interview and returns its id. The same launch twice gives the same interview."""
    from buddy.services.buddy.mock_interview import create_mock

    setup = setup_for(found, **choices)
    if errors := inputs.check(setup)["errors"]:
        raise UnprocessableEntityError(errors[0]["message"])
    return create_mock(user_id, launch_id, sessions.mock_setup(setup, setup["roleTitle"], start_at)).id
