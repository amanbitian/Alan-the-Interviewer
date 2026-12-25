"""Practical coding problems from AI engineering work: search, evaluation, model calls, agents and documents.

Same contract as role_coding.py: tests give `args` only and the expected values are computed from
`reference_solution["python"]` at seed time. Every problem also carries a JavaScript reference. Everything runs
with the standard library: no network and no model.

`roles` holds role families (constants.ROLE_FAMILIES), because the selection reads those: "ml" and "backend" are
an AI engineer, "ml" and "data" an ML engineer or a data scientist, "backend" and "data" a forward deployed
engineer. The job names themselves are in `extra["jobRoles"]`. `extra["gist"]` is the spoken one-line summary.

tests/test_ai_coding_bank.py runs both references on every test and checks that common wrong solutions fail.
"""
from __future__ import annotations

import json
import random
from typing import Any


# ── large-case generators (deterministic) ─────────────────────────────────────
def _fusion_large() -> list[Any]:
    r = random.Random(201)
    ids = [f"doc-{i:05d}" for i in range(30000)]
    return [r.sample(ids, 20000), r.sample(ids, 20000), 60]


def _mrr_large() -> list[Any]:
    r = random.Random(202)
    return [[[[f"d{r.randint(1, 400)}" for _ in range(50)], [f"d{r.randint(1, 400)}" for _ in range(4)]] for _ in range(1500)], 20]


def _pack_large() -> list[Any]:
    r = random.Random(203)
    return [[r.randint(1, 1050) for _ in range(50000)], 16, 1000]


def _labels_large() -> list[Any]:
    r = random.Random(204)
    labels = [f"topic-{i}" for i in range(40)]
    actual = [r.choice(labels) for _ in range(40000)]
    return [actual, [a if r.random() < 0.7 else r.choice(labels) for a in actual]]


def _alarm_large() -> list[Any]:
    r = random.Random(205)
    out: list[int] = []
    while len(out) < 100000:
        share = r.choice([0.01, 0.05, 0.3])
        out += [int(r.random() < share) for _ in range(4000)]
    return [out, 12000, 11]


def _runs_large() -> list[Any]:
    r = random.Random(206)
    old = {f"q{i:05d}": r.randint(0, 100) for i in range(20000)}
    new = {name: max(0, min(100, score + r.randint(-12, 12))) for name, score in old.items() if r.random() < 0.97}
    new.update({f"x{i}": 50 for i in range(300)})
    return [old, new, 5]


def _events_large() -> list[Any]:
    r = random.Random(207)
    return [[[f"user-{r.randint(1, 400)}", r.randint(0, 10**7), r.randint(1, 900)] for _ in range(30000)], 1800]


def _mask_large() -> list[Any]:
    r = random.Random(208)
    parts = ["please call", "+44 7700 900123", "order 12345", "ana.b@mail.example.com", "thanks", "12-34-56-78", "at 10:30", "x@y", "room 7"]
    return [" ".join(r.choice(parts) for _ in range(15000))]


def _top_large() -> list[Any]:
    r = random.Random(209)
    return [[[f"p{i}", r.randint(0, 50000)] for i in range(40000)], 1500]


def _retry_large() -> list[Any]:
    return [[[503, 20, 0] if i % 3 else [429, 10, 700] for i in range(3999)] + [[200, 35, 0]], 100, 5000, 5000, 10**9]


def _fit_large() -> list[Any]:
    r = random.Random(211)
    messages: list[list[Any]] = [["system", 400]]
    while len(messages) < 40000:
        messages += [["user", r.randint(5, 80)], ["assistant", r.randint(5, 200)]]
        messages += [["tool", r.randint(20, 400)] for _ in range(r.randint(0, 3))]
    return [messages, 1000000, 2000]


def _cache_large() -> list[Any]:
    r = random.Random(212)
    centres = [[r.randint(-50, 50) for _ in range(8)] for _ in range(150)]
    return [[[x + r.randint(-4, 4) for x in r.choice(centres)] for _ in range(2500)], 95, 100]


def _stream_large() -> list[Any]:
    r = random.Random(213)
    events: list[list[Any]] = []
    for block in range(300):
        first = block * 4
        texts = [json.dumps({"query": f"case {first + i}", "limit": r.randint(1, 50), "tags": ["a", "b{"]}) for i in range(4)]
        if block % 25 == 0:
            texts[2] = texts[2][:-3]
        events += [["call", first + i, f"call_{first + i}", r.choice(["search", "fetch"]), ""] for i in range(4)]
        while any(texts):
            i = r.choice([n for n, text in enumerate(texts) if text])
            size = r.randint(1, 6)
            events.append(["call", first + i, "", "", texts[i][:size]])
            texts[i] = texts[i][size:]
        events.append(["text", f"step {block}. "])
    return [events + [["done"]]]


def _near_large() -> list[Any]:
    r = random.Random(214)
    words = [f"word{i}" for i in range(600)]
    base = [r.sample(words, 30) for _ in range(500)]
    out = []
    for _ in range(1000):
        text = list(r.choice(base))
        for _ in range(r.randint(0, 5)):
            text[r.randrange(30)] = r.choice(words)
        out.append(" ".join(text))
    return [out, 80]


def _citations_large() -> list[Any]:
    r = random.Random(215)
    out = []
    for i in range(6000):
        roll = r.random()
        mark = "" if roll < 0.2 else f" [{r.randint(1, 900)}]" if roll < 0.7 else f" [{r.randint(1, 900)}, {r.randint(1, 900)}]"
        out.append(f"Finding {i} grew by 3.5 percent{mark}{r.choice('..!?')}")
    return [" ".join(out), list(range(1, 801))]


def _route_large() -> list[Any]:
    r = random.Random(216)
    return [[[r.randint(0, 100), r.randint(1, 5), r.randint(10, 80)] for _ in range(40000)], 70, 600000]


def _chunk_large() -> list[Any]:
    r = random.Random(217)
    return [" ".join(" ".join(f"w{r.randint(1, 999)}" for _ in range(r.randint(1, 30))) + r.choice(".!?") for _ in range(6000)), 120, 3]


def _reply_large() -> list[Any]:
    r = random.Random(218)
    rows = ",\n".join(json.dumps({"id": i, "note": r.choice(["ok, }", 'he said \\"no,]\\"', "a{b", "plain"]), "on": i % 2 == 0})[:-1] + ", }"
                      for i in range(3000))
    return ["Use {name} here. {broken: yes}\n```json\n{\"rows\": [" + rows + ",\n],\n}\n```\nDone {really}."]


def _quota_large() -> list[Any]:
    r = random.Random(219)
    calls, now = [], 0
    for _ in range(40000):
        now += r.randint(0, 3)
        calls.append([now, r.randint(1, 1000) if r.random() < 0.999 else 25001])
    return [calls, 50, 25000]


def _tools_large() -> list[Any]:
    r = random.Random(220)
    names = [f"tool-{i:04d}" for i in range(4000)]
    order = r.sample(names, len(names))
    tools = [[name, r.randint(1, 60), sorted({order[r.randrange(i)] for _ in range(r.randint(0, 3))} if i else [])] for i, name in enumerate(order)]
    r.shuffle(tools)
    return [tools, 6]


AI_CODING_PROBLEMS: list[dict[str, Any]] = [
    # ══ easy ═════════════════════════════════════════════════════════════════
    {
        "id": "fuse_search_results",
        "title": "Merge keyword and vector search results",
        "statement": (
            "Your help-centre search runs twice for each question: once by keywords and once by meaning. Each search returns "
            "a list of document ids, best first. You must merge both lists into one.\n\n"
            "A document gets 1 / (k + rank) points from each list that contains it. The first place has rank 1. Add the points "
            "from both lists. Return all document ids, highest total first. When two documents have the same total, the id that "
            "comes first in alphabetical order goes first."
        ),
        "constraints": ["0 ≤ length of each list ≤ 20000", "1 ≤ k ≤ 1000", "An id appears at most once in each list", "Ids use only lowercase letters, digits and -"],
        "examples": [
            {"input": 'keyword = ["a", "b", "c"], vector = ["c", "a", "d"], k = 60', "output": '["a", "c", "b", "d"]'},
            {"input": 'keyword = [], vector = ["x"], k = 60', "output": '["x"]'},
        ],
        "difficulty": 2, "topics": ["hashing", "sorting", "arrays"], "levels": ["L3", "L4"], "roles": ["ml", "backend"],
        "expected_minutes": 15,
        "optimal_complexity": {"time": "O(n log n)", "space": "O(n)"},
        "clarifications": [
            {"q": "Does the rank start at 0 or 1?", "a": "At 1. The best result of a list gets 1 / (k + 1).", "keywords": ["rank start", "start at", "zero-based", "first rank", "index"]},
            {"q": "What about a document that is in only one list?", "a": "It gets points from that list only, and it is still returned.", "keywords": ["only one", "one list", "missing", "not in both"]},
            {"q": "How do I break ties?", "a": "The id that comes first in alphabetical order goes first.", "keywords": ["tie", "same score", "equal", "same total"]},
            {"q": "Can a list be empty?", "a": "Yes, one or both. If both are empty, return an empty list.", "keywords": ["empty", "no results"]},
            {"q": "Can an id appear twice in one list?", "a": "No, only once in each list.", "keywords": ["duplicate", "twice", "repeated"]},
        ],
        "hint_ladder": [
            "What do you need to remember for each document while you read the two lists?",
            "Keep a dict from document id to its total points, and fill it from both lists.",
            "Use enumerate(results, start=1) for the rank, and dict.get(doc, 0) to add the points.",
            "For each list add 1 / (k + rank) to totals[doc]. Then return sorted(totals, key=lambda d: (-totals[d], d)).",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Why do we use the rank and not the scores that the two searches give?", "escalation": 1, "expectedAnswer": "The two scores have different scales and cannot be added; ranks are comparable without tuning."},
            {"id": "fu2", "spoken": "What changes in the result when k is very small or very large?", "escalation": 2, "expectedAnswer": "A small k gives the first places much more weight; a large k makes all ranks nearly equal, so being in both lists matters most."},
            {"id": "fu3", "spoken": "How would you check that the merged list is better than vector search alone?", "escalation": 3, "expectedAnswer": "Questions with known good documents, compare recall at k and mean reciprocal rank for both, look at the questions that got worse."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Adds points in a dict and sorts with the tie rule.", "5": "Also explains why ranks are safer than raw scores."},
            "verification": {"3": "Tests an empty list and a document in only one list.", "5": "Also tests a tie in the total."},
        },
        "pitfalls": ["Starting the rank at 0", "Forgetting documents that only the second list contains", "Leaving ties in the order of the dict"],
        "signature": {"python": "fuse_results", "javascript": "fuseResults", "params": ["keyword", "vector", "k"], "compare": "exact"},
        "starter_code": {
            "python": "def fuse_results(keyword: list[str], vector: list[str], k: int) -> list[str]:\n    # Write your solution here\n    pass\n",
            "javascript": "function fuseResults(keyword, vector, k) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Add 1 / (k + rank) for each list in a dict, then sort by total and id.",
            "complexity": "O(n log n) time, O(n) space",
            "python": """\
def fuse_results(keyword, vector, k):
    totals = {}
    for results in (keyword, vector):
        for rank, doc in enumerate(results, start=1):
            totals[doc] = totals.get(doc, 0) + 1 / (k + rank)
    return sorted(totals, key=lambda doc: (-totals[doc], doc))
""",
            "javascript": """\
function fuseResults(keyword, vector, k) {
  const totals = new Map();
  for (const results of [keyword, vector]) {
    results.forEach((doc, i) => totals.set(doc, (totals.get(doc) || 0) + 1 / (k + i + 1)));
  }
  return [...totals.keys()].sort((a, b) => totals.get(b) - totals.get(a) || (a < b ? -1 : 1));
}
""",
        },
        "tests": [
            {"args": [["a", "b", "c"], ["c", "a", "d"], 60], "visible": True},
            {"args": [[], ["x"], 60], "visible": True, "category": "edge"},
            {"args": [[], [], 60], "category": "edge"},
            {"args": [["b", "a"], ["a", "b"], 60], "category": "trap"},
            {"args": [["z", "y"], ["m", "n"], 10], "category": "trap"},
            {"args": [["only"], ["only"], 1], "category": "edge"},
            {"args": [["a", "b", "c", "d", "e", "f"], ["f", "g"], 1]},
            {"args": [["a", "b", "c", "d", "e", "f"], ["f", "g"], 1000], "category": "trap"},
            {"args": [["x", "p", "q", "r"], ["s", "r", "q", "p"], 1], "category": "trap"},
            {"args": [["doc-9", "doc-10", "doc-2"], [], 5], "category": "edge"},
            {"gen": _fusion_large, "category": "large", "weight": 2},
        ],
        "extra": {"gist": "two searches each return a ranked list of documents, and you need to merge them into one ranked list",
                  "jobRoles": ["ai_engineer", "ml_engineer", "forward_deployed_engineer"]},
    },
    {
        "id": "mean_reciprocal_rank",
        "title": "How high is the first good result?",
        "statement": (
            "You test the search behind a support assistant. For each test question you have the list of document ids that the "
            "search returned, best first, and the list of ids that a person marked as good.\n\n"
            "A question scores 1 / rank of the first good document, where the first place has rank 1. Only the first `k` results "
            "count. If there is no good document among them, the question scores 0. Return the average score of all questions, or "
            "0 when there are no questions."
        ),
        "constraints": ["0 ≤ number of questions ≤ 2000", "0 ≤ length of each list ≤ 1000", "1 ≤ k ≤ 1000", "Answers within 1e-6 are accepted"],
        "examples": [
            {"input": 'searches = [[["d1", "d2", "d3"], ["d2"]], [["d4", "d5"], ["d4", "d5"]]], k = 3', "output": "0.75  (1/2 and 1)"},
            {"input": 'searches = [[["d1", "d2", "d3"], ["d3"]]], k = 2', "output": "0"},
        ],
        "difficulty": 2, "topics": ["metrics", "hashing", "arrays"], "levels": ["L3", "L4"], "roles": ["ml", "data"],
        "expected_minutes": 12,
        "optimal_complexity": {"time": "O(total length)", "space": "O(good ids of one question)"},
        "clarifications": [
            {"q": "What if a question has no good documents?", "a": "It scores 0 and still counts in the average.", "keywords": ["no good", "empty good", "no relevant", "nothing marked"]},
            {"q": "What if there are several good documents?", "a": "Only the first one in the results counts.", "keywords": ["several", "more than one", "multiple", "two good"]},
            {"q": "Can the results be shorter than k?", "a": "Yes. Then you look at all of them.", "keywords": ["shorter", "fewer than k", "less than k"]},
            {"q": "What do I return for no questions?", "a": "0.", "keywords": ["no questions", "empty list", "empty input"]},
            {"q": "How exact must the answer be?", "a": "Within 1e-6. Do not round it.", "keywords": ["round", "precision", "exact", "decimals"]},
        ],
        "hint_ladder": [
            "For one question, when can you stop reading the results?",
            "Stop at the first good document. Its place gives the score of the question.",
            "Turn the good ids into a set, and loop over enumerate(results[:k], start=1).",
            "Per question: add 1 / rank at the first id that is in the set and break. At the end divide by len(searches), or return 0 for no questions.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "When does this number look good although the search is bad for the user?", "escalation": 2, "expectedAnswer": "When an answer needs several documents: it sees only the first one. Use recall at k next to it."},
            {"id": "fu2", "spoken": "Your average went from 0.62 to 0.64 on 50 questions. Would you ship the change?", "escalation": 2, "expectedAnswer": "Not from that alone: the set is small. Compare question by question, use a paired test or bootstrap, add questions."},
            {"id": "fu3", "spoken": "Where do you get the good documents from if nobody has marked them?", "escalation": 3, "expectedAnswer": "Clicks or solved tickets as weak labels, a small set marked by people, model-made labels checked by a person."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Stops at the first good result and averages over all questions.", "5": "Also says what this number hides."},
            "verification": {"3": "Tests k smaller than the place of the good result.", "5": "Also tests no questions and a question without good documents."},
        },
        "pitfalls": ["Leaving out questions that score 0 from the average", "Ignoring the limit k", "Adding up every good document and not only the first"],
        "signature": {"python": "mean_reciprocal_rank", "javascript": "meanReciprocalRank", "params": ["searches", "k"], "compare": "float"},
        "starter_code": {
            "python": "def mean_reciprocal_rank(searches: list[list[list[str]]], k: int) -> float:\n    # Write your solution here\n    pass\n",
            "javascript": "function meanReciprocalRank(searches, k) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Find the first good result within k for each question, add 1 / rank, divide by the number of questions.",
            "complexity": "O(total length) time, O(good ids of one question) space",
            "python": """\
def mean_reciprocal_rank(searches, k):
    total = 0
    for results, good in searches:
        wanted = set(good)
        for rank, doc in enumerate(results[:k], start=1):
            if doc in wanted:
                total += 1 / rank
                break
    return total / len(searches) if searches else 0
""",
            "javascript": """\
function meanReciprocalRank(searches, k) {
  let total = 0;
  for (const [results, good] of searches) {
    const wanted = new Set(good);
    const place = results.slice(0, k).findIndex((doc) => wanted.has(doc));
    if (place >= 0) total += 1 / (place + 1);
  }
  return searches.length ? total / searches.length : 0;
}
""",
        },
        "tests": [
            {"args": [[[["d1", "d2", "d3"], ["d2"]], [["d4", "d5"], ["d4", "d5"]]], 3], "visible": True},
            {"args": [[[["d1", "d2", "d3"], ["d3"]]], 2], "visible": True, "category": "edge"},
            {"args": [[], 5], "category": "edge"},
            {"args": [[[["a", "b"], []], [["a", "b"], ["a"]]], 5], "category": "trap"},
            {"args": [[[[], ["a"]], [["x"], ["x"]], [["y", "z"], ["z"]]], 10], "category": "edge"},
            {"args": [[[["a", "b", "c", "d"], ["d"]]], 4], "category": "edge"},
            {"args": [[[["a", "b", "c", "d"], ["c", "b", "d"]]], 4], "category": "trap"},
            {"args": [[[["a", "b"], ["b"]], [["c", "d"], ["d"]]], 1], "category": "trap"},
            {"args": [[[["a"], ["q"]], [["b"], ["q"]], [["c"], ["c"]]], 1]},
            {"gen": _mrr_large, "category": "large", "weight": 2},
        ],
        "extra": {"gist": "you get search results and the documents a person marked as good, and need to measure how high the first good one is",
                  "jobRoles": ["ml_engineer", "ai_engineer", "data_scientist"]},
    },
    {
        "id": "pack_model_requests",
        "title": "Pack texts into model requests",
        "statement": (
            "You send many short texts to an embedding service. One request may hold at most `max_items` texts and at most "
            "`max_tokens` tokens in total. You get the token count of each text.\n\n"
            "Go through the texts in order. Put each text into the current request if it still fits. If not, close that request "
            "and start a new one with this text. A text that has more than `max_tokens` tokens can never be sent: leave it out, "
            "and keep the current request open.\n\n"
            'Return {"requests": lists of text positions, "too_long": positions that were left out}. Positions start at 0.'
        ),
        "constraints": ["0 ≤ n ≤ 10^5", "0 ≤ tokens of a text ≤ 10^6", "1 ≤ max_items ≤ 10^4", "1 ≤ max_tokens ≤ 10^6"],
        "examples": [
            {"input": "tokens = [40, 50, 30, 200, 60], max_items = 3, max_tokens = 100", "output": '{"requests": [[0, 1], [2, 4]], "too_long": [3]}'},
            {"input": "tokens = [], max_items = 2, max_tokens = 10", "output": '{"requests": [], "too_long": []}'},
        ],
        "difficulty": 2, "topics": ["arrays", "greedy", "simulation"], "levels": ["L3", "L4"], "roles": ["ml", "backend", "data"],
        "expected_minutes": 15,
        "optimal_complexity": {"time": "O(n)", "space": "O(n)"},
        "clarifications": [
            {"q": "May I change the order to pack better?", "a": "No. Keep the order of the texts.", "keywords": ["order", "reorder", "sort", "rearrange"]},
            {"q": "Does a text that is too long close the current request?", "a": "No. Leave it out and go on with the same request.", "keywords": ["too long", "close", "oversize", "too big", "left out"]},
            {"q": "Is a request with exactly max_tokens allowed?", "a": "Yes, both limits may be reached exactly.", "keywords": ["exactly", "equal", "limit reached", "inclusive"]},
            {"q": "Can a text have 0 tokens?", "a": "Yes. It still counts as one text.", "keywords": ["zero", "0 tokens", "empty text"]},
            {"q": "May I return an empty request?", "a": "No. A request always holds at least one text.", "keywords": ["empty request", "empty batch", "empty list"]},
        ],
        "hint_ladder": [
            "What do you need to know about the current request to decide if the next text fits?",
            "Keep the current list of positions and its token total. There are two limits to check.",
            "Handle the text that is too long first with continue, before you look at the current request.",
            "If len(current) == max_items or total + t > max_tokens: append current to requests and start a new list. Then add the text. After the loop, append current if it is not empty.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "What would you do with the texts that are too long in a real product?", "escalation": 1, "expectedAnswer": "Split them into chunks and embed each chunk, or cut them with a clear mark; never drop them silently."},
            {"id": "fu2", "spoken": "One request of ten fails. How do you make sure that every text gets its result in the end?", "escalation": 2, "expectedAnswer": "Retry only that request, keep positions with the results, make writes repeatable, record failures."},
            {"id": "fu3", "spoken": "If the order did not matter, could you send fewer requests?", "escalation": 3, "expectedAnswer": "Yes, it becomes bin packing: sort from long to short and use first fit; the exact best answer is hard."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "One pass with both limits and the last request added.", "5": "Also discusses splitting long texts and failed requests."},
            "verification": {"3": "Tests both limits and an empty list.", "5": "Also tests a text that is too long in the middle of a request."},
        },
        "pitfalls": ["Forgetting the last open request", "Closing the current request at a text that is too long", "Returning an empty request"],
        "signature": {"python": "pack_requests", "javascript": "packRequests", "params": ["tokens", "max_items", "max_tokens"], "compare": "exact"},
        "starter_code": {
            "python": "def pack_requests(tokens: list[int], max_items: int, max_tokens: int) -> dict:\n    # Write your solution here\n    pass\n",
            "javascript": "function packRequests(tokens, maxItems, maxTokens) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "One pass with the open request and its token total; close it when a limit would be broken.",
            "complexity": "O(n) time, O(n) space",
            "python": """\
def pack_requests(tokens, max_items, max_tokens):
    requests, too_long = [], []
    current, total = [], 0
    for i, size in enumerate(tokens):
        if size > max_tokens:
            too_long.append(i)
            continue
        if len(current) == max_items or total + size > max_tokens:
            requests.append(current)
            current, total = [], 0
        current.append(i)
        total += size
    if current:
        requests.append(current)
    return {"requests": requests, "too_long": too_long}
""",
            "javascript": """\
function packRequests(tokens, maxItems, maxTokens) {
  const requests = [], tooLong = [];
  let current = [], total = 0;
  tokens.forEach((size, i) => {
    if (size > maxTokens) { tooLong.push(i); return; }
    if (current.length === maxItems || total + size > maxTokens) {
      requests.push(current);
      current = [];
      total = 0;
    }
    current.push(i);
    total += size;
  });
  if (current.length) requests.push(current);
  return { requests, too_long: tooLong };
}
""",
        },
        "tests": [
            {"args": [[40, 50, 30, 200, 60], 3, 100], "visible": True},
            {"args": [[], 2, 10], "visible": True, "category": "edge"},
            {"args": [[1, 1, 1, 1, 1], 2, 100]},
            {"args": [[50, 50, 50], 5, 100], "category": "edge"},
            {"args": [[11], 3, 10], "category": "edge"},
            {"args": [[11, 12, 13], 3, 10], "category": "trap"},
            {"args": [[10], 1, 10], "category": "edge"},
            {"args": [[5, 99, 5, 99, 5], 3, 10], "category": "trap"},
            {"args": [[0, 0, 0, 10, 0], 3, 10], "category": "trap"},
            {"args": [[7, 3, 1, 9, 1, 10], 10, 10]},
            {"gen": _pack_large, "category": "large", "weight": 2},
        ],
        "extra": {"gist": "you need to pack many texts into requests that have a limit on the number of texts and on the number of tokens",
                  "jobRoles": ["ai_engineer", "forward_deployed_engineer", "ml_engineer"]},
    },
    {
        "id": "ticket_macro_f1",
        "title": "Score a ticket classifier",
        "statement": (
            "A model sorts support tickets into labels such as \"billing\" or \"login\". Most tickets have the same few labels, so "
            "plain accuracy hides mistakes on the rare ones.\n\n"
            "Given the correct labels and the predicted labels in the same order, compute the F1 score of each label: "
            "2 × right / (2 × right + wrongly predicted + missed). \"Right\" are tickets of this label that were predicted as this "
            "label, \"wrongly predicted\" are tickets of other labels that got this label, and \"missed\" are tickets of this label "
            "that got another one.\n\n"
            "Return the plain average of the F1 scores over all labels that appear in either list. Return 0 for no tickets."
        ),
        "constraints": ["0 ≤ n ≤ 10^5", "Both lists have the same length", "At most 1000 different labels", "Answers within 1e-6 are accepted"],
        "examples": [
            {"input": 'actual = ["a", "a", "b"], predicted = ["a", "b", "b"]', "output": "0.6666667  (both labels have F1 2/3)"},
            {"input": 'actual = ["a", "a"], predicted = ["a", "c"]', "output": "0.3333333  (2/3 for a, 0 for c)"},
        ],
        "difficulty": 2, "topics": ["metrics", "hashing", "arrays"], "levels": ["L3", "L4"], "roles": ["ml", "data"],
        "expected_minutes": 15,
        "optimal_complexity": {"time": "O(n)", "space": "O(labels)"},
        "clarifications": [
            {"q": "Does a label count that was only predicted and never correct?", "a": "Yes. Its F1 is 0 and it counts in the average.", "keywords": ["only predicted", "never correct", "either list", "not in actual"]},
            {"q": "Do frequent labels count more?", "a": "No. Every label has the same weight.", "keywords": ["weight", "frequent", "weighted", "macro", "micro"]},
            {"q": "What do I return for empty lists?", "a": "0.", "keywords": ["empty", "no tickets"]},
            {"q": "Can the lists have different lengths?", "a": "No, they always have the same length.", "keywords": ["different length", "same length", "lengths"]},
            {"q": "How exact must the answer be?", "a": "Within 1e-6. Do not round it.", "keywords": ["round", "precision", "exact"]},
        ],
        "hint_ladder": [
            "Which counts do you need for each label?",
            "Count three things for each label in one pass: right, wrongly predicted, missed.",
            "Use collections.Counter objects and zip(actual, predicted). A wrong ticket adds one to two different labels.",
            "Note that 2*right + wrong + missed equals count in actual + count in predicted. So F1 = 2*right[l] / (actual_count[l] + predicted_count[l]); average over the union of labels.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "When would you report the plain average over labels, and when a weighted one?", "escalation": 1, "expectedAnswer": "Plain average when rare labels matter as much; weighted or micro when each ticket matters the same."},
            {"id": "fu2", "spoken": "One label has an F1 of 0.2. What do you look at first?", "escalation": 2, "expectedAnswer": "The confusion matrix row and column for it, precision or recall, number of examples, wrong or unclear labels."},
            {"id": "fu3", "spoken": "The score on last month's tickets is much lower than on your test set. What could be the reason?", "escalation": 3, "expectedAnswer": "Different mix of tickets, new kinds of issues, leakage in the test set, changed labelling rules."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Correct counts per label in one pass.", "5": "Also explains when this average is the wrong choice."},
            "verification": {"3": "Tests a label that was only predicted.", "5": "Also tests no tickets and all wrong."},
        },
        "pitfalls": ["Averaging only over the labels in the correct list", "Reporting accuracy in place of F1", "Dividing by zero for empty lists"],
        "signature": {"python": "macro_f1", "javascript": "macroF1", "params": ["actual", "predicted"], "compare": "float"},
        "starter_code": {
            "python": "def macro_f1(actual: list[str], predicted: list[str]) -> float:\n    # Write your solution here\n    pass\n",
            "javascript": "function macroF1(actual, predicted) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Count right, actual and predicted tickets per label, then average F1 over all labels seen.",
            "complexity": "O(n) time, O(labels) space",
            "python": """\
def macro_f1(actual, predicted):
    right, seen = {}, {}
    for a, p in zip(actual, predicted):
        seen[a] = seen.get(a, 0) + 1
        seen[p] = seen.get(p, 0) + 1
        if a == p:
            right[a] = right.get(a, 0) + 1
    if not seen:
        return 0
    return sum(2 * right.get(label, 0) / seen[label] for label in seen) / len(seen)
""",
            "javascript": """\
function macroF1(actual, predicted) {
  const right = new Map(), seen = new Map();
  const add = (map, key) => map.set(key, (map.get(key) || 0) + 1);
  actual.forEach((a, i) => {
    add(seen, a);
    add(seen, predicted[i]);
    if (a === predicted[i]) add(right, a);
  });
  let total = 0;
  for (const [label, count] of seen) total += (2 * (right.get(label) || 0)) / count;
  return seen.size ? total / seen.size : 0;
}
""",
        },
        "tests": [
            {"args": [["a", "a", "b"], ["a", "b", "b"]], "visible": True},
            {"args": [["a", "a"], ["a", "c"]], "visible": True, "category": "trap"},
            {"args": [[], []], "category": "edge"},
            {"args": [["login"], ["login"]], "category": "edge"},
            {"args": [["login"], ["billing"]], "category": "edge"},
            {"args": [["a", "b", "c"], ["b", "c", "a"]], "category": "trap"},
            {"args": [["a"] * 9 + ["b"], ["a"] * 10], "category": "trap"},
            {"args": [["a", "b", "a", "c", "c", "b"], ["a", "b", "c", "c", "c", "a"]]},
            {"args": [["x", "x", "y", "y"], ["x", "x", "y", "y"]]},
            {"args": [["a", "a", "a", "a"], ["b", "c", "d", "a"]], "category": "trap"},
            {"gen": _labels_large, "category": "large", "weight": 2},
        ],
        "extra": {"gist": "you get the correct and the predicted labels of support tickets and need one score that treats every label the same",
                  "jobRoles": ["ml_engineer", "data_scientist", "ai_engineer"]},
    },
    {
        "id": "error_rate_alarm",
        "title": "Alarm on a rolling error rate",
        "statement": (
            "Your service calls a model provider all day. You get the outcomes of the calls in order: 1 for an error and 0 for a "
            "good call. An alarm watches the last `window` calls.\n\n"
            "The alarm is on after a call when at least `window` calls have been made and more than `limit` percent of the last "
            "`window` calls were errors. In all other cases it is off. Return the positions (starting at 0) of the calls at which "
            "the alarm goes from off to on."
        ),
        "constraints": ["0 ≤ n ≤ 10^5", "1 ≤ window ≤ 10^5", "0 ≤ limit ≤ 100, a whole number"],
        "examples": [
            {"input": "outcomes = [0, 1, 1, 0, 0, 0, 1, 1], window = 3, limit = 50", "output": "[2, 7]"},
            {"input": "outcomes = [1, 1], window = 3, limit = 10", "output": "[]"},
        ],
        "difficulty": 2, "topics": ["sliding_window", "simulation", "arrays"], "levels": ["L3", "L4"], "roles": ["ml", "backend"],
        "expected_minutes": 15,
        "optimal_complexity": {"time": "O(n)", "space": "O(1)"},
        "clarifications": [
            {"q": "Is the alarm on when the share is exactly the limit?", "a": "No. It must be more than the limit.", "keywords": ["exactly", "equal", "more than", "at least"]},
            {"q": "What happens before there are enough calls?", "a": "The alarm stays off until `window` calls have been made.", "keywords": ["before", "enough calls", "not full", "first calls", "fewer"]},
            {"q": "Do I return every call while the alarm is on?", "a": "No. Only the call at which it goes from off to on.", "keywords": ["every", "while on", "stays on", "each call", "repeated"]},
            {"q": "Can the alarm go on more than once?", "a": "Yes, each time after it was off.", "keywords": ["again", "more than once", "twice", "second time"]},
            {"q": "Are the calls evenly spread over time?", "a": "It does not matter. The window counts calls and not seconds.", "keywords": ["time", "seconds", "minutes", "spread"]},
        ],
        "hint_ladder": [
            "How does the number of errors in the window change when one call enters and one leaves?",
            "Keep one running count of errors, and one flag that says if the alarm is on.",
            "Compare whole numbers: errors * 100 > limit * window. This avoids rounding.",
            "For each i add outcomes[i]; if i >= window subtract outcomes[i - window]; on = i + 1 >= window and errors * 100 > limit * window. Append i when on is true and it was false before.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "The alarm goes on and off many times around the limit. How do you calm it down?", "escalation": 2, "expectedAnswer": "Two limits, a higher one to switch on and a lower one to switch off, or a minimum time in each state."},
            {"id": "fu2", "spoken": "At night there are only ten calls per hour. What is the problem with this window?", "escalation": 2, "expectedAnswer": "The window covers many hours, so it reacts late; use a time window with a minimum number of calls."},
            {"id": "fu3", "spoken": "What should the service do by itself when the alarm goes on?", "escalation": 3, "expectedAnswer": "Circuit breaker, a second provider or a smaller model, a clear message to the user, tell the person on call."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Running count with a flag for the change.", "5": "Also suggests two limits to stop flapping."},
            "verification": {"3": "Tests the exact limit and fewer calls than the window.", "5": "Also tests an alarm that goes on twice."},
        },
        "pitfalls": ["Counting the window again for every call", "Using at least in place of more than", "Returning every call while the alarm is on"],
        "signature": {"python": "alarm_starts", "javascript": "alarmStarts", "params": ["outcomes", "window", "limit"], "compare": "exact"},
        "starter_code": {
            "python": "def alarm_starts(outcomes: list[int], window: int, limit: int) -> list[int]:\n    # Write your solution here\n    pass\n",
            "javascript": "function alarmStarts(outcomes, window, limit) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Running error count over the window and a flag; note the position when the flag turns on.",
            "complexity": "O(n) time, O(1) extra space",
            "python": """\
def alarm_starts(outcomes, window, limit):
    starts, errors, was_on = [], 0, False
    for i, failed in enumerate(outcomes):
        errors += failed
        if i >= window:
            errors -= outcomes[i - window]
        on = i + 1 >= window and errors * 100 > limit * window
        if on and not was_on:
            starts.append(i)
        was_on = on
    return starts
""",
            "javascript": """\
function alarmStarts(outcomes, window, limit) {
  const starts = [];
  let errors = 0, wasOn = false;
  outcomes.forEach((failed, i) => {
    errors += failed;
    if (i >= window) errors -= outcomes[i - window];
    const on = i + 1 >= window && errors * 100 > limit * window;
    if (on && !wasOn) starts.push(i);
    wasOn = on;
  });
  return starts;
}
""",
        },
        "tests": [
            {"args": [[0, 1, 1, 0, 0, 0, 1, 1], 3, 50], "visible": True},
            {"args": [[1, 1], 3, 10], "visible": True, "category": "edge"},
            {"args": [[], 1, 0], "category": "edge"},
            {"args": [[1, 0, 1, 0, 1], 2, 50], "category": "trap"},
            {"args": [[1, 0, 1, 1, 0, 1], 1, 0], "category": "edge"},
            {"args": [[1, 1, 1, 1], 2, 100], "category": "trap"},
            {"args": [[1, 1, 1, 1, 1], 2, 40], "category": "trap"},
            {"args": [[1, 1, 1], 3, 99], "category": "edge"},
            {"args": [[0, 0, 0, 1, 0, 0, 0, 0, 1], 4, 0]},
            {"args": [[0, 0, 0, 0, 0], 2, 0], "category": "edge"},
            {"gen": _alarm_large, "category": "large", "weight": 2},
        ],
        "extra": {"gist": "you watch the last calls to a model provider and need to say when an alarm for too many errors goes on",
                  "jobRoles": ["ai_engineer", "ml_engineer", "forward_deployed_engineer"]},
    },
    {
        "id": "compare_eval_runs",
        "title": "Compare two evaluation runs",
        "statement": (
            "Before you ship a new prompt, you run the same test questions with the old and with the new prompt. Each run maps a "
            "question id to a score from 0 to 100. The average can go up while some questions get much worse, so you want to see "
            "the questions themselves.\n\n"
            "A question is better when the new score is more than `margin` points higher, and worse when it is more than `margin` "
            "points lower. Otherwise it is the same. A question that is in only one of the runs cannot be compared.\n\n"
            'Return {"better": ids, "worse": ids, "same": how many, "not_compared": ids}. Put the ids in alphabetical order.'
        ),
        "constraints": ["0 ≤ questions in a run ≤ 20000", "0 ≤ score ≤ 100, whole numbers", "0 ≤ margin ≤ 100", "Ids use only lowercase letters, digits and -"],
        "examples": [
            {"input": 'old = {"q1": 50, "q2": 80, "q3": 70}, new = {"q1": 90, "q2": 60, "q4": 10}, margin = 5',
             "output": '{"better": ["q1"], "worse": ["q2"], "same": 0, "not_compared": ["q3", "q4"]}'},
            {"input": 'old = {"a": 50}, new = {"a": 55}, margin = 5', "output": '{"better": [], "worse": [], "same": 1, "not_compared": []}'},
        ],
        "difficulty": 2, "topics": ["hashing", "sorting"], "levels": ["L3", "L4"], "roles": ["ml", "data"],
        "expected_minutes": 12,
        "optimal_complexity": {"time": "O(n log n)", "space": "O(n)"},
        "clarifications": [
            {"q": "What if the difference is exactly the margin?", "a": "Then the question is the same.", "keywords": ["exactly", "equal to the margin", "difference is"]},
            {"q": "Does a missing question count as score 0?", "a": "No. It goes to not_compared.", "keywords": ["missing", "zero", "only one run", "not in both"]},
            {"q": "Can a score be 0?", "a": "Yes, 0 is a normal score.", "keywords": ["score 0", "score of zero", "zero score"]},
            {"q": "In which order do I return the ids?", "a": "In alphabetical order in every list.", "keywords": ["order", "sorted", "alphabetical"]},
            {"q": "Can a run be empty?", "a": "Yes. Then every question of the other run is not compared.", "keywords": ["empty", "no questions"]},
        ],
        "hint_ladder": [
            "Which question ids do you have to look at, so that you miss none?",
            "Look at every id that is in at least one of the runs, in alphabetical order.",
            "sorted(old.keys() | new.keys()) gives the ids. Test with `in`, because a score can be 0.",
            "For each id: if it is not in both, not_compared; else diff = new - old; diff > margin is better, diff < -margin is worse, otherwise same += 1.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Twelve questions are better and ten are worse. Would you ship the new prompt?", "escalation": 1, "expectedAnswer": "The difference is noise-sized; read the worse ones, check if they are important, run again or add questions."},
            {"id": "fu2", "spoken": "The same prompt gives different scores when you run it twice. How do you handle that?", "escalation": 2, "expectedAnswer": "Run several times and average, measure the normal spread first and set the margin above it, fixed settings."},
            {"id": "fu3", "spoken": "A model gives the scores. How do you know that you can trust it?", "escalation": 3, "expectedAnswer": "Compare it with scores by people on a sample, measure agreement, clear rules, check for bias to long answers or first place."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Covers ids from both runs with the right limits.", "5": "Also talks about noise between runs."},
            "verification": {"3": "Tests a difference that is exactly the margin.", "5": "Also tests a score of 0 and an empty run."},
        },
        "pitfalls": ["Treating a score of 0 as missing", "Forgetting ids that only the new run has", "Counting a difference of exactly the margin as a change"],
        "signature": {"python": "compare_runs", "javascript": "compareRuns", "params": ["old", "new", "margin"], "compare": "exact"},
        "starter_code": {
            "python": "def compare_runs(old: dict[str, int], new: dict[str, int], margin: int) -> dict:\n    # Write your solution here\n    pass\n",
            "javascript": "function compareRuns(oldRun, newRun, margin) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Walk over the sorted union of the ids and sort each question into one of four groups.",
            "complexity": "O(n log n) time, O(n) space",
            "python": """\
def compare_runs(old, new, margin):
    better, worse, same, not_compared = [], [], 0, []
    for name in sorted(old.keys() | new.keys()):
        if name not in old or name not in new:
            not_compared.append(name)
        elif new[name] - old[name] > margin:
            better.append(name)
        elif old[name] - new[name] > margin:
            worse.append(name)
        else:
            same += 1
    return {"better": better, "worse": worse, "same": same, "not_compared": not_compared}
""",
            "javascript": """\
function compareRuns(oldRun, newRun, margin) {
  const out = { better: [], worse: [], same: 0, not_compared: [] };
  const a = new Map(Object.entries(oldRun)), b = new Map(Object.entries(newRun));
  for (const name of [...new Set([...a.keys(), ...b.keys()])].sort()) {
    if (!a.has(name) || !b.has(name)) out.not_compared.push(name);
    else if (b.get(name) - a.get(name) > margin) out.better.push(name);
    else if (a.get(name) - b.get(name) > margin) out.worse.push(name);
    else out.same += 1;
  }
  return out;
}
""",
        },
        "tests": [
            {"args": [{"q1": 50, "q2": 80, "q3": 70}, {"q1": 90, "q2": 60, "q4": 10}, 5], "visible": True},
            {"args": [{"a": 50}, {"a": 55}, 5], "visible": True, "category": "edge"},
            {"args": [{}, {}, 0], "category": "edge"},
            {"args": [{"a": 0, "b": 40}, {"a": 30, "b": 0}, 10], "category": "trap"},
            {"args": [{}, {"b": 1, "a": 2}, 3], "category": "edge"},
            {"args": [{"b": 1, "a": 2}, {}, 3], "category": "edge"},
            {"args": [{"a": 60, "b": 60, "c": 60}, {"a": 50, "b": 49, "c": 70}, 10], "category": "trap"},
            {"args": [{"z": 10, "m": 10, "a": 10}, {"a": 11, "z": 11, "m": 11}, 0], "category": "trap"},
            {"args": [{"a": 0}, {"a": 0}, 0], "category": "edge"},
            {"args": [{"q10": 5, "q9": 5, "q1": 5}, {"q9": 90, "q10": 90, "q2": 1}, 20]},
            {"gen": _runs_large, "category": "large", "weight": 2},
        ],
        "extra": {"gist": "you have the scores of two test runs and need to say which questions got better and which got worse",
                  "jobRoles": ["ai_engineer", "ml_engineer", "data_scientist"]},
    },
    {
        "id": "split_conversations",
        "title": "Split chat events into conversations",
        "statement": (
            "Your assistant writes one event for each message: [user, second, tokens]. The log has no conversation id, and the "
            "events are not in order. The finance team wants to know what each conversation costs.\n\n"
            "Events of one user belong to the same conversation as long as the pause between two neighbouring events is not longer "
            "than `gap` seconds. A longer pause starts a new conversation.\n\n"
            "Return one row for each conversation: [user, first second, last second, number of events, total tokens]. Sort the rows "
            "by first second, and by user when the first second is the same."
        ),
        "constraints": ["0 ≤ n ≤ 10^5", "0 ≤ second ≤ 10^9", "0 ≤ tokens ≤ 10^6", "0 ≤ gap ≤ 10^9", "User names use only lowercase letters, digits and -"],
        "examples": [
            {"input": 'events = [["ana", 100, 5], ["bo", 90, 7], ["ana", 40, 3], ["ana", 500, 1]], gap = 60',
             "output": '[["ana", 40, 100, 2, 8], ["bo", 90, 90, 1, 7], ["ana", 500, 500, 1, 1]]'},
            {"input": "events = [], gap = 60", "output": "[]"},
        ],
        "difficulty": 2, "topics": ["hashing", "sorting", "arrays"], "levels": ["L3", "L4"], "roles": ["data", "backend"],
        "expected_minutes": 18,
        "optimal_complexity": {"time": "O(n log n)", "space": "O(n)"},
        "clarifications": [
            {"q": "Are the events in time order?", "a": "No. You have to sort them.", "keywords": ["order", "sorted", "time order"]},
            {"q": "Does a pause of exactly `gap` start a new conversation?", "a": "No. Only a longer pause does.", "keywords": ["exactly", "equal", "same as gap"]},
            {"q": "Is the pause measured from the start of the conversation?", "a": "No, from the event of this user just before.", "keywords": ["from the start", "measured", "previous event", "last event"]},
            {"q": "Can two events of one user have the same second?", "a": "Yes. They belong to the same conversation.", "keywords": ["same second", "same time", "duplicate"]},
            {"q": "Can a conversation have two users?", "a": "No. Each user has their own conversations.", "keywords": ["two users", "shared", "mixed", "other user"]},
        ],
        "hint_ladder": [
            "Which order of the events would make this easy?",
            "Sort by user and then by second. Then a new conversation starts at a new user or after a long pause.",
            "Keep the open row as a list in the result and change it in place with rows[-1].",
            "for user, second, tokens in sorted(events): if rows and rows[-1][0] == user and second - rows[-1][2] <= gap, update the row; else append a new one. At the end sort by (first second, user).",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "How would you choose the length of the gap?", "escalation": 1, "expectedAnswer": "Look at the spread of pauses between events, find the dip between short and long ones, check samples by hand."},
            {"id": "fu2", "spoken": "Events arrive live and some come ten minutes late. What changes?", "escalation": 3, "expectedAnswer": "Keep open conversations per user, wait for a set time before closing, allow a late event to join two conversations."},
            {"id": "fu3", "spoken": "How would you write this in SQL?", "escalation": 2, "expectedAnswer": "LAG per user for the pause, a flag for a new conversation, a running sum as the id, then group by user and id."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Sorts by user and time and makes one pass.", "5": "Also explains late events or the SQL version."},
            "verification": {"3": "Tests a pause of exactly the gap.", "5": "Also tests two users with mixed events and equal seconds."},
        },
        "pitfalls": ["Trusting the order of the log", "Measuring the pause from the start of the conversation", "Returning rows in the order of users and not of time"],
        "signature": {"python": "split_conversations", "javascript": "splitConversations", "params": ["events", "gap"], "compare": "exact"},
        "starter_code": {
            "python": "def split_conversations(events: list[list], gap: int) -> list[list]:\n    # Write your solution here\n    pass\n",
            "javascript": "function splitConversations(events, gap) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Sort by user and second, extend the last row or start a new one, then sort the rows by start and user.",
            "complexity": "O(n log n) time, O(n) space",
            "python": """\
def split_conversations(events, gap):
    rows = []
    for user, second, tokens in sorted(events):
        if rows and rows[-1][0] == user and second - rows[-1][2] <= gap:
            rows[-1][2] = second
            rows[-1][3] += 1
            rows[-1][4] += tokens
        else:
            rows.append([user, second, second, 1, tokens])
    return sorted(rows, key=lambda row: (row[1], row[0]))
""",
            "javascript": """\
function splitConversations(events, gap) {
  const byName = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
  const rows = [];
  for (const [user, second, tokens] of [...events].sort((a, b) => byName(a[0], b[0]) || a[1] - b[1])) {
    const last = rows[rows.length - 1];
    if (last && last[0] === user && second - last[2] <= gap) {
      last[2] = second;
      last[3] += 1;
      last[4] += tokens;
    } else {
      rows.push([user, second, second, 1, tokens]);
    }
  }
  return rows.sort((a, b) => a[1] - b[1] || byName(a[0], b[0]));
}
""",
        },
        "tests": [
            {"args": [[["ana", 100, 5], ["bo", 90, 7], ["ana", 40, 3], ["ana", 500, 1]], 60], "visible": True},
            {"args": [[], 60], "visible": True, "category": "edge"},
            {"args": [[["ana", 5, 9]], 0], "category": "edge"},
            {"args": [[["ana", 0, 1], ["ana", 50, 1], ["ana", 100, 1], ["ana", 150, 1]], 50], "category": "trap"},
            {"args": [[["ana", 0, 1], ["ana", 51, 2]], 50], "category": "edge"},
            {"args": [[["ana", 7, 1], ["ana", 7, 2], ["ana", 8, 3]], 0], "category": "trap"},
            {"args": [[["zoe", 10, 1], ["ana", 10, 2], ["mia", 5, 3]], 100], "category": "trap"},
            {"args": [[["a", 1, 1], ["b", 2, 1], ["a", 3, 1], ["b", 4, 1], ["a", 5, 1]], 2], "category": "trap"},
            {"args": [[["ana", 900, 0], ["ana", 300, 4], ["ana", 600, 0], ["ana", 0, 4]], 299]},
            {"args": [[["ana", 1000000000, 1000000], ["ana", 0, 1000000]], 1000000000], "category": "edge"},
            {"gen": _events_large, "category": "large", "weight": 2},
        ],
        "extra": {"gist": "a chat log has no conversation numbers, and you need to split the events of each user into conversations by the pauses",
                  "jobRoles": ["forward_deployed_engineer", "data_scientist", "ai_engineer"]},
    },
    # ══ medium ═══════════════════════════════════════════════════════════════
    {
        "id": "mask_personal_data",
        "title": "Mask personal data before a model call",
        "statement": (
            "Customer messages go to an outside model, so email addresses and phone numbers must be removed first. Replace each "
            "email address with [EMAIL] and each phone number with [PHONE]. Change nothing else.\n\n"
            "An email address is a name, then @, then a domain. The name has one or more letters, digits, or the characters . _ + -. "
            "The domain has two or more parts with a dot between them, and each part has one or more letters, digits or -.\n\n"
            "A phone number has at least 8 digits. There may be one space or one - between two digits, and one + directly before "
            "the first digit. Always take the longest match. Look for email addresses first, then for phone numbers in the rest."
        ),
        "constraints": ["0 ≤ length of the text ≤ 200000", "The text has only plain ASCII characters", "No word is longer than 200 characters"],
        "examples": [
            {"input": 'text = "Write to ana@shop.com or call +44 7700 900123."', "output": '"Write to [EMAIL] or call [PHONE]."'},
            {"input": 'text = "Order 12345 has 3 items"', "output": '"Order 12345 has 3 items"'},
        ],
        "difficulty": 3, "topics": ["strings", "parsing"], "levels": ["L3", "L4", "L5"], "roles": ["backend", "data", "ml"],
        "expected_minutes": 20,
        "optimal_complexity": {"time": "O(n)", "space": "O(n)"},
        "clarifications": [
            {"q": "Does a full stop after an email belong to it?", "a": "No. A dot counts only when another part of the domain follows.", "keywords": ["full stop", "dot at the end", "period", "end of sentence"]},
            {"q": "What about a number with fewer than 8 digits?", "a": "Leave it as it is, for example an order number.", "keywords": ["fewer", "short number", "7 digits", "order number"]},
            {"q": "Can there be two spaces between digits?", "a": "Two spaces end the number. Only one space or one - may stand between two digits.", "keywords": ["two spaces", "double space", "separator", "brackets"]},
            {"q": "Is a@b an email address?", "a": "No. The domain needs at least two parts, such as b.com.", "keywords": ["a@b", "without a dot", "domain", "valid email"]},
            {"q": "What about digits inside a longer word?", "a": "The same rule: 8 or more digits are a phone number, also inside a word.", "keywords": ["inside a word", "letters and digits", "word"]},
        ],
        "hint_ladder": [
            "Can you describe each of the two patterns in one line, exactly as the text does?",
            "Two regular expressions are enough. Do the emails first, because an email can contain many digits.",
            "Use re.sub twice. For the domain, write one part and then one or more groups of a dot and a part.",
            r"Email: [A-Za-z0-9._+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+ and phone: \+?[0-9](?:[ -]?[0-9]){7,}. Replace emails first, then phones.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "The answer of the model must contain the real email address again. How would you do that?", "escalation": 2, "expectedAnswer": "Numbered placeholders, keep the mapping on your side for this request only, put the values back in the answer."},
            {"id": "fu2", "spoken": "Names and street addresses are personal data too. What would you use for them?", "escalation": 2, "expectedAnswer": "A named-entity model that runs locally, plus rules; measure how much it misses on real messages."},
            {"id": "fu3", "spoken": "How would you prove to a customer that no personal data leaves the system?", "escalation": 3, "expectedAnswer": "One gateway for all model calls, tests with planted data, sampling of outgoing text, logs without content, block on failure."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Two correct patterns in the right order.", "5": "Also knows the limits of patterns and how to put values back."},
            "verification": {"3": "Tests an email at the end of a sentence.", "5": "Also tests an email with many digits and a short number."},
        },
        "pitfalls": ["Taking the full stop after an email as part of it", "Replacing digits inside an email address first", "Masking short order numbers"],
        "signature": {"python": "mask_personal_data", "javascript": "maskPersonalData", "params": ["text"], "compare": "exact"},
        "starter_code": {
            "python": "def mask_personal_data(text: str) -> str:\n    # Write your solution here\n    pass\n",
            "javascript": "function maskPersonalData(text) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Two regular expressions: replace email addresses first, then runs of at least 8 digits with single separators.",
            "complexity": "O(n) time, O(n) space",
            "python": r"""
import re

EMAIL = re.compile(r"[A-Za-z0-9._+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
PHONE = re.compile(r"\+?[0-9](?:[ -]?[0-9]){7,}")


def mask_personal_data(text):
    return PHONE.sub("[PHONE]", EMAIL.sub("[EMAIL]", text))
""".lstrip(),
            "javascript": r"""
function maskPersonalData(text) {
  return text
    .replace(/[A-Za-z0-9._+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+/g, "[EMAIL]")
    .replace(/\+?[0-9](?:[ -]?[0-9]){7,}/g, "[PHONE]");
}
""".lstrip(),
        },
        "tests": [
            {"args": ["Write to ana@shop.com or call +44 7700 900123."], "visible": True},
            {"args": ["Order 12345 has 3 items"], "visible": True, "category": "edge"},
            {"args": [""], "category": "edge"},
            {"args": ["My mail is bo.k+news@mail.example.org."], "category": "trap"},
            {"args": ["ana12345678@shop.com"], "category": "trap"},
            {"args": ["a@b is not a mail, a@b.c is"], "category": "edge"},
            {"args": ["1234567 12345678"], "category": "trap"},
            {"args": ["call 1234567  or 1234  5678 or 12-34-56-78"], "category": "trap"},
            {"args": ["+12345678+87654321 and ++4412345678"], "category": "trap"},
            {"args": ["x@y.com,z@w.net;ref AB12345678CD"]},
            {"args": ["12345678@numbers.io 1234567- 8 -12345678-"], "category": "edge"},
            {"gen": _mask_large, "category": "large", "weight": 2},
        ],
        "extra": {"gist": "customer messages go to an outside model, and you need to hide email addresses and phone numbers first",
                  "jobRoles": ["forward_deployed_engineer", "ai_engineer", "data_scientist"]},
    },
    {
        "id": "live_shortlist",
        "title": "Keep the best passages of a stream",
        "statement": (
            "A reranking model scores passages one by one and sends you [id, score]. You keep a shortlist of at most `k` passages "
            "for the prompt. The stream is long, so you cannot keep everything.\n\n"
            "Add each passage to the shortlist when it arrives. If the shortlist then has more than `k` passages, drop the one with "
            "the lowest score. If several have the lowest score, drop the one that arrived last.\n\n"
            'Return {"dropped": ids in the order in which they were dropped, "kept": the final shortlist}. The shortlist starts with '
            "the highest score; with equal scores, the passage that arrived first comes first."
        ),
        "constraints": ["0 ≤ number of passages ≤ 10^5", "0 ≤ k ≤ 10^4", "-10^9 ≤ score ≤ 10^9, whole numbers", "All ids are different"],
        "examples": [
            {"input": 'passages = [["a", 5], ["b", 9], ["c", 7], ["d", 1]], k = 2', "output": '{"dropped": ["a", "d"], "kept": ["b", "c"]}'},
            {"input": 'passages = [["a", 5], ["b", 5]], k = 1', "output": '{"dropped": ["b"], "kept": ["a"]}'},
        ],
        "difficulty": 3, "topics": ["heap", "sorting", "arrays"], "levels": ["L3", "L4", "L5"], "roles": ["ml", "backend"],
        "expected_minutes": 20,
        "optimal_complexity": {"time": "O(n log k)", "space": "O(k)"},
        "clarifications": [
            {"q": "Can the new passage itself be dropped at once?", "a": "Yes, when its score is the lowest. It then goes to dropped.", "keywords": ["new one", "itself", "at once", "directly"]},
            {"q": "What if k is 0?", "a": "Then every passage is dropped when it arrives.", "keywords": ["k is 0", "zero", "k = 0"]},
            {"q": "What if there are fewer than k passages?", "a": "Then nothing is dropped and all are kept.", "keywords": ["fewer", "less than k", "smaller"]},
            {"q": "How do I handle equal scores?", "a": "The passage that arrived first is the better one.", "keywords": ["equal", "tie", "same score"]},
            {"q": "Can a score be negative?", "a": "Yes.", "keywords": ["negative", "below zero", "minus"]},
        ],
        "hint_ladder": [
            "Which passage of the shortlist do you need to find quickly, the best or the worst?",
            "You always need the worst one. A min-heap gives it to you without sorting each time.",
            "Use heapq with tuples (score, -arrival, id), so that with equal scores the latest passage is the smallest.",
            "For each passage: heappush, and if len(heap) > k then heappop and note its id. At the end sort the heap in reverse and take the ids.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "When would you simply sort the whole list and not use a heap?", "escalation": 1, "expectedAnswer": "When all passages are in memory and there are few of them; sorting is simpler and fast enough."},
            {"id": "fu2", "spoken": "The stream comes from ten machines. How do you find the best k overall?", "escalation": 2, "expectedAnswer": "Each machine keeps its own best k, then merge the ten short lists and take the best k."},
            {"id": "fu3", "spoken": "The best five passages all say the same thing. What would you change?", "escalation": 3, "expectedAnswer": "Remove near copies or use maximal marginal relevance: balance score and difference from passages already chosen."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "A min-heap of size k with the tie rule.", "5": "Unaided, and explains merging over several machines."},
            "verification": {"3": "Tests equal scores.", "5": "Also tests k of 0 and fewer passages than k."},
        },
        "pitfalls": ["Using a max-heap, so the worst passage is hard to find", "Dropping the older passage when scores are equal", "Popping from an empty shortlist when k is 0"],
        "signature": {"python": "run_shortlist", "javascript": "runShortlist", "params": ["passages", "k"], "compare": "exact"},
        "starter_code": {
            "python": "def run_shortlist(passages: list[list], k: int) -> dict:\n    # Write your solution here\n    pass\n",
            "javascript": "function runShortlist(passages, k) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "A min-heap of at most k passages, ordered by score and then by latest arrival.",
            "complexity": "O(n log k) time, O(k) space plus the output",
            "python": """\
import heapq


def run_shortlist(passages, k):
    heap, dropped = [], []
    for arrival, (name, score) in enumerate(passages):
        heapq.heappush(heap, (score, -arrival, name))
        if len(heap) > k:
            dropped.append(heapq.heappop(heap)[2])
    return {"dropped": dropped, "kept": [name for _, _, name in sorted(heap, reverse=True)]}
""",
            "javascript": """\
function runShortlist(passages, k) {
  // list is sorted from best to worst; a new passage goes behind equal scores.
  const list = [], dropped = [];
  for (const [name, score] of passages) {
    let lo = 0, hi = list.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (list[mid][1] >= score) lo = mid + 1;
      else hi = mid;
    }
    list.splice(lo, 0, [name, score]);
    if (list.length > k) dropped.push(list.pop()[0]);
  }
  return { dropped, kept: list.map(([name]) => name) };
}
""",
        },
        "tests": [
            {"args": [[["a", 5], ["b", 9], ["c", 7], ["d", 1]], 2], "visible": True},
            {"args": [[["a", 5], ["b", 5]], 1], "visible": True, "category": "edge"},
            {"args": [[], 3], "category": "edge"},
            {"args": [[["a", 1], ["b", 2]], 0], "category": "edge"},
            {"args": [[["a", 1], ["b", 3], ["c", 2]], 5], "category": "edge"},
            {"args": [[["a", -5], ["b", -1], ["c", -9], ["d", -1]], 2], "category": "edge"},
            {"args": [[["z", 4], ["y", 4], ["x", 4], ["w", 8]], 2], "category": "trap"},
            {"args": [[["p", 3], ["q", 3], ["r", 1], ["s", 3], ["t", 2]], 4], "category": "trap"},
            {"args": [[["a", 1], ["b", 2], ["c", 3], ["d", 4], ["e", 5]], 3]},
            {"args": [[["a", 5], ["b", 4], ["c", 3], ["d", 2], ["e", 1]], 3]},
            {"gen": _top_large, "category": "large", "weight": 2},
        ],
        "extra": {"gist": "scored passages arrive one by one, and you need to keep only the best few and say which ones you drop",
                  "jobRoles": ["ai_engineer", "ml_engineer"]},
    },
    {
        "id": "retry_model_calls",
        "title": "Retry model calls with growing waits",
        "statement": (
            "A model provider is sometimes busy. You write the retry rules and test them with recorded calls and no real waiting. "
            "Call number i would give calls[i] = [status, took, retry_after]; the times are in milliseconds.\n\n"
            "Make the first call. Each call adds `took` to the time used. Then look at the status:\n"
            "- 200: stop, the result is \"ok\".\n"
            "- 429 or 500 to 599: the provider is busy, try again after a wait.\n"
            "- anything else: stop, the result is \"failed\".\n\n"
            "The wait after the first busy call is `base`. It doubles after each further busy call, but is never more than `cap`. After "
            "a 429 you wait at least `retry_after`, even if that is more than `cap`. Before you wait, check two rules: at most "
            "`max_calls` calls, and time used plus the wait must not be more than `budget`. If a rule would be broken, stop at once "
            "without waiting; the result is \"gave_up\".\n\n"
            'Return {"result": ..., "calls": number of calls made, "time": time used}. Waits count as time used.'
        ),
        "constraints": ["1 ≤ max_calls ≤ 5000", "calls has enough entries for every call you make", "1 ≤ base ≤ cap ≤ 10^6", "0 ≤ took, retry_after ≤ 10^6", "0 ≤ budget ≤ 10^9"],
        "examples": [
            {"input": "calls = [[503, 20, 0], [429, 10, 500], [200, 30, 0]], base = 100, cap = 1000, max_calls = 5, budget = 5000",
             "output": '{"result": "ok", "calls": 3, "time": 660}  (20 + 100 + 10 + 500 + 30)'},
            {"input": "calls = [[400, 15, 0]], base = 100, cap = 1000, max_calls = 5, budget = 5000", "output": '{"result": "failed", "calls": 1, "time": 15}'},
        ],
        "difficulty": 3, "topics": ["simulation", "arrays"], "levels": ["L3", "L4", "L5"], "roles": ["backend", "ml"],
        "expected_minutes": 20,
        "optimal_complexity": {"time": "O(max_calls)", "space": "O(1)"},
        "clarifications": [
            {"q": "Is a call stopped when the budget runs out while it runs?", "a": "No. The budget is checked only before a wait. A call always finishes.", "keywords": ["running", "stopped", "during a call", "while it runs"]},
            {"q": "Is it fine to use exactly the whole budget?", "a": "Yes. Give up only if the time would be more than the budget.", "keywords": ["exactly", "equal", "whole budget"]},
            {"q": "Does the wait also double after a 429 with retry_after?", "a": "Yes. The doubling counts every busy call. retry_after only sets a lower limit for that one wait.", "keywords": ["double", "429", "retry_after", "retry after"]},
            {"q": "Do I look at retry_after for a 503?", "a": "No, only for a 429.", "keywords": ["503", "500", "other status", "only 429"]},
            {"q": "Should I add a random part to the wait?", "a": "Not here, so that the tests always give the same answer. It is a good idea in real code.", "keywords": ["random", "jitter"]},
        ],
        "hint_ladder": [
            "What are the three ways in which this process can end?",
            "Write one loop over the calls. Each round: add the time, check the status, work out the wait, check both limits.",
            "The wait after busy call number n is min(cap, base * 2 ** (n - 1)); for a 429 use max(wait, retry_after).",
            "for n, (status, took, after) in enumerate(calls, 1): time += took; return on 200 or on a status that is not busy; compute wait; if n == max_calls or time + wait > budget return gave_up; time += wait.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Why do we add a random part to the waits in real systems?", "escalation": 1, "expectedAnswer": "Many clients fail at the same moment; without it they all come back together and overload the service again."},
            {"id": "fu2", "spoken": "The call creates an invoice. What can go wrong when you retry it?", "escalation": 2, "expectedAnswer": "The first call may have worked although the answer was lost; use an idempotency key so it happens once."},
            {"id": "fu3", "spoken": "Your code retries three times, and the service below you also retries three times. What happens in an outage?", "escalation": 3, "expectedAnswer": "Retries multiply to nine calls; retry in one layer only, share a retry budget, use a circuit breaker."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "One loop with correct waits and both limits.", "5": "Also explains random waits and repeatable calls."},
            "verification": {"3": "Tests each of the three results.", "5": "Also tests the exact budget and retry_after above the cap."},
        },
        "pitfalls": ["Waiting after the last allowed call", "Retrying errors that can never work, such as 400", "Cutting retry_after down to the cap"],
        "signature": {"python": "run_with_retries", "javascript": "runWithRetries", "params": ["calls", "base", "cap", "max_calls", "budget"], "compare": "exact"},
        "starter_code": {
            "python": "def run_with_retries(calls: list[list[int]], base: int, cap: int, max_calls: int, budget: int) -> dict:\n    # Write your solution here\n    pass\n",
            "javascript": "function runWithRetries(calls, base, cap, maxCalls, budget) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "One loop: add the call time, stop on ok or failed, compute the wait, stop if a limit would be broken.",
            "complexity": "O(max_calls) time, O(1) space",
            "python": """\
def run_with_retries(calls, base, cap, max_calls, budget):
    used, wait = 0, base
    for made, (status, took, retry_after) in enumerate(calls, start=1):
        used += took
        if status == 200:
            return {"result": "ok", "calls": made, "time": used}
        if status != 429 and not 500 <= status <= 599:
            return {"result": "failed", "calls": made, "time": used}
        pause = max(wait, retry_after) if status == 429 else wait
        if made == max_calls or used + pause > budget:
            return {"result": "gave_up", "calls": made, "time": used}
        used += pause
        wait = min(cap, wait * 2)
""",
            "javascript": """\
function runWithRetries(calls, base, cap, maxCalls, budget) {
  let time = 0, wait = base, made = 0;
  for (const [status, took, retryAfter] of calls) {
    time += took;
    made += 1;
    if (status === 200) return { result: "ok", calls: made, time };
    if (status !== 429 && !(status >= 500 && status <= 599)) return { result: "failed", calls: made, time };
    const pause = status === 429 ? Math.max(wait, retryAfter) : wait;
    if (made === maxCalls || time + pause > budget) return { result: "gave_up", calls: made, time };
    time += pause;
    wait = Math.min(cap, wait * 2);
  }
}
""",
        },
        "tests": [
            {"args": [[[503, 20, 0], [429, 10, 500], [200, 30, 0]], 100, 1000, 5, 5000], "visible": True},
            {"args": [[[400, 15, 0]], 100, 1000, 5, 5000], "visible": True, "category": "edge"},
            {"args": [[[200, 0, 0]], 1, 1, 1, 0], "category": "edge"},
            {"args": [[[500, 10, 0], [500, 10, 0], [500, 10, 0]], 100, 1000, 3, 100000], "category": "trap"},
            {"args": [[[500, 10, 0], [200, 5, 0]], 100, 1000, 3, 110], "category": "trap"},
            {"args": [[[500, 10, 0], [200, 5, 0]], 100, 1000, 3, 109], "category": "trap"},
            {"args": [[[429, 10, 9000], [200, 5, 0]], 100, 1000, 3, 20000], "category": "trap"},
            {"args": [[[503, 10, 9000], [200, 5, 0]], 100, 1000, 3, 20000], "category": "trap"},
            {"args": [[[500, 1, 0]] * 6 + [[200, 1, 0]], 100, 450, 10, 100000], "category": "trap"},
            {"args": [[[599, 5, 0], [404, 5, 0], [200, 5, 0]], 10, 100, 9, 1000], "category": "trap"},
            {"args": [[[429, 3, 50], [429, 3, 0], [429, 3, 0], [200, 3, 0]], 20, 1000, 4, 1000]},
            {"args": [[[200, 700, 0]], 10, 10, 2, 100], "category": "edge"},
            {"gen": _retry_large, "category": "large", "weight": 2},
        ],
        "extra": {"gist": "a model provider is sometimes busy, and you need to write the rules for trying again with longer and longer waits",
                  "jobRoles": ["ai_engineer", "forward_deployed_engineer", "ml_engineer"]},
    },
    {
        "id": "fit_chat_window",
        "title": "Fit a chat into the context window",
        "statement": (
            "A chat has grown too long for the model. You get the messages in order, each as [role, tokens]. The role is "
            "\"system\", \"user\", \"assistant\" or \"tool\". The model can read `window` tokens, and `reserve` of them must stay free "
            "for its answer. Choose the messages to send:\n\n"
            "1. Keep every system message. If they do not fit alone, return an empty list.\n"
            "2. Go through the other messages from the newest to the oldest and keep each one that fits. Stop at the first one that "
            "does not fit, so that the chat has no holes.\n"
            "3. A tool message is the result of a call by the assistant message before it, and makes no sense without it. So if the "
            "oldest message kept in step 2 is a tool message, remove it, and repeat this until it is not.\n\n"
            "Return the positions of the messages to send, in rising order. Positions start at 0."
        ),
        "constraints": ["0 ≤ n ≤ 10^5", "0 ≤ tokens ≤ 10^6", "0 ≤ reserve ≤ window ≤ 10^9"],
        "examples": [
            {"input": 'messages = [["system", 10], ["user", 40], ["assistant", 30], ["user", 20]], window = 80, reserve = 10', "output": "[0, 2, 3]"},
            {"input": 'messages = [["system", 10], ["user", 5], ["assistant", 50], ["tool", 20], ["assistant", 20]], window = 60, reserve = 0', "output": "[0, 4]"},
        ],
        "difficulty": 3, "topics": ["arrays", "simulation", "greedy"], "levels": ["L3", "L4", "L5"], "roles": ["ml", "backend"],
        "expected_minutes": 20,
        "optimal_complexity": {"time": "O(n)", "space": "O(n)"},
        "clarifications": [
            {"q": "May I skip a long message and keep an older short one?", "a": "No. Stop at the first message that does not fit.", "keywords": ["skip", "older", "hole", "gap", "short one"]},
            {"q": "Can there be several system messages?", "a": "Yes, at any place. All of them are kept.", "keywords": ["several system", "more than one system", "system message"]},
            {"q": "Can one assistant message have several tool results?", "a": "Yes. They come directly after it, one after the other.", "keywords": ["several tool", "tool results", "many tools", "two tool"]},
            {"q": "Is it fine to fill the space exactly?", "a": "Yes.", "keywords": ["exactly", "equal", "full"]},
            {"q": "After I remove a tool message there is free space. Do I use it?", "a": "No. Removing messages is the last step.", "keywords": ["free space", "use it", "fill up", "after removing"]},
        ],
        "hint_ladder": [
            "Which messages are fixed, and how many tokens are left after them?",
            "Take the system tokens off first. Then walk backwards over the other messages.",
            "Use reversed(range(len(messages))) and break at the first message that does not fit. The kept positions are then newest first.",
            "left = window - reserve - system tokens; if left < 0 return []. Walk back and collect. While the last collected position is a tool message, pop it. Return sorted(system + kept).",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "The user asks about something from the beginning of the chat that you have cut. What can you do?", "escalation": 2, "expectedAnswer": "Keep a running summary of old messages, store facts, search old messages and add the matching ones."},
            {"id": "fu2", "spoken": "You do not know the exact token counts. How do you stay safe?", "escalation": 2, "expectedAnswer": "Use the provider's tokenizer or count endpoint, or an estimate with a safety margin, and handle the error for a too long prompt."},
            {"id": "fu3", "spoken": "Cutting the oldest message on each turn makes the prompt cache useless. Why, and what would you change?", "escalation": 3, "expectedAnswer": "The cache needs the same beginning; cut rarely and in large steps, keep the system part first and stable."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "All three steps in the right order.", "5": "Also suggests a summary or search for the old part."},
            "verification": {"3": "Tests a tool message at the cut.", "5": "Also tests system messages that do not fit and an exact fit."},
        },
        "pitfalls": ["Skipping a long message and leaving a hole", "Leaving a tool message without its assistant message", "Forgetting the space for the answer"],
        "signature": {"python": "fit_messages", "javascript": "fitMessages", "params": ["messages", "window", "reserve"], "compare": "exact"},
        "starter_code": {
            "python": "def fit_messages(messages: list[list], window: int, reserve: int) -> list[int]:\n    # Write your solution here\n    pass\n",
            "javascript": "function fitMessages(messages, window, reserve) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Subtract the system messages, walk back while messages fit, then remove tool messages at the old end.",
            "complexity": "O(n) time, O(n) space",
            "python": """\
def fit_messages(messages, window, reserve):
    system = [i for i, (role, _) in enumerate(messages) if role == "system"]
    left = window - reserve - sum(messages[i][1] for i in system)
    if left < 0:
        return []
    kept = []
    for i in reversed(range(len(messages))):
        role, tokens = messages[i]
        if role == "system":
            continue
        if tokens > left:
            break
        left -= tokens
        kept.append(i)
    while kept and messages[kept[-1]][0] == "tool":
        kept.pop()
    return sorted(system + kept)
""",
            "javascript": """\
function fitMessages(messages, window, reserve) {
  const out = [];
  let left = window - reserve;
  messages.forEach(([role, tokens], i) => {
    if (role === "system") { out.push(i); left -= tokens; }
  });
  if (left < 0) return [];
  const kept = [];
  for (let i = messages.length - 1; i >= 0; i--) {
    const [role, tokens] = messages[i];
    if (role === "system") continue;
    if (tokens > left) break;
    left -= tokens;
    kept.push(i);
  }
  while (kept.length && messages[kept[kept.length - 1]][0] === "tool") kept.pop();
  return out.concat(kept).sort((a, b) => a - b);
}
""",
        },
        "tests": [
            {"args": [[["system", 10], ["user", 40], ["assistant", 30], ["user", 20]], 80, 10], "visible": True},
            {"args": [[["system", 10], ["user", 5], ["assistant", 50], ["tool", 20], ["assistant", 20]], 60, 0], "visible": True, "category": "trap"},
            {"args": [[], 100, 10], "category": "edge"},
            {"args": [[["system", 95], ["user", 1]], 100, 10], "category": "edge"},
            {"args": [[["system", 90], ["user", 1]], 100, 10], "category": "edge"},
            {"args": [[["user", 5], ["assistant", 100], ["user", 5]], 50, 0], "category": "trap"},
            {"args": [[["user", 9], ["assistant", 40], ["tool", 5], ["tool", 5], ["tool", 5], ["assistant", 5]], 30, 0], "category": "trap"},
            {"args": [[["user", 10], ["system", 5], ["assistant", 10], ["system", 5], ["user", 10]], 30, 0], "category": "trap"},
            {"args": [[["user", 10], ["assistant", 10], ["tool", 10]], 30, 0], "category": "edge"},
            {"args": [[["user", 10], ["assistant", 10], ["tool", 10]], 15, 0], "category": "edge"},
            {"args": [[["user", 3], ["assistant", 9], ["tool", 4], ["system", 2], ["tool", 4], ["user", 1]], 14, 1], "category": "trap"},
            {"args": [[["user", 0], ["assistant", 0], ["user", 7]], 7, 0], "category": "edge"},
            {"gen": _fit_large, "category": "large", "weight": 2},
        ],
        "extra": {"gist": "a chat has become too long for the model, and you need to choose which messages to send so that they fit",
                  "jobRoles": ["ai_engineer", "forward_deployed_engineer"]},
    },
    {
        "id": "semantic_cache",
        "title": "Reuse answers for similar questions",
        "statement": (
            "Many users ask the same thing in other words. To save model calls you keep a cache. Each question comes as a vector of "
            "whole numbers, and questions with similar meaning have a high cosine similarity: the dot product divided by the product "
            "of the two lengths.\n\n"
            "Handle the questions in order. Find the cached question with the highest similarity; with equal similarity, take the one "
            "that was stored first. If the similarity is at least `min_percent` / 100, reuse its answer. Otherwise the model answers, "
            "and the new question goes into the cache. If the cache then holds more than `capacity` questions, remove the one that was "
            "stored first.\n\n"
            "Return one number for each question: the position of the cached question whose answer is reused, or -1 for a model call."
        ),
        "constraints": ["0 ≤ number of questions ≤ 2500", "1 ≤ capacity ≤ 100", "1 ≤ length of a vector ≤ 16, the same for all", "Vectors hold whole numbers from -1000 to 1000 and are never all 0", "1 ≤ min_percent ≤ 100", "Treat similarities as equal when they differ by less than 1e-9"],
        "examples": [
            {"input": "vectors = [[1, 0], [10, 1], [0, 1], [1, 9]], min_percent = 95, capacity = 10", "output": "[-1, 0, -1, 2]"},
            {"input": "vectors = [[1, 0], [0, 1], [1, 0]], min_percent = 95, capacity = 1", "output": "[-1, -1, -1]  (the first question was removed)"},
        ],
        "difficulty": 3, "topics": ["arrays", "simulation", "design"], "levels": ["L3", "L4", "L5"], "roles": ["ml", "backend"],
        "expected_minutes": 25,
        "optimal_complexity": {"time": "O(n * capacity * length)", "space": "O(capacity * length)"},
        "clarifications": [
            {"q": "Does a question that reuses an answer go into the cache?", "a": "No. Only questions that the model answered are stored.", "keywords": ["go into the cache", "stored", "hit", "reused question"]},
            {"q": "Does reuse make a cached question newer?", "a": "No. The one that was stored first is removed, no matter how often it was used.", "keywords": ["newer", "recently used", "lru", "refresh", "evict"]},
            {"q": "What about small rounding errors?", "a": "Treat similarities as equal when they differ by less than 1e-9. This also holds for the limit.", "keywords": ["rounding", "precision", "float", "exactly", "equal"]},
            {"q": "Can the similarity be negative?", "a": "Yes, for vectors that point in opposite directions. It never reaches the limit.", "keywords": ["negative", "opposite", "below zero"]},
            {"q": "Do longer vectors count as more similar?", "a": "No. Only the direction counts, because you divide by both lengths.", "keywords": ["length", "scale", "longer", "normalise", "normalize"]},
        ],
        "hint_ladder": [
            "What must you store for each cached question so that you do not compute it again?",
            "Store the vector divided by its length. Then the similarity is only a dot product.",
            "Use a collections.deque of (position, unit vector). New questions go to the right end, and popleft removes the oldest.",
            "For each vector: scan the deque from the oldest, and replace the best only if the similarity is more than best + 1e-9. If best >= min_percent / 100 - 1e-9 reuse it, else store the vector and popleft when there are more than capacity.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Two questions have a similarity of 0.97 but need different answers. Can you give an example, and what would you do?", "escalation": 2, "expectedAnswer": "\"Cancel order 12\" and \"cancel order 13\", or with and without not; do not cache personal or account answers, compare numbers and names, check with a small model."},
            {"id": "fu2", "spoken": "How would you choose the limit for the similarity?", "escalation": 2, "expectedAnswer": "Label pairs of real questions as same answer or not, plot wrong reuse against saved calls, choose by the cost of a wrong answer."},
            {"id": "fu3", "spoken": "The cache now has two million questions. What changes?", "escalation": 3, "expectedAnswer": "An approximate nearest neighbour index, expiry by age, separate caches per customer, clear when documents change."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Correct similarity, limit and removal.", "5": "Also stores unit vectors and names the risk of a wrong reuse."},
            "verification": {"3": "Tests the capacity limit.", "5": "Also tests scaled vectors, equal similarity and opposite directions."},
        },
        "pitfalls": ["Comparing dot products without dividing by the lengths", "Storing questions that reused an answer", "Removing the least used question and not the oldest"],
        "signature": {"python": "cache_hits", "javascript": "cacheHits", "params": ["vectors", "min_percent", "capacity"], "compare": "exact"},
        "starter_code": {
            "python": "def cache_hits(vectors: list[list[int]], min_percent: int, capacity: int) -> list[int]:\n    # Write your solution here\n    pass\n",
            "javascript": "function cacheHits(vectors, minPercent, capacity) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Keep unit vectors in a queue, scan for the highest dot product, reuse it or store the new vector and drop the oldest.",
            "complexity": "O(n * capacity * length) time, O(capacity * length) space",
            "python": """\
import math
from collections import deque


def cache_hits(vectors, min_percent, capacity):
    cache, out = deque(), []
    for i, vector in enumerate(vectors):
        length = math.sqrt(sum(x * x for x in vector))
        unit = [x / length for x in vector]
        best, found = -2, -1
        for position, other in cache:
            similarity = sum(a * b for a, b in zip(unit, other))
            if similarity > best + 1e-9:
                best, found = similarity, position
        if best >= min_percent / 100 - 1e-9:
            out.append(found)
            continue
        out.append(-1)
        cache.append((i, unit))
        if len(cache) > capacity:
            cache.popleft()
    return out
""",
            "javascript": """\
function cacheHits(vectors, minPercent, capacity) {
  const cache = [];
  return vectors.map((vector, i) => {
    const length = Math.sqrt(vector.reduce((sum, x) => sum + x * x, 0));
    const unit = vector.map((x) => x / length);
    let best = -2, found = -1;
    for (const [position, other] of cache) {
      let similarity = 0;
      for (let d = 0; d < unit.length; d++) similarity += unit[d] * other[d];
      if (similarity > best + 1e-9) { best = similarity; found = position; }
    }
    if (best >= minPercent / 100 - 1e-9) return found;
    cache.push([i, unit]);
    if (cache.length > capacity) cache.shift();
    return -1;
  });
}
""",
        },
        "tests": [
            {"args": [[[1, 0], [10, 1], [0, 1], [1, 9]], 95, 10], "visible": True},
            {"args": [[[1, 0], [0, 1], [1, 0]], 95, 1], "visible": True, "category": "edge"},
            {"args": [[], 90, 5], "category": "edge"},
            {"args": [[[1, 2, 3], [100, 200, 300], [7, 14, 21]], 100, 5], "category": "trap"},
            {"args": [[[5, 5], [-5, -5], [5, 5]], 90, 5], "category": "trap"},
            {"args": [[[1, 0], [0, 1], [1, 1], [1, 1]], 70, 5], "category": "trap"},
            {"args": [[[1, 0], [0, 1], [1, 0], [-1, 0], [1, 0]], 99, 2], "category": "trap"},
            {"args": [[[100, 0], [95, 31], [81, 59], [59, 81]], 94, 5], "category": "trap"},
            {"args": [[[3], [-3], [9], [-1]], 50, 1], "category": "edge"},
            {"args": [[[3, 4], [4, 3], [1000, -1000], [0, 1]], 97, 3]},
            {"args": [[[900, 100], [100, 900], [2, 1], [1, 2], [90, 11]], 90, 2]},
            {"gen": _cache_large, "category": "large", "weight": 2},
        ],
        "extra": {"gist": "many users ask the same thing in other words, and you need to reuse an old answer when two questions are similar enough",
                  "jobRoles": ["ai_engineer", "ml_engineer"]},
    },
    {
        "id": "join_model_stream",
        "title": "Join the pieces of a streamed answer",
        "statement": (
            "A model sends its answer as a stream of small events. The text comes in pieces, and the model can prepare several tool "
            "calls at the same time, so their pieces are mixed. There are three kinds of events:\n\n"
            '- ["text", piece]: the next piece of the text.\n'
            '- ["call", number, id, name, piece]: the next piece of the arguments of tool call `number`. Only the first event of a '
            "call has the id and the name; later ones have empty strings there.\n"
            '- ["done"]: the end. Ignore everything after it. If the connection breaks, it is missing.\n\n'
            "Join the text and the arguments of each call. If the arguments are empty, use \"{}\". A call whose joined arguments are "
            "not valid JSON must not run.\n\n"
            'Return {"text": the whole text, "calls": [{"id", "name", "arguments"}, ...], "broken": ids of the calls that must not run}. '
            "The arguments stay a string. Sort both lists by call number."
        ),
        "constraints": ["0 ≤ number of events ≤ 10^5", "0 ≤ call number ≤ 10^6", "All pieces together have at most 10^6 characters"],
        "examples": [
            {"input": 'events = [["text", "Let me "], ["call", 0, "c1", "search", "{\\"q\\": "], ["text", "look."], ["call", 0, "", "", "\\"tax\\"}"], ["done"]]',
             "output": '{"text": "Let me look.", "calls": [{"id": "c1", "name": "search", "arguments": "{\\"q\\": \\"tax\\"}"}], "broken": []}'},
            {"input": 'events = [["call", 0, "c1", "now", ""], ["call", 1, "c2", "search", "{\\"q\\": "]]',
             "output": '{"text": "", "calls": [{"id": "c1", "name": "now", "arguments": "{}"}], "broken": ["c2"]}'},
        ],
        "difficulty": 3, "topics": ["strings", "hashing", "simulation"], "levels": ["L3", "L4", "L5"], "roles": ["ml", "backend"],
        "expected_minutes": 25,
        "optimal_complexity": {"time": "O(total length + calls log calls)", "space": "O(total length)"},
        "clarifications": [
            {"q": "Do the call numbers start at 0 without holes?", "a": "Not always. Use them only to match pieces and to sort.", "keywords": ["start at 0", "holes", "numbers", "in order", "index"]},
            {"q": "Can I parse each piece on its own?", "a": "No. A piece can end in the middle of a word or a number.", "keywords": ["each piece", "on its own", "parse", "middle"]},
            {"q": "Do I return the arguments as an object?", "a": "No, as the joined string, exactly as it came.", "keywords": ["object", "string", "parsed", "format"]},
            {"q": "What if there is no done event?", "a": "Then use all events. Calls that are not complete end up in broken.", "keywords": ["no done", "missing", "connection", "cut off"]},
            {"q": "Is a broken call also in calls?", "a": "No, only its id in broken.", "keywords": ["also in calls", "both lists", "broken"]},
        ],
        "hint_ladder": [
            "How do you find the right call when a new piece arrives?",
            "Keep a dict from call number to its id, its name and a list of pieces.",
            "Collect pieces in lists and use \"\".join at the end. json.loads in a try block tells you if the arguments are valid.",
            "Loop over the events: break at done, append text pieces, use calls.setdefault(number, [id, name, []]) and append the piece. Then for number in sorted(calls): join, use {} if empty, test with json.loads, and put it into calls or broken.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "The arguments are valid JSON, but a required field is missing. Where do you catch that?", "escalation": 1, "expectedAnswer": "Check against the tool's schema before running it, and send a clear error back to the model so it can correct the call."},
            {"id": "fu2", "spoken": "Why do we collect pieces in a list and not add them to one string?", "escalation": 1, "expectedAnswer": "Strings do not change in Python; adding copies the old text each time, so many pieces can cost quadratic time."},
            {"id": "fu3", "spoken": "The connection breaks in the middle of the answer. The user has already seen half of it. What do you do?", "escalation": 3, "expectedAnswer": "Keep the text, mark it as not complete, never run half a call, retry or continue from the text, avoid doing an action twice."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Joins mixed pieces by call number.", "5": "Also checks calls before they run and talks about broken connections."},
            "verification": {"3": "Tests two calls with mixed pieces.", "5": "Also tests empty arguments, a missing done event and events after it."},
        },
        "pitfalls": ["Overwriting the id and the name with the later empty strings", "Sorting call numbers as text, so 10 comes before 9", "Running a call with half of its arguments"],
        "signature": {"python": "join_stream", "javascript": "joinStream", "params": ["events"], "compare": "exact"},
        "starter_code": {
            "python": "def join_stream(events: list[list]) -> dict:\n    # Write your solution here\n    pass\n",
            "javascript": "function joinStream(events) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Collect pieces in a dict by call number, join them at the end and test each call with a JSON parser.",
            "complexity": "O(total length + calls log calls) time, O(total length) space",
            "python": """\
import json


def join_stream(events):
    text, found = [], {}
    for event in events:
        if event[0] == "done":
            break
        if event[0] == "text":
            text.append(event[1])
        else:
            _, number, call_id, name, piece = event
            found.setdefault(number, (call_id, name, []))[2].append(piece)
    calls, broken = [], []
    for number in sorted(found):
        call_id, name, pieces = found[number]
        arguments = "".join(pieces) or "{}"
        try:
            json.loads(arguments)
        except ValueError:
            broken.append(call_id)
        else:
            calls.append({"id": call_id, "name": name, "arguments": arguments})
    return {"text": "".join(text), "calls": calls, "broken": broken}
""",
            "javascript": """\
function joinStream(events) {
  const text = [], found = new Map(), calls = [], broken = [];
  for (const event of events) {
    if (event[0] === "done") break;
    if (event[0] === "text") { text.push(event[1]); continue; }
    const [, number, id, name, piece] = event;
    if (!found.has(number)) found.set(number, { id, name, pieces: [] });
    found.get(number).pieces.push(piece);
  }
  for (const number of [...found.keys()].sort((a, b) => a - b)) {
    const { id, name, pieces } = found.get(number);
    const joined = pieces.join("") || "{}";
    try {
      JSON.parse(joined);
      calls.push({ id, name, arguments: joined });
    } catch (e) {
      broken.push(id);
    }
  }
  return { text: text.join(""), calls, broken };
}
""",
        },
        "tests": [
            {"args": [[["text", "Let me "], ["call", 0, "c1", "search", '{"q": '], ["text", "look."], ["call", 0, "", "", '"tax"}'], ["done"]]], "visible": True},
            {"args": [[["call", 0, "c1", "now", ""], ["call", 1, "c2", "search", '{"q": ']]], "visible": True, "category": "edge"},
            {"args": [[]], "category": "edge"},
            {"args": [[["done"], ["text", "late"], ["call", 0, "c1", "x", "{}"]]], "category": "edge"},
            {"args": [[["call", 1, "b", "fetch", '{"u'], ["call", 0, "a", "search", '{"n'], ["call", 1, "", "", 'rl": 2}'], ["call", 0, "", "", '": 1'], ["call", 0, "", "", "}"], ["done"]]], "category": "trap"},
            {"args": [[["call", 10, "ten", "t", "{}"], ["call", 9, "nine", "t", "{}"], ["call", 2, "two", "t", "{"], ["call", 100, "hundred", "t", "}"], ["done"]]], "category": "trap"},
            {"args": [[["text", "a"], ["text", ""], ["text", " b\n"], ["done"], ["text", "c"]]], "category": "trap"},
            {"args": [[["call", 3, "c", "run", '{"code": "if (a) { b'], ["call", 3, "", "", ' }"}'], ["done"]]], "category": "trap"},
            {"args": [[["call", 0, "c", "stop", ""], ["call", 0, "", "", ""], ["call", 0, "", "", ""], ["done"]]], "category": "edge"},
            {"args": [[["call", 0, "a", "x", '{"n": 1}'], ["call", 0, "", "", '{"n": 2}'], ["text", "ok"], ["done"]]], "category": "trap"},
            {"gen": _stream_large, "category": "large", "weight": 2},
        ],
        "extra": {"gist": "a model sends its answer and its tool calls in many small mixed pieces, and you need to put them together again",
                  "jobRoles": ["ai_engineer", "forward_deployed_engineer"]},
    },
    {
        "id": "drop_near_copies",
        "title": "Remove passages that say the same",
        "statement": (
            "A document search often returns almost the same passage several times, for example from two versions of one contract. "
            "The copies waste space in the prompt.\n\n"
            "The words of a passage are its longest runs of letters and digits, in lower case. Each different word counts once. The "
            "overlap of two passages is the number of words that are in both, divided by the number of words that are in at least one "
            "of them.\n\n"
            "Go through the passages in order. Drop a passage if its overlap with any passage that you have kept is at least "
            "`percent` / 100. Also drop a passage that has no words. Return the positions of the kept passages. Positions start at 0."
        ),
        "constraints": ["0 ≤ number of passages ≤ 1000", "0 ≤ words of a passage ≤ 100", "1 ≤ percent ≤ 100, a whole number", "The text has only plain ASCII characters"],
        "examples": [
            {"input": 'passages = ["Pay within 30 days.", "pay within 30 DAYS", "Pay within 60 days."], percent = 80', "output": "[0, 2]  (the last overlap is 3 / 5)"},
            {"input": 'passages = ["Hello", "..."], percent = 50', "output": "[0]"},
        ],
        "difficulty": 3, "topics": ["strings", "hashing", "arrays"], "levels": ["L3", "L4", "L5"], "roles": ["ml", "data"],
        "expected_minutes": 20,
        "optimal_complexity": {"time": "O(n * kept * words)", "space": "O(total words)"},
        "clarifications": [
            {"q": "Do I compare with passages that I have dropped?", "a": "No, only with the ones you have kept.", "keywords": ["dropped", "compare with", "kept", "all before"]},
            {"q": "Does it matter how often a word appears in a passage?", "a": "No. Each different word counts once.", "keywords": ["how often", "twice", "repeated word", "count"]},
            {"q": "Is an overlap of exactly the limit a copy?", "a": "Yes.", "keywords": ["exactly", "equal", "at least", "limit"]},
            {"q": "How do I split a word with a hyphen or an apostrophe?", "a": "Every character that is not a letter or a digit ends the word. So \"don't\" gives \"don\" and \"t\".", "keywords": ["hyphen", "apostrophe", "punctuation", "split"]},
            {"q": "Does the order of the words matter?", "a": "No.", "keywords": ["order of the words", "word order", "sequence"]},
        ],
        "hint_ladder": [
            "In which form should you store a passage, so that two of them are easy to compare?",
            "Turn each passage into a set of lower-case words once, and keep the sets of the kept passages.",
            "Use set(re.findall(r\"[a-z0-9]+\", text.lower())). In Python a & b is the common part of two sets, a | b is both together.",
            "For each passage: skip it if the set is empty; skip it if any kept set has len(a & b) * 100 >= percent * len(a | b); else keep the position and the set.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Pay within 30 days and pay within 60 days share most words. Is it dangerous to drop one of them?", "escalation": 2, "expectedAnswer": "Yes, the number changes the meaning; compare numbers and dates separately, use a high limit, show the newest version."},
            {"id": "fu2", "spoken": "You now have ten million passages. How do you find copies without comparing all pairs?", "escalation": 3, "expectedAnswer": "MinHash with locality-sensitive hashing, or a search in the vector index for the nearest passages, then the exact check."},
            {"id": "fu3", "spoken": "The two copies come from different versions of a contract. Which one do you keep?", "escalation": 2, "expectedAnswer": "The one that is valid now: use date and version from the metadata, and sort before you remove copies."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Word sets and a comparison with the kept passages.", "5": "Also knows how to do it for millions of passages."},
            "verification": {"3": "Tests upper case and punctuation.", "5": "Also tests the exact limit and a passage like a dropped one."},
        },
        "pitfalls": ["Comparing with dropped passages too", "Dividing by the shorter passage and not by all words together", "Dividing by zero for a passage without words"],
        "signature": {"python": "drop_near_copies", "javascript": "dropNearCopies", "params": ["passages", "percent"], "compare": "exact"},
        "starter_code": {
            "python": "def drop_near_copies(passages: list[str], percent: int) -> list[int]:\n    # Write your solution here\n    pass\n",
            "javascript": "function dropNearCopies(passages, percent) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "A set of words per passage; compare each new set with the sets of the kept passages.",
            "complexity": "O(n * kept * words) time, O(total words) space",
            "python": """\
import re


def drop_near_copies(passages, percent):
    kept, positions = [], []
    for i, text in enumerate(passages):
        words = set(re.findall(r"[a-z0-9]+", text.lower()))
        if not words:
            continue
        for other in kept:
            shared = len(words & other)
            if shared * 100 >= percent * (len(words) + len(other) - shared):
                break
        else:
            kept.append(words)
            positions.append(i)
    return positions
""",
            "javascript": """\
function dropNearCopies(passages, percent) {
  const kept = [], positions = [];
  passages.forEach((text, i) => {
    const words = new Set(text.toLowerCase().match(/[a-z0-9]+/g) || []);
    if (!words.size) return;
    const copy = kept.some((other) => {
      let shared = 0;
      for (const word of words) if (other.has(word)) shared += 1;
      return shared * 100 >= percent * (words.size + other.size - shared);
    });
    if (copy) return;
    kept.push(words);
    positions.push(i);
  });
  return positions;
}
""",
        },
        "tests": [
            {"args": [["Pay within 30 days.", "pay within 30 DAYS", "Pay within 60 days."], 80], "visible": True},
            {"args": [["Hello", "..."], 50], "visible": True, "category": "edge"},
            {"args": [[], 80], "category": "edge"},
            {"args": [["", " ", "-- !"], 1], "category": "edge"},
            {"args": [["a b c d", "a b c e", "b c e f"], 60], "category": "trap"},
            {"args": [["a b c", "a b c d e f"], 60], "category": "trap"},
            {"args": [["a b c d", "a b c"], 75], "category": "trap"},
            {"args": [["no no no yes", "no yes yes", "yes"], 100], "category": "trap"},
            {"args": [["x-ray don't", "T don x RAY", "ray"], 100], "category": "trap"},
            {"args": [["one two", "three four", "two one", "four five", "six"], 30]},
            {"args": [["a b", "c d", "a d"], 1], "category": "edge"},
            {"gen": _near_large, "category": "large", "weight": 2},
        ],
        "extra": {"gist": "a document search returns almost the same passage several times, and you need to drop the copies",
                  "jobRoles": ["ai_engineer", "ml_engineer", "data_scientist"]},
    },
    {
        "id": "check_citations",
        "title": "Check the sources of an answer",
        "statement": (
            "Your assistant must give a source for every statement. It writes source numbers in square brackets, such as [2] or "
            "[2, 5], before the full stop of the sentence. Check an answer before the user sees it.\n\n"
            "Split the answer into words at spaces. A sentence ends with a word whose last character is . or ! or ?, or at the end of "
            "the answer. A sentence that ends with ? is a question and needs no source. Every other sentence needs at least one source "
            "number that is in the list `sources`.\n\n"
            'Return {"no_source": numbers of the sentences without a real source (the first sentence is 1), "unknown": cited numbers '
            'that are not in `sources`, "unused": numbers in `sources` that are never cited}. Each list is sorted and has no number twice.'
        ),
        "constraints": ["0 ≤ length of the answer ≤ 300000", "0 ≤ number of sources ≤ 1000", "Source numbers are from 1 to 10^6", "Inside brackets there are only numbers, with a comma or a comma and one space between them"],
        "examples": [
            {"input": 'answer = "Rent rose by 3.5 percent [1]. Wages fell [4]. Why?", sources = [1, 2]', "output": '{"no_source": [2], "unknown": [4], "unused": [2]}'},
            {"input": 'answer = "All good [2, 1].", sources = [1, 2]', "output": '{"no_source": [], "unknown": [], "unused": []}'},
        ],
        "difficulty": 3, "topics": ["strings", "parsing", "hashing"], "levels": ["L3", "L4", "L5"], "roles": ["ml", "backend"],
        "expected_minutes": 25,
        "optimal_complexity": {"time": "O(length of the answer)", "space": "O(length of the answer)"},
        "clarifications": [
            {"q": "What if a sentence has one real and one unknown source?", "a": "Then the sentence is fine, and the unknown number goes to unknown.", "keywords": ["one real", "mixed", "both", "partly"]},
            {"q": "Does the dot in 3.5 end a sentence?", "a": "No. Only the last character of a word can end a sentence.", "keywords": ["3.5", "decimal", "dot in", "point"]},
            {"q": "Do sources in a question count?", "a": "A question needs none, but if it cites numbers, they count as cited.", "keywords": ["in a question", "question cites", "question mark"]},
            {"q": "What if the last sentence has no full stop?", "a": "It is still a sentence and needs a source.", "keywords": ["no full stop", "last sentence", "without a dot", "end of the answer"]},
            {"q": "What do I return for an empty answer?", "a": "No sentence is wrong, nothing is unknown, and all sources are unused.", "keywords": ["empty", "no text", "blank"]},
        ],
        "hint_ladder": [
            "What are the two separate jobs here?",
            "First split the text into sentences. Then collect the cited numbers of each sentence.",
            "Use answer.split() and close a sentence when word[-1] is in \".!?\". For the numbers use re.findall on the brackets and split at the comma.",
            "Build sentences from the words. For each one: cited = numbers in brackets; add them to all_cited; if it does not end with ? and cited & sources is empty, note its number. unknown = all_cited - sources, unused = sources - all_cited, both sorted.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Every sentence now has a real source number. Is the answer correct?", "escalation": 1, "expectedAnswer": "No, the source may not say it; check that the passage supports the sentence with a model judge or a person."},
            {"id": "fu2", "spoken": "What should the product do when a sentence has no source?", "escalation": 2, "expectedAnswer": "Ask the model again with the problem named, remove or mark the sentence, or say that the documents do not answer it."},
            {"id": "fu3", "spoken": "How would you measure the quality of the sources over a week of real answers?", "escalation": 3, "expectedAnswer": "Share of sentences with sources, share that is supported on a checked sample, unused passages, trend and alarm by document type."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Splits sentences by the given rule and compares sets.", "5": "Also says that a source number is not a proof."},
            "verification": {"3": "Tests a number like 3.5 and a question.", "5": "Also tests a last sentence without a full stop and mixed sources."},
        },
        "pitfalls": ["Splitting at every dot, also inside 3.5", "Accepting a sentence that cites only unknown numbers", "Missing the second number in [2, 5]"],
        "signature": {"python": "check_citations", "javascript": "checkCitations", "params": ["answer", "sources"], "compare": "exact"},
        "starter_code": {
            "python": "def check_citations(answer: str, sources: list[int]) -> dict:\n    # Write your solution here\n    pass\n",
            "javascript": "function checkCitations(answer, sources) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Build sentences word by word, read the numbers in brackets with a pattern, then compare sets.",
            "complexity": "O(length of the answer) time and space",
            "python": r"""
import re


def check_citations(answer, sources):
    sentences, words = [], []
    for word in answer.split():
        words.append(word)
        if word[-1] in ".!?":
            sentences.append(" ".join(words))
            words = []
    if words:
        sentences.append(" ".join(words))
    known, cited, no_source = set(sources), set(), []
    for number, sentence in enumerate(sentences, start=1):
        found = {int(n) for group in re.findall(r"\[([0-9, ]+)\]", sentence) for n in group.split(",")}
        cited |= found
        if not sentence.endswith("?") and not found & known:
            no_source.append(number)
    return {"no_source": no_source, "unknown": sorted(cited - known), "unused": sorted(known - cited)}
""".lstrip(),
            "javascript": r"""
function checkCitations(answer, sources) {
  const sentences = [];
  let words = [];
  for (const word of answer.split(/\s+/).filter(Boolean)) {
    words.push(word);
    if (".!?".includes(word[word.length - 1])) { sentences.push(words.join(" ")); words = []; }
  }
  if (words.length) sentences.push(words.join(" "));
  const known = new Set(sources), cited = new Set(), noSource = [];
  sentences.forEach((sentence, i) => {
    const found = [...sentence.matchAll(/\[([0-9, ]+)\]/g)].flatMap((m) => m[1].split(",").map(Number));
    found.forEach((n) => cited.add(n));
    if (!sentence.endsWith("?") && !found.some((n) => known.has(n))) noSource.push(i + 1);
  });
  const only = (a, b) => [...a].filter((n) => !b.has(n)).sort((x, y) => x - y);
  return { no_source: noSource, unknown: only(cited, known), unused: only(known, cited) };
}
""".lstrip(),
        },
        "tests": [
            {"args": ["Rent rose by 3.5 percent [1]. Wages fell [4]. Why?", [1, 2]], "visible": True},
            {"args": ["All good [2, 1].", [1, 2]], "visible": True},
            {"args": ["", [3, 1]], "category": "edge"},
            {"args": ["No source here", []], "category": "edge"},
            {"args": ["Fine [1]. The end has none", [1]], "category": "trap"},
            {"args": ["Mixed [7, 1]. Only wrong [7,8]!", [1, 9]], "category": "trap"},
            {"args": ["Is it true [5]? Yes [2]. Really?", [2, 5, 10, 9]], "category": "trap"},
            {"args": ["One [1]. Two [1]. Three [1]. Four.", [1]]},
            {"args": ["Big [100] and [20] and [3].", [3]], "category": "trap"},
            {"args": ["Version 2.0.1 is out [1].  Update   now! See a.b.c [2].", [1, 2]], "category": "trap"},
            {"args": ["[1]", [1, 1]], "category": "edge"},
            {"gen": _citations_large, "category": "large", "weight": 2},
        ],
        "extra": {"gist": "an assistant must give a source for every statement, and you need to check its answer before the user sees it",
                  "jobRoles": ["ai_engineer", "forward_deployed_engineer"]},
    },
    {
        "id": "route_by_confidence",
        "title": "Send only the hard questions to the large model",
        "statement": (
            "You have a cheap small model and an expensive large one. For each question you know [confidence, small_cost, "
            "large_cost]: how sure the small model is about its answer (0 to 100), and what each model costs.\n\n"
            "The small model answers every question, and you always pay small_cost for that. Every question with a confidence below "
            "`limit` should also go to the large model. But the total cost must not be more than `budget`. So go through these "
            "questions from the lowest confidence to the highest; with equal confidence, the earlier question goes first. Send a "
            "question to the large model if the money left is enough for its large_cost. If not, leave it with the small answer and "
            "look at the next one.\n\n"
            'Return {"large": positions of the questions sent to the large model, in rising order, "cost": the total cost}. Positions start at 0.'
        ),
        "constraints": ["0 ≤ n ≤ 10^5", "0 ≤ confidence, limit ≤ 100", "0 ≤ each cost ≤ 10^6", "The budget always covers all small costs"],
        "examples": [
            {"input": "questions = [[90, 1, 20], [30, 1, 20], [50, 1, 20], [10, 1, 20]], limit = 60, budget = 50", "output": '{"large": [1, 3], "cost": 44}'},
            {"input": "questions = [[80, 2, 10]], limit = 60, budget = 100", "output": '{"large": [], "cost": 2}'},
        ],
        "difficulty": 3, "topics": ["greedy", "sorting", "arrays"], "levels": ["L3", "L4", "L5"], "roles": ["ml", "backend"],
        "expected_minutes": 18,
        "optimal_complexity": {"time": "O(n log n)", "space": "O(n)"},
        "clarifications": [
            {"q": "Do I still pay the small model for a question that goes to the large one?", "a": "Yes. The small model always answers first.", "keywords": ["still pay", "both", "pay twice", "small cost"]},
            {"q": "Does a confidence of exactly the limit go to the large model?", "a": "No, only a confidence below the limit.", "keywords": ["exactly", "equal", "below"]},
            {"q": "If one question is too expensive, do I stop?", "a": "No. Leave it and look at the next one.", "keywords": ["too expensive", "stop", "skip", "not enough"]},
            {"q": "Should I choose the questions so that as many as possible go to the large model?", "a": "No. Follow the order from the lowest confidence.", "keywords": ["as many as possible", "best choice", "optimal", "knapsack"]},
            {"q": "May I spend exactly the budget?", "a": "Yes.", "keywords": ["spend exactly", "whole budget", "full budget"]},
        ],
        "hint_ladder": [
            "Which part of the cost is fixed before you decide anything?",
            "Take all small costs off the budget first. Then decide about the large model in the right order.",
            "sorted() keeps the order of equal items, so sort the positions with key=lambda i: questions[i][0].",
            "left = budget - sum of small costs. For i in the sorted positions with confidence < limit: if large_cost <= left, take it and subtract. Return the sorted positions and budget - left.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "The small model says that it is 95 percent sure but it is often wrong. How do you find out, and what do you do?", "escalation": 2, "expectedAnswer": "Compare confidence with real results per group (calibration), correct the numbers or use another signal such as agreement of two answers."},
            {"id": "fu2", "spoken": "The user waits for both models now. How can you make it faster?", "escalation": 2, "expectedAnswer": "Decide before the small model runs with a light classifier, or start both and cancel one; it costs more."},
            {"id": "fu3", "spoken": "How do you show the finance team that this routing is worth it?", "escalation": 3, "expectedAnswer": "Same test questions with small only, large only and routing; quality against cost; then a live test with a small share of users."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Fixed costs first, then the right order with skipping.", "5": "Also questions whether the confidence can be trusted."},
            "verification": {"3": "Tests a question that is too expensive in the middle.", "5": "Also tests equal confidence and the exact limit and budget."},
        },
        "pitfalls": ["Forgetting to pay the small model for every question", "Stopping at the first question that is too expensive", "Returning positions in order of confidence"],
        "signature": {"python": "route_questions", "javascript": "routeQuestions", "params": ["questions", "limit", "budget"], "compare": "exact"},
        "starter_code": {
            "python": "def route_questions(questions: list[list[int]], limit: int, budget: int) -> dict:\n    # Write your solution here\n    pass\n",
            "javascript": "function routeQuestions(questions, limit, budget) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Pay the small costs, sort the unsure questions by confidence, and take each one that the money left can pay.",
            "complexity": "O(n log n) time, O(n) space",
            "python": """\
def route_questions(questions, limit, budget):
    left = budget - sum(small for _, small, _ in questions)
    unsure = [i for i, (confidence, _, _) in enumerate(questions) if confidence < limit]
    large = []
    for i in sorted(unsure, key=lambda i: questions[i][0]):
        if questions[i][2] <= left:
            left -= questions[i][2]
            large.append(i)
    return {"large": sorted(large), "cost": budget - left}
""",
            "javascript": """\
function routeQuestions(questions, limit, budget) {
  let left = budget;
  const unsure = [], large = [];
  questions.forEach(([confidence, small], i) => {
    left -= small;
    if (confidence < limit) unsure.push(i);
  });
  unsure.sort((a, b) => questions[a][0] - questions[b][0] || a - b);
  for (const i of unsure) {
    if (questions[i][2] <= left) { left -= questions[i][2]; large.push(i); }
  }
  return { large: large.sort((a, b) => a - b), cost: budget - left };
}
""",
        },
        "tests": [
            {"args": [[[90, 1, 20], [30, 1, 20], [50, 1, 20], [10, 1, 20]], 60, 50], "visible": True},
            {"args": [[[80, 2, 10]], 60, 100], "visible": True, "category": "edge"},
            {"args": [[], 50, 10], "category": "edge"},
            {"args": [[[60, 1, 5], [59, 1, 5]], 60, 100], "category": "trap"},
            {"args": [[[10, 1, 50], [20, 1, 5], [30, 1, 5]], 60, 15], "category": "trap"},
            {"args": [[[40, 1, 10], [40, 1, 10], [40, 1, 10]], 60, 23], "category": "trap"},
            {"args": [[[5, 3, 7], [5, 3, 7]], 10, 6], "category": "edge"},
            {"args": [[[5, 3, 7], [6, 3, 7]], 10, 20], "category": "edge"},
            {"args": [[[0, 0, 0], [100, 0, 0]], 100, 0], "category": "edge"},
            {"args": [[[70, 4, 30], [20, 2, 25], [65, 3, 10], [20, 1, 12], [90, 5, 50]], 75, 60]},
            {"gen": _route_large, "category": "large", "weight": 2},
        ],
        "extra": {"gist": "a small model answers every question, and you need to choose which ones also go to the expensive model within a budget",
                  "jobRoles": ["ai_engineer", "ml_engineer", "forward_deployed_engineer"]},
    },
    # ══ hard ═════════════════════════════════════════════════════════════════
    {
        "id": "chunk_with_overlap",
        "title": "Cut a document into chunks with overlap",
        "statement": (
            "Before you store a document for search, you cut it into chunks. A chunk must never end in the middle of a sentence, and "
            "neighbouring chunks share some sentences, so that no idea is lost at the border.\n\n"
            "Split the text into words at spaces and line breaks. A sentence ends with a word whose last character is . or ! or ?, or "
            "at the end of the text.\n\n"
            "Build the chunks from left to right:\n"
            "1. Add the next sentence to the chunk as long as the chunk has at most `max_words` words.\n"
            "2. If the next sentence does not fit, close the chunk. The new chunk starts with the last `overlap` sentences of the "
            "closed chunk, or with all of them if it has fewer.\n"
            "3. If the next sentence still does not fit after these repeated sentences, remove repeated sentences from the front, one "
            "by one, until it fits or none are left. Then add the next sentence in any case.\n\n"
            "So a sentence with more than `max_words` words gets a chunk of its own. Return the chunks as strings, with one space "
            "between words."
        ),
        "constraints": ["0 ≤ number of words ≤ 10^5", "1 ≤ max_words ≤ 10^4", "0 ≤ overlap ≤ 100"],
        "examples": [
            {"input": 'text = "One two. Three four. Five six. Seven.", max_words = 4, overlap = 1',
             "output": '["One two. Three four.", "Three four. Five six.", "Five six. Seven."]'},
            {"input": 'text = "A b c d e. F g.", max_words = 3, overlap = 1', "output": '["A b c d e.", "F g."]'},
        ],
        "difficulty": 4, "topics": ["strings", "simulation", "sliding_window"], "levels": ["L4", "L5", "L6"], "roles": ["ml", "backend"],
        "expected_minutes": 30,
        "optimal_complexity": {"time": "O(number of words)", "space": "O(number of words)"},
        "clarifications": [
            {"q": "What if one sentence is longer than max_words?", "a": "It becomes a chunk of its own, and it is not cut.", "keywords": ["longer than", "too long", "one sentence", "cut a sentence"]},
            {"q": "Does \"Dr.\" end a sentence?", "a": "Yes, by this simple rule. Every word that ends with . or ! or ? closes a sentence.", "keywords": ["dr.", "abbreviation", "e.g.", "short form"]},
            {"q": "Is the overlap counted in words or in sentences?", "a": "In sentences.", "keywords": ["words or sentences", "overlap counted", "unit"]},
            {"q": "Can a chunk have only repeated sentences?", "a": "No. Every chunk has at least one new sentence.", "keywords": ["only repeated", "new sentence", "endless", "infinite"]},
            {"q": "What do I return for an empty text?", "a": "An empty list.", "keywords": ["empty", "no text", "only spaces"]},
        ],
        "hint_ladder": [
            "Can you split the work into two separate steps?",
            "First make a list of sentences. Then build the chunks from whole sentences and count words.",
            "Keep the open chunk as a list of sentences, each as a list of words, and a running word count. current[-overlap:] gives the repeated part, but it is wrong for overlap 0.",
            "For each sentence: if current and total + len(s) > max_words: save the chunk, keep the last overlap sentences, and pop from the front while the sentence does not fit. Then append it. After the loop, save the open chunk.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "How would you choose the size of the chunks for a set of contracts?", "escalation": 2, "expectedAnswer": "Test several sizes on real questions with known passages; follow the structure of the document such as clauses; watch the limit of the embedding model."},
            {"id": "fu2", "spoken": "A chunk says only that it ends after 30 days. The search finds it, but nobody knows what ends. What do you change?", "escalation": 2, "expectedAnswer": "Add title, section and document to each chunk, or a short context line; return the larger parent section."},
            {"id": "fu3", "spoken": "One page of a long document changes. Must you embed the whole document again?", "escalation": 3, "expectedAnswer": "Hash each chunk and embed only new hashes; cut at stable places such as headings so that a change does not move all chunks."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Correct chunks for normal cases with small hints.", "5": "All rules in one clean pass, and a view on chunk size."},
            "verification": {"3": "Tests a sentence that is too long.", "5": "Also tests overlap 0 and an overlap that must shrink."},
        },
        "pitfalls": ["current[-0:] keeps everything when the overlap is 0", "An endless loop when the repeated sentences fill the chunk", "Forgetting the last open chunk"],
        "signature": {"python": "chunk_text", "javascript": "chunkText", "params": ["text", "max_words", "overlap"], "compare": "exact"},
        "starter_code": {
            "python": "def chunk_text(text: str, max_words: int, overlap: int) -> list[str]:\n    # Write your solution here\n    pass\n",
            "javascript": "function chunkText(text, maxWords, overlap) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Split into sentences, fill an open chunk, and start the next one with the repeated sentences that still leave room.",
            "complexity": "O(number of words) time and space for a small overlap",
            "python": """\
def chunk_text(text, max_words, overlap):
    sentences, words = [], []
    for word in text.split():
        words.append(word)
        if word[-1] in ".!?":
            sentences.append(words)
            words = []
    if words:
        sentences.append(words)

    chunks, current, total = [], [], 0
    for sentence in sentences:
        if current and total + len(sentence) > max_words:
            chunks.append(current)
            current = current[max(0, len(current) - overlap):]
            total = sum(len(s) for s in current)
            while current and total + len(sentence) > max_words:
                total -= len(current[0])
                current = current[1:]
        current.append(sentence)
        total += len(sentence)
    if current:
        chunks.append(current)
    return [" ".join(word for s in chunk for word in s) for chunk in chunks]
""",
            "javascript": r"""
function chunkText(text, maxWords, overlap) {
  const sentences = [];
  let words = [];
  for (const word of text.split(/\s+/).filter(Boolean)) {
    words.push(word);
    if (".!?".includes(word[word.length - 1])) { sentences.push(words); words = []; }
  }
  if (words.length) sentences.push(words);

  const chunks = [];
  let current = [], total = 0;
  for (const sentence of sentences) {
    if (current.length && total + sentence.length > maxWords) {
      chunks.push(current);
      current = current.slice(Math.max(0, current.length - overlap));
      total = current.reduce((sum, s) => sum + s.length, 0);
      while (current.length && total + sentence.length > maxWords) total -= current.shift().length;
    }
    current.push(sentence);
    total += sentence.length;
  }
  if (current.length) chunks.push(current);
  return chunks.map((chunk) => chunk.flat().join(" "));
}
""".lstrip(),
        },
        "tests": [
            {"args": ["One two. Three four. Five six. Seven.", 4, 1], "visible": True},
            {"args": ["A b c d e. F g.", 3, 1], "visible": True, "category": "edge"},
            {"args": ["", 5, 1], "category": "edge"},
            {"args": [" \n ", 5, 0], "category": "edge"},
            {"args": ["A b. C d. E f. G h.", 4, 0], "category": "trap"},
            {"args": ["A. B. C. D. E. F.", 3, 5], "category": "trap"},
            {"args": ["A b. C. D. E f g. H.", 4, 2], "category": "trap"},
            {"args": ["Hi there! Is it 3.5 or 4? It is  4\nI think", 5, 1], "category": "trap"},
            {"args": ["A b c d e f. A b c d e f. X.", 3, 2], "category": "trap"},
            {"args": ["One two three four", 10, 3], "category": "edge"},
            {"args": ["A b c. D e f. G.", 6, 1], "category": "edge"},
            {"args": ["A. B b. C c c. D. E e. F f f f. G. H h.", 5, 2]},
            {"gen": _chunk_large, "category": "large", "weight": 2},
        ],
        "extra": {"gist": "you need to cut a long document into chunks that end with a sentence and share some sentences with the next chunk",
                  "jobRoles": ["ai_engineer", "ml_engineer", "forward_deployed_engineer"]},
    },
    {
        "id": "read_model_json",
        "title": "Read JSON from a model reply",
        "statement": (
            "You ask a model for a JSON object, but the reply often has text around it, a code fence, or a comma too many. Write a "
            "safe reader. It must never crash and never run the reply as code.\n\n"
            "1. Take the first { in the reply and find the } that closes it. Braces inside strings do not count. A string starts and "
            "ends with \", and a \\ inside a string means that the next character belongs to the string.\n"
            "2. In this part, remove every comma outside strings that has only spaces or line breaks between it and a } or ].\n"
            "3. Parse the result as JSON. If the { is never closed or the part is not valid JSON, go back to step 1 with the next { "
            "in the reply, the first one after the { that you just tried.\n\n"
            'Return {"ok": true, "data": the object} for the first part that works, or {"ok": false, "data": {}} if none does.'
        ),
        "constraints": ["0 ≤ length of the reply ≤ 300000", "At most 100 of the { that you try do not work", "Numbers in the JSON are whole numbers below 10^9 or simple decimals"],
        "examples": [
            {"input": 'reply = "Sure! {\\"name\\": \\"Ana\\", \\"tags\\": [1, 2,],} Hope it helps."', "output": '{"ok": true, "data": {"name": "Ana", "tags": [1, 2]}}'},
            {"input": 'reply = "Sorry, I cannot do that."', "output": '{"ok": false, "data": {}}'},
        ],
        "difficulty": 4, "topics": ["strings", "parsing", "stack"], "levels": ["L4", "L5", "L6"], "roles": ["ml", "backend"],
        "expected_minutes": 30,
        "optimal_complexity": {"time": "O(n) for each { that is tried", "space": "O(n)"},
        "clarifications": [
            {"q": "May I use a JSON parser?", "a": "Yes, the normal one of the language. Do not use eval.", "keywords": ["json parser", "json.loads", "library", "eval"]},
            {"q": "Must I repair other mistakes, such as single quotes?", "a": "No, only the extra commas. Other mistakes make that part invalid.", "keywords": ["single quotes", "other mistakes", "repair", "comments", "missing"]},
            {"q": "What if there are several good objects?", "a": "Return the first one that works.", "keywords": ["several", "two objects", "more than one"]},
            {"q": "Can the reply have braces in normal text?", "a": "Yes, for example \"use {name}\". That part does not parse, so you go on with the next {.", "keywords": ["normal text", "braces in", "placeholder", "{name}"]},
            {"q": "What about two commas before a }?", "a": "Only the last one has nothing but spaces before the }. So one comma is left, and the part is not valid.", "keywords": ["two commas", "double comma", ",,"]},
        ],
        "hint_ladder": [
            "Why is it not enough to take everything from the first { to the last }?",
            "Read character by character from the { and remember two things: how deep you are, and whether you are inside a string.",
            "Collect the characters in a list on the way. When you reach a } or ] outside a string, look back over the spaces: if there is a comma, remove it.",
            "For each start from reply.find(\"{\", start + 1): scan with depth and in_string, skip the character after a \\, remove commas before } or ], stop at depth 0, and try json.loads in try/except ValueError. Return the first success.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "How could you avoid this repair work at all?", "escalation": 1, "expectedAnswer": "Structured output or tool calls with a schema, so that the provider returns valid JSON; still check the values."},
            {"id": "fu2", "spoken": "The JSON is valid now, but the age is minus five. Where do you catch that?", "escalation": 2, "expectedAnswer": "Validation against a schema with ranges after parsing; ask the model again with the error text, with a limit on tries."},
            {"id": "fu3", "spoken": "One reply in two hundred still cannot be read. What does your product do, and what do you log?", "escalation": 3, "expectedAnswer": "Retry once, then a safe fallback or a person; log reply, prompt version and model without personal data; alarm on the rate."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Matches braces and respects strings.", "5": "All steps unaided, and knows structured output as the better way."},
            "verification": {"3": "Tests text around the object and an extra comma.", "5": "Also tests braces, commas and escaped quotes inside strings."},
        },
        "pitfalls": ["Taking everything up to the last }", "Removing commas inside strings", "Ending a string at an escaped quote"],
        "signature": {"python": "read_reply", "javascript": "readReply", "params": ["reply"], "compare": "exact"},
        "starter_code": {
            "python": "def read_reply(reply: str) -> dict:\n    # Write your solution here\n    pass\n",
            "javascript": "function readReply(reply) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Scan from each { with a depth and a string flag, drop commas before a closing bracket, then use the JSON parser.",
            "complexity": "O(n) time for each { that is tried, O(n) space",
            "python": r"""
import json


def read_reply(reply):
    start = reply.find("{")
    while start >= 0:
        part = _closed_part(reply, start)
        if part is not None:
            try:
                return {"ok": True, "data": json.loads(part)}
            except ValueError:
                pass
        start = reply.find("{", start + 1)
    return {"ok": False, "data": {}}


def _closed_part(reply, start):
    out, depth, in_string, i = [], 0, False, start
    comma = -1  # place in out of a comma that has only spaces after it
    while i < len(reply):
        c = reply[i]
        if in_string:
            if c == "\\":
                out.append(reply[i:i + 2])
                i += 2
                continue
            in_string = c != '"'
        elif c == ",":
            comma = len(out)
        elif c not in " \t\r\n":
            if c in "}]" and comma >= 0:
                out[comma] = ""
            comma = -1
            in_string = c == '"'
            depth += (c == "{") - (c == "}")
        out.append(c)
        if depth == 0:
            return "".join(out)
        i += 1
    return None
""".lstrip(),
            "javascript": r"""
function readReply(reply) {
  for (let start = reply.indexOf("{"); start >= 0; start = reply.indexOf("{", start + 1)) {
    const part = closedPart(reply, start);
    if (part === null) continue;
    try {
      return { ok: true, data: JSON.parse(part) };
    } catch (e) {
      // not JSON: try the next brace
    }
  }
  return { ok: false, data: {} };
}

function closedPart(reply, start) {
  const out = [];
  let depth = 0, inString = false, comma = -1;
  for (let i = start; i < reply.length; i++) {
    const c = reply[i];
    if (inString) {
      if (c === "\\") { out.push(reply.slice(i, i + 2)); i++; continue; }
      if (c === '"') inString = false;
    } else if (c === ",") {
      comma = out.length;
    } else if (!" \t\r\n".includes(c)) {
      if ((c === "}" || c === "]") && comma >= 0) out[comma] = "";
      comma = -1;
      if (c === '"') inString = true;
      if (c === "{") depth++;
      if (c === "}") depth--;
    }
    out.push(c);
    if (depth === 0) return out.join("");
  }
  return null;
}
""".lstrip(),
        },
        "tests": [
            {"args": ['Sure! {"name": "Ana", "tags": [1, 2,],} Hope it helps.'], "visible": True},
            {"args": ["Sorry, I cannot do that."], "visible": True, "category": "edge"},
            {"args": [""], "category": "edge"},
            {"args": ["{}"], "category": "edge"},
            {"args": ['```json\n{"a": {"b": [true, null,\n ]\t, },\n}\n```\nUse } with care.'], "category": "trap"},
            {"args": ['{"text": "a, } b ,] {", "n": 1}'], "category": "trap"},
            {"args": ['Fill {name} and {"x": 1.5} or {"x": 2}'], "category": "trap"},
            {"args": [r'{"say": "she said \"hi, }\" and \\", "ok": true,} }'], "category": "trap"},
            {"args": ['{"a": 1,, }'], "category": "edge"},
            {"args": ['{ {"inner": [1]} '], "category": "trap"},
            {"args": ["{'a': 1} {\"b\": {}}"], "category": "trap"},
            {"args": ['{"a": "never closed }'], "category": "edge"},
            {"args": ['{"open": [1, 2 {"small": 3,}'], "category": "trap"},
            {"gen": _reply_large, "category": "large", "weight": 2},
        ],
        "extra": {"gist": "a model returns JSON with text around it and small mistakes, and you need to read the object safely",
                  "jobRoles": ["ai_engineer", "forward_deployed_engineer"]},
    },
    {
        "id": "provider_quota",
        "title": "Stay under the limits of a model provider",
        "statement": (
            "Your model provider has two limits. In any 60 seconds you may start at most `max_calls` calls, and these calls may have "
            "at most `max_tokens` tokens together. If you break a limit, all your calls are blocked, so you wait before a call when "
            "you have to.\n\n"
            "You get the calls in order of arrival, each as [arrival second, tokens]. Start each call as early as possible, but never "
            "before it arrives and never before an earlier call has started. Several calls may start in the same second. A call that "
            "started at second s counts for the seconds s to s + 59, and no longer at s + 60.\n\n"
            "A call with more than `max_tokens` tokens can never start: its result is -1, and it does not hold up the others. Return "
            "the start second of each call."
        ),
        "constraints": ["0 ≤ n ≤ 10^5", "0 ≤ arrival ≤ 10^9, in rising order, equal seconds are possible", "0 ≤ tokens ≤ 10^6", "1 ≤ max_calls ≤ 10^5", "1 ≤ max_tokens ≤ 10^9"],
        "examples": [
            {"input": "calls = [[0, 10], [1, 10], [2, 10]], max_calls = 2, max_tokens = 100", "output": "[0, 1, 60]"},
            {"input": "calls = [[0, 60], [5, 50], [6, 200], [7, 10]], max_calls = 9, max_tokens = 100", "output": "[0, 60, -1, 60]"},
        ],
        "difficulty": 4, "topics": ["queue", "simulation", "sliding_window", "rate_limiting"], "levels": ["L4", "L5", "L6"], "roles": ["backend", "ml"],
        "expected_minutes": 30,
        "optimal_complexity": {"time": "O(n)", "space": "O(calls in one minute)"},
        "clarifications": [
            {"q": "May a small call overtake a large one that waits?", "a": "No. Calls start in the order in which they arrive.", "keywords": ["overtake", "order", "small call", "skip ahead"]},
            {"q": "When does a call stop counting?", "a": "A call that started at second s no longer counts at second s + 60.", "keywords": ["stop counting", "expire", "60 seconds", "window end", "exactly 60"]},
            {"q": "Does the minute start at a full minute of the clock?", "a": "No. The limit holds for any 60 seconds in a row.", "keywords": ["full minute", "clock", "fixed window", "any 60"]},
            {"q": "Does a call with result -1 count for the limits?", "a": "No. It is never sent.", "keywords": ["-1", "too large", "rejected"]},
            {"q": "Does it matter how long a call runs?", "a": "No. Only the start counts.", "keywords": ["how long", "duration", "running", "finish"]},
        ],
        "hint_ladder": [
            "Which earlier calls can still have an effect on the call that you look at now?",
            "Only the calls of the last 60 seconds. Keep them in a queue, together with their number of tokens and the total.",
            "Use collections.deque. If a limit is reached, the next possible second is the start of the oldest call in the queue plus 60. No need to try each second.",
            "now = max(now, arrival). Remove calls with start <= now - 60. While len(queue) == max_calls or total + tokens > max_tokens: now = queue[0][0] + 60 and remove the calls that have expired. Then append (now, tokens).",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "You do not know how long the answer will be before the call. How do you count its tokens?", "escalation": 2, "expectedAnswer": "Reserve the maximum output, correct it after the answer, watch the limits in the response headers."},
            {"id": "fu2", "spoken": "Ten servers share the same quota. What changes?", "escalation": 3, "expectedAnswer": "One shared counter with atomic updates such as Redis, or a fixed part for each server, or one queue that sends all calls."},
            {"id": "fu3", "spoken": "A large nightly job fills the queue, and users wait for a minute. What would you do?", "escalation": 2, "expectedAnswer": "Two queues with priority for users, a reserved share, run the job through a batch service or at night only."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "A queue with both limits, small hints.", "5": "Unaided, jumps in time, and explains several servers."},
            "verification": {"3": "Tests each limit alone.", "5": "Also tests the edge at exactly 60 seconds and a call that is too large."},
        },
        "pitfalls": ["Counting per clock minute and not for any 60 seconds", "Trying each second, which is too slow", "Letting a later call start before an earlier one"],
        "signature": {"python": "start_times", "javascript": "startTimes", "params": ["calls", "max_calls", "max_tokens"], "compare": "exact"},
        "starter_code": {
            "python": "def start_times(calls: list[list[int]], max_calls: int, max_tokens: int) -> list[int]:\n    # Write your solution here\n    pass\n",
            "javascript": "function startTimes(calls, maxCalls, maxTokens) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "A queue of the calls of the last 60 seconds with a running token total; when a limit is reached, jump to the moment the oldest call expires.",
            "complexity": "O(n) time, O(calls in one minute) space",
            "python": """\
from collections import deque


def start_times(calls, max_calls, max_tokens):
    recent, used, now, out = deque(), 0, 0, []
    for arrival, tokens in calls:
        if tokens > max_tokens:
            out.append(-1)
            continue
        now = max(now, arrival)
        while recent and (recent[0][0] <= now - 60 or len(recent) == max_calls or used + tokens > max_tokens):
            start, old = recent.popleft()
            now = max(now, start + 60)
            used -= old
        recent.append((now, tokens))
        used += tokens
        out.append(now)
    return out
""",
            "javascript": """\
function startTimes(calls, maxCalls, maxTokens) {
  const recent = [], out = [];
  let head = 0, used = 0, now = 0;
  for (const [arrival, tokens] of calls) {
    if (tokens > maxTokens) { out.push(-1); continue; }
    now = Math.max(now, arrival);
    while (head < recent.length &&
           (recent[head][0] <= now - 60 || recent.length - head === maxCalls || used + tokens > maxTokens)) {
      const [start, old] = recent[head++];
      now = Math.max(now, start + 60);
      used -= old;
    }
    recent.push([now, tokens]);
    used += tokens;
    out.push(now);
  }
  return out;
}
""",
        },
        "tests": [
            {"args": [[[0, 10], [1, 10], [2, 10]], 2, 100], "visible": True},
            {"args": [[[0, 60], [5, 50], [6, 200], [7, 10]], 9, 100], "visible": True},
            {"args": [[], 1, 1], "category": "edge"},
            {"args": [[[5, 0], [5, 0], [5, 0], [5, 0]], 1, 1], "category": "edge"},
            {"args": [[[0, 1], [60, 1], [119, 1], [120, 1]], 1, 10], "category": "trap"},
            {"args": [[[50, 5], [55, 5], [61, 5], [70, 5]], 2, 100], "category": "trap"},
            {"args": [[[0, 100], [10, 100], [11, 1], [12, 1]], 10, 100], "category": "trap"},
            {"args": [[[0, 30], [10, 30], [20, 30], [30, 80]], 10, 100], "category": "trap"},
            {"args": [[[3, 11], [4, 10], [4, 11]], 5, 10], "category": "edge"},
            {"args": [[[1000000000, 1], [1000000000, 1], [1000000000, 1]], 2, 5], "category": "edge"},
            {"args": [[[0, 40], [0, 40], [30, 10], [59, 30], [60, 40], [61, 90], [200, 100]], 3, 100]},
            {"gen": _quota_large, "category": "large", "weight": 2},
        ],
        "extra": {"gist": "a model provider limits the calls and the tokens in any minute, and you need to say when each call can start",
                  "jobRoles": ["ai_engineer", "forward_deployed_engineer", "ml_engineer"]},
    },
    {
        "id": "schedule_agent_tools",
        "title": "Run the tools of an agent in the right order",
        "statement": (
            "An agent has made a plan with several tools. Each tool is [name, seconds, needs], where `needs` lists the tools that must "
            "finish before it can start. At most `workers` tools can run at the same time.\n\n"
            "A tool is ready when all tools in its `needs` have finished. Time starts at 0. Whenever a worker is free and tools are "
            "ready, start the ready tool whose name comes first in alphabetical order. If several tools finish in the same second, "
            "count all of them as finished before you start the next ones.\n\n"
            'Return {"order": the names in the order in which they start, "time": the second at which the last tool finishes}. '
            "If the plan can never be finished, because tools wait for each other or need a tool that is not in the plan, start "
            'nothing and return {"order": [], "time": -1}.'
        ),
        "constraints": ["0 ≤ number of tools ≤ 5000", "1 ≤ workers ≤ 100", "1 ≤ seconds ≤ 10^6", "All names are different and use only lowercase letters, digits and -", "A name appears at most once in one `needs` list"],
        "examples": [
            {"input": 'tools = [["write", 5, ["search", "crm"]], ["search", 3, []], ["crm", 1, []], ["mail", 2, ["write"]]], workers = 2',
             "output": '{"order": ["crm", "search", "write", "mail"], "time": 10}'},
            {"input": 'tools = [["a", 1, ["b"]], ["b", 1, ["a"]], ["c", 1, []]], workers = 2', "output": '{"order": [], "time": -1}'},
        ],
        "difficulty": 4, "topics": ["graphs", "topological_sort", "heap", "simulation"], "levels": ["L4", "L5", "L6"], "roles": ["ml", "backend"],
        "expected_minutes": 35,
        "optimal_complexity": {"time": "O((n + needs) log n)", "space": "O(n + needs)"},
        "clarifications": [
            {"q": "What if the plan has no tools?", "a": "Then the order is empty and the time is 0.", "keywords": ["no tools", "empty", "empty plan"]},
            {"q": "Two tools start in the same second. Which one comes first in the order?", "a": "The one that comes first in alphabetical order, because you start them one by one.", "keywords": ["same second", "same time", "which first", "tie"]},
            {"q": "Should I wait for a better tool when a worker is free?", "a": "No. Start a ready tool at once.", "keywords": ["wait", "better", "optimal", "shortest"]},
            {"q": "If only a part of the plan is stuck, do I run the rest?", "a": "No. Return the empty order and -1.", "keywords": ["part", "rest", "stuck", "cycle", "partly"]},
            {"q": "Can a running tool be stopped?", "a": "No. It runs until it is finished.", "keywords": ["stopped", "interrupt", "pause", "cancel"]},
        ],
        "hint_ladder": [
            "What can change the state of the plan? Do you have to look at every second?",
            "Only a tool that finishes changes something. Jump from one finish to the next.",
            "Use two heaps from heapq: ready names, and running tools as (end, name). Count the open needs of each tool.",
            "Loop: while a worker is free and ready is not empty, start the smallest name. If nothing runs, stop. Else pop the smallest end, and all others with the same end, and lower the counts of the tools that need them. At the end, if not all tools were started, return -1.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "One tool fails in the middle of the plan. What should the agent do with the others?", "escalation": 2, "expectedAnswer": "Stop only the tools that depend on it, let independent ones finish, retry if safe, tell the model the error so it can plan again."},
            {"id": "fu2", "spoken": "The model wrote the plan itself. What do you check before you run it?", "escalation": 2, "expectedAnswer": "Known tool names, no cycle, arguments against the schema, rights of the user, limits on number and cost, approval for actions that change data."},
            {"id": "fu3", "spoken": "Would another starting order finish earlier, and how would you find it?", "escalation": 3, "expectedAnswer": "Often yes: start the tool with the longest remaining path first; the exact best order is a hard problem, so use a rule of thumb."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Counts open needs and jumps between finishes, with a small hint.", "5": "Unaided with two heaps, and checks the plan before it runs."},
            "verification": {"3": "Tests a cycle.", "5": "Also tests an unknown tool, equal finish times and one worker."},
        },
        "pitfalls": ["Starting a new tool before all tools of the same second have finished", "Running a part of a plan that can never finish", "Walking second by second through long tools"],
        "signature": {"python": "schedule_tools", "javascript": "scheduleTools", "params": ["tools", "workers"], "compare": "exact"},
        "starter_code": {
            "python": "def schedule_tools(tools: list[list], workers: int) -> dict:\n    # Write your solution here\n    pass\n",
            "javascript": "function scheduleTools(tools, workers) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Simulate from finish to finish with a heap of ready names, a heap of running tools and a count of open needs.",
            "complexity": "O((n + needs) log n) time, O(n + needs) space",
            "python": """\
import heapq


def schedule_tools(tools, workers):
    seconds = {name: time for name, time, _ in tools}
    waiting = {name: len(needs) for name, _, needs in tools}
    followers = {name: [] for name in seconds}
    for name, _, needs in tools:
        for need in needs:
            if need in followers:
                followers[need].append(name)
    ready = sorted(name for name, count in waiting.items() if count == 0)
    running, order, now = [], [], 0
    while ready or running:
        while ready and len(running) < workers:
            name = heapq.heappop(ready)
            order.append(name)
            heapq.heappush(running, (now + seconds[name], name))
        now = running[0][0]
        while running and running[0][0] == now:
            for follower in followers[heapq.heappop(running)[1]]:
                waiting[follower] -= 1
                if waiting[follower] == 0:
                    heapq.heappush(ready, follower)
    if len(order) < len(tools):
        return {"order": [], "time": -1}
    return {"order": order, "time": now}
""",
            "javascript": """\
function scheduleTools(tools, workers) {
  const info = new Map(tools.map(([name, seconds, needs]) => [name, { seconds, open: needs.length, followers: [] }]));
  for (const [name, , needs] of tools) for (const need of needs) if (info.has(need)) info.get(need).followers.push(name);
  // ready is sorted from last to first name, so pop() gives the first one.
  const ready = tools.filter(([, , needs]) => !needs.length).map(([name]) => name).sort().reverse();
  const addReady = (name) => {
    let lo = 0, hi = ready.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (ready[mid] > name) lo = mid + 1;
      else hi = mid;
    }
    ready.splice(lo, 0, name);
  };
  const order = [];
  let running = [], now = 0;
  while (ready.length || running.length) {
    while (ready.length && running.length < workers) {
      const name = ready.pop();
      order.push(name);
      running.push([now + info.get(name).seconds, name]);
    }
    now = Math.min(...running.map(([end]) => end));
    const done = running.filter(([end]) => end === now);
    running = running.filter(([end]) => end !== now);
    for (const [, name] of done) {
      for (const follower of info.get(name).followers) {
        info.get(follower).open -= 1;
        if (info.get(follower).open === 0) addReady(follower);
      }
    }
  }
  return order.length < tools.length ? { order: [], time: -1 } : { order, time: now };
}
""",
        },
        "tests": [
            {"args": [[["write", 5, ["search", "crm"]], ["search", 3, []], ["crm", 1, []], ["mail", 2, ["write"]]], 2], "visible": True},
            {"args": [[["a", 1, ["b"]], ["b", 1, ["a"]], ["c", 1, []]], 2], "visible": True, "category": "edge"},
            {"args": [[], 3], "category": "edge"},
            {"args": [[["a", 4, ["missing"]], ["b", 1, []]], 1], "category": "trap"},
            {"args": [[["a", 2, ["a"]]], 1], "category": "edge"},
            {"args": [[["d", 2, []], ["c", 2, []], ["b", 2, []], ["a", 2, []]], 1], "category": "edge"},
            {"args": [[["x", 3, []], ["y", 3, []], ["a", 1, ["y"]], ["b", 1, ["x"]], ["z", 9, []]], 2], "category": "trap"},
            {"args": [[["a", 10, []], ["b", 1, []], ["c", 1, ["b"]], ["d", 1, ["c"]], ["e", 1, ["d"]]], 2], "category": "trap"},
            {"args": [[["load", 5, []], ["split", 1, ["load"]], ["embed-1", 4, ["split"]], ["embed-2", 2, ["split"]], ["embed-3", 2, ["split"]], ["save", 1, ["embed-1", "embed-2", "embed-3"]]], 2]},
            {"args": [[["t10", 1, []], ["t9", 1, []], ["t1", 1000000, []]], 100], "category": "trap"},
            {"args": [[["m", 2, []], ["n", 4, []], ["a", 5, ["m"]], ["k", 1, ["n"]], ["b", 1, ["m"]]], 2], "category": "trap"},
            {"gen": _tools_large, "category": "large", "weight": 2},
        ],
        "extra": {"gist": "an agent has planned several tools that need each other, and you need to say in which order they run and when all are done",
                  "jobRoles": ["ai_engineer", "ml_engineer", "forward_deployed_engineer"]},
    },
]
