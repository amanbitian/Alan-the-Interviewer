"""Local addition — general coding problems for the topics a hiring team can ask
for (constants.CODING_TOPICS) that the original bank did not cover: dynamic
programming, backtracking, trees, greedy, two pointers and binary search.

Same contract as coding.py: expected values come from the Python reference at
seed time; every problem also has a JavaScript reference, and
tests/test_topic_coding_bank.py runs both through the sandbox on every test.
Roles are "general": with no topic chosen these rank after role-specific
problems; with a topic chosen they are picked first for that topic.

Trees are given as level-order lists with None (null in JavaScript) for a
missing child, e.g. [3, 9, 20, None, None, 15, 7].
"""
from __future__ import annotations

import random
from typing import Any


def _rng(seed: int) -> random.Random:
    return random.Random(seed)


def _problem(*, id, title, statement, constraints, examples, difficulty, topics, levels, minutes, complexity,
             clarifications, hints, follow_ups, pitfalls, py_name, js_name, params, compare, py_sig, js_args,
             approach, ref_py, ref_js, tests, anchors=None) -> dict[str, Any]:
    """One bank entry with the boilerplate filled in."""
    return {
        "id": id, "title": title, "statement": statement, "constraints": constraints, "examples": examples,
        "difficulty": difficulty, "topics": topics, "levels": levels, "roles": ["general"],
        "expected_minutes": minutes, "optimal_complexity": complexity,
        "clarifications": [{"q": q, "a": a, "keywords": k} for q, a, k in clarifications],
        "hint_ladder": hints,
        "follow_ups": [{"id": f"fu{i + 1}", "spoken": s, "escalation": e, "expectedAnswer": x}
                       for i, (s, e, x) in enumerate(follow_ups)],
        "rubric_anchors": anchors or {
            "problem_solving": {"3": "Reaches the intended approach with at most a direction hint.",
                                "5": "Unaided, and handles the harder follow-up cleanly."},
            "verification": {"3": "Tests the main edge case unprompted.", "5": "Tests edge, trap and size cases."},
        },
        "pitfalls": pitfalls,
        "signature": {"python": py_name, "javascript": js_name, "params": params, "compare": compare},
        "starter_code": {
            "python": f"def {py_name}({py_sig}:\n    # Write your solution here\n    pass\n",
            "javascript": f"function {js_name}({js_args}) {{\n  // Write your solution here\n}}\n",
        },
        "reference_solution": {"approach": approach, "complexity": complexity.get("time", ""), "python": ref_py,
                               "javascript": ref_js},
        "tests": tests,
    }


# ── large-case generators ────────────────────────────────────────────────────
def _lis_large():
    r = _rng(201)
    return [[r.randint(-10**9, 10**9) for _ in range(60000)]]


def _coins_large():
    return [[7, 13, 29, 31, 53, 97], 9973]


def _edit_large():
    r = _rng(203)
    a = "".join(r.choice("acgt") for _ in range(700))
    b = "".join(r.choice("acgt") for _ in range(700))
    return [a, b]


def _trade_large():
    r = _rng(205)
    return [[r.randint(1, 10**4) for _ in range(20000)], 6]


def _water_large():
    r = _rng(207)
    return [[r.randint(0, 10**4) for _ in range(80000)]]


def _ship_large():
    r = _rng(209)
    return [[r.randint(1, 500) for _ in range(50000)], 37]


def _first_large():
    r = _rng(211)
    nums = sorted(r.randint(0, 2000) for _ in range(100000))
    return [nums, nums[54321]]


def _depth_large():
    # a long left spine (depth 2000) as a level-order list would be huge; a complete tree of 2^15-1 nodes instead
    return [list(range(1, 2 ** 15))]


def _three_large():
    r = _rng(213)
    return [[r.randint(-500, 500) for _ in range(900)]]


TREE_HELPER_PY = (
    "def _build(values):\n"
    "    if not values or values[0] is None:\n"
    "        return None\n"
    "    nodes = [None if v is None else {'v': v, 'l': None, 'r': None} for v in values]\n"
    "    kids = iter(nodes[1:])\n"
    "    for node in nodes:\n"
    "        if node is None:\n"
    "            continue\n"
    "        node['l'] = next(kids, None)\n"
    "        node['r'] = next(kids, None)\n"
    "    return nodes[0]\n"
)
TREE_HELPER_JS = (
    "function build(values) {\n"
    "  if (!values.length || values[0] === null) return null;\n"
    "  const nodes = values.map((v) => (v === null ? null : { v, l: null, r: null }));\n"
    "  let k = 1;\n"
    "  for (const node of nodes) {\n"
    "    if (!node) continue;\n"
    "    node.l = k < nodes.length ? nodes[k] : null; k++;\n"
    "    node.r = k < nodes.length ? nodes[k] : null; k++;\n"
    "  }\n"
    "  return nodes[0];\n"
    "}\n"
)
TREE_NOTE = ("The tree is given as a level-order list: the root, then each present node's left and right "
             "child in turn, with None (null in JavaScript) for a missing child.")

TOPIC_CODING_PROBLEMS: list[dict[str, Any]] = [
    # ══ dynamic programming ══════════════════════════════════════════════════
    _problem(
        id="min_cost_stairs", title="Cheapest way up the stairs",
        statement=("cost[i] is the price of standing on step i. You start on step 0 or step 1, and from each step you "
                   "climb one or two steps, paying the price of every step you stand on. Return the least you can pay "
                   "to get past the last step."),
        constraints=["2 ≤ n ≤ 10^5", "0 ≤ cost[i] ≤ 1000"],
        examples=[{"input": "cost = [10, 15, 20]", "output": "15"}, {"input": "cost = [1, 100, 1, 1, 1, 100, 1, 1, 100, 1]", "output": "6"}],
        difficulty=2, topics=["dynamic_programming", "arrays"], levels=["L3", "L4"], minutes=15,
        complexity={"time": "O(n)", "space": "O(1)"},
        clarifications=[("Do I pay for the step I start on?", "Yes, every step you stand on is paid, including the first.", ["start", "first step", "pay for"]),
                        ("Is the top a step I pay for?", "No, the top is past the last step and costs nothing.", ["top", "last step", "past the end"]),
                        ("Can I climb more than two steps?", "No, one or two at a time.", ["three", "more than two", "jump"]),
                        ("Can a cost be zero?", "Yes.", ["zero", "free"])],
        hints=["What is the cheapest way to arrive at step i?",
               "You arrive at step i from step i-1 or step i-2.",
               "best[i] = cost[i] + min(best[i-1], best[i-2]); the answer is min(best[n-1], best[n-2]).",
               "Keep only the last two values: walk the array updating two running minimums."],
        follow_ups=[("Can you do it in constant extra space?", 1, "Two rolling variables."),
                    ("Now you may also climb three steps at a time. What changes?", 2, "Look back three values; keep three rolling variables."),
                    ("Return the steps you stood on, not just the cost.", 2, "Store the choice per step and walk back from the end.")],
        pitfalls=["Recursion without memoization (exponential)", "Forgetting you can start on step 1", "Paying for the top"],
        py_name="min_cost_stairs", js_name="minCostStairs", params=["cost"], compare="exact",
        py_sig="cost: list[int]) -> int", js_args="cost",
        approach="Rolling DP over the last two steps.",
        ref_py=("def min_cost_stairs(cost):\n"
                "    a, b = cost[0], cost[1]\n"
                "    for c in cost[2:]:\n"
                "        a, b = b, c + min(a, b)\n"
                "    return min(a, b)\n"),
        ref_js=("function minCostStairs(cost) {\n"
                "  let a = cost[0], b = cost[1];\n"
                "  for (let i = 2; i < cost.length; i++) [a, b] = [b, cost[i] + Math.min(a, b)];\n"
                "  return Math.min(a, b);\n"
                "}\n"),
        tests=[{"args": [[10, 15, 20]], "visible": True}, {"args": [[1, 100, 1, 1, 1, 100, 1, 1, 100, 1]], "visible": True},
               {"args": [[0, 0]], "category": "edge"}, {"args": [[5, 1]], "category": "edge"},
               {"args": [[1, 2, 100, 2, 1]], "category": "trap"}, {"args": [[3, 7, 2, 9, 4, 4, 8, 1]]}],
    ),
    _problem(
        id="fewest_coins", title="Fewest coins for an amount",
        statement=("Given coin values (unlimited coins of each) and an amount, return the fewest coins that add up "
                   "to exactly the amount, or -1 if it cannot be made."),
        constraints=["1 ≤ coins ≤ 12", "1 ≤ coin ≤ 10^4", "0 ≤ amount ≤ 10^4"],
        examples=[{"input": "coins = [1, 2, 5], amount = 11", "output": "3  (5 + 5 + 1)"}, {"input": "coins = [2], amount = 3", "output": "-1"}],
        difficulty=3, topics=["dynamic_programming"], levels=["L3", "L4", "L5"], minutes=20,
        complexity={"time": "O(amount × coins)", "space": "O(amount)"},
        clarifications=[("Can I use a coin more than once?", "Yes, as many times as you like.", ["more than once", "reuse", "unlimited"]),
                        ("What if the amount is zero?", "Zero coins.", ["zero", "amount 0"]),
                        ("What if it cannot be made?", "Return -1.", ["cannot", "impossible", "not possible"]),
                        ("Does taking the biggest coin first work?", "Not always; that is for you to check.", ["greedy", "biggest first", "largest coin"])],
        hints=["Why does always taking the largest coin fail for some coin sets?",
               "Think about the best answer for every smaller amount first.",
               "best[x] = 1 + min(best[x - c]) over coins c ≤ x, with best[0] = 0.",
               "Fill an array of size amount+1 with infinity, set best[0]=0, loop amounts and coins; return -1 if still infinite."],
        follow_ups=[("Count the number of different ways to make the amount instead.", 2, "Loop coins outer, amounts inner, ways[x] += ways[x-c]."),
                    ("The amount is a billion but the coins are few and small. Any idea?", 3, "Periodicity/large coin multiples; BFS on remainders modulo the largest coin.")],
        pitfalls=["Greedy largest-coin-first", "Recursion without memoization", "Returning infinity instead of -1"],
        py_name="fewest_coins", js_name="fewestCoins", params=["coins", "amount"], compare="exact",
        py_sig="coins: list[int], amount: int) -> int", js_args="coins, amount",
        approach="Unbounded-knapsack DP over amounts.",
        ref_py=("def fewest_coins(coins, amount):\n"
                "    inf = float('inf')\n"
                "    best = [0] + [inf] * amount\n"
                "    for x in range(1, amount + 1):\n"
                "        for c in coins:\n"
                "            if c <= x and best[x - c] + 1 < best[x]:\n"
                "                best[x] = best[x - c] + 1\n"
                "    return -1 if best[amount] == inf else best[amount]\n"),
        ref_js=("function fewestCoins(coins, amount) {\n"
                "  const best = new Array(amount + 1).fill(Infinity); best[0] = 0;\n"
                "  for (let x = 1; x <= amount; x++) for (const c of coins) if (c <= x && best[x - c] + 1 < best[x]) best[x] = best[x - c] + 1;\n"
                "  return best[amount] === Infinity ? -1 : best[amount];\n"
                "}\n"),
        tests=[{"args": [[1, 2, 5], 11], "visible": True}, {"args": [[2], 3], "visible": True, "category": "edge"},
               {"args": [[1], 0], "category": "edge"}, {"args": [[1, 3, 4], 6], "category": "trap"},
               {"args": [[186, 419, 83, 408], 6249]}, {"gen": _coins_large, "category": "large", "weight": 2}],
    ),
    _problem(
        id="longest_increasing_subsequence", title="Longest increasing subsequence",
        statement=("Return the length of the longest strictly increasing subsequence of nums (the elements keep their "
                   "order but need not be next to each other)."),
        constraints=["0 ≤ n ≤ 10^5", "-10^9 ≤ nums[i] ≤ 10^9"],
        examples=[{"input": "[10, 9, 2, 5, 3, 7, 101, 18]", "output": "4  (2, 3, 7, 18)"}, {"input": "[7, 7, 7]", "output": "1"}],
        difficulty=4, topics=["dynamic_programming", "binary_search"], levels=["L4", "L5", "L6"], minutes=30,
        complexity={"time": "O(n log n)", "space": "O(n)"},
        clarifications=[("Strictly increasing, or can values repeat?", "Strictly increasing.", ["strictly", "equal", "repeat", "non-decreasing"]),
                        ("Must the elements be next to each other?", "No, only in order.", ["contiguous", "adjacent", "next to"]),
                        ("Do I return the sequence?", "Just its length.", ["return the sequence", "which elements"]),
                        ("How big can the input be?", "Up to 100,000 numbers, so O(n^2) is too slow.", ["how big", "size", "constraints", "n squared"])],
        hints=["The O(n^2) DP works; what makes it too slow here?",
               "Keep, for each length, the smallest possible tail value of an increasing subsequence of that length.",
               "Those tails are sorted, so you can binary-search where each number goes.",
               "For each x: find the first tail ≥ x (bisect_left); replace it, or append if none. The answer is the number of tails."],
        follow_ups=[("Return one actual longest subsequence.", 3, "Store predecessor indices when placing each element; walk back from the last tail."),
                    ("Count how many longest increasing subsequences there are.", 3, "O(n^2) DP with lengths and counts, or BIT over values.")],
        pitfalls=["O(n^2) on 10^5 elements", "bisect_right (allows equal values)", "Thinking the tails array is the subsequence"],
        py_name="lis_length", js_name="lisLength", params=["nums"], compare="exact",
        py_sig="nums: list[int]) -> int", js_args="nums",
        approach="Patience sorting: smallest tail per length, binary search per element.",
        ref_py=("def lis_length(nums):\n"
                "    import bisect\n"
                "    tails = []\n"
                "    for x in nums:\n"
                "        i = bisect.bisect_left(tails, x)\n"
                "        if i == len(tails):\n"
                "            tails.append(x)\n"
                "        else:\n"
                "            tails[i] = x\n"
                "    return len(tails)\n"),
        ref_js=("function lisLength(nums) {\n"
                "  const tails = [];\n"
                "  for (const x of nums) {\n"
                "    let lo = 0, hi = tails.length;\n"
                "    while (lo < hi) { const m = (lo + hi) >> 1; if (tails[m] < x) lo = m + 1; else hi = m; }\n"
                "    tails[lo] = x;\n"
                "  }\n"
                "  return tails.length;\n"
                "}\n"),
        tests=[{"args": [[10, 9, 2, 5, 3, 7, 101, 18]], "visible": True}, {"args": [[7, 7, 7]], "visible": True, "category": "trap"},
               {"args": [[]], "category": "edge"}, {"args": [[5, 4, 3, 2, 1]], "category": "edge"},
               {"args": [[0, 8, 4, 12, 2, 10, 6, 14, 1, 9, 5, 13, 3, 11, 7, 15]]}, {"gen": _lis_large, "category": "large", "weight": 2}],
    ),
    _problem(
        id="edit_distance", title="Edit distance between two strings",
        statement=("Return the fewest single-character edits (insert, delete or replace a character) that turn string "
                   "a into string b."),
        constraints=["0 ≤ len(a), len(b) ≤ 1000", "lowercase letters"],
        examples=[{"input": "a = \"horse\", b = \"ros\"", "output": "3"}, {"input": "a = \"\", b = \"abc\"", "output": "3"}],
        difficulty=4, topics=["dynamic_programming", "strings"], levels=["L4", "L5", "L6"], minutes=30,
        complexity={"time": "O(n·m)", "space": "O(min(n, m))"},
        clarifications=[("Which edits are allowed?", "Insert, delete or replace one character; each costs 1.", ["which edits", "operations", "swap"]),
                        ("Is swapping two letters one edit?", "No, only insert, delete and replace.", ["swap", "transpose"]),
                        ("Can a string be empty?", "Yes.", ["empty"]),
                        ("Is it case-sensitive?", "Inputs are lowercase.", ["case", "uppercase"])],
        hints=["Look at the last characters of both strings. What are the choices?",
               "Define d[i][j] = edits to turn the first i chars of a into the first j chars of b.",
               "If a[i-1] == b[j-1], d[i][j] = d[i-1][j-1]; else 1 + min(d[i-1][j], d[i][j-1], d[i-1][j-1]).",
               "Fill the table row by row with d[0][j] = j and d[i][0] = i; you only need the previous row."],
        follow_ups=[("Return the list of edits, not just the count.", 2, "Keep the full table and walk back from the corner."),
                    ("You only need to know if the distance is at most k. Faster?", 3, "Band of width 2k+1 around the diagonal: O(n·k).")],
        pitfalls=["Plain recursion (exponential)", "Off-by-one in the base row and column", "Full O(n·m) memory when one row suffices"],
        py_name="edit_distance", js_name="editDistance", params=["a", "b"], compare="exact",
        py_sig="a: str, b: str) -> int", js_args="a, b",
        approach="Levenshtein DP with one rolling row.",
        ref_py=("def edit_distance(a, b):\n"
                "    prev = list(range(len(b) + 1))\n"
                "    for i, ca in enumerate(a, 1):\n"
                "        cur = [i] + [0] * len(b)\n"
                "        for j, cb in enumerate(b, 1):\n"
                "            cur[j] = prev[j - 1] if ca == cb else 1 + min(prev[j], cur[j - 1], prev[j - 1])\n"
                "        prev = cur\n"
                "    return prev[len(b)]\n"),
        ref_js=("function editDistance(a, b) {\n"
                "  let prev = Array.from({ length: b.length + 1 }, (_, j) => j);\n"
                "  for (let i = 1; i <= a.length; i++) {\n"
                "    const cur = [i];\n"
                "    for (let j = 1; j <= b.length; j++) cur[j] = a[i - 1] === b[j - 1] ? prev[j - 1] : 1 + Math.min(prev[j], cur[j - 1], prev[j - 1]);\n"
                "    prev = cur;\n"
                "  }\n"
                "  return prev[b.length];\n"
                "}\n"),
        tests=[{"args": ["horse", "ros"], "visible": True}, {"args": ["", "abc"], "visible": True, "category": "edge"},
               {"args": ["same", "same"], "category": "edge"}, {"args": ["intention", "execution"]},
               {"args": ["ab", "ba"], "category": "trap"}, {"gen": _edit_large, "category": "large", "weight": 2}],
    ),
    _problem(
        id="max_profit_k_trades", title="Best profit with at most k trades",
        statement=("prices[i] is a stock's price on day i. You may complete at most k trades (buy, then sell later); "
                   "you hold at most one share at a time and must sell before buying again. Return the maximum profit."),
        constraints=["0 ≤ n ≤ 2·10^4", "0 ≤ k ≤ 100", "1 ≤ price ≤ 10^4"],
        examples=[{"input": "prices = [3, 2, 6, 5, 0, 3], k = 2", "output": "7  (buy 2 sell 6, buy 0 sell 3)"}],
        difficulty=5, topics=["dynamic_programming"], levels=["L5", "L6"], minutes=35,
        complexity={"time": "O(n·k)", "space": "O(k)"},
        clarifications=[("Can I buy and sell on the same day?", "That earns nothing, so it does not matter.", ["same day"]),
                        ("Can I hold more than one share?", "No, at most one at a time.", ["more than one", "several shares", "hold"]),
                        ("What if k is larger than the number of days?", "Then trades are effectively unlimited.", ["k larger", "unlimited", "many trades"]),
                        ("Can profit be negative?", "No; you can always choose not to trade, giving 0.", ["negative", "loss"])],
        hints=["What do you need to know at the end of each day?",
               "Track, for each number of trades used, the best cash while holding and while not holding.",
               "hold[j] = max(hold[j], free[j-1] - price); free[j] = max(free[j], hold[j] + price).",
               "Loop days, then j from 1..k; when k ≥ n/2, just sum every rising step."],
        follow_ups=[("Add a fee on every trade. What changes?", 2, "Subtract the fee when selling (or buying) in the transition."),
                    ("Add a one-day cooldown after selling.", 3, "Use the 'free' value from two days ago when buying.")],
        pitfalls=["Greedy on the k biggest rises (overlapping trades)", "O(n²·k)", "Not handling large k"],
        py_name="max_profit", js_name="maxProfit", params=["prices", "k"], compare="exact",
        py_sig="prices: list[int], k: int) -> int", js_args="prices, k",
        approach="State DP over trades used: holding / not holding.",
        ref_py=("def max_profit(prices, k):\n"
                "    n = len(prices)\n"
                "    if n < 2 or k == 0:\n"
                "        return 0\n"
                "    if k >= n // 2:\n"
                "        return sum(max(0, b - a) for a, b in zip(prices, prices[1:]))\n"
                "    hold = [-10**18] * (k + 1)\n"
                "    free = [0] * (k + 1)\n"
                "    for p in prices:\n"
                "        for j in range(1, k + 1):\n"
                "            hold[j] = max(hold[j], free[j - 1] - p)\n"
                "            free[j] = max(free[j], hold[j] + p)\n"
                "    return free[k]\n"),
        ref_js=("function maxProfit(prices, k) {\n"
                "  const n = prices.length;\n"
                "  if (n < 2 || k === 0) return 0;\n"
                "  if (k >= Math.floor(n / 2)) { let s = 0; for (let i = 1; i < n; i++) s += Math.max(0, prices[i] - prices[i - 1]); return s; }\n"
                "  const hold = new Array(k + 1).fill(-1e18), free = new Array(k + 1).fill(0);\n"
                "  for (const p of prices) for (let j = 1; j <= k; j++) { hold[j] = Math.max(hold[j], free[j - 1] - p); free[j] = Math.max(free[j], hold[j] + p); }\n"
                "  return free[k];\n"
                "}\n"),
        tests=[{"args": [[3, 2, 6, 5, 0, 3], 2], "visible": True}, {"args": [[], 3], "visible": True, "category": "edge"},
               {"args": [[5, 4, 3, 2], 2], "category": "edge"}, {"args": [[1, 2, 4, 2, 5, 7, 2, 4, 9, 0], 2], "category": "trap"},
               {"args": [[1, 3, 2, 8, 4, 9], 100]}, {"gen": _trade_large, "category": "large", "weight": 2}],
    ),
    # ══ backtracking ═════════════════════════════════════════════════════════
    _problem(
        id="all_subsets", title="All subsets",
        statement="Given a list of distinct integers, return every subset (including the empty one), in any order.",
        constraints=["0 ≤ n ≤ 12", "values are distinct"],
        examples=[{"input": "[1, 2, 3]", "output": "[[], [1], [2], [3], [1,2], [1,3], [2,3], [1,2,3]] in any order"}],
        difficulty=2, topics=["backtracking", "arrays"], levels=["L3", "L4"], minutes=15,
        complexity={"time": "O(n·2^n)", "space": "O(n) besides the output"},
        clarifications=[("Does the order of subsets matter?", "No, any order, and any order inside each subset.", ["order", "sorted"]),
                        ("Is the empty set included?", "Yes.", ["empty"]),
                        ("Can values repeat?", "No, they are distinct.", ["duplicate", "repeat"]),
                        ("How large can the list be?", "Up to 12 values.", ["how large", "size", "how many"])],
        hints=["For each value, what are the two choices?",
               "Each value is either in a subset or not, so there are 2^n subsets.",
               "Recurse over positions: once skipping the value, once taking it.",
               "Backtrack with a current list: at index i, recurse without nums[i], then append it, recurse, and pop."],
        follow_ups=[("Now the input can contain duplicates and you must not repeat a subset.", 2, "Sort; skip a value equal to the previous one at the same depth."),
                    ("How would you list them with a bitmask instead?", 1, "Loop mask 0..2^n-1; bit i set means nums[i] is in.")],
        pitfalls=["Appending the shared list instead of a copy", "Missing the empty set"],
        py_name="all_subsets", js_name="allSubsets", params=["nums"], compare="unordered_nested",
        py_sig="nums: list[int]) -> list[list[int]]", js_args="nums",
        approach="Include/exclude backtracking.",
        ref_py=("def all_subsets(nums):\n"
                "    out = []\n"
                "    def go(i, cur):\n"
                "        if i == len(nums):\n"
                "            out.append(list(cur))\n"
                "            return\n"
                "        go(i + 1, cur)\n"
                "        cur.append(nums[i])\n"
                "        go(i + 1, cur)\n"
                "        cur.pop()\n"
                "    go(0, [])\n"
                "    return out\n"),
        ref_js=("function allSubsets(nums) {\n"
                "  const out = [];\n"
                "  const go = (i, cur) => { if (i === nums.length) { out.push([...cur]); return; } go(i + 1, cur); cur.push(nums[i]); go(i + 1, cur); cur.pop(); };\n"
                "  go(0, []);\n"
                "  return out;\n"
                "}\n"),
        tests=[{"args": [[1, 2, 3]], "visible": True}, {"args": [[]], "visible": True, "category": "edge"},
               {"args": [[5]], "category": "edge"}, {"args": [[-1, 0, 1, 2]]}, {"args": [[9, 3, 7, 1, 5]], "category": "trap"}],
    ),
    _problem(
        id="combination_sum", title="Combinations that add up to a target",
        statement=("Given distinct positive integers and a target, return every unique combination whose values add up "
                   "to the target. A value may be used any number of times. Combinations that differ only in order "
                   "are the same; return them in any order."),
        constraints=["1 ≤ candidates ≤ 30", "2 ≤ value ≤ 40", "1 ≤ target ≤ 40"],
        examples=[{"input": "candidates = [2, 3, 6, 7], target = 7", "output": "[[2, 2, 3], [7]]"}],
        difficulty=3, topics=["backtracking"], levels=["L3", "L4", "L5"], minutes=20,
        complexity={"time": "exponential in target / smallest value", "space": "O(target / smallest value)"},
        clarifications=[("Can I reuse a value?", "Yes, any number of times.", ["reuse", "more than once", "repeat"]),
                        ("Are [2, 3, 2] and [2, 2, 3] different?", "No, order does not matter; list each once.", ["order", "same combination", "duplicate combination"]),
                        ("What if nothing adds up?", "Return an empty list.", ["nothing", "none", "impossible"]),
                        ("Are the values sorted?", "Not necessarily.", ["sorted"])],
        hints=["How can you avoid producing the same combination in a different order?",
               "Only ever pick values at or after the current index.",
               "Recurse with (start index, remaining target); stop when the remainder goes below zero.",
               "Sort; for i from start: if c[i] > remaining break; push c[i], recurse with (i, remaining - c[i]), pop."],
        follow_ups=[("Each value may be used at most once, and the input may have duplicates.", 2, "Recurse with i+1 and skip equal neighbours at the same depth."),
                    ("Only count the combinations; the target is 10,000.", 3, "Unbounded-knapsack DP counting combinations (values outer loop).")],
        pitfalls=["Producing permutations of the same combination", "Not pruning when the value exceeds the remainder"],
        py_name="combination_sum", js_name="combinationSum", params=["candidates", "target"], compare="unordered_nested",
        py_sig="candidates: list[int], target: int) -> list[list[int]]", js_args="candidates, target",
        approach="Backtracking from a start index over sorted values.",
        ref_py=("def combination_sum(candidates, target):\n"
                "    vals = sorted(candidates)\n"
                "    out = []\n"
                "    def go(start, left, cur):\n"
                "        if left == 0:\n"
                "            out.append(list(cur))\n"
                "            return\n"
                "        for i in range(start, len(vals)):\n"
                "            if vals[i] > left:\n"
                "                break\n"
                "            cur.append(vals[i])\n"
                "            go(i, left - vals[i], cur)\n"
                "            cur.pop()\n"
                "    go(0, target, [])\n"
                "    return out\n"),
        ref_js=("function combinationSum(candidates, target) {\n"
                "  const vals = [...candidates].sort((a, b) => a - b), out = [];\n"
                "  const go = (start, left, cur) => {\n"
                "    if (left === 0) { out.push([...cur]); return; }\n"
                "    for (let i = start; i < vals.length && vals[i] <= left; i++) { cur.push(vals[i]); go(i, left - vals[i], cur); cur.pop(); }\n"
                "  };\n"
                "  go(0, target, []);\n"
                "  return out;\n"
                "}\n"),
        tests=[{"args": [[2, 3, 6, 7], 7], "visible": True}, {"args": [[2], 1], "visible": True, "category": "edge"},
               {"args": [[2, 3, 5], 8]}, {"args": [[7, 3, 2], 18], "category": "trap"}, {"args": [[8, 10, 12], 40]}],
    ),
    _problem(
        id="word_search", title="Find a word in a letter grid",
        statement=("Return true if the word can be traced in the grid by moving between horizontally or vertically "
                   "adjacent cells, using each cell at most once."),
        constraints=["1 ≤ rows, cols ≤ 8", "1 ≤ len(word) ≤ 15", "letters only"],
        examples=[{"input": "board = [\"ABCE\",\"SFCS\",\"ADEE\"], word = \"ABCCED\"", "output": "true"},
                  {"input": "same board, word = \"ABCB\"", "output": "false"}],
        difficulty=4, topics=["backtracking", "matrix", "dfs"], levels=["L4", "L5"], minutes=25,
        complexity={"time": "O(rows·cols·3^L)", "space": "O(L)"},
        clarifications=[("Can I move diagonally?", "No, only up, down, left and right.", ["diagonal"]),
                        ("Can I reuse a cell?", "No, each cell at most once in one path.", ["reuse", "same cell", "twice"]),
                        ("Is it case-sensitive?", "Yes.", ["case", "uppercase", "lowercase"]),
                        ("How is the grid given?", "As a list of equal-length strings, one per row.", ["format", "grid", "rows"])],
        hints=["From which cells could the word start?",
               "Try each matching cell and explore its neighbours for the next letter.",
               "Depth-first search that marks a cell as used on the way in and unmarks it on the way out.",
               "For each cell call dfs(r, c, 0): fail on bounds/mismatch/used; succeed at the last letter; mark, try 4 neighbours, unmark."],
        follow_ups=[("Find which of 10,000 words appear in the grid.", 3, "Build a trie of the words and do one DFS per cell walking the trie."),
                    ("How would you speed it up when the word has a letter the grid lacks?", 1, "Count letters first and reject early; start from the rarer end.")],
        pitfalls=["Forgetting to unmark the cell (backtrack)", "Reusing a cell", "Allowing diagonal moves"],
        py_name="word_search", js_name="wordSearch", params=["board", "word"], compare="exact",
        py_sig="board: list[str], word: str) -> bool", js_args="board, word",
        approach="DFS with backtracking from every cell.",
        ref_py=("def word_search(board, word):\n"
                "    rows, cols = len(board), len(board[0])\n"
                "    used = set()\n"
                "    def dfs(r, c, i):\n"
                "        if i == len(word):\n"
                "            return True\n"
                "        if r < 0 or c < 0 or r >= rows or c >= cols or (r, c) in used or board[r][c] != word[i]:\n"
                "            return False\n"
                "        used.add((r, c))\n"
                "        ok = dfs(r + 1, c, i + 1) or dfs(r - 1, c, i + 1) or dfs(r, c + 1, i + 1) or dfs(r, c - 1, i + 1)\n"
                "        used.discard((r, c))\n"
                "        return ok\n"
                "    return any(dfs(r, c, 0) for r in range(rows) for c in range(cols))\n"),
        ref_js=("function wordSearch(board, word) {\n"
                "  const rows = board.length, cols = board[0].length, used = new Set();\n"
                "  const dfs = (r, c, i) => {\n"
                "    if (i === word.length) return true;\n"
                "    if (r < 0 || c < 0 || r >= rows || c >= cols || used.has(r * cols + c) || board[r][c] !== word[i]) return false;\n"
                "    used.add(r * cols + c);\n"
                "    const ok = dfs(r + 1, c, i + 1) || dfs(r - 1, c, i + 1) || dfs(r, c + 1, i + 1) || dfs(r, c - 1, i + 1);\n"
                "    used.delete(r * cols + c);\n"
                "    return ok;\n"
                "  };\n"
                "  for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) if (dfs(r, c, 0)) return true;\n"
                "  return false;\n"
                "}\n"),
        tests=[{"args": [["ABCE", "SFCS", "ADEE"], "ABCCED"], "visible": True}, {"args": [["ABCE", "SFCS", "ADEE"], "ABCB"], "visible": True, "category": "trap"},
               {"args": [["A"], "A"], "category": "edge"}, {"args": [["AB", "CD"], "ACDB"]}, {"args": [["AB", "CD"], "AD"], "category": "trap"},
               {"args": [["AAAAAAAA"] * 8, "AAAAAAAAAAAAAB"], "category": "large", "weight": 2}],
    ),
    _problem(
        id="n_queens_count", title="Count the N-queens placements",
        statement="Return how many ways n queens can be placed on an n×n board so that no two attack each other.",
        constraints=["1 ≤ n ≤ 10"],
        examples=[{"input": "4", "output": "2"}, {"input": "1", "output": "1"}],
        difficulty=5, topics=["backtracking"], levels=["L5", "L6"], minutes=30,
        complexity={"time": "O(n!) with pruning", "space": "O(n)"},
        clarifications=[("How do queens attack?", "Along rows, columns and both diagonals.", ["attack", "diagonal", "move"]),
                        ("Do rotations count as different placements?", "Yes, every board counts.", ["rotation", "mirror", "symmetric"]),
                        ("How large can n be?", "Up to 10.", ["how large", "size", "n"]),
                        ("Do I return the boards?", "Only the count.", ["return the boards", "positions"])],
        hints=["How many queens can each row hold?",
               "Place one queen per row, choosing a column that is still safe.",
               "Track used columns and both diagonals (row+col and row-col) in sets.",
               "Recurse row by row; for each free column whose diagonals are free, mark all three, recurse, unmark; count at row n."],
        follow_ups=[("Use bitmasks to make it much faster.", 3, "Columns and diagonals as bit fields; available = ~(cols|d1|d2) & full; iterate lowest set bits."),
                    ("Return one valid board for n = 1000 quickly.", 3, "Known constructive patterns, or min-conflicts local search.")],
        pitfalls=["Checking the whole board for each placement (slow)", "Missing one of the diagonals"],
        py_name="n_queens", js_name="nQueens", params=["n"], compare="exact",
        py_sig="n: int) -> int", js_args="n",
        approach="Row-by-row backtracking with column and diagonal sets.",
        ref_py=("def n_queens(n):\n"
                "    cols, d1, d2 = set(), set(), set()\n"
                "    def go(r):\n"
                "        if r == n:\n"
                "            return 1\n"
                "        total = 0\n"
                "        for c in range(n):\n"
                "            if c in cols or r + c in d1 or r - c in d2:\n"
                "                continue\n"
                "            cols.add(c); d1.add(r + c); d2.add(r - c)\n"
                "            total += go(r + 1)\n"
                "            cols.discard(c); d1.discard(r + c); d2.discard(r - c)\n"
                "        return total\n"
                "    return go(0)\n"),
        ref_js=("function nQueens(n) {\n"
                "  const cols = new Set(), d1 = new Set(), d2 = new Set();\n"
                "  const go = (r) => {\n"
                "    if (r === n) return 1;\n"
                "    let total = 0;\n"
                "    for (let c = 0; c < n; c++) {\n"
                "      if (cols.has(c) || d1.has(r + c) || d2.has(r - c)) continue;\n"
                "      cols.add(c); d1.add(r + c); d2.add(r - c);\n"
                "      total += go(r + 1);\n"
                "      cols.delete(c); d1.delete(r + c); d2.delete(r - c);\n"
                "    }\n"
                "    return total;\n"
                "  };\n"
                "  return go(0);\n"
                "}\n"),
        tests=[{"args": [4], "visible": True}, {"args": [1], "visible": True, "category": "edge"},
               {"args": [2], "category": "edge"}, {"args": [3], "category": "trap"}, {"args": [6]}, {"args": [8]},
               {"args": [10], "category": "large", "weight": 2}],
    ),
    # ══ trees ════════════════════════════════════════════════════════════════
    _problem(
        id="tree_max_depth", title="Depth of a binary tree",
        statement="Return the number of nodes on the longest path from the root down to a leaf. " + TREE_NOTE,
        constraints=["0 ≤ nodes ≤ 10^5"],
        examples=[{"input": "[3, 9, 20, None, None, 15, 7]", "output": "3"}, {"input": "[]", "output": "0"}],
        difficulty=2, topics=["trees", "bfs"], levels=["L3", "L4"], minutes=15,
        complexity={"time": "O(n)", "space": "O(width) or O(height)"},
        clarifications=[("What is the depth of an empty tree?", "0.", ["empty", "no nodes"]),
                        ("Is depth counted in nodes or edges?", "In nodes: a single root has depth 1.", ["nodes or edges", "edges", "count"]),
                        ("How is the tree given?", "As a level-order list with None for missing children.", ["format", "how is the tree", "list"]),
                        ("Can the tree be very deep?", "It can be large, so avoid deep recursion limits.", ["deep", "recursion", "stack"])],
        hints=["How do you visit a tree level by level?",
               "Build the tree, or walk the level-order list directly with a queue.",
               "A breadth-first search that counts the levels gives the depth.",
               "Queue the root; while the queue is non-empty, process one whole level, enqueue children, add 1."],
        follow_ups=[("Return the minimum depth instead.", 1, "BFS and stop at the first leaf."),
                    ("Check whether the tree is height-balanced.", 2, "Post-order heights; fail if any subtree heights differ by more than 1.")],
        pitfalls=["Recursion depth limits on a skewed tree", "Counting edges instead of nodes"],
        py_name="max_depth", js_name="maxDepth", params=["values"], compare="exact",
        py_sig="values: list) -> int", js_args="values",
        approach="Level-by-level BFS over the built tree.",
        ref_py=(TREE_HELPER_PY +
                "def max_depth(values):\n"
                "    root = _build(values)\n"
                "    depth, level = 0, [root] if root else []\n"
                "    while level:\n"
                "        depth += 1\n"
                "        level = [k for n in level for k in (n['l'], n['r']) if k]\n"
                "    return depth\n"),
        ref_js=(TREE_HELPER_JS +
                "function maxDepth(values) {\n"
                "  const root = build(values);\n"
                "  let depth = 0, level = root ? [root] : [];\n"
                "  while (level.length) { depth++; level = level.flatMap((n) => [n.l, n.r].filter(Boolean)); }\n"
                "  return depth;\n"
                "}\n"),
        tests=[{"args": [[3, 9, 20, None, None, 15, 7]], "visible": True}, {"args": [[]], "visible": True, "category": "edge"},
               {"args": [[1]], "category": "edge"}, {"args": [[1, 2, None, 3, None, 4, None, 5]], "category": "trap"},
               {"args": [[1, 2, 3, 4, 5, 6, 7]]}, {"gen": _depth_large, "category": "large", "weight": 2}],
    ),
    _problem(
        id="tree_level_order", title="Binary tree, level by level",
        statement="Return the tree's values level by level: a list per level, left to right. " + TREE_NOTE,
        constraints=["0 ≤ nodes ≤ 10^4"],
        examples=[{"input": "[3, 9, 20, None, None, 15, 7]", "output": "[[3], [9, 20], [15, 7]]"}],
        difficulty=3, topics=["trees", "bfs", "queue"], levels=["L3", "L4", "L5"], minutes=20,
        complexity={"time": "O(n)", "space": "O(width)"},
        clarifications=[("Left to right within a level?", "Yes.", ["left to right", "order within"]),
                        ("What for an empty tree?", "An empty list.", ["empty"]),
                        ("Can values repeat?", "Yes.", ["repeat", "duplicate"]),
                        ("How is the tree given?", "Level-order list, None for missing children.", ["format", "how is the tree"])],
        hints=["Which data structure visits nodes in the order they were found?",
               "A queue gives breadth-first order.",
               "Process the queue one level at a time: take exactly the nodes that were in it when the level started.",
               "While the queue has nodes: size = len(queue); pop that many, collect their values, enqueue their children; append the list."],
        follow_ups=[("Return the levels in zigzag order (alternate direction).", 1, "Reverse every other level, or append left/right by parity."),
                    ("Return only the rightmost value of each level.", 1, "Last node of each level in the BFS.")],
        pitfalls=["Mixing levels by not tracking the level size", "Depth-first order instead of breadth-first"],
        py_name="level_order", js_name="levelOrder", params=["values"], compare="exact",
        py_sig="values: list) -> list[list[int]]", js_args="values",
        approach="BFS one level at a time.",
        ref_py=(TREE_HELPER_PY +
                "def level_order(values):\n"
                "    root = _build(values)\n"
                "    out, level = [], [root] if root else []\n"
                "    while level:\n"
                "        out.append([n['v'] for n in level])\n"
                "        level = [k for n in level for k in (n['l'], n['r']) if k]\n"
                "    return out\n"),
        ref_js=(TREE_HELPER_JS +
                "function levelOrder(values) {\n"
                "  const root = build(values), out = [];\n"
                "  let level = root ? [root] : [];\n"
                "  while (level.length) { out.push(level.map((n) => n.v)); level = level.flatMap((n) => [n.l, n.r].filter(Boolean)); }\n"
                "  return out;\n"
                "}\n"),
        tests=[{"args": [[3, 9, 20, None, None, 15, 7]], "visible": True}, {"args": [[]], "visible": True, "category": "edge"},
               {"args": [[1]], "category": "edge"}, {"args": [[1, 2, 3, None, 4, None, 5]], "category": "trap"},
               {"args": [[5, 5, 5, 5, None, None, 5]]}],
    ),
    _problem(
        id="lowest_common_ancestor", title="Lowest common ancestor",
        statement=("All values in the binary tree are distinct, and p and q are values in it. Return the value of their "
                   "lowest common ancestor: the deepest node that has both p and q in its subtree (a node is in its "
                   "own subtree). " + TREE_NOTE),
        constraints=["2 ≤ nodes ≤ 10^4", "values distinct", "p ≠ q, both present"],
        examples=[{"input": "[3,5,1,6,2,0,8,None,None,7,4], p = 5, q = 1", "output": "3"},
                  {"input": "same tree, p = 5, q = 4", "output": "5"}],
        difficulty=4, topics=["trees", "dfs"], levels=["L4", "L5", "L6"], minutes=25,
        complexity={"time": "O(n)", "space": "O(height)"},
        clarifications=[("Is it a binary search tree?", "No, a general binary tree.", ["search tree", "bst", "sorted"]),
                        ("Can a node be its own ancestor?", "Yes; if p is above q, the answer is p.", ["own ancestor", "itself", "above"]),
                        ("Are p and q always in the tree?", "Yes.", ["present", "missing", "not in the tree"]),
                        ("Can values repeat?", "No, values are distinct.", ["repeat", "duplicate"])],
        hints=["When is a node the answer?",
               "When p and q are found in different subtrees of it, or it is one of them and the other is below.",
               "A post-order search can return 'found p or q' upwards.",
               "dfs(node): if None or node is p or q, return node; l = dfs(left), r = dfs(right); return node if l and r else l or r."],
        follow_ups=[("What if it is a binary search tree?", 1, "Walk down from the root: go left if both are smaller, right if both larger, else stop."),
                    ("Answer a million LCA queries on the same tree.", 3, "Binary lifting or Euler tour + RMQ: O(log n) or O(1) per query.")],
        pitfalls=["Assuming a BST", "Searching root-to-p and root-to-q paths with lots of copying (fine but slower)"],
        py_name="lowest_common_ancestor", js_name="lowestCommonAncestor", params=["values", "p", "q"], compare="exact",
        py_sig="values: list, p: int, q: int) -> int", js_args="values, p, q",
        approach="Post-order search returning the found node upwards.",
        ref_py=(TREE_HELPER_PY +
                "def lowest_common_ancestor(values, p, q):\n"
                "    import sys\n"
                "    sys.setrecursionlimit(100000)\n"
                "    def dfs(n):\n"
                "        if n is None or n['v'] in (p, q):\n"
                "            return n\n"
                "        l, r = dfs(n['l']), dfs(n['r'])\n"
                "        return n if l and r else l or r\n"
                "    return dfs(_build(values))['v']\n"),
        ref_js=(TREE_HELPER_JS +
                "function lowestCommonAncestor(values, p, q) {\n"
                "  const dfs = (n) => { if (!n || n.v === p || n.v === q) return n; const l = dfs(n.l), r = dfs(n.r); return l && r ? n : l || r; };\n"
                "  return dfs(build(values)).v;\n"
                "}\n"),
        tests=[{"args": [[3, 5, 1, 6, 2, 0, 8, None, None, 7, 4], 5, 1], "visible": True},
               {"args": [[3, 5, 1, 6, 2, 0, 8, None, None, 7, 4], 5, 4], "visible": True, "category": "trap"},
               {"args": [[1, 2], 1, 2], "category": "edge"}, {"args": [[3, 5, 1, 6, 2, 0, 8, None, None, 7, 4], 7, 8]},
               {"args": [[1, 2, 3, None, 4, 5, 6, None, None, 7], 7, 6]}],
    ),
    # ══ greedy ═══════════════════════════════════════════════════════════════
    _problem(
        id="can_reach_end", title="Can you reach the last position?",
        statement=("jumps[i] is the farthest you can jump forward from position i. Starting at position 0, return true "
                   "if you can reach the last position."),
        constraints=["1 ≤ n ≤ 10^5", "0 ≤ jumps[i] ≤ 10^5"],
        examples=[{"input": "[2, 3, 1, 1, 4]", "output": "true"}, {"input": "[3, 2, 1, 0, 4]", "output": "false"}],
        difficulty=3, topics=["greedy", "arrays"], levels=["L3", "L4", "L5"], minutes=20,
        complexity={"time": "O(n)", "space": "O(1)"},
        clarifications=[("Must I jump the full distance?", "No, any distance up to jumps[i].", ["full", "exactly", "up to"]),
                        ("Can a value be zero?", "Yes; you cannot move from there.", ["zero", "stuck"]),
                        ("With one position, am I already there?", "Yes, return true.", ["one position", "single", "already"]),
                        ("Can I jump backwards?", "No, only forward.", ["backward", "back"])],
        hints=["Do you need to try every path?",
               "Track the farthest position you can reach so far.",
               "Walk left to right; if you ever stand beyond the farthest reachable position, you are stuck.",
               "farthest = 0; for i, j in enumerate: if i > farthest return false; farthest = max(farthest, i + j); return true."],
        follow_ups=[("Return the fewest jumps to reach the end.", 2, "Greedy BFS by layers: track the current layer's end and the next farthest."),
                    ("Why is the greedy choice safe here?", 2, "Reachable positions form a prefix; extending the farthest index never loses options.")],
        pitfalls=["Trying all paths (exponential)", "Off-by-one at the last index"],
        py_name="can_reach_end", js_name="canReachEnd", params=["jumps"], compare="exact",
        py_sig="jumps: list[int]) -> bool", js_args="jumps",
        approach="Greedy farthest-reach scan.",
        ref_py=("def can_reach_end(jumps):\n"
                "    far = 0\n"
                "    for i, j in enumerate(jumps):\n"
                "        if i > far:\n"
                "            return False\n"
                "        far = max(far, i + j)\n"
                "    return True\n"),
        ref_js=("function canReachEnd(jumps) {\n"
                "  let far = 0;\n"
                "  for (let i = 0; i < jumps.length; i++) { if (i > far) return false; far = Math.max(far, i + jumps[i]); }\n"
                "  return true;\n"
                "}\n"),
        tests=[{"args": [[2, 3, 1, 1, 4]], "visible": True}, {"args": [[3, 2, 1, 0, 4]], "visible": True, "category": "trap"},
               {"args": [[0]], "category": "edge"}, {"args": [[0, 1]], "category": "edge"}, {"args": [[1, 0, 1, 0]]},
               {"args": [[5, 0, 0, 0, 0, 0]]}],
    ),
    _problem(
        id="min_interval_removals", title="Fewest meetings to cancel",
        statement=("Given meetings as [start, end), return the fewest you must cancel so that none of the rest overlap. "
                   "Meetings that only touch (one ends when the next starts) do not overlap."),
        constraints=["0 ≤ n ≤ 10^5", "start < end"],
        examples=[{"input": "[[1,2],[2,3],[3,4],[1,3]]", "output": "1"}, {"input": "[[1,2],[1,2],[1,2]]", "output": "2"}],
        difficulty=3, topics=["greedy", "intervals", "sorting"], levels=["L3", "L4", "L5"], minutes=20,
        complexity={"time": "O(n log n)", "space": "O(1) besides sorting"},
        clarifications=[("Do touching meetings overlap?", "No: [1,2] and [2,3] can both stay.", ["touch", "end equals start", "back to back"]),
                        ("Are the meetings sorted?", "No.", ["sorted", "order"]),
                        ("Do I return which to cancel?", "Only how many.", ["which", "return the meetings"]),
                        ("Can two meetings be identical?", "Yes.", ["identical", "duplicate", "same"])],
        hints=["Which meetings are safest to keep?",
               "Keeping the meeting that ends earliest leaves the most room for the rest.",
               "Sort by end time and keep a meeting whenever it starts at or after the last kept end.",
               "Sort by end; kept = 0, last = -inf; for s, e: if s >= last: kept += 1, last = e; answer n - kept."],
        follow_ups=[("Why does sorting by start time fail?", 2, "An early-starting long meeting can block many short ones."),
                    ("How many rooms do you need to keep every meeting?", 2, "Sweep starts/ends or a min-heap of end times.")],
        pitfalls=["Sorting by start", "Treating touching meetings as overlapping"],
        py_name="min_removals", js_name="minRemovals", params=["meetings"], compare="exact",
        py_sig="meetings: list[list[int]]) -> int", js_args="meetings",
        approach="Earliest-end-first greedy.",
        ref_py=("def min_removals(meetings):\n"
                "    kept, last = 0, float('-inf')\n"
                "    for s, e in sorted(meetings, key=lambda m: m[1]):\n"
                "        if s >= last:\n"
                "            kept += 1\n"
                "            last = e\n"
                "    return len(meetings) - kept\n"),
        ref_js=("function minRemovals(meetings) {\n"
                "  let kept = 0, last = -Infinity;\n"
                "  for (const [s, e] of [...meetings].sort((a, b) => a[1] - b[1])) if (s >= last) { kept++; last = e; }\n"
                "  return meetings.length - kept;\n"
                "}\n"),
        tests=[{"args": [[[1, 2], [2, 3], [3, 4], [1, 3]]], "visible": True}, {"args": [[[1, 2], [1, 2], [1, 2]]], "visible": True},
               {"args": [[]], "category": "edge"}, {"args": [[[1, 100], [2, 3], [4, 5], [6, 7]]], "category": "trap"},
               {"args": [[[5, 9], [1, 4], [3, 6], [8, 10], [2, 3]]]}],
    ),
    # ══ two pointers ═════════════════════════════════════════════════════════
    _problem(
        id="three_sum_zero", title="Triplets that sum to zero",
        statement=("Return every unique triplet of values from nums that sums to zero. Each triplet uses three different "
                   "positions; triplets with the same values count once. Any order."),
        constraints=["0 ≤ n ≤ 3000", "-10^5 ≤ nums[i] ≤ 10^5"],
        examples=[{"input": "[-1, 0, 1, 2, -1, -4]", "output": "[[-1, -1, 2], [-1, 0, 1]]"}],
        difficulty=3, topics=["two_pointers", "sorting", "arrays"], levels=["L3", "L4", "L5"], minutes=25,
        complexity={"time": "O(n^2)", "space": "O(1) besides the output"},
        clarifications=[("Can a value be reused?", "Only if it appears at more than one position.", ["reuse", "same element", "twice"]),
                        ("Is [-1, 0, 1] the same as [0, 1, -1]?", "Yes; list each set of values once.", ["order", "duplicate triplet", "same values"]),
                        ("What order should the output be in?", "Any order.", ["output order", "sorted"]),
                        ("How large can the input be?", "Up to 3,000 numbers, so O(n^3) is too slow.", ["how large", "size", "n cubed"])],
        hints=["Can you reduce it to finding pairs?",
               "Fix the first value, then look for two values summing to its negative.",
               "Sort first; then a left and a right pointer find pairs in linear time.",
               "Sort; for i skip duplicates; l=i+1, r=n-1: move l up if sum<0, r down if sum>0; on a hit record and skip equal neighbours."],
        follow_ups=[("Now find the triplet whose sum is closest to a target.", 2, "Same sort + two pointers, tracking the closest sum."),
                    ("Generalize to k values summing to a target.", 3, "Recurse down to two-sum with pointers: O(n^(k-1)).")],
        pitfalls=["O(n^3) brute force", "Duplicate triplets", "Skipping duplicates incorrectly"],
        py_name="three_sum", js_name="threeSum", params=["nums"], compare="unordered_nested",
        py_sig="nums: list[int]) -> list[list[int]]", js_args="nums",
        approach="Sort, fix one value, two pointers for the rest.",
        ref_py=("def three_sum(nums):\n"
                "    a = sorted(nums)\n"
                "    out = []\n"
                "    for i in range(len(a) - 2):\n"
                "        if i and a[i] == a[i - 1]:\n"
                "            continue\n"
                "        l, r = i + 1, len(a) - 1\n"
                "        while l < r:\n"
                "            s = a[i] + a[l] + a[r]\n"
                "            if s < 0:\n"
                "                l += 1\n"
                "            elif s > 0:\n"
                "                r -= 1\n"
                "            else:\n"
                "                out.append([a[i], a[l], a[r]])\n"
                "                l += 1\n"
                "                while l < r and a[l] == a[l - 1]:\n"
                "                    l += 1\n"
                "                r -= 1\n"
                "    return out\n"),
        ref_js=("function threeSum(nums) {\n"
                "  const a = [...nums].sort((x, y) => x - y), out = [];\n"
                "  for (let i = 0; i < a.length - 2; i++) {\n"
                "    if (i && a[i] === a[i - 1]) continue;\n"
                "    let l = i + 1, r = a.length - 1;\n"
                "    while (l < r) {\n"
                "      const s = a[i] + a[l] + a[r];\n"
                "      if (s < 0) l++; else if (s > 0) r--;\n"
                "      else { out.push([a[i], a[l], a[r]]); l++; while (l < r && a[l] === a[l - 1]) l++; r--; }\n"
                "    }\n"
                "  }\n"
                "  return out;\n"
                "}\n"),
        tests=[{"args": [[-1, 0, 1, 2, -1, -4]], "visible": True}, {"args": [[]], "visible": True, "category": "edge"},
               {"args": [[0, 0, 0, 0]], "category": "trap"}, {"args": [[1, 2, 3]], "category": "edge"},
               {"args": [[-2, 0, 1, 1, 2, -1, -4, 3]]}, {"gen": _three_large, "category": "large", "weight": 2}],
    ),
    _problem(
        id="trapped_rain_water", title="Trapped rain water",
        statement=("heights[i] is the height of a wall of width 1. After rain, how many units of water are trapped "
                   "between the walls?"),
        constraints=["0 ≤ n ≤ 10^5", "0 ≤ heights[i] ≤ 10^5"],
        examples=[{"input": "[0,1,0,2,1,0,1,3,2,1,2,1]", "output": "6"}, {"input": "[4,2,0,3,2,5]", "output": "9"}],
        difficulty=4, topics=["two_pointers", "arrays"], levels=["L4", "L5", "L6"], minutes=30,
        complexity={"time": "O(n)", "space": "O(1)"},
        clarifications=[("Does water spill off the ends?", "Yes; the outside is open.", ["ends", "edges", "spill"]),
                        ("Are all walls width 1?", "Yes.", ["width"]),
                        ("Can a height be zero?", "Yes.", ["zero"]),
                        ("How large can the input be?", "Up to 100,000 walls.", ["how large", "size"])],
        hints=["How much water sits above one position?",
               "It is min(highest wall to its left, highest wall to its right) minus its own height.",
               "You can precompute left and right maxima, or walk two pointers inward.",
               "l, r at the ends with lmax, rmax: move the side with the lower max inward, adding max - height there."],
        follow_ups=[("Do it in O(1) extra space.", 2, "Two pointers, moving the side whose running max is smaller."),
                    ("The heights are a 2D map. How would you compute the water?", 3, "Min-heap from the border inward (Dijkstra-like).")],
        pitfalls=["O(n^2) scanning for maxima per position", "Counting water at the ends"],
        py_name="trapped_water", js_name="trappedWater", params=["heights"], compare="exact",
        py_sig="heights: list[int]) -> int", js_args="heights",
        approach="Two pointers with running maxima.",
        ref_py=("def trapped_water(heights):\n"
                "    l, r = 0, len(heights) - 1\n"
                "    lmax = rmax = total = 0\n"
                "    while l < r:\n"
                "        if heights[l] < heights[r]:\n"
                "            lmax = max(lmax, heights[l])\n"
                "            total += lmax - heights[l]\n"
                "            l += 1\n"
                "        else:\n"
                "            rmax = max(rmax, heights[r])\n"
                "            total += rmax - heights[r]\n"
                "            r -= 1\n"
                "    return total\n"),
        ref_js=("function trappedWater(heights) {\n"
                "  let l = 0, r = heights.length - 1, lmax = 0, rmax = 0, total = 0;\n"
                "  while (l < r) {\n"
                "    if (heights[l] < heights[r]) { lmax = Math.max(lmax, heights[l]); total += lmax - heights[l]; l++; }\n"
                "    else { rmax = Math.max(rmax, heights[r]); total += rmax - heights[r]; r--; }\n"
                "  }\n"
                "  return total;\n"
                "}\n"),
        tests=[{"args": [[0, 1, 0, 2, 1, 0, 1, 3, 2, 1, 2, 1]], "visible": True}, {"args": [[4, 2, 0, 3, 2, 5]], "visible": True},
               {"args": [[]], "category": "edge"}, {"args": [[5, 4, 3, 2, 1]], "category": "edge"},
               {"args": [[3, 0, 0, 0, 3]], "category": "trap"}, {"gen": _water_large, "category": "large", "weight": 2}],
    ),
    # ══ binary search ════════════════════════════════════════════════════════
    _problem(
        id="first_position", title="First position of a value",
        statement="nums is sorted ascending and may contain repeats. Return the index of the first occurrence of target, or -1.",
        constraints=["0 ≤ n ≤ 10^5"],
        examples=[{"input": "nums = [1, 2, 2, 2, 3], target = 2", "output": "1"}, {"input": "nums = [1, 3], target = 2", "output": "-1"}],
        difficulty=2, topics=["binary_search", "arrays"], levels=["L3", "L4"], minutes=15,
        complexity={"time": "O(log n)", "space": "O(1)"},
        clarifications=[("Can values repeat?", "Yes; return the first one.", ["repeat", "duplicate", "first"]),
                        ("What if it is missing?", "Return -1.", ["missing", "not found", "absent"]),
                        ("Is it sorted ascending?", "Yes.", ["sorted", "descending"]),
                        ("Can I just scan?", "It works, but aim for better than O(n).", ["scan", "linear", "loop"])],
        hints=["The array is sorted. What does that let you skip?",
               "Binary search, but do not stop at the first match you see.",
               "When you find the target, keep searching the left half.",
               "lo=0, hi=n: while lo<hi: mid; if nums[mid] < target: lo=mid+1 else hi=mid; check nums[lo] == target."],
        follow_ups=[("Return the first and last positions.", 1, "Two lower-bound searches: target and target+1."),
                    ("The array is rotated at an unknown point. Can you still search in O(log n)?", 3, "Decide which half is sorted at each step.")],
        pitfalls=["Stopping at any match", "Infinite loop with lo/hi updates", "Linear scan"],
        py_name="first_position", js_name="firstPosition", params=["nums", "target"], compare="exact",
        py_sig="nums: list[int], target: int) -> int", js_args="nums, target",
        approach="Lower-bound binary search.",
        ref_py=("def first_position(nums, target):\n"
                "    lo, hi = 0, len(nums)\n"
                "    while lo < hi:\n"
                "        mid = (lo + hi) // 2\n"
                "        if nums[mid] < target:\n"
                "            lo = mid + 1\n"
                "        else:\n"
                "            hi = mid\n"
                "    return lo if lo < len(nums) and nums[lo] == target else -1\n"),
        ref_js=("function firstPosition(nums, target) {\n"
                "  let lo = 0, hi = nums.length;\n"
                "  while (lo < hi) { const mid = (lo + hi) >> 1; if (nums[mid] < target) lo = mid + 1; else hi = mid; }\n"
                "  return lo < nums.length && nums[lo] === target ? lo : -1;\n"
                "}\n"),
        tests=[{"args": [[1, 2, 2, 2, 3], 2], "visible": True}, {"args": [[1, 3], 2], "visible": True, "category": "edge"},
               {"args": [[], 5], "category": "edge"}, {"args": [[7, 7, 7, 7], 7], "category": "trap"}, {"args": [[1, 2, 3], 4]},
               {"gen": _first_large, "category": "large", "weight": 2}],
    ),
    _problem(
        id="min_ship_capacity", title="Smallest truck that ships on time",
        statement=("Packages must ship in the given order. Each day one truck carries a run of consecutive packages whose "
                   "total weight is at most its capacity. Return the smallest capacity that ships everything within days."),
        constraints=["1 ≤ n ≤ 5·10^4", "1 ≤ weight ≤ 500", "1 ≤ days ≤ n"],
        examples=[{"input": "weights = [1,2,3,4,5,6,7,8,9,10], days = 5", "output": "15"}],
        difficulty=4, topics=["binary_search", "greedy"], levels=["L4", "L5", "L6"], minutes=25,
        complexity={"time": "O(n log(sum))", "space": "O(1)"},
        clarifications=[("Can the order change?", "No, packages ship in the given order.", ["order", "reorder", "sort"]),
                        ("Can a package be split?", "No.", ["split", "partial"]),
                        ("What is the smallest possible capacity?", "At least the heaviest package.", ["smallest", "lower bound", "heaviest"]),
                        ("Can the truck skip a day?", "It may, but you want to finish within the days.", ["skip", "idle"])],
        hints=["If a capacity works, does every larger capacity work too?",
               "Yes, so you can binary-search the capacity.",
               "For a given capacity, a greedy pass counts how many days it needs.",
               "lo = max(weights), hi = sum(weights); while lo < hi: mid; if days_needed(mid) <= days: hi = mid else lo = mid + 1."],
        follow_ups=[("Prove the greedy day count is optimal for a fixed capacity.", 2, "Filling each day as much as possible never increases the days needed (exchange)."),
                    ("Packages may now be reordered. Is it still easy?", 3, "Becomes bin packing (NP-hard); heuristics or approximations.")],
        pitfalls=["Linear search over capacities", "lo = 1 instead of the heaviest package", "Off-by-one in the binary search"],
        py_name="min_capacity", js_name="minCapacity", params=["weights", "days"], compare="exact",
        py_sig="weights: list[int], days: int) -> int", js_args="weights, days",
        approach="Binary search on capacity with a greedy feasibility check.",
        ref_py=("def min_capacity(weights, days):\n"
                "    def needed(cap):\n"
                "        d, load = 1, 0\n"
                "        for w in weights:\n"
                "            if load + w > cap:\n"
                "                d += 1\n"
                "                load = 0\n"
                "            load += w\n"
                "        return d\n"
                "    lo, hi = max(weights), sum(weights)\n"
                "    while lo < hi:\n"
                "        mid = (lo + hi) // 2\n"
                "        if needed(mid) <= days:\n"
                "            hi = mid\n"
                "        else:\n"
                "            lo = mid + 1\n"
                "    return lo\n"),
        ref_js=("function minCapacity(weights, days) {\n"
                "  const needed = (cap) => { let d = 1, load = 0; for (const w of weights) { if (load + w > cap) { d++; load = 0; } load += w; } return d; };\n"
                "  let lo = Math.max(...weights), hi = weights.reduce((a, b) => a + b, 0);\n"
                "  while (lo < hi) { const mid = Math.floor((lo + hi) / 2); if (needed(mid) <= days) hi = mid; else lo = mid + 1; }\n"
                "  return lo;\n"
                "}\n"),
        tests=[{"args": [[1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 5], "visible": True}, {"args": [[3, 2, 2, 4, 1, 4], 3], "visible": True},
               {"args": [[7], 1], "category": "edge"}, {"args": [[1, 2, 3, 1, 1], 4], "category": "trap"},
               {"args": [[10, 50, 100, 100, 50, 100, 100, 100], 5]}, {"gen": _ship_large, "category": "large", "weight": 2}],
    ),
]
