"""The AI engineering coding problems (bank/ai_coding.py) and the extra hidden tests (bank/more_tests.json).

Everything runs in this process, so no Docker is needed. The JavaScript references run in one node process.
"""
from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import pytest

from buddy.services.buddy.blueprint import rules
from buddy.services.buddy.blueprint.coding_bank import _LEVEL, _TOPIC
from buddy.tech import bank
from buddy.tech.bank.ai_coding import AI_CODING_PROBLEMS
from buddy.tech.bank.blind import BLIND_PROBLEMS
from buddy.tech.bank.coding import CODING_PROBLEMS
from buddy.tech.bank.role_coding import ROLE_CODING_PROBLEMS
from buddy.tech.bank.sql_coding import SQL_CODING_PROBLEMS
from buddy.tech.bank.sql_interview import SQL_INTERVIEW_PROBLEMS
from buddy.tech.bank.topic_coding import TOPIC_CODING_PROBLEMS
from buddy.tech.constants import LEVEL_DIFFICULTY, ROLE_FAMILIES, problem_coding_topics
from buddy.tech.problem_bank import _expected_from_reference, validate_problem
from buddy.tech.sandbox import outputs_match

OLD_PROBLEMS = {p["id"]: p for p in (*BLIND_PROBLEMS, *CODING_PROBLEMS, *ROLE_CODING_PROBLEMS, *TOPIC_CODING_PROBLEMS,
                                     *SQL_CODING_PROBLEMS, *SQL_INTERVIEW_PROBLEMS)}
MORE_TESTS = json.loads(Path(bank.__file__).with_name("more_tests.json").read_text("utf8"))
RECORD_KEYS = set(ROLE_CODING_PROBLEMS[0]) | {"extra"}

# Two mistakes that people really make, for each problem. Each must fail at least one hidden test.
WRONG_SOLUTIONS: dict[str, list[str]] = {
    "fuse_search_results": [
        # ties stay in the order of the dict
        """
def fuse_results(keyword, vector, k):
    totals = {}
    for results in (keyword, vector):
        for rank, doc in enumerate(results, 1):
            totals[doc] = totals.get(doc, 0) + 1 / (k + rank)
    return sorted(totals, key=totals.get, reverse=True)
""",
        # sorts by the best rank and not by the points
        """
def fuse_results(keyword, vector, k):
    best = {}
    for results in (keyword, vector):
        for rank, doc in enumerate(results, 1):
            best[doc] = min(best.get(doc, rank), rank)
    return sorted(best, key=lambda d: (best[d], d))
""",
    ],
    "mean_reciprocal_rank": [
        # leaves questions without a good result out of the average
        """
def mean_reciprocal_rank(searches, k):
    scores = []
    for results, good in searches:
        for rank, doc in enumerate(results[:k], 1):
            if doc in good:
                scores.append(1 / rank)
                break
    return sum(scores) / len(scores) if scores else 0
""",
        # ignores k
        """
def mean_reciprocal_rank(searches, k):
    total = 0
    for results, good in searches:
        ranks = [i + 1 for i, doc in enumerate(results) if doc in good]
        total += 1 / ranks[0] if ranks else 0
    return total / len(searches) if searches else 0
""",
    ],
    "pack_model_requests": [
        # a text that is too long closes the open request
        """
def pack_requests(tokens, max_items, max_tokens):
    requests, too_long, current, total = [], [], [], 0
    for i, size in enumerate(tokens):
        if size > max_tokens or len(current) == max_items or total + size > max_tokens:
            if current:
                requests.append(current)
            current, total = [], 0
        if size > max_tokens:
            too_long.append(i)
        else:
            current.append(i)
            total += size
    if current:
        requests.append(current)
    return {"requests": requests, "too_long": too_long}
""",
        # does not allow a request that is exactly full
        """
def pack_requests(tokens, max_items, max_tokens):
    requests, too_long, current, total = [], [], [], 0
    for i, size in enumerate(tokens):
        if size > max_tokens:
            too_long.append(i)
            continue
        if current and (len(current) == max_items or total + size >= max_tokens):
            requests.append(current)
            current, total = [], 0
        current.append(i)
        total += size
    if current:
        requests.append(current)
    return {"requests": requests, "too_long": too_long}
""",
    ],
    "ticket_macro_f1": [
        # averages only over the correct labels
        """
def macro_f1(actual, predicted):
    labels, total = set(actual), 0
    for label in labels:
        right = sum(a == p == label for a, p in zip(actual, predicted))
        total += 2 * right / (actual.count(label) + predicted.count(label))
    return total / len(labels) if labels else 0
""",
        # plain accuracy
        """
def macro_f1(actual, predicted):
    return sum(a == p for a, p in zip(actual, predicted)) / len(actual) if actual else 0
""",
    ],
    "error_rate_alarm": [
        # "at least" the limit and not "more than"
        """
def alarm_starts(outcomes, window, limit):
    starts, errors, was_on = [], 0, False
    for i, failed in enumerate(outcomes):
        errors += failed - (outcomes[i - window] if i >= window else 0)
        on = i + 1 >= window and errors * 100 >= limit * window
        if on and not was_on:
            starts.append(i)
        was_on = on
    return starts
""",
        # returns every call while the alarm is on
        """
def alarm_starts(outcomes, window, limit):
    starts, errors = [], 0
    for i, failed in enumerate(outcomes):
        errors += failed - (outcomes[i - window] if i >= window else 0)
        if i + 1 >= window and errors * 100 > limit * window:
            starts.append(i)
    return starts
""",
    ],
    "compare_eval_runs": [
        # a score of 0 looks like a missing one
        """
def compare_runs(old, new, margin):
    out = {"better": [], "worse": [], "same": 0, "not_compared": []}
    for name in sorted(set(old) | set(new)):
        a, b = old.get(name), new.get(name)
        if not a or not b:
            out["not_compared"].append(name)
        elif b - a > margin:
            out["better"].append(name)
        elif a - b > margin:
            out["worse"].append(name)
        else:
            out["same"] += 1
    return out
""",
        # forgets the questions that only the new run has
        """
def compare_runs(old, new, margin):
    out = {"better": [], "worse": [], "same": 0, "not_compared": []}
    for name in sorted(old):
        if name not in new:
            out["not_compared"].append(name)
        elif new[name] - old[name] > margin:
            out["better"].append(name)
        elif old[name] - new[name] > margin:
            out["worse"].append(name)
        else:
            out["same"] += 1
    return out
""",
    ],
    "split_conversations": [
        # measures the pause from the start of the conversation
        """
def split_conversations(events, gap):
    rows = []
    for user, second, tokens in sorted(events):
        if rows and rows[-1][0] == user and second - rows[-1][1] <= gap:
            rows[-1][2] = second
            rows[-1][3] += 1
            rows[-1][4] += tokens
        else:
            rows.append([user, second, second, 1, tokens])
    return sorted(rows, key=lambda r: (r[1], r[0]))
""",
        # returns the rows in the order of the users
        """
def split_conversations(events, gap):
    rows = []
    for user, second, tokens in sorted(events):
        if rows and rows[-1][0] == user and second - rows[-1][2] <= gap:
            rows[-1][2] = second
            rows[-1][3] += 1
            rows[-1][4] += tokens
        else:
            rows.append([user, second, second, 1, tokens])
    return rows
""",
    ],
    "mask_personal_data": [
        # takes everything around the @ up to the next space, also the full stop
        r'''
import re
def mask_personal_data(text):
    text = re.sub(r"\S+@\S+\.\S+", "[EMAIL]", text)
    return re.sub(r"\+?[0-9](?:[ -]?[0-9]){7,}", "[PHONE]", text)
''',
        # phone numbers first
        r'''
import re
def mask_personal_data(text):
    text = re.sub(r"\+?[0-9](?:[ -]?[0-9]){7,}", "[PHONE]", text)
    return re.sub(r"[A-Za-z0-9._+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", "[EMAIL]", text)
''',
    ],
    "live_shortlist": [
        # drops the older passage when scores are equal
        """
import heapq
def run_shortlist(passages, k):
    heap, dropped = [], []
    for i, (name, score) in enumerate(passages):
        heapq.heappush(heap, (score, i, name))
        if len(heap) > k:
            dropped.append(heapq.heappop(heap)[2])
    return {"dropped": dropped, "kept": [n for _, _, n in sorted(heap, key=lambda x: (-x[0], x[1]))]}
""",
        # sorts once at the end, so the order of the dropped ones is wrong
        """
def run_shortlist(passages, k):
    ranked = [name for name, _ in sorted(passages, key=lambda p: -p[1])]
    kept = ranked[:k]
    return {"dropped": [name for name, _ in passages if name not in set(kept)], "kept": kept}
""",
    ],
    "retry_model_calls": [
        # cuts retry_after down to the cap
        """
def run_with_retries(calls, base, cap, max_calls, budget):
    used = 0
    for n, (status, took, after) in enumerate(calls, 1):
        used += took
        if status == 200:
            return {"result": "ok", "calls": n, "time": used}
        if status != 429 and not 500 <= status <= 599:
            return {"result": "failed", "calls": n, "time": used}
        wait = min(cap, max(base * 2 ** (n - 1), after if status == 429 else 0))
        if n == max_calls or used + wait > budget:
            return {"result": "gave_up", "calls": n, "time": used}
        used += wait
""",
        # waits after the last allowed call
        """
def run_with_retries(calls, base, cap, max_calls, budget):
    used = 0
    for n, (status, took, after) in enumerate(calls[:max_calls], 1):
        used += took
        if status == 200:
            return {"result": "ok", "calls": n, "time": used}
        if status != 429 and not 500 <= status <= 599:
            return {"result": "failed", "calls": n, "time": used}
        wait = min(cap, base * 2 ** (n - 1))
        if status == 429:
            wait = max(wait, after)
        if used + wait > budget:
            break
        used += wait
    return {"result": "gave_up", "calls": n, "time": used}
""",
    ],
    "fit_chat_window": [
        # skips a long message and goes on with older ones
        """
def fit_messages(messages, window, reserve):
    left = window - reserve - sum(t for r, t in messages if r == "system")
    if left < 0:
        return []
    kept = []
    for i in range(len(messages) - 1, -1, -1):
        role, tokens = messages[i]
        if role != "system" and tokens <= left:
            left -= tokens
            kept.append(i)
    while kept and messages[kept[-1]][0] == "tool":
        kept.pop()
    return sorted(kept + [i for i, m in enumerate(messages) if m[0] == "system"])
""",
        # leaves tool messages without their call
        """
def fit_messages(messages, window, reserve):
    left = window - reserve - sum(t for r, t in messages if r == "system")
    if left < 0:
        return []
    kept = [i for i, m in enumerate(messages) if m[0] == "system"]
    for i in range(len(messages) - 1, -1, -1):
        role, tokens = messages[i]
        if role == "system":
            continue
        if tokens > left:
            break
        left -= tokens
        kept.append(i)
    return sorted(kept)
""",
    ],
    "semantic_cache": [
        # compares dot products without the lengths
        """
def cache_hits(vectors, min_percent, capacity):
    cache, out = [], []
    for i, v in enumerate(vectors):
        best, found = 0, -1
        for j in cache:
            s = sum(a * b for a, b in zip(v, vectors[j]))
            if s > best:
                best, found = s, j
        if found >= 0 and best * 100 >= min_percent * sum(a * a for a in v):
            out.append(found)
        else:
            out.append(-1)
            cache = (cache + [i])[-capacity:]
    return out
""",
        # stores every question, also one that reused an answer
        """
import math
def cache_hits(vectors, min_percent, capacity):
    cache, out = [], []
    for i, v in enumerate(vectors):
        n = math.sqrt(sum(a * a for a in v))
        unit = [a / n for a in v]
        best, found = -2, -1
        for j, other in cache:
            s = sum(a * b for a, b in zip(unit, other))
            if s > best + 1e-9:
                best, found = s, j
        out.append(found if best >= min_percent / 100 - 1e-9 else -1)
        cache = (cache + [(i, unit)])[-capacity:]
    return out
""",
    ],
    "join_model_stream": [
        # the later empty strings overwrite the id and the name
        """
import json
def join_stream(events):
    text, found = "", {}
    for e in events:
        if e[0] == "done":
            break
        if e[0] == "text":
            text += e[1]
        else:
            old = found.get(e[1], ("", "", ""))
            found[e[1]] = (e[2], e[3], old[2] + e[4])
    calls, broken = [], []
    for n in sorted(found):
        i, name, args = found[n]
        try:
            json.loads(args or "{}")
            calls.append({"id": i, "name": name, "arguments": args or "{}"})
        except ValueError:
            broken.append(i)
    return {"text": text, "calls": calls, "broken": broken}
""",
        # sorts the call numbers as text
        """
import json
def join_stream(events):
    text, found = "", {}
    for e in events:
        if e[0] == "done":
            break
        if e[0] == "text":
            text += e[1]
        else:
            call = found.setdefault(str(e[1]), [e[2], e[3], ""])
            call[2] += e[4]
    calls, broken = [], []
    for n in sorted(found):
        i, name, args = found[n]
        try:
            json.loads(args or "{}")
            calls.append({"id": i, "name": name, "arguments": args or "{}"})
        except ValueError:
            broken.append(i)
    return {"text": text, "calls": calls, "broken": broken}
""",
    ],
    "drop_near_copies": [
        # compares with dropped passages too
        """
import re
def drop_near_copies(passages, percent):
    seen, out = [], []
    for i, text in enumerate(passages):
        words = set(re.findall("[a-z0-9]+", text.lower()))
        if not words:
            continue
        if not any(len(words & o) * 100 >= percent * len(words | o) for o in seen):
            out.append(i)
        seen.append(words)
    return out
""",
        # divides by the shorter passage
        """
import re
def drop_near_copies(passages, percent):
    kept, out = [], []
    for i, text in enumerate(passages):
        words = set(re.findall("[a-z0-9]+", text.lower()))
        if not words:
            continue
        if not any(len(words & o) * 100 >= percent * min(len(words), len(o)) for o in kept):
            out.append(i)
            kept.append(words)
    return out
""",
    ],
    "check_citations": [
        # splits at every full stop and loses the last sentence without one
        r'''
import re
def check_citations(answer, sources):
    known, cited, bad = set(sources), set(), []
    for n, s in enumerate(re.findall(r"[^.!?]+[.!?]", answer), 1):
        found = {int(x) for g in re.findall(r"\[([0-9, ]+)\]", s) for x in g.split(",")}
        cited |= found
        if not s.endswith("?") and not found & known:
            bad.append(n)
    return {"no_source": bad, "unknown": sorted(cited - known), "unused": sorted(known - cited)}
''',
        # accepts any number as a source and reads only one number per bracket
        r'''
import re
def check_citations(answer, sources):
    known, cited, bad = set(sources), set(), []
    for n, s in enumerate(re.split(r"(?<=[.!?])\s+", answer.strip()) if answer.strip() else [], 1):
        found = {int(x) for x in re.findall(r"\[([0-9]+)", s)}
        cited |= found
        if not s.endswith("?") and not found:
            bad.append(n)
    return {"no_source": bad, "unknown": sorted(cited - known), "unused": sorted(known - cited)}
''',
    ],
    "route_by_confidence": [
        # stops at the first question that is too expensive
        """
def route_questions(questions, limit, budget):
    left = budget - sum(q[1] for q in questions)
    large = []
    for i in sorted(range(len(questions)), key=lambda i: questions[i][0]):
        if questions[i][0] >= limit or questions[i][2] > left:
            break
        left -= questions[i][2]
        large.append(i)
    return {"large": sorted(large), "cost": budget - left}
""",
        # does not pay the small model for questions that go to the large one
        """
def route_questions(questions, limit, budget):
    left = budget - sum(q[1] for q in questions)
    large = []
    for i in sorted(range(len(questions)), key=lambda i: questions[i][0]):
        extra = questions[i][2] - questions[i][1]
        if questions[i][0] < limit and extra <= left:
            left -= extra
            large.append(i)
    return {"large": sorted(large), "cost": budget - left}
""",
    ],
    "chunk_with_overlap": [
        # [-0:] keeps every sentence when the overlap is 0
        """
def chunk_text(text, max_words, overlap):
    sentences, words = [], []
    for w in text.split():
        words.append(w)
        if w[-1] in ".!?":
            sentences.append(words)
            words = []
    if words:
        sentences.append(words)
    chunks, current = [], []
    for s in sentences:
        if current and sum(map(len, current)) + len(s) > max_words:
            chunks.append(current)
            current = current[-overlap:]
            while current and sum(map(len, current)) + len(s) > max_words:
                current = current[1:]
        current = current + [s]
    if current:
        chunks.append(current)
    return [" ".join(w for s in c for w in s) for c in chunks]
""",
        # never shortens the repeated part, so a chunk can be too long
        """
def chunk_text(text, max_words, overlap):
    sentences, words = [], []
    for w in text.split():
        words.append(w)
        if w[-1] in ".!?":
            sentences.append(words)
            words = []
    if words:
        sentences.append(words)
    chunks, current = [], []
    for s in sentences:
        if current and sum(map(len, current)) + len(s) > max_words:
            chunks.append(current)
            current = current[-overlap:] if overlap else []
        current = current + [s]
    if current:
        chunks.append(current)
    return [" ".join(w for s in c for w in s) for c in chunks]
""",
    ],
    "read_model_json": [
        # from the first { to the last }, commas removed everywhere
        r'''
import json, re
def read_reply(reply):
    m = re.search(r"\{.*\}", reply, re.S)
    try:
        return {"ok": True, "data": json.loads(re.sub(r",\s*([}\]])", r"\1", m.group()))}
    except (ValueError, AttributeError):
        return {"ok": False, "data": {}}
''',
        # counts braces inside strings
        r'''
import json, re
def read_reply(reply):
    for start in [i for i, c in enumerate(reply) if c == "{"][:300]:
        depth = 0
        for i in range(start, len(reply)):
            depth += (reply[i] == "{") - (reply[i] == "}")
            if depth == 0:
                try:
                    return {"ok": True, "data": json.loads(re.sub(r",\s*([}\]])", r"\1", reply[start:i + 1]))}
                except ValueError:
                    break
    return {"ok": False, "data": {}}
''',
    ],
    "provider_quota": [
        # counts per full minute of the clock
        """
def start_times(calls, max_calls, max_tokens):
    out, now, minute, count, used = [], 0, -1, 0, 0
    for arrival, tokens in calls:
        if tokens > max_tokens:
            out.append(-1)
            continue
        now = max(now, arrival)
        if now // 60 != minute:
            minute, count, used = now // 60, 0, 0
        if count == max_calls or used + tokens > max_tokens:
            minute, count, used = minute + 1, 0, 0
            now = minute * 60
        count += 1
        used += tokens
        out.append(now)
    return out
""",
        # a later small call can start before an earlier one
        """
from collections import deque
def start_times(calls, max_calls, max_tokens):
    recent, out = deque(), []
    for arrival, tokens in calls:
        if tokens > max_tokens:
            out.append(-1)
            continue
        now = arrival
        while recent and (recent[0][0] <= now - 60 or len(recent) == max_calls or sum(t for _, t in recent) + tokens > max_tokens):
            now = max(now, recent.popleft()[0] + 60)
        recent.append((now, tokens))
        out.append(now)
    return out
""",
    ],
    "schedule_agent_tools": [
        # starts new tools after each finish, before the others of the same second have finished
        """
import heapq
def schedule_tools(tools, workers):
    secs = {n: s for n, s, _ in tools}
    needs = {n: set(d) for n, _, d in tools}
    ready = sorted(n for n in needs if not needs[n])
    running, order, now = [], [], 0
    while ready or running:
        while ready and len(running) < workers:
            n = heapq.heappop(ready)
            order.append(n)
            heapq.heappush(running, (now + secs[n], n))
        now, done = heapq.heappop(running)
        for n in needs:
            if done in needs[n]:
                needs[n].discard(done)
                if not needs[n]:
                    heapq.heappush(ready, n)
    return {"order": order, "time": now} if len(order) == len(tools) else {"order": [], "time": -1}
""",
        # runs the tools in waves and waits for the whole wave
        """
def schedule_tools(tools, workers):
    left, done, order, now = {n: (s, d) for n, s, d in tools}, set(), [], 0
    while left:
        wave = sorted(n for n, (s, d) in left.items() if set(d) <= done)[:workers]
        if not wave:
            return {"order": [], "time": -1}
        now += max(left[n][0] for n in wave)
        order += wave
        done |= set(wave)
        for n in wave:
            del left[n]
    return {"order": order, "time": now}
""",
    ],
}


def _tests(problem):
    """(args, hidden) of every test, with the large inputs made."""
    return [(t["gen"]() if callable(t.get("gen")) else t["args"], not t.get("visible")) for t in problem["tests"]]


@lru_cache(maxsize=None)
def _cases(problem_id):
    """(args, expected, hidden) of one new problem. The expected value has the types that JSON has."""
    problem = next(p for p in AI_CODING_PROBLEMS if p["id"] == problem_id)
    return [(args, json.loads(json.dumps(_expected_from_reference(problem, args))), hidden) for args, hidden in _tests(problem)]


def _run(code, name, args):
    scope: dict = {}
    exec(compile(code, "<solution>", "exec"), scope)  # noqa: S102 - code from this file
    return scope[name](*copy.deepcopy(args))


each_problem = pytest.mark.parametrize("problem", AI_CODING_PROBLEMS, ids=lambda p: p["id"])


# ── the new problems ─────────────────────────────────────────────────────────
def test_there_are_twenty_problems_with_the_planned_mix():
    levels = [_LEVEL[p["difficulty"]] for p in AI_CODING_PROBLEMS]
    assert (levels.count("easy"), levels.count("medium"), levels.count("hard")) == (7, 9, 4)
    for key in ("id", "title"):
        new = [p[key].lower() for p in AI_CODING_PROBLEMS]
        assert len(set(new)) == 20 and not set(new) & {p[key].lower() for p in OLD_PROBLEMS.values()}


@each_problem
def test_record_follows_the_contract(problem):
    assert validate_problem(problem) == [] and set(problem) == RECORD_KEYS
    assert problem["roles"] and set(problem["roles"]) <= set(ROLE_FAMILIES)
    assert problem["extra"]["jobRoles"] and set(problem["extra"]["jobRoles"]) <= set(rules.ROLES)
    assert problem["levels"] and set(problem["levels"]) <= set(LEVEL_DIFFICULTY) and len(problem["id"]) <= 64
    assert set(problem["signature"]) == {"python", "javascript", "params", "compare"} and problem["signature"]["compare"] in ("exact", "float")
    assert set(problem["reference_solution"]) == {"approach", "complexity", "python", "javascript"}
    for language in ("python", "javascript"):
        assert problem["signature"][language] in problem["starter_code"][language]
        assert problem["signature"][language] in problem["reference_solution"][language]
    assert len(problem["clarifications"]) >= 4 and all(c["q"] and c["a"] and c["keywords"] for c in problem["clarifications"])
    assert len(problem["follow_ups"]) == 3 and all(set(f) == {"id", "spoken", "escalation", "expectedAnswer"} for f in problem["follow_ups"])
    assert len(problem["pitfalls"]) >= 3 and set(problem["rubric_anchors"]) == {"problem_solving", "verification"}
    # One line that can be spoken; the interview puts it into a sentence.
    gist = problem["extra"]["gist"]
    assert not set(gist) & set("`[]{}()=<>^_*—") and not gist.endswith(".") and gist[0].islower()


@each_problem
def test_problem_can_be_picked_for_its_jobs(problem):
    topics = {_TOPIC.get(t, t) for t in problem_coding_topics(problem["topics"])}
    for role in problem["extra"]["jobRoles"]:
        assert topics & set(rules.ROLE_CODING_TOPICS[role]), role


@each_problem
def test_tests_are_enough_and_run_the_reference(problem):
    tests = problem["tests"]
    assert sum(bool(t.get("visible")) for t in tests) >= 2 and sum(not t.get("visible") for t in tests) >= 8
    assert sum(callable(t.get("gen")) for t in tests) == 1 and tests[-1]["gen"]() == tests[-1]["gen"]()
    assert all(len(args) == len(problem["signature"]["params"]) for args, _ in _tests(problem))
    seen = [json.dumps(t["args"]) for t in tests if "args" in t]
    assert len(seen) == len(set(seen))
    for args, expected, _ in _cases(problem["id"]):
        assert expected is not None
        assert outputs_match(_run(problem["reference_solution"]["python"], problem["signature"]["python"], args), expected, problem["signature"]["compare"])


@each_problem
def test_examples_show_the_real_output(problem):
    """The examples are the first tests. The words after two spaces are an explanation."""
    for example, (_, expected, hidden) in zip(problem["examples"], _cases(problem["id"])):
        shown = json.loads(re.split(r"  \(", example["output"])[0])
        assert not hidden and outputs_match(shown, expected, problem["signature"]["compare"]), example


@each_problem
def test_wrong_solutions_fail_a_hidden_test(problem):
    assert len(WRONG_SOLUTIONS[problem["id"]]) == 2
    for code in WRONG_SOLUTIONS[problem["id"]]:
        failed = 0
        for args, expected, hidden in _cases(problem["id"]):
            try:
                good = outputs_match(_run(code, problem["signature"]["python"], args), expected, problem["signature"]["compare"])
            except Exception:  # noqa: BLE001 - a crash is a failed test
                good = False
            failed += hidden and not good
            if failed:
                break
        assert failed, code


NODE_RUNNER = """
const jobs = JSON.parse(require("fs").readFileSync(0, "utf8"));
console.log(JSON.stringify(jobs.map(({ code, name, cases }) => {
  const solution = new Function(code + "; return " + name + ";")();
  return cases.map((args) => solution(...args));
})));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_javascript_references_agree():
    jobs = [{"code": p["reference_solution"]["javascript"], "name": p["signature"]["javascript"], "cases": [c[0] for c in _cases(p["id"])]}
            for p in AI_CODING_PROBLEMS]
    done = subprocess.run(["node", "-e", NODE_RUNNER], input=json.dumps(jobs), capture_output=True, text=True, encoding="utf8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    for problem, results in zip(AI_CODING_PROBLEMS, json.loads(done.stdout)):
        for i, (got, (_, expected, _)) in enumerate(zip(results, _cases(problem["id"]))):
            assert outputs_match(got, expected, problem["signature"]["compare"]), (problem["id"], i)


# ── more_tests.json ──────────────────────────────────────────────────────────
# Counted without the tests that more_tests.json adds, so this also holds after the file is merged into the bank.
def _own_tests(problem):
    extra = [t["args"] for t in MORE_TESTS.get(problem["id"], [])]
    return [t for t in problem["tests"] if t.get("args") not in extra]


def test_every_old_problem_reaches_six_hidden_tests():
    short = {ref for ref, p in OLD_PROBLEMS.items() if sum(not t.get("visible") for t in _own_tests(p)) < 6}
    assert set(MORE_TESTS) == short
    for ref in short:
        assert sum(not t.get("visible") for t in _own_tests(OLD_PROBLEMS[ref])) + len(MORE_TESTS[ref]) >= 6, ref


@pytest.mark.parametrize("problem_id", sorted(MORE_TESTS))
def test_more_tests_match_the_reference(problem_id):
    problem = OLD_PROBLEMS[problem_id]
    old = [json.dumps(t["args"]) for t in _own_tests(problem) if "args" in t]
    new = [json.dumps(t["args"]) for t in MORE_TESTS[problem_id]]
    assert len(set(old + new)) == len(old) + len(new), "a test is there twice"
    for test in MORE_TESTS[problem_id]:
        assert set(test) == {"args", "expected", "category"} and test["category"] in ("basic", "edge", "trap", "large")
        assert len(test["args"]) == len(problem["signature"]["params"])
        got = json.loads(json.dumps(_expected_from_reference(problem, test["args"])))
        assert outputs_match(got, test["expected"], problem["signature"].get("compare", "exact"))
