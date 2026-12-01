"""Seed coding problems.

Each entry is complete enough to run an interview without any LLM: the
clarification table answers questions, the hint ladder is spoken verbatim,
follow-ups come from the list, and tests are graded by the sandbox.

Tests give `args` only; `expected` is computed at seed time by running
`reference_solution["python"]` (trusted code), so the bank can never ship a
wrong expected value. `large` cases are generated deterministically and run in
their own sandbox call so a slow solution fails them without starving the rest.
"""
from __future__ import annotations

import random
from typing import Any


def _rng(seed: int) -> random.Random:
    return random.Random(seed)


def _pair_sum_large() -> list[Any]:
    r = _rng(7)
    nums = r.sample(range(-10**9, 10**9), 60000)
    i, j = 12345, 54321
    return [nums, nums[i] + nums[j]]


def _intervals_large() -> list[Any]:
    r = _rng(11)
    out = []
    for _ in range(40000):
        a = r.randint(0, 10**6)
        out.append([a, a + r.randint(0, 40)])
    return [out]


def _substring_large() -> list[Any]:
    r = _rng(13)
    alphabet = "abcdefghijklmnopqrstuvwxyz0123456789"
    return ["".join(r.choice(alphabet) for _ in range(100000))]


def _topk_large() -> list[Any]:
    r = _rng(17)
    nums = []
    for value in range(2000):
        nums += [value] * (value % 97 + 1)
    nums += [5000] * 500 + [6000] * 400 + [7000] * 300
    r.shuffle(nums)
    return [nums, 3]


def _islands_large() -> list[Any]:
    r = _rng(19)
    return [[["1" if r.random() < 0.45 else "0" for _ in range(300)] for _ in range(300)]]


def _lru_large() -> list[Any]:
    r = _rng(23)
    ops = []
    for _ in range(60000):
        if r.random() < 0.5:
            ops.append(["put", r.randint(0, 3000), r.randint(0, 10**6)])
        else:
            ops.append(["get", r.randint(0, 3000)])
    return [1000, ops]


def _courses_large() -> list[Any]:
    n = 50000
    prereqs = [[i + 1, i] for i in range(n - 1)]
    return [n, prereqs]


def _rooms_large() -> list[Any]:
    r = _rng(29)
    out = []
    for _ in range(50000):
        a = r.randint(0, 10**7)
        out.append([a, a + r.randint(1, 5000)])
    return [out]


def _window_max_large() -> list[Any]:
    r = _rng(31)
    return [[r.randint(-10**4, 10**4) for _ in range(100000)], 500]


def _ladder_large() -> list[Any]:
    letters = "abcdefghij"
    words = ["".join(t) for t in (a + b + c + d for a in letters for b in letters for c in letters for d in letters)]
    return ["aaaa", "jjjj", words]


CODING_PROBLEMS: list[dict[str, Any]] = [
    # ── 1 ──────────────────────────────────────────────────────────────────
    {
        "id": "valid_brackets",
        "title": "Balanced brackets",
        "statement": (
            "Given a string containing only the characters ( ) [ ] { }, return true if every opening bracket "
            "is closed by the same type of bracket in the correct order, and false otherwise."
        ),
        "constraints": ["0 ≤ length ≤ 10^5", "Only the six bracket characters appear"],
        "examples": [
            {"input": '"([]{})"', "output": "true"},
            {"input": '"([)]"', "output": "false"},
        ],
        "difficulty": 1,
        "topics": ["stack", "strings"],
        "levels": ["L3", "L4"],
        "expected_minutes": 10,
        "optimal_complexity": {"time": "O(n)", "space": "O(n)"},
        "clarifications": [
            {"q": "Is an empty string balanced?", "a": "Yes, an empty string counts as balanced.", "keywords": ["empty", "blank", "zero length"]},
            {"q": "Can other characters appear?", "a": "No, only the six bracket characters appear.", "keywords": ["other characters", "letters", "spaces", "only brackets"]},
            {"q": "How long can the string be?", "a": "Up to 100,000 characters.", "keywords": ["how long", "length", "size", "large"]},
            {"q": "Do brackets of different types have to nest properly?", "a": "Yes. \"([)]\" is not balanced even though the counts match.", "keywords": ["nest", "interleave", "different types", "order"]},
            {"q": "Should I return a boolean?", "a": "Yes, return true or false.", "keywords": ["return", "boolean", "output"]},
        ],
        "hint_ladder": [
            "When you meet a closing bracket, which opening bracket does it have to match?",
            "Think about keeping track of the openings you haven't closed yet, most recent first.",
            "A stack works well: push openings, and on a closing bracket pop and check it matches.",
            "Push each opening bracket; on a closing one, return false if the stack is empty or the top doesn't match, otherwise pop. At the end the stack must be empty.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "How would you report the position of the first unmatched bracket instead of just true or false?", "escalation": 1, "expectedAnswer": "Track indices on the stack; first mismatch or leftover top index."},
            {"id": "fu2", "spoken": "If the string were too large to fit in memory and streamed in, what would change?", "escalation": 2, "expectedAnswer": "Stack size is the risk; with one bracket type a counter suffices; otherwise stack bounded by depth."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Arrives at the stack approach with at most a nudge.", "5": "Stack unaided and handles the position follow-up."},
            "verification": {"3": "Tests empty string or an interleaved case unprompted.", "5": "Tests empty, single closing, interleaved and leftover openings."},
        },
        "pitfalls": ["Only counting brackets (fails interleaving)", "Not checking an empty stack before popping", "Forgetting leftover openings at the end"],
        "signature": {"python": "is_balanced", "javascript": "isBalanced", "params": ["s"], "compare": "exact"},
        "starter_code": {
            "python": "def is_balanced(s: str) -> bool:\n    # Write your solution here\n    pass\n",
            "javascript": "function isBalanced(s) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Stack of open brackets; match on close; stack empty at end.",
            "complexity": "O(n) time, O(n) space",
            "python": (
                "def is_balanced(s):\n"
                "    pairs = {')': '(', ']': '[', '}': '{'}\n"
                "    stack = []\n"
                "    for ch in s:\n"
                "        if ch in '([{':\n"
                "            stack.append(ch)\n"
                "        elif not stack or stack.pop() != pairs[ch]:\n"
                "            return False\n"
                "    return not stack\n"
            ),
        },
        "tests": [
            {"args": ["([]{})"], "visible": True},
            {"args": ["([)]"], "visible": True},
            {"args": [""], "visible": True, "category": "edge"},
            {"args": ["("], "category": "edge"},
            {"args": [")"], "category": "edge"},
            {"args": ["(((("], "category": "edge"},
            {"args": ["{[()()]}"]},
            {"args": ["{[(])}"], "category": "trap"},
            {"args": ["()[]{}"]},
            {"args": ["]["], "category": "trap"},
            # Counting brackets per type passes all of the above except two;
            # these fail it too (order and type matter, not just counts).
            {"args": [")("], "category": "trap"},
            {"args": ["{[}]"], "category": "trap"},
            {"args": ["[]]["], "category": "trap"},
            {"args": ["(]"], "category": "trap"},
            {"args": ["(" * 50000 + ")" * 50000], "category": "large"},
        ],
    },
    # ── 2 ──────────────────────────────────────────────────────────────────
    {
        "id": "pair_sum",
        "title": "Pair with target sum",
        "statement": (
            "Given an array of integers nums and an integer target, return the indices of the two numbers "
            "that add up to target, as a list of two indices. Exactly one valid pair exists."
        ),
        "constraints": ["2 ≤ n ≤ 10^5", "-10^9 ≤ nums[i] ≤ 10^9", "Exactly one answer exists"],
        "examples": [
            {"input": "nums = [2, 7, 11, 15], target = 9", "output": "[0, 1]"},
            {"input": "nums = [3, 2, 4], target = 6", "output": "[1, 2]"},
        ],
        "difficulty": 2,
        "topics": ["arrays", "hashing"],
        "levels": ["L3", "L4"],
        "expected_minutes": 20,
        "optimal_complexity": {"time": "O(n)", "space": "O(n)"},
        "clarifications": [
            {"q": "Can the array be empty?", "a": "No, it always has at least two elements.", "keywords": ["empty", "no elements", "size zero"]},
            {"q": "Can values repeat?", "a": "Yes, values can repeat; return the indices of any valid pair of distinct positions.", "keywords": ["duplicate", "repeat", "same value", "twice in the array"]},
            {"q": "Is the array sorted?", "a": "No, the array is not sorted.", "keywords": ["sorted", "order of the array", "ascending"]},
            {"q": "Can numbers be negative?", "a": "Yes, values can be negative.", "keywords": ["negative", "minus", "below zero"]},
            {"q": "Does the order of the two indices matter?", "a": "No, either order is fine.", "keywords": ["order of the indices", "which order", "return order", "smaller index first"]},
            {"q": "Can I use the same element twice?", "a": "No, the two indices must be different.", "keywords": ["same element", "same index", "use twice", "itself"]},
            {"q": "What if there's no answer?", "a": "You can assume exactly one answer exists.", "keywords": ["no answer", "no solution", "not found", "doesn't exist", "multiple answers"]},
            {"q": "How big can the input be?", "a": "Up to 100,000 numbers.", "keywords": ["how big", "how large", "size of the input", "constraints", "how many"]},
        ],
        "hint_ladder": [
            "Is there a way to avoid checking every possible pair?",
            "As you scan the array, think about what you've already seen.",
            "A hash map from value to index lets you look up the needed complement in constant time.",
            "Scan once; for each value, check whether target minus it is already in the map, otherwise store the value with its index.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "What if the array were sorted? Could you use less memory?", "escalation": 1, "expectedAnswer": "Two pointers from both ends, O(1) extra space."},
            {"id": "fu2", "spoken": "Now return all unique pairs of values that sum to the target. What changes?", "escalation": 2, "expectedAnswer": "Track seen values and emitted pairs; or sort + two pointers skipping duplicates."},
            {"id": "fu3", "spoken": "The data is too large for one machine. How would you approach it?", "escalation": 3, "expectedAnswer": "Partition by value (hash of v and target-v) so complements land on the same shard."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Reaches the hash-map approach with at most a direction hint.", "5": "Unaided, and solves the all-pairs follow-up cleanly."},
            "verification": {"3": "Tests duplicates or negatives unprompted.", "5": "Tests duplicates, negatives and the self-pair trap."},
        },
        "pitfalls": ["Nested loops O(n^2)", "Using the same index twice", "Sorting and losing original indices"],
        "signature": {"python": "pair_sum", "javascript": "pairSum", "params": ["nums", "target"], "compare": "unordered"},
        "starter_code": {
            "python": "def pair_sum(nums: list[int], target: int) -> list[int]:\n    # Write your solution here\n    pass\n",
            "javascript": "function pairSum(nums, target) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "One pass with a value→index hash map, checking the complement first.",
            "complexity": "O(n) time, O(n) space",
            "python": (
                "def pair_sum(nums, target):\n"
                "    seen = {}\n"
                "    for i, x in enumerate(nums):\n"
                "        if target - x in seen:\n"
                "            return [seen[target - x], i]\n"
                "        seen[x] = i\n"
            ),
        },
        "tests": [
            {"args": [[2, 7, 11, 15], 9], "visible": True},
            {"args": [[3, 2, 4], 6], "visible": True},
            {"args": [[3, 3], 6], "visible": True, "category": "edge"},
            {"args": [[-1, -2, -3, -4, -5], -8], "category": "edge"},
            {"args": [[0, 4, 3, 0], 0], "category": "trap"},
            {"args": [[1, 5, 1, 5], 10], "category": "trap"},
            {"args": [[10**9, 3 - 10**9, 8], 3], "category": "edge"},
            {"args": [[5, 75, 25], 100]},
            {"args": [[1, 2], 3], "category": "edge"},
            {"gen": _pair_sum_large, "category": "large", "weight": 2},
        ],
    },
    # ── 3 ──────────────────────────────────────────────────────────────────
    {
        "id": "merge_intervals",
        "title": "Merge overlapping intervals",
        "statement": (
            "Given a list of intervals [start, end], merge all overlapping intervals and return the merged "
            "intervals sorted by start. Intervals that touch (one ends where the next starts) also merge."
        ),
        "constraints": ["0 ≤ n ≤ 10^5", "0 ≤ start ≤ end ≤ 10^9"],
        "examples": [
            {"input": "[[1,3],[2,6],[8,10],[15,18]]", "output": "[[1,6],[8,10],[15,18]]"},
            {"input": "[[1,4],[4,5]]", "output": "[[1,5]]"},
        ],
        "difficulty": 3,
        "topics": ["sorting", "intervals", "arrays"],
        "levels": ["L3", "L4", "L5"],
        "expected_minutes": 20,
        "optimal_complexity": {"time": "O(n log n)", "space": "O(n)"},
        "clarifications": [
            {"q": "Is the input sorted?", "a": "No, intervals can come in any order.", "keywords": ["sorted", "order", "in order"]},
            {"q": "Do touching intervals merge?", "a": "Yes, [1,4] and [4,5] merge into [1,5].", "keywords": ["touch", "adjacent", "same endpoint", "boundary", "inclusive"]},
            {"q": "Can the list be empty?", "a": "Yes; return an empty list.", "keywords": ["empty", "no intervals"]},
            {"q": "Can start equal end?", "a": "Yes, a single point like [5,5] is a valid interval.", "keywords": ["start equal", "zero length", "point", "same start and end"]},
            {"q": "Can I modify the input?", "a": "Yes, you may modify or sort the input in place.", "keywords": ["modify", "in place", "mutate", "change the input"]},
            {"q": "How should the output be ordered?", "a": "Sorted by start.", "keywords": ["output order", "return order", "sorted output"]},
            {"q": "How many intervals?", "a": "Up to 100,000.", "keywords": ["how many", "how large", "size", "constraints"]},
        ],
        "hint_ladder": [
            "If the intervals were in some particular order, would merging be easier?",
            "Try ordering them so that any interval that could overlap the current one comes right after it.",
            "Sort by start, then sweep: extend the last merged interval while the next one starts before or at its end.",
            "Sort by start. Keep a result list; for each interval, if it starts at or before the last result's end, set that end to the max of both ends, otherwise append it.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "How would you insert one new interval into an already merged, sorted list efficiently?", "escalation": 1, "expectedAnswer": "Binary search position, merge neighbours, O(n) copy or O(log n) with a balanced tree."},
            {"id": "fu2", "spoken": "Intervals now arrive one at a time and you must answer 'is this point covered' at any moment. What structure would you use?", "escalation": 2, "expectedAnswer": "Balanced BST / sorted map keyed by start, or interval tree."},
            {"id": "fu3", "spoken": "There are a billion intervals spread over many machines. How would you merge them?", "escalation": 3, "expectedAnswer": "Range-partition by start, merge per partition, then fix boundaries between neighbours."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Sort + sweep with at most a direction hint.", "5": "Unaided, and designs the streaming follow-up."},
            "verification": {"3": "Tests touching intervals or empty input unprompted.", "5": "Tests empty, contained intervals, touching, and unsorted input."},
        },
        "pitfalls": ["Not sorting first", "Using the new interval's end instead of the max of ends (contained intervals)", "Treating touching intervals as separate"],
        "signature": {"python": "merge_intervals", "javascript": "mergeIntervals", "params": ["intervals"], "compare": "exact"},
        "starter_code": {
            "python": "def merge_intervals(intervals: list[list[int]]) -> list[list[int]]:\n    # Write your solution here\n    pass\n",
            "javascript": "function mergeIntervals(intervals) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Sort by start, sweep and extend the last merged interval.",
            "complexity": "O(n log n) time, O(n) space for the output",
            "python": (
                "def merge_intervals(intervals):\n"
                "    out = []\n"
                "    for s, e in sorted(intervals):\n"
                "        if out and s <= out[-1][1]:\n"
                "            out[-1][1] = max(out[-1][1], e)\n"
                "        else:\n"
                "            out.append([s, e])\n"
                "    return out\n"
            ),
        },
        "tests": [
            {"args": [[[1, 3], [2, 6], [8, 10], [15, 18]]], "visible": True},
            {"args": [[[1, 4], [4, 5]]], "visible": True, "category": "edge"},
            {"args": [[[8, 10], [1, 3]]], "visible": True},
            {"args": [[]], "category": "edge"},
            {"args": [[[5, 5]]], "category": "edge"},
            {"args": [[[1, 10], [2, 3], [4, 5]]], "category": "trap"},
            {"args": [[[1, 4], [0, 0]]], "category": "edge"},
            {"args": [[[2, 3], [4, 5], [6, 7], [1, 10]]], "category": "trap"},
            {"args": [[[1, 4], [0, 2], [3, 5]]]},
            {"gen": _intervals_large, "category": "large", "weight": 2},
        ],
    },
    # ── 4 ──────────────────────────────────────────────────────────────────
    {
        "id": "longest_unique_substring",
        "title": "Longest substring without repeats",
        "statement": "Given a string s, return the length of the longest substring that contains no repeated characters.",
        "constraints": ["0 ≤ length ≤ 10^5", "s contains ASCII letters, digits, symbols and spaces"],
        "examples": [
            {"input": '"abcabcbb"', "output": "3 (\"abc\")"},
            {"input": '"pwwkew"', "output": "3 (\"wke\")"},
        ],
        "difficulty": 3,
        "topics": ["strings", "sliding_window", "hashing"],
        "levels": ["L3", "L4", "L5"],
        "expected_minutes": 20,
        "optimal_complexity": {"time": "O(n)", "space": "O(min(n, alphabet))"},
        "clarifications": [
            {"q": "Substring or subsequence?", "a": "Substring: the characters must be contiguous.", "keywords": ["subsequence", "contiguous", "consecutive", "substring"]},
            {"q": "Is it case sensitive?", "a": "Yes, 'a' and 'A' are different characters.", "keywords": ["case", "uppercase", "lowercase", "capital"]},
            {"q": "Can the string be empty?", "a": "Yes; return 0.", "keywords": ["empty", "blank"]},
            {"q": "Do spaces count as characters?", "a": "Yes, spaces and symbols are ordinary characters.", "keywords": ["space", "whitespace", "symbol", "punctuation"]},
            {"q": "Do I return the length or the substring?", "a": "Just the length.", "keywords": ["return the length", "return the substring", "what do i return", "output"]},
            {"q": "Which characters can appear?", "a": "Printable ASCII.", "keywords": ["unicode", "ascii", "characters can", "alphabet"]},
            {"q": "How long can the string be?", "a": "Up to 100,000 characters.", "keywords": ["how long", "length", "size", "constraints"]},
        ],
        "hint_ladder": [
            "When you find a repeated character, do you really need to restart the search from the next position?",
            "Think about a window over the string that you grow on the right and shrink on the left.",
            "Use a sliding window with a map from character to its last index; jump the left edge past the previous occurrence.",
            "Keep left = 0 and a map of last positions. For each right index, if the char was seen at or after left, move left to last+1; update the map and the best length right - left + 1.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "What if you can allow at most k distinct characters instead of no repeats?", "escalation": 2, "expectedAnswer": "Window with a count map; shrink while distinct > k."},
            {"id": "fu2", "spoken": "Return the substring itself, and if there are ties, the earliest one. What changes?", "escalation": 1, "expectedAnswer": "Track start index of best window; strict > keeps earliest."},
            {"id": "fu3", "spoken": "The text is a stream of characters you can't store. Can you still answer?", "escalation": 3, "expectedAnswer": "Window bounded by alphabet size; keep only the current window."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Sliding window with at most a direction hint.", "5": "Last-index jump unaided and handles the k-distinct variant."},
            "verification": {"3": "Tests empty string or all-same characters unprompted.", "5": "Tests empty, all same, all unique and the 'abba' trap."},
        },
        "pitfalls": ["Restarting from scratch on every repeat (O(n^2))", "Moving left backwards on stale map entries ('abba')", "Counting subsequences"],
        "signature": {"python": "longest_unique", "javascript": "longestUnique", "params": ["s"], "compare": "exact"},
        "starter_code": {
            "python": "def longest_unique(s: str) -> int:\n    # Write your solution here\n    pass\n",
            "javascript": "function longestUnique(s) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Sliding window with last-seen index map.",
            "complexity": "O(n) time, O(alphabet) space",
            "python": (
                "def longest_unique(s):\n"
                "    last, left, best = {}, 0, 0\n"
                "    for i, ch in enumerate(s):\n"
                "        if ch in last and last[ch] >= left:\n"
                "            left = last[ch] + 1\n"
                "        last[ch] = i\n"
                "        best = max(best, i - left + 1)\n"
                "    return best\n"
            ),
        },
        "tests": [
            {"args": ["abcabcbb"], "visible": True},
            {"args": ["pwwkew"], "visible": True},
            {"args": [""], "visible": True, "category": "edge"},
            {"args": ["bbbbb"], "category": "edge"},
            {"args": ["abba"], "category": "trap"},
            {"args": [" "], "category": "edge"},
            {"args": ["dvdf"], "category": "trap"},
            {"args": ["aA"]},
            {"args": ["abcdefghijklmnopqrstuvwxyz"]},
            {"gen": _substring_large, "category": "large", "weight": 2},
        ],
    },
    # ── 5 ──────────────────────────────────────────────────────────────────
    {
        "id": "top_k_frequent",
        "title": "Top k frequent elements",
        "statement": (
            "Given an integer array nums and an integer k, return the k most frequent elements, in any order. "
            "The answer is guaranteed to be unique."
        ),
        "constraints": ["1 ≤ n ≤ 10^5", "1 ≤ k ≤ number of distinct values", "The answer is unique"],
        "examples": [
            {"input": "nums = [1,1,1,2,2,3], k = 2", "output": "[1, 2]"},
            {"input": "nums = [4], k = 1", "output": "[4]"},
        ],
        "difficulty": 3,
        "topics": ["hashing", "heap", "bucket_sort"],
        "levels": ["L4", "L5"],
        "expected_minutes": 20,
        "optimal_complexity": {"time": "O(n log k) or O(n)", "space": "O(n)"},
        "clarifications": [
            {"q": "Does the output order matter?", "a": "No, any order is fine.", "keywords": ["order", "sorted output", "which order"]},
            {"q": "What about ties?", "a": "You can assume the answer is unique, so ties at the cut-off don't occur.", "keywords": ["tie", "same frequency", "equal count"]},
            {"q": "Can k be larger than the number of distinct values?", "a": "No, k is at most the number of distinct values.", "keywords": ["k larger", "k bigger", "k greater", "too large"]},
            {"q": "Can numbers be negative?", "a": "Yes.", "keywords": ["negative", "minus"]},
            {"q": "Can the array be empty?", "a": "No, it has at least one element.", "keywords": ["empty"]},
            {"q": "How large is the input?", "a": "Up to 100,000 numbers.", "keywords": ["how large", "how big", "size", "constraints"]},
        ],
        "hint_ladder": [
            "What do you need to know about each value before you can pick the top ones?",
            "Once you have counts, you don't need to fully sort everything to find the k largest.",
            "Count with a hash map, then keep a min-heap of size k, or bucket values by frequency.",
            "Build counts; create buckets indexed by frequency (0..n); walk buckets from high to low collecting values until you have k.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Can you do it in linear time?", "escalation": 1, "expectedAnswer": "Bucket sort by frequency, or quickselect on counts."},
            {"id": "fu2", "spoken": "Now the numbers arrive as a stream and you're asked for the top k at any time. What would you keep?", "escalation": 2, "expectedAnswer": "Count map + heap with lazy updates, or count-min sketch + heap for approximations."},
            {"id": "fu3", "spoken": "The stream is huge and spread across many servers. How would you find the global top k?", "escalation": 3, "expectedAnswer": "Local counts, shard by key for exact merge; or sketches with heavy-hitter merge and verification."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Count + heap or sort, with at most a direction hint.", "5": "Linear bucket approach unaided and a sound streaming design."},
            "complexity": {"3": "States O(n log n) or O(n log k) correctly.", "5": "Compares heap vs bucket vs quickselect with reasons."},
        },
        "pitfalls": ["Sorting values instead of counts", "Max-heap of all n items without considering k", "Returning counts instead of values"],
        "signature": {"python": "top_k_frequent", "javascript": "topKFrequent", "params": ["nums", "k"], "compare": "unordered"},
        "starter_code": {
            "python": "def top_k_frequent(nums: list[int], k: int) -> list[int]:\n    # Write your solution here\n    pass\n",
            "javascript": "function topKFrequent(nums, k) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Counter + bucket by frequency.",
            "complexity": "O(n) time, O(n) space",
            "python": (
                "def top_k_frequent(nums, k):\n"
                "    from collections import Counter\n"
                "    return [v for v, _ in Counter(nums).most_common(k)]\n"
            ),
        },
        "tests": [
            {"args": [[1, 1, 1, 2, 2, 3], 2], "visible": True},
            {"args": [[4], 1], "visible": True, "category": "edge"},
            {"args": [[-1, -1, 2, 2, 2, 3], 1], "visible": True},
            {"args": [[5, 5, 5, 6, 6, 7, 7, 7, 7], 2]},
            {"args": [[1, 2], 2], "category": "edge"},
            {"args": [[3, 0, 1, 0], 1], "category": "edge"},
            {"args": [[9, 9, 8, 8, 8, 7, 7, 7, 7, 6], 3]},
            {"gen": _topk_large, "category": "large", "weight": 2},
        ],
    },
    # ── 6 ──────────────────────────────────────────────────────────────────
    {
        "id": "count_islands",
        "title": "Count islands",
        "statement": (
            "Given a 2D grid of '1' (land) and '0' (water), return the number of islands. An island is a group "
            "of land cells connected horizontally or vertically (not diagonally)."
        ),
        "constraints": ["0 ≤ rows, cols ≤ 300", "Cells are the strings '0' or '1'"],
        "examples": [
            {"input": '[["1","1","0"],["0","1","0"],["0","0","1"]]', "output": "2"},
        ],
        "difficulty": 3,
        "topics": ["graphs", "bfs", "dfs", "matrix"],
        "levels": ["L3", "L4", "L5"],
        "expected_minutes": 20,
        "optimal_complexity": {"time": "O(rows × cols)", "space": "O(rows × cols)"},
        "clarifications": [
            {"q": "Do diagonal cells connect?", "a": "No, only up, down, left and right.", "keywords": ["diagonal", "corner", "eight directions"]},
            {"q": "Can I modify the grid?", "a": "Yes, you may modify it in place.", "keywords": ["modify", "in place", "mutate", "change the grid"]},
            {"q": "Can the grid be empty?", "a": "Yes; return 0.", "keywords": ["empty", "no rows", "zero rows"]},
            {"q": "Are the cells strings or numbers?", "a": "Strings, '0' or '1'.", "keywords": ["string", "number", "integer", "type of the cells"]},
            {"q": "Is the grid rectangular?", "a": "Yes, every row has the same length.", "keywords": ["rectangular", "jagged", "same length"]},
            {"q": "Does the edge of the grid count as water?", "a": "Yes, everything outside the grid is water.", "keywords": ["edge", "border", "outside", "wrap"]},
            {"q": "How big can the grid be?", "a": "Up to 300 by 300.", "keywords": ["how big", "how large", "size", "constraints"]},
        ],
        "hint_ladder": [
            "When you find a piece of land, how could you make sure you don't count the rest of that island again?",
            "Think of the grid as a graph where each land cell links to its land neighbours.",
            "For each unvisited land cell, start a BFS or DFS that marks its whole island visited, and count one island.",
            "Loop over cells; on a '1', increment the count and flood-fill with a stack or queue, setting each reached land cell to '0'.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Recursion could overflow on a 300 by 300 grid of land. How would you avoid that?", "escalation": 1, "expectedAnswer": "Iterative BFS/DFS with an explicit stack/queue."},
            {"id": "fu2", "spoken": "Land cells are now added one at a time and you report the island count after each addition. What would you use?", "escalation": 2, "expectedAnswer": "Union-find with path compression; union with land neighbours."},
            {"id": "fu3", "spoken": "The grid is a huge satellite image split into tiles on different machines. How would you count islands?", "escalation": 3, "expectedAnswer": "Per-tile union-find, then merge boundary components across neighbouring tiles."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Flood fill with at most a direction hint.", "5": "Flood fill unaided and union-find for the dynamic follow-up."},
            "coding": {"3": "Correct bounds checks and visited marking.", "5": "Iterative traversal, clean neighbour loop, no recursion limits."},
        },
        "pitfalls": ["Counting diagonal neighbours", "Recursion depth on large grids", "Missing bounds checks"],
        "signature": {"python": "count_islands", "javascript": "countIslands", "params": ["grid"], "compare": "exact"},
        "starter_code": {
            "python": "def count_islands(grid: list[list[str]]) -> int:\n    # Write your solution here\n    pass\n",
            "javascript": "function countIslands(grid) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Iterative flood fill from every unvisited land cell.",
            "complexity": "O(R·C) time and space",
            "python": (
                "def count_islands(grid):\n"
                "    if not grid:\n"
                "        return 0\n"
                "    R, C = len(grid), len(grid[0])\n"
                "    seen = [[False] * C for _ in range(R)]\n"
                "    count = 0\n"
                "    for r in range(R):\n"
                "        for c in range(C):\n"
                "            if grid[r][c] == '1' and not seen[r][c]:\n"
                "                count += 1\n"
                "                stack = [(r, c)]\n"
                "                seen[r][c] = True\n"
                "                while stack:\n"
                "                    y, x = stack.pop()\n"
                "                    for ny, nx in ((y+1, x), (y-1, x), (y, x+1), (y, x-1)):\n"
                "                        if 0 <= ny < R and 0 <= nx < C and grid[ny][nx] == '1' and not seen[ny][nx]:\n"
                "                            seen[ny][nx] = True\n"
                "                            stack.append((ny, nx))\n"
                "    return count\n"
            ),
        },
        "tests": [
            {"args": [[["1", "1", "0"], ["0", "1", "0"], ["0", "0", "1"]]], "visible": True},
            {"args": [[["1", "1", "1"], ["1", "0", "1"], ["1", "1", "1"]]], "visible": True},
            {"args": [[]], "visible": True, "category": "edge"},
            {"args": [[["0"]]], "category": "edge"},
            {"args": [[["1", "0", "1"], ["0", "1", "0"], ["1", "0", "1"]]], "category": "trap"},
            {"args": [[["1"] * 50]], "category": "edge"},
            {"args": [[["1"], ["1"], ["0"], ["1"]]]},
            {"args": [[["1"] * 120 for _ in range(120)]], "category": "large"},
            {"gen": _islands_large, "category": "large", "weight": 2},
        ],
    },
    # ── 7 ──────────────────────────────────────────────────────────────────
    {
        "id": "meeting_rooms",
        "title": "Minimum meeting rooms",
        "statement": (
            "Given a list of meetings [start, end), return the minimum number of rooms needed so that no two "
            "meetings in the same room overlap. A meeting ending at time t frees its room for one starting at t."
        ),
        "constraints": ["0 ≤ n ≤ 10^5", "0 ≤ start < end ≤ 10^9"],
        "examples": [
            {"input": "[[0,30],[5,10],[15,20]]", "output": "2"},
            {"input": "[[7,10],[2,4]]", "output": "1"},
        ],
        "difficulty": 4,
        "topics": ["heap", "sorting", "intervals", "sweep_line"],
        "levels": ["L4", "L5"],
        "expected_minutes": 25,
        "optimal_complexity": {"time": "O(n log n)", "space": "O(n)"},
        "clarifications": [
            {"q": "If one meeting ends when another starts, can they share a room?", "a": "Yes, intervals are half-open: [start, end).", "keywords": ["ends when", "same time", "back to back", "touch", "inclusive", "half open"]},
            {"q": "Is the input sorted?", "a": "No.", "keywords": ["sorted", "order"]},
            {"q": "Can the list be empty?", "a": "Yes; return 0.", "keywords": ["empty", "no meetings"]},
            {"q": "Can start equal end?", "a": "No, every meeting has start strictly before end.", "keywords": ["start equal", "zero length", "zero duration"]},
            {"q": "Are times integers?", "a": "Yes, non-negative integers.", "keywords": ["integer", "float", "time format", "units"]},
            {"q": "How many meetings?", "a": "Up to 100,000.", "keywords": ["how many", "how large", "size", "constraints"]},
        ],
        "hint_ladder": [
            "At any moment, how many rooms are in use, and when does that number go up or down?",
            "Process meetings in start order, and keep track of which rooms will free up soonest.",
            "Sort by start and keep a min-heap of end times; reuse a room when the earliest end is at or before the new start.",
            "Sort meetings by start. For each, pop the heap top if it's ≤ start, then push this end. The answer is the largest heap size reached.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Can you solve it without a heap?", "escalation": 1, "expectedAnswer": "Two sorted arrays of starts and ends with two pointers (sweep line)."},
            {"id": "fu2", "spoken": "Now return which room each meeting is assigned to.", "escalation": 2, "expectedAnswer": "Heap of (end, room id) plus a free-room pool."},
            {"id": "fu3", "spoken": "Rooms have different capacities and meetings have sizes. How does the problem change?", "escalation": 3, "expectedAnswer": "Best-fit assignment with sorted free rooms by capacity; harder, greedy may fail; discuss trade-offs."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Heap or sweep with at most a direction hint.", "5": "Both approaches and room assignment unaided."},
            "verification": {"3": "Tests back-to-back meetings unprompted.", "5": "Tests empty, back-to-back, fully nested and identical meetings."},
        },
        "pitfalls": ["Treating back-to-back as overlapping", "Counting pairwise overlaps (O(n^2))", "Forgetting to sort"],
        "signature": {"python": "min_rooms", "javascript": "minRooms", "params": ["meetings"], "compare": "exact"},
        "starter_code": {
            "python": "def min_rooms(meetings: list[list[int]]) -> int:\n    # Write your solution here\n    pass\n",
            "javascript": "function minRooms(meetings) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Sweep line over sorted starts and ends.",
            "complexity": "O(n log n) time, O(n) space",
            "python": (
                "def min_rooms(meetings):\n"
                "    starts = sorted(m[0] for m in meetings)\n"
                "    ends = sorted(m[1] for m in meetings)\n"
                "    rooms = best = j = 0\n"
                "    for s in starts:\n"
                "        while j < len(ends) and ends[j] <= s:\n"
                "            j += 1\n"
                "            rooms -= 1\n"
                "        rooms += 1\n"
                "        best = max(best, rooms)\n"
                "    return best\n"
            ),
        },
        "tests": [
            {"args": [[[0, 30], [5, 10], [15, 20]]], "visible": True},
            {"args": [[[7, 10], [2, 4]]], "visible": True},
            {"args": [[[1, 5], [5, 10]]], "visible": True, "category": "edge"},
            {"args": [[]], "category": "edge"},
            {"args": [[[1, 10], [1, 10], [1, 10]]], "category": "edge"},
            {"args": [[[1, 100], [2, 3], [3, 4], [4, 5]]], "category": "trap"},
            {"args": [[[9, 10], [4, 9], [4, 17]]]},
            {"args": [[[2, 15], [36, 45], [9, 29], [16, 23], [4, 9]]]},
            {"gen": _rooms_large, "category": "large", "weight": 2},
        ],
    },
    # ── 8 ──────────────────────────────────────────────────────────────────
    {
        "id": "lru_cache",
        "title": "LRU cache operations",
        "statement": (
            "Implement a least-recently-used cache with a fixed capacity, then run a list of operations on it. "
            "Each operation is [\"get\", key] or [\"put\", key, value]. get returns the value or -1 and marks the "
            "key as recently used; put inserts or updates the key, marks it recently used, and evicts the least "
            "recently used key when over capacity. Return the list of results of the get operations, in order."
        ),
        "constraints": ["1 ≤ capacity ≤ 3000", "0 ≤ number of operations ≤ 10^5", "get and put must be O(1) on average"],
        "examples": [
            {"input": 'capacity = 2, ops = [["put",1,1],["put",2,2],["get",1],["put",3,3],["get",2],["get",3]]', "output": "[1, -1, 3]"},
        ],
        "difficulty": 4,
        "topics": ["design", "hashing", "linked_list"],
        "levels": ["L4", "L5"],
        "expected_minutes": 30,
        "optimal_complexity": {"time": "O(1) per operation", "space": "O(capacity)"},
        "clarifications": [
            {"q": "Does put on an existing key count as a use?", "a": "Yes, updating a key makes it the most recently used.", "keywords": ["existing key", "update", "overwrite", "put again"]},
            {"q": "Does a get on a missing key change anything?", "a": "No, it just returns -1.", "keywords": ["missing key", "not present", "miss"]},
            {"q": "What do I return?", "a": "A list with the result of each get, in order.", "keywords": ["return", "output", "results"]},
            {"q": "Can I use a built-in ordered dictionary?", "a": "Yes, but be ready to explain how it works underneath.", "keywords": ["ordered dict", "ordereddict", "built in", "library", "linkedhashmap", "map preserves"]},
            {"q": "Can capacity be zero?", "a": "No, capacity is at least 1.", "keywords": ["capacity zero", "zero capacity", "capacity be"]},
            {"q": "Are keys and values integers?", "a": "Yes, non-negative integers.", "keywords": ["integer", "type", "string keys"]},
            {"q": "Is it multi-threaded?", "a": "No, assume a single thread.", "keywords": ["thread", "concurren", "parallel", "lock"]},
        ],
        "hint_ladder": [
            "Which two things does the cache need to do quickly, and what structure is fast at each?",
            "You need fast lookup by key and a fast way to move a key to the 'most recent' end and drop from the other end.",
            "Combine a hash map from key to node with a doubly linked list ordered by recency.",
            "Map key→node; on get, move the node to the front; on put, update or insert at the front and, if over capacity, remove the tail node and its key.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "How would you make this cache safe to use from multiple threads?", "escalation": 2, "expectedAnswer": "Single lock; or sharded caches by key hash; trade-offs on contention and global recency."},
            {"id": "fu2", "spoken": "How would you add a time-to-live on each entry?", "escalation": 2, "expectedAnswer": "Store expiry; lazy check on get; optional heap or timing wheel for eager eviction."},
            {"id": "fu3", "spoken": "Now the cache is distributed across many nodes. What changes?", "escalation": 3, "expectedAnswer": "Consistent hashing, per-node LRU, approximate global recency, replication and invalidation."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Hash map + linked list (or OrderedDict explained) with at most a direction hint.", "5": "Unaided, and a sound thread-safety or TTL design."},
            "coding": {"3": "All operations correct incl. update of an existing key.", "5": "Clean node helpers, sentinel nodes, no off-by-one on eviction."},
        },
        "pitfalls": ["O(n) list removal", "Not refreshing recency on update", "Evicting before inserting / wrong eviction order"],
        "signature": {"python": "lru_simulate", "javascript": "lruSimulate", "params": ["capacity", "ops"], "compare": "exact"},
        "starter_code": {
            "python": (
                "def lru_simulate(capacity: int, ops: list[list]) -> list[int]:\n"
                "    # Build your cache here, run each op, and collect the results of every \"get\".\n"
                "    pass\n"
            ),
            "javascript": (
                "function lruSimulate(capacity, ops) {\n"
                "  // Build your cache here, run each op, and collect the results of every \"get\".\n"
                "}\n"
            ),
        },
        "reference_solution": {
            "approach": "OrderedDict (hash map + doubly linked list).",
            "complexity": "O(1) per op, O(capacity) space",
            "python": (
                "def lru_simulate(capacity, ops):\n"
                "    from collections import OrderedDict\n"
                "    cache, out = OrderedDict(), []\n"
                "    for op in ops:\n"
                "        if op[0] == 'get':\n"
                "            k = op[1]\n"
                "            if k in cache:\n"
                "                cache.move_to_end(k)\n"
                "                out.append(cache[k])\n"
                "            else:\n"
                "                out.append(-1)\n"
                "        else:\n"
                "            k, v = op[1], op[2]\n"
                "            cache[k] = v\n"
                "            cache.move_to_end(k)\n"
                "            if len(cache) > capacity:\n"
                "                cache.popitem(last=False)\n"
                "    return out\n"
            ),
        },
        "tests": [
            {"args": [2, [["put", 1, 1], ["put", 2, 2], ["get", 1], ["put", 3, 3], ["get", 2], ["get", 3]]], "visible": True},
            {"args": [1, [["put", 1, 10], ["get", 1], ["put", 2, 20], ["get", 1], ["get", 2]]], "visible": True, "category": "edge"},
            {"args": [2, [["put", 1, 1], ["put", 2, 2], ["put", 1, 5], ["put", 3, 3], ["get", 1], ["get", 2]]], "visible": True, "category": "trap"},
            {"args": [2, []], "category": "edge"},
            {"args": [2, [["get", 7]]], "category": "edge"},
            {"args": [3, [["put", 1, 1], ["put", 2, 2], ["put", 3, 3], ["get", 1], ["put", 4, 4], ["get", 2], ["get", 3], ["get", 4], ["get", 1]]]},
            {"args": [2, [["put", 2, 1], ["put", 1, 1], ["put", 2, 3], ["put", 4, 1], ["get", 1], ["get", 2]]], "category": "trap"},
            {"gen": _lru_large, "category": "large", "weight": 2},
        ],
    },
    # ── 9 ──────────────────────────────────────────────────────────────────
    {
        "id": "course_order",
        "title": "Can all courses be finished",
        "statement": (
            "There are n courses labelled 0 to n-1 and a list of prerequisite pairs [a, b], meaning you must take "
            "b before a. Return true if it is possible to finish every course, false otherwise."
        ),
        "constraints": ["1 ≤ n ≤ 10^5", "0 ≤ pairs ≤ 10^5", "Pairs are distinct"],
        "examples": [
            {"input": "n = 2, prerequisites = [[1,0]]", "output": "true"},
            {"input": "n = 2, prerequisites = [[1,0],[0,1]]", "output": "false"},
        ],
        "difficulty": 4,
        "topics": ["graphs", "topological_sort", "cycle_detection"],
        "levels": ["L4", "L5"],
        "expected_minutes": 25,
        "optimal_complexity": {"time": "O(n + e)", "space": "O(n + e)"},
        "clarifications": [
            {"q": "Which direction is the pair?", "a": "[a, b] means b must be taken before a.", "keywords": ["direction", "which way", "a before b", "b before a", "order of the pair"]},
            {"q": "Can a course require itself?", "a": "It can appear; that's a cycle, so the answer would be false.", "keywords": ["itself", "self", "same course"]},
            {"q": "Can there be duplicate pairs?", "a": "No, pairs are distinct.", "keywords": ["duplicate", "repeat", "same pair"]},
            {"q": "Can courses have no prerequisites?", "a": "Yes, many will have none.", "keywords": ["no prerequisites", "independent", "isolated"]},
            {"q": "Do I need to return the order?", "a": "No, just true or false.", "keywords": ["return the order", "order of courses", "which order", "output"]},
            {"q": "How large is the graph?", "a": "Up to 100,000 courses and 100,000 pairs.", "keywords": ["how large", "how big", "size", "constraints"]},
        ],
        "hint_ladder": [
            "What situation would make it impossible to finish every course?",
            "Think of courses as nodes and prerequisites as directed edges; what are you really checking for?",
            "Detect a cycle: Kahn's algorithm with in-degrees, or DFS with three colours.",
            "Build adjacency and in-degrees; queue all courses with in-degree 0; pop, decrement neighbours, enqueue new zeros; if you processed all n, return true.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Return a valid order to take the courses in, if one exists.", "escalation": 1, "expectedAnswer": "Record Kahn pop order; empty if not all processed."},
            {"id": "fu2", "spoken": "Students can take up to k courses per semester. What's the minimum number of semesters?", "escalation": 2, "expectedAnswer": "Level-by-level BFS gives lower bound; with k cap it's NP-hard in general — discuss heuristics."},
            {"id": "fu3", "spoken": "This dependency graph now describes build targets in a huge monorepo. How would you schedule builds across many machines?", "escalation": 3, "expectedAnswer": "Topological scheduling with a ready queue, critical-path priority, caching and incremental rebuilds."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Identifies cycle detection and a working method with at most a direction hint.", "5": "Kahn's unaided, explains why, handles the ordering follow-up."},
            "coding": {"3": "Correct graph build and traversal.", "5": "Iterative, no recursion limit, clean structure."},
        },
        "pitfalls": ["Reversing the edge direction (still works for cycle check but confuses ordering)", "Recursive DFS overflow on a long chain", "Only checking direct two-node cycles"],
        "signature": {"python": "can_finish", "javascript": "canFinish", "params": ["n", "prerequisites"], "compare": "exact"},
        "starter_code": {
            "python": "def can_finish(n: int, prerequisites: list[list[int]]) -> bool:\n    # Write your solution here\n    pass\n",
            "javascript": "function canFinish(n, prerequisites) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Kahn's algorithm (BFS on in-degree zero).",
            "complexity": "O(n + e) time and space",
            "python": (
                "def can_finish(n, prerequisites):\n"
                "    from collections import deque\n"
                "    adj = [[] for _ in range(n)]\n"
                "    indeg = [0] * n\n"
                "    for a, b in prerequisites:\n"
                "        adj[b].append(a)\n"
                "        indeg[a] += 1\n"
                "    q = deque(i for i in range(n) if indeg[i] == 0)\n"
                "    done = 0\n"
                "    while q:\n"
                "        u = q.popleft()\n"
                "        done += 1\n"
                "        for v in adj[u]:\n"
                "            indeg[v] -= 1\n"
                "            if indeg[v] == 0:\n"
                "                q.append(v)\n"
                "    return done == n\n"
            ),
        },
        "tests": [
            {"args": [2, [[1, 0]]], "visible": True},
            {"args": [2, [[1, 0], [0, 1]]], "visible": True},
            {"args": [1, []], "visible": True, "category": "edge"},
            {"args": [3, [[0, 0]]], "category": "edge"},
            {"args": [4, [[1, 0], [2, 1], [3, 2], [1, 3]]], "category": "trap"},
            {"args": [5, [[1, 0], [2, 0], [3, 1], [3, 2], [4, 3]]]},
            {"args": [3, [[1, 0], [2, 1]]]},
            {"args": [6, [[1, 0], [0, 1], [3, 2]]], "category": "trap"},
            {"gen": _courses_large, "category": "large", "weight": 2},
        ],
    },
    # ── 10 ─────────────────────────────────────────────────────────────────
    {
        "id": "sliding_window_max",
        "title": "Sliding window maximum",
        "statement": (
            "Given an integer array nums and a window size k, return a list with the maximum of each contiguous "
            "window of size k, from left to right."
        ),
        "constraints": ["1 ≤ k ≤ n ≤ 10^5", "-10^4 ≤ nums[i] ≤ 10^4"],
        "examples": [
            {"input": "nums = [1,3,-1,-3,5,3,6,7], k = 3", "output": "[3,3,5,5,6,7]"},
        ],
        "difficulty": 5,
        "topics": ["deque", "sliding_window", "monotonic_queue"],
        "levels": ["L5", "L6"],
        "expected_minutes": 30,
        "optimal_complexity": {"time": "O(n)", "space": "O(k)"},
        "clarifications": [
            {"q": "Is k always within the array length?", "a": "Yes, 1 ≤ k ≤ n.", "keywords": ["k larger", "k bigger", "k greater", "k zero", "range of k"]},
            {"q": "Can values repeat?", "a": "Yes.", "keywords": ["duplicate", "repeat", "same value"]},
            {"q": "Can values be negative?", "a": "Yes.", "keywords": ["negative"]},
            {"q": "How many results should there be?", "a": "n - k + 1, one per window.", "keywords": ["how many results", "output length", "number of windows"]},
            {"q": "What's the input size?", "a": "Up to 100,000 elements.", "keywords": ["how large", "how big", "size", "constraints"]},
        ],
        "hint_ladder": [
            "When a new element enters the window, are there older elements that can never be the maximum again?",
            "Keep only candidates that could still become the maximum, in an order that makes the current maximum easy to read.",
            "Use a deque of indices with decreasing values: pop smaller values from the back, drop expired indices from the front.",
            "For each i: pop the back while nums[back] ≤ nums[i]; push i; pop the front if it is ≤ i - k; once i ≥ k - 1, record nums[front].",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "What about the sliding window median instead of the maximum?", "escalation": 2, "expectedAnswer": "Two heaps with lazy deletion, or an order-statistics tree; O(n log k)."},
            {"id": "fu2", "spoken": "The data is an infinite stream and k is huge. How would you bound memory?", "escalation": 3, "expectedAnswer": "Monotonic deque is bounded by k worst case; block-based sparse tables or approximate sketches."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Heap-based O(n log k) or deque with at most a direction hint.", "5": "Monotonic deque unaided with a crisp invariant."},
            "complexity": {"3": "Correct analysis of the chosen approach.", "5": "Explains amortised O(n) for the deque."},
        },
        "pitfalls": ["Recomputing max per window (O(nk))", "Storing values instead of indices (can't expire)", "Off-by-one on window start"],
        "signature": {"python": "window_max", "javascript": "windowMax", "params": ["nums", "k"], "compare": "exact"},
        "starter_code": {
            "python": "def window_max(nums: list[int], k: int) -> list[int]:\n    # Write your solution here\n    pass\n",
            "javascript": "function windowMax(nums, k) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Monotonic decreasing deque of indices.",
            "complexity": "O(n) amortised time, O(k) space",
            "python": (
                "def window_max(nums, k):\n"
                "    from collections import deque\n"
                "    dq, out = deque(), []\n"
                "    for i, x in enumerate(nums):\n"
                "        while dq and nums[dq[-1]] <= x:\n"
                "            dq.pop()\n"
                "        dq.append(i)\n"
                "        if dq[0] <= i - k:\n"
                "            dq.popleft()\n"
                "        if i >= k - 1:\n"
                "            out.append(nums[dq[0]])\n"
                "    return out\n"
            ),
        },
        "tests": [
            {"args": [[1, 3, -1, -3, 5, 3, 6, 7], 3], "visible": True},
            {"args": [[1], 1], "visible": True, "category": "edge"},
            {"args": [[9, 8, 7, 6, 5], 2], "visible": True},
            {"args": [[1, 2, 3, 4, 5], 5], "category": "edge"},
            {"args": [[4, 4, 4, 4], 2], "category": "edge"},
            {"args": [[-7, -8, 7, 5, 7, 1, 6, 0], 4], "category": "trap"},
            {"args": [[1, -1], 1]},
            {"gen": _window_max_large, "category": "large", "weight": 2},
        ],
    },
    # ── 11 ─────────────────────────────────────────────────────────────────
    {
        "id": "word_ladder",
        "title": "Shortest word ladder",
        "statement": (
            "Given a begin word, an end word and a word list, return the number of words in the shortest "
            "transformation sequence from begin to end, changing one letter at a time, where every intermediate "
            "word must be in the list. Return 0 if no sequence exists. The begin word counts as the first word."
        ),
        "constraints": ["All words have the same length (1–10)", "Up to 10^4 words", "Lowercase letters only"],
        "examples": [
            {"input": 'begin = "hit", end = "cog", words = ["hot","dot","dog","lot","log","cog"]', "output": "5 (hit → hot → dot → dog → cog)"},
        ],
        "difficulty": 5,
        "topics": ["graphs", "bfs", "strings"],
        "levels": ["L5", "L6"],
        "expected_minutes": 30,
        "optimal_complexity": {"time": "O(N · L · 26)", "space": "O(N · L)"},
        "clarifications": [
            {"q": "Does the end word have to be in the list?", "a": "Yes; if it isn't, return 0.", "keywords": ["end word in the list", "end word not", "target not in"]},
            {"q": "Is the begin word in the list?", "a": "It may or may not be; it doesn't need to be.", "keywords": ["begin word in", "start word in", "first word in"]},
            {"q": "Do I count words or steps?", "a": "Words, including the begin and end words.", "keywords": ["count words", "count steps", "number of transformations", "length of"]},
            {"q": "Are all words the same length?", "a": "Yes.", "keywords": ["same length", "different length"]},
            {"q": "Can the list contain duplicates?", "a": "No.", "keywords": ["duplicate", "repeat"]},
            {"q": "What if begin equals end?", "a": "That won't happen.", "keywords": ["begin equals", "same word", "begin is end"]},
        ],
        "hint_ladder": [
            "If you think of words as places and one-letter changes as roads, what kind of question is 'shortest sequence'?",
            "Shortest path in an unweighted graph suggests exploring level by level.",
            "Use BFS from the begin word; generate neighbours by trying all 26 letters in each position and checking a set.",
            "Put words in a set; BFS with (word, length); for each position and letter build the candidate, and if it's in the set, remove it and enqueue with length+1; return the length when you reach the end word.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "How could you make the search faster in practice?", "escalation": 2, "expectedAnswer": "Bidirectional BFS; wildcard pattern buckets."},
            {"id": "fu2", "spoken": "Return every shortest sequence, not just the length.", "escalation": 3, "expectedAnswer": "BFS to build parent map by levels, then DFS/backtrack paths."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "BFS with at most a direction hint.", "5": "BFS unaided plus bidirectional optimisation."},
            "complexity": {"3": "Correct O(N·L·26) analysis.", "5": "Compares neighbour generation strategies with numbers."},
        },
        "pitfalls": ["DFS (finds a path, not the shortest)", "Comparing every pair of words O(N^2·L)", "Not marking visited → revisits"],
        "signature": {"python": "ladder_length", "javascript": "ladderLength", "params": ["begin", "end", "words"], "compare": "exact"},
        "starter_code": {
            "python": "def ladder_length(begin: str, end: str, words: list[str]) -> int:\n    # Write your solution here\n    pass\n",
            "javascript": "function ladderLength(begin, end, words) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "BFS over one-letter neighbours using a word set.",
            "complexity": "O(N·L·26) time, O(N·L) space",
            "python": (
                "def ladder_length(begin, end, words):\n"
                "    from collections import deque\n"
                "    pool = set(words)\n"
                "    if end not in pool:\n"
                "        return 0\n"
                "    q = deque([(begin, 1)])\n"
                "    pool.discard(begin)\n"
                "    while q:\n"
                "        w, d = q.popleft()\n"
                "        if w == end:\n"
                "            return d\n"
                "        for i in range(len(w)):\n"
                "            for c in 'abcdefghijklmnopqrstuvwxyz':\n"
                "                nxt = w[:i] + c + w[i+1:]\n"
                "                if nxt in pool:\n"
                "                    pool.remove(nxt)\n"
                "                    q.append((nxt, d + 1))\n"
                "    return 0\n"
            ),
        },
        "tests": [
            {"args": ["hit", "cog", ["hot", "dot", "dog", "lot", "log", "cog"]], "visible": True},
            {"args": ["hit", "cog", ["hot", "dot", "dog", "lot", "log"]], "visible": True, "category": "edge"},
            {"args": ["a", "c", ["a", "b", "c"]], "visible": True, "category": "edge"},
            {"args": ["hot", "dog", ["hot", "dog"]], "category": "trap"},
            {"args": ["lost", "cost", ["most", "fist", "lost", "cost", "fish"]]},
            {"args": ["red", "tax", ["ted", "tex", "red", "tax", "tad", "den", "rex", "pee"]]},
            {"gen": _ladder_large, "category": "large", "weight": 2},
        ],
    },
]

# Local addition: role families each general problem also suits (constants.ROLE_FAMILIES).
# "general" comes first so that, at the same difficulty, a problem written for the
# role (role_coding.py, its family first) is preferred over one that merely suits
# it (problem_bank.choose_from_pool ranks by the family's position in `roles`).
_ROLE_TAGS = {
    "valid_brackets": ["general", "frontend"],
    "merge_intervals": ["general", "backend", "data"],
    "top_k_frequent": ["general", "data", "ml"],
    "meeting_rooms": ["general", "platform", "backend"],
    "lru_cache": ["general", "backend", "platform"],
    "course_order": ["general", "platform", "data"],
    "sliding_window_max": ["general", "quant", "data"],
}
for _problem in CODING_PROBLEMS:
    _problem.setdefault("roles", _ROLE_TAGS.get(_problem["id"], []))
