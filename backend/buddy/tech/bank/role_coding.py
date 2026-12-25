"""Local addition — role-specific coding problems.

The original bank (coding.py) is general algorithms only, so a quant developer,
a frontend developer and a platform engineer at the same level got the same
problem. These problems are framed in each role's own work and tagged with the
role families they suit (`roles`, constants.ROLE_FAMILIES); selection prefers a
problem tagged for the role at the right difficulty (problem_bank.select_problems).

Same contract as coding.py: tests give `args` only and the expected values are
computed from `reference_solution["python"]` at seed time. Every problem also
carries a JavaScript reference; tests/test_role_coding_bank.py runs both
references through the real harnesses and checks they agree on every test.
Outputs are integers, strings, lists or string-keyed objects, or ONE number
compared with a tolerance (`compare: "float"`), so Python and JavaScript
answers compare the same way.
"""
from __future__ import annotations

import random
from typing import Any


def _rng(seed: int) -> random.Random:
    return random.Random(seed)


# ── large-case generators (deterministic) ─────────────────────────────────────
def _vwap_large() -> list[Any]:
    r = _rng(101)
    return [[[round(r.uniform(90, 110), 2), r.randint(0, 500)] for _ in range(50000)]]


def _orders_large() -> list[Any]:
    r = _rng(103)
    out = []
    for i in range(6000):
        side = "B" if r.random() < 0.5 else "S"
        price = 100 + r.randint(-5, 5)
        out.append([i + 1, side, price, r.randint(1, 50)])
    return [out]


def _visible_large() -> list[Any]:
    r = _rng(105)
    heights = [r.randint(20, 80) for _ in range(60000)]
    total = sum(heights)
    queries = [r.randint(0, total - 1) for _ in range(30000)]
    return [heights, 600, queries, 3]


def _rate_large() -> list[Any]:
    r = _rng(107)
    reqs, t = [], 0
    for _ in range(60000):
        t += r.randint(0, 2)
        reqs.append([t, f"c{r.randint(1, 40)}"])
    return [reqs, 5, 10]


def _ring_large() -> list[Any]:
    r = _rng(109)
    positions = r.sample(range(0, 10**9), 3000)
    nodes = [[f"node-{i}", p] for i, p in enumerate(positions)]
    keys = [r.randint(0, 10**9) for _ in range(50000)]
    return [nodes, keys]


def _sessions_large() -> list[Any]:
    r = _rng(111)
    return [[[f"u{r.randint(1, 300)}", r.randint(0, 10**7)] for _ in range(60000)], 1800]


def _batches_large() -> list[Any]:
    r = _rng(113)
    reqs, t = [], 0
    for _ in range(60000):
        t += r.randint(0, 7)
        reqs.append([t, r.randint(1, 512)])
    return [reqs, 2048, 25]


ROLE_CODING_PROBLEMS: list[dict[str, Any]] = [
    # ══ quant ════════════════════════════════════════════════════════════════
    {
        "id": "vwap",
        "title": "Volume-weighted average price",
        "statement": (
            "Given a list of trades, each [price, quantity], return the volume-weighted average price: the sum of "
            "price × quantity divided by the total quantity. Return 0 when the total quantity is 0."
        ),
        "constraints": ["0 ≤ n ≤ 10^5", "0 < price ≤ 10^6", "0 ≤ quantity ≤ 10^6", "Answers within 1e-6 are accepted"],
        "examples": [
            {"input": "trades = [[100, 10], [101, 30]]", "output": "100.75"},
            {"input": "trades = []", "output": "0"},
        ],
        "difficulty": 2, "topics": ["arrays", "aggregation"], "levels": ["L3", "L4"], "roles": ["quant", "data"],
        "expected_minutes": 15,
        "optimal_complexity": {"time": "O(n)", "space": "O(1)"},
        "clarifications": [
            {"q": "Can the list be empty?", "a": "Yes; return 0.", "keywords": ["empty", "no trades", "zero trades"]},
            {"q": "Can a quantity be zero?", "a": "Yes. Zero-quantity trades add nothing; if every quantity is zero, return 0.", "keywords": ["zero quantity", "quantity zero", "qty 0", "no volume", "zero volume"]},
            {"q": "Are prices whole numbers?", "a": "Not always; prices can have decimals.", "keywords": ["decimal", "integer", "whole number", "float"]},
            {"q": "How exact must the answer be?", "a": "Within 1e-6 of the exact value.", "keywords": ["precision", "rounding", "round", "exact", "tolerance"]},
            {"q": "Are the trades in time order?", "a": "Yes, but the order does not change the answer.", "keywords": ["order", "sorted", "time order"]},
        ],
        "hint_ladder": [
            "What two totals do you need to keep while you read the trades?",
            "Keep the total quantity and the total traded value as you go.",
            "Add price times quantity to one running sum and quantity to another.",
            "One pass: value += price*qty, volume += qty; return value/volume, or 0 when volume is 0.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Trades now arrive as a stream and you must report the VWAP of the last five minutes at any moment. What would you keep?", "escalation": 2, "expectedAnswer": "A queue of trades in the window with running value and volume; add new trades, subtract expired ones."},
            {"id": "fu2", "spoken": "Prices are large and quantities huge. Where could precision go wrong, and how would you avoid it?", "escalation": 2, "expectedAnswer": "Floating sums lose precision; use integer ticks/cents and integer volume, or decimal/Kahan summation."},
            {"id": "fu3", "spoken": "How would you compute VWAP per symbol across many exchanges feeding one service?", "escalation": 3, "expectedAnswer": "Per-symbol accumulators keyed by symbol; shard by symbol; merge partial sums (value, volume) since they add."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Two running sums with a zero-volume check.", "5": "Also handles the windowed stream follow-up cleanly."},
            "verification": {"3": "Tests the empty and zero-quantity cases.", "5": "Also reasons about precision with large values."},
        },
        "pitfalls": ["Dividing by zero when volume is 0", "Averaging prices without weighting by quantity", "Integer division in some languages"],
        "signature": {"python": "vwap", "javascript": "vwap", "params": ["trades"], "compare": "float"},
        "starter_code": {
            "python": "def vwap(trades: list[list[float]]) -> float:\n    # Write your solution here\n    pass\n",
            "javascript": "function vwap(trades) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Running traded value and volume; value / volume, 0 when volume is 0.",
            "complexity": "O(n) time, O(1) space",
            "python": (
                "def vwap(trades):\n"
                "    value = 0\n"
                "    volume = 0\n"
                "    for price, qty in trades:\n"
                "        value += price * qty\n"
                "        volume += qty\n"
                "    return value / volume if volume else 0.0\n"
            ),
            "javascript": (
                "function vwap(trades) {\n"
                "  let value = 0, volume = 0;\n"
                "  for (const [price, qty] of trades) { value += price * qty; volume += qty; }\n"
                "  return volume ? value / volume : 0;\n"
                "}\n"
            ),
        },
        "tests": [
            {"args": [[[100, 10], [101, 30]]], "visible": True},
            {"args": [[]], "visible": True, "category": "edge"},
            {"args": [[[50, 0], [60, 0]]], "category": "trap"},
            {"args": [[[10.5, 3], [10.25, 1], [10.75, 4]]]},
            {"args": [[[999999, 1], [0.01, 1000000]]], "category": "edge"},
            {"args": [[[42, 7]]], "category": "edge"},
            {"gen": _vwap_large, "category": "large", "weight": 2},
        ],
    },
    {
        "id": "max_drawdown",
        "title": "Maximum drawdown",
        "statement": (
            "Given a list of positive prices in time order, return the maximum drawdown: the largest fall from a "
            "previous peak to a later price, as a fraction of that peak. For example 120 falling to 90 is 0.25. "
            "Return 0 when the price never falls below an earlier peak."
        ),
        "constraints": ["0 ≤ n ≤ 10^5", "0 < price ≤ 10^9", "Answers within 1e-6 are accepted"],
        "examples": [
            {"input": "prices = [100, 120, 90, 130, 65]", "output": "0.5  (130 → 65)"},
            {"input": "prices = [1, 2, 3]", "output": "0"},
        ],
        "difficulty": 3, "topics": ["arrays", "running_max"], "levels": ["L3", "L4", "L5"], "roles": ["quant", "data"],
        "expected_minutes": 20,
        "optimal_complexity": {"time": "O(n)", "space": "O(1)"},
        "clarifications": [
            {"q": "Is the drawdown a fraction or a price difference?", "a": "A fraction of the peak: (peak - price) / peak.", "keywords": ["fraction", "percent", "percentage", "absolute", "difference", "ratio"]},
            {"q": "Must the low come after the peak?", "a": "Yes, the fall is from an earlier peak to a later price.", "keywords": ["after", "before", "later", "order", "earlier"]},
            {"q": "What if the list is empty or has one price?", "a": "Return 0.", "keywords": ["empty", "one price", "single", "no prices"]},
            {"q": "Can prices be zero or negative?", "a": "No, prices are always positive.", "keywords": ["zero", "negative", "positive"]},
            {"q": "Do I return the peak and trough too?", "a": "No, just the fraction.", "keywords": ["indices", "index", "return the peak", "which days"]},
        ],
        "hint_ladder": [
            "For each price, which earlier price matters most?",
            "Only the highest price seen so far matters for the fall ending today.",
            "Keep a running peak; at each price compute (peak - price) / peak.",
            "One pass: update peak = max(peak, price); best = max(best, (peak - price) / peak); return best.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Return the dates of the peak and the trough as well. What extra state do you need?", "escalation": 1, "expectedAnswer": "Index of the current peak, and the peak/trough indices whenever best improves."},
            {"id": "fu2", "spoken": "Now report the maximum drawdown over a rolling one-year window. How does that change things?", "escalation": 3, "expectedAnswer": "Peak must stay inside the window: a monotonic deque of maxima; drawdown per point against the window max."},
            {"id": "fu3", "spoken": "How would you compute the drawdown duration, the longest time spent below a previous peak?", "escalation": 2, "expectedAnswer": "Track when the current peak was set; duration = index - peak index while below; reset on a new peak."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Running peak with one pass, at most a direction hint.", "5": "Unaided, and handles the rolling-window follow-up."},
            "verification": {"3": "Tests a rising-only series.", "5": "Tests empty, rising, falling and a later deeper fall."},
        },
        "pitfalls": ["Using the global max and global min (the min may come before the max)", "Returning an absolute difference", "O(n^2) pair check"],
        "signature": {"python": "max_drawdown", "javascript": "maxDrawdown", "params": ["prices"], "compare": "float"},
        "starter_code": {
            "python": "def max_drawdown(prices: list[float]) -> float:\n    # Write your solution here\n    pass\n",
            "javascript": "function maxDrawdown(prices) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Running peak; the deepest fraction below it.",
            "complexity": "O(n) time, O(1) space",
            "python": (
                "def max_drawdown(prices):\n"
                "    peak = None\n"
                "    best = 0.0\n"
                "    for p in prices:\n"
                "        if peak is None or p > peak:\n"
                "            peak = p\n"
                "        else:\n"
                "            best = max(best, (peak - p) / peak)\n"
                "    return best\n"
            ),
            "javascript": (
                "function maxDrawdown(prices) {\n"
                "  let peak = null, best = 0;\n"
                "  for (const p of prices) {\n"
                "    if (peak === null || p > peak) peak = p;\n"
                "    else best = Math.max(best, (peak - p) / peak);\n"
                "  }\n"
                "  return best;\n"
                "}\n"
            ),
        },
        "tests": [
            {"args": [[100, 120, 90, 130, 65]], "visible": True},
            {"args": [[1, 2, 3]], "visible": True, "category": "edge"},
            {"args": [[]], "category": "edge"},
            {"args": [[5, 4, 3]]},
            {"args": [[10, 5, 20, 4]], "category": "trap"},
            {"args": [[3, 1, 10, 9.5]], "category": "trap"},
            {"args": [[7]], "category": "edge"},
        ],
    },
    {
        "id": "match_orders",
        "title": "Limit order book matching",
        "statement": (
            "Orders arrive one at a time as [id, side, price, quantity], side \"B\" (buy) or \"S\" (sell). A new buy "
            "matches the resting sells with the lowest price first, as long as that price is at or below the buy's "
            "price; a new sell matches the resting buys with the highest price first, at or above its price. Among "
            "resting orders at the same price, the earlier one fills first. Each fill trades at the RESTING order's "
            "price. Whatever is left of the new order rests on the book. Return every trade in the order it happens, "
            "as [buy_id, sell_id, price, quantity]."
        ),
        "constraints": ["1 ≤ n ≤ 10^4", "ids are unique positive integers", "1 ≤ price, quantity ≤ 10^6"],
        "examples": [
            {"input": "[[1,'S',101,5],[2,'S',100,5],[3,'B',101,8]]", "output": "[[3,2,100,5],[3,1,101,3]]"},
        ],
        "difficulty": 4, "topics": ["heap", "simulation", "priority_queue"], "levels": ["L4", "L5", "L6"], "roles": ["quant"],
        "expected_minutes": 35,
        "optimal_complexity": {"time": "O(n log n)", "space": "O(n)"},
        "clarifications": [
            {"q": "At what price does a trade happen?", "a": "At the resting order's price, not the incoming order's.", "keywords": ["what price", "trade price", "execution price", "which price"]},
            {"q": "Can one order fill against several resting orders?", "a": "Yes, it keeps filling until it is done or nothing matches.", "keywords": ["several", "multiple", "partial", "partially", "split"]},
            {"q": "What happens to an unfilled remainder?", "a": "It rests on the book at its own price and can be filled by later orders.", "keywords": ["remainder", "left over", "rest", "unfilled", "remaining"]},
            {"q": "How are ties at the same price broken?", "a": "Time priority: the order that arrived first fills first.", "keywords": ["tie", "same price", "priority", "first come", "fifo"]},
            {"q": "Are there market orders or cancels?", "a": "No, only limit orders.", "keywords": ["market order", "cancel", "modify", "amend"]},
            {"q": "Can a buyer trade with themselves?", "a": "There are no owners in this version; ignore self-trade rules.", "keywords": ["self trade", "same trader", "owner"]},
        ],
        "hint_ladder": [
            "Which resting order does an incoming buy want to meet first?",
            "Keep buys and sells in two structures, each giving you its best price, then the earliest order, quickly.",
            "Use a min-heap of sells keyed by (price, arrival) and a max-heap of buys keyed by (-price, arrival).",
            "For each order, while it has quantity and the best opposite price crosses, fill min(qty) at the resting price and pop or reduce that order; push any remainder onto its own side.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Add cancellations by order id. How would you support them without scanning the heap?", "escalation": 2, "expectedAnswer": "Lazy deletion: mark cancelled ids in a set/map and skip them when they reach the top; or price-level maps with linked lists."},
            {"id": "fu2", "spoken": "This must run at millions of orders per second. What data structure would a real matching engine use?", "escalation": 3, "expectedAnswer": "Price-level arrays or maps (ticks are discrete) holding FIFO queues; best-price pointers; avoid allocation; O(1) for most operations."},
            {"id": "fu3", "spoken": "How would you test that the engine never loses or creates quantity?", "escalation": 2, "expectedAnswer": "Invariant: submitted qty = traded qty × 2 sides accounted + resting qty; property-based tests with random order streams; compare to a slow reference."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Two priority queues with price-time priority, at most a direction hint.", "5": "Unaided, and a sound design for cancels at scale."},
            "verification": {"3": "Tests a multi-level sweep and a partial fill.", "5": "Also tests time priority at one price and a non-crossing order."},
        },
        "pitfalls": ["Trading at the incoming price", "Ignoring time priority at equal prices", "Forgetting to rest the remainder", "Re-sorting the whole book on every order"],
        "signature": {"python": "match_orders", "javascript": "matchOrders", "params": ["orders"], "compare": "exact"},
        "starter_code": {
            "python": "def match_orders(orders: list[list]) -> list[list[int]]:\n    # Write your solution here\n    pass\n",
            "javascript": "function matchOrders(orders) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Min-heap of asks (price, seq) and max-heap of bids (-price, seq); sweep while crossing.",
            "complexity": "O(n log n) time, O(n) space",
            "python": (
                "def match_orders(orders):\n"
                "    import heapq\n"
                "    bids, asks, trades, seq = [], [], [], 0\n"
                "    for oid, side, price, qty in orders:\n"
                "        if side == 'B':\n"
                "            while qty > 0 and asks and asks[0][0] <= price:\n"
                "                top = asks[0]\n"
                "                fill = min(qty, top[3])\n"
                "                trades.append([oid, top[2], top[0], fill])\n"
                "                qty -= fill\n"
                "                top[3] -= fill\n"
                "                if top[3] == 0:\n"
                "                    heapq.heappop(asks)\n"
                "            if qty > 0:\n"
                "                heapq.heappush(bids, [-price, seq, oid, qty])\n"
                "                seq += 1\n"
                "        else:\n"
                "            while qty > 0 and bids and -bids[0][0] >= price:\n"
                "                top = bids[0]\n"
                "                fill = min(qty, top[3])\n"
                "                trades.append([top[2], oid, -top[0], fill])\n"
                "                qty -= fill\n"
                "                top[3] -= fill\n"
                "                if top[3] == 0:\n"
                "                    heapq.heappop(bids)\n"
                "            if qty > 0:\n"
                "                heapq.heappush(asks, [price, seq, oid, qty])\n"
                "                seq += 1\n"
                "    return trades\n"
            ),
            "javascript": (
                "function matchOrders(orders) {\n"
                "  const bids = [], asks = [], trades = []; let seq = 0;\n"
                "  const best = (book, better) => { let b = -1; for (let i = 0; i < book.length; i++) if (b < 0 || better(book[i], book[b])) b = i; return b; };\n"
                "  const bestAsk = (a, b) => a.price < b.price || (a.price === b.price && a.seq < b.seq);\n"
                "  const bestBid = (a, b) => a.price > b.price || (a.price === b.price && a.seq < b.seq);\n"
                "  for (const [id, side, price, q] of orders) {\n"
                "    let qty = q;\n"
                "    const other = side === 'B' ? asks : bids, own = side === 'B' ? bids : asks;\n"
                "    while (qty > 0 && other.length) {\n"
                "      const i = best(other, side === 'B' ? bestAsk : bestBid), top = other[i];\n"
                "      if (side === 'B' ? top.price > price : top.price < price) break;\n"
                "      const fill = Math.min(qty, top.qty);\n"
                "      trades.push(side === 'B' ? [id, top.id, top.price, fill] : [top.id, id, top.price, fill]);\n"
                "      qty -= fill; top.qty -= fill;\n"
                "      if (top.qty === 0) other.splice(i, 1);\n"
                "    }\n"
                "    if (qty > 0) own.push({ id, price, qty, seq: seq++ });\n"
                "  }\n"
                "  return trades;\n"
                "}\n"
            ),
        },
        "tests": [
            {"args": [[[1, "S", 101, 5], [2, "S", 100, 5], [3, "B", 101, 8]]], "visible": True},
            {"args": [[[1, "B", 99, 5], [2, "S", 100, 5]]], "visible": True, "category": "edge"},
            {"args": [[[1, "B", 100, 5], [2, "B", 100, 5], [3, "S", 100, 7]]], "category": "trap"},
            {"args": [[[1, "S", 100, 10], [2, "B", 105, 4], [3, "B", 105, 4], [4, "B", 105, 4]]], "category": "trap"},
            {"args": [[[1, "B", 102, 3], [2, "B", 101, 3], [3, "S", 100, 10], [4, "B", 100, 4]]]},
            {"args": [[[1, "S", 100, 1]]], "category": "edge"},
            {"args": [[[1, "S", 103, 2], [2, "S", 101, 2], [3, "S", 102, 2], [4, "B", 102, 5], [5, "S", 90, 1]]]},
            {"gen": _orders_large, "category": "large", "weight": 2},
        ],
    },
    # ══ frontend ═════════════════════════════════════════════════════════════
    {
        "id": "debounce_times",
        "title": "When does a debounced handler fire?",
        "statement": (
            "A search box calls a handler debounced by `wait` milliseconds: each event restarts a timer, and the "
            "handler fires `wait` ms after an event only if no other event came in before then. Given the event times "
            "in milliseconds (sorted ascending) and `wait`, return the times at which the handler fires. An event "
            "that arrives exactly when the timer would fire comes after the firing."
        ),
        "constraints": ["0 ≤ n ≤ 10^5", "event times are sorted and may repeat", "1 ≤ wait ≤ 10^6"],
        "examples": [
            {"input": "events = [0, 100, 150, 400], wait = 200", "output": "[350, 600]"},
            {"input": "events = [], wait = 300", "output": "[]"},
        ],
        "difficulty": 2, "topics": ["arrays", "timers", "simulation"], "levels": ["L3", "L4"], "roles": ["frontend"],
        "expected_minutes": 15,
        "optimal_complexity": {"time": "O(n)", "space": "O(1) beyond the output"},
        "clarifications": [
            {"q": "Is this a trailing debounce or a leading one?", "a": "Trailing: the handler fires after the quiet period, never on the first event.", "keywords": ["leading", "trailing", "immediately", "first event"]},
            {"q": "What if an event comes exactly at the firing time?", "a": "The handler fires first; that event then starts a new timer.", "keywords": ["exactly", "same time", "at the same moment", "boundary", "equal"]},
            {"q": "Are the times sorted?", "a": "Yes, ascending, and two events can share a time.", "keywords": ["sorted", "order", "duplicate", "same timestamp"]},
            {"q": "Do I return times or counts?", "a": "The list of firing times.", "keywords": ["count", "how many", "return times", "output"]},
        ],
        "hint_ladder": [
            "For an event, what decides whether its timer survives?",
            "Only the next event matters: does it come before this event's timer runs out?",
            "Compare each event with the following one: the handler fires at t + wait when the next event is at or after t + wait.",
            "Loop i: if i is the last event or events[i+1] - events[i] >= wait, append events[i] + wait.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Now add a maxWait: the handler must fire at least every maxWait milliseconds while events keep coming. What changes?", "escalation": 2, "expectedAnswer": "Track the start of the burst; fire at start + maxWait if the burst is still going, then restart the burst."},
            {"id": "fu2", "spoken": "How would you implement debounce itself in JavaScript, and what goes wrong with `this` and arguments?", "escalation": 1, "expectedAnswer": "Closure holding a timer id; clearTimeout/setTimeout; keep the latest args and this via apply; return a cancel/flush."},
            {"id": "fu3", "spoken": "When would you use throttle instead of debounce in a UI?", "escalation": 1, "expectedAnswer": "Throttle for continuous feedback (scroll, resize, drag); debounce when only the final value matters (search input, autosave)."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Compares each event with the next, at most a direction hint.", "5": "Unaided, and handles maxWait correctly."},
            "verification": {"3": "Tests the empty list and the exact-boundary case.", "5": "Also tests repeated timestamps."},
        },
        "pitfalls": ["Firing on every event", "Using > instead of >= at the boundary", "Forgetting the last event always fires"],
        "signature": {"python": "debounce_times", "javascript": "debounceTimes", "params": ["events", "wait"], "compare": "exact"},
        "starter_code": {
            "python": "def debounce_times(events: list[int], wait: int) -> list[int]:\n    # Write your solution here\n    pass\n",
            "javascript": "function debounceTimes(events, wait) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "An event's timer survives when the next event is at least `wait` later; the last always fires.",
            "complexity": "O(n) time",
            "python": (
                "def debounce_times(events, wait):\n"
                "    out = []\n"
                "    for i, t in enumerate(events):\n"
                "        if i + 1 == len(events) or events[i + 1] - t >= wait:\n"
                "            out.append(t + wait)\n"
                "    return out\n"
            ),
            "javascript": (
                "function debounceTimes(events, wait) {\n"
                "  const out = [];\n"
                "  for (let i = 0; i < events.length; i++)\n"
                "    if (i + 1 === events.length || events[i + 1] - events[i] >= wait) out.push(events[i] + wait);\n"
                "  return out;\n"
                "}\n"
            ),
        },
        "tests": [
            {"args": [[0, 100, 150, 400], 200], "visible": True},
            {"args": [[], 300], "visible": True, "category": "edge"},
            {"args": [[0, 200], 200], "category": "trap"},
            {"args": [[5, 5, 5], 10], "category": "edge"},
            {"args": [[0, 50, 100, 150, 200], 60]},
            {"args": [[0, 1000, 2000], 300]},
        ],
    },
    {
        "id": "parse_query",
        "title": "Parse a URL query string",
        "statement": (
            "Parse a URL query string such as \"?tag=a&tag=b&q=hello+world\" into an object that maps each key to the "
            "list of its values, in the order they appear. Decode both keys and values: '+' means a space and %XX is "
            "a percent-encoded UTF-8 byte. A leading '?' is ignored, empty pieces (from \"&&\") are skipped, and a key "
            "with no '=' has the value \"\". Only the first '=' in a piece separates key from value."
        ),
        "constraints": ["0 ≤ length ≤ 10^5", "every percent escape is valid UTF-8"],
        "examples": [
            {"input": "\"?tag=a&tag=b&q=hello+world\"", "output": "{\"tag\": [\"a\", \"b\"], \"q\": [\"hello world\"]}"},
            {"input": "\"debug&x=1=2\"", "output": "{\"debug\": [\"\"], \"x\": [\"1=2\"]}"},
        ],
        "difficulty": 3, "topics": ["strings", "parsing", "hashing"], "levels": ["L3", "L4", "L5"], "roles": ["frontend", "backend"],
        "expected_minutes": 20,
        "optimal_complexity": {"time": "O(n)", "space": "O(n)"},
        "clarifications": [
            {"q": "What if a key appears more than once?", "a": "Keep every value, in order, in that key's list.", "keywords": ["repeat", "more than once", "duplicate key", "same key", "twice"]},
            {"q": "How should '+' be treated?", "a": "As a space, in keys and values.", "keywords": ["plus", "+", "space"]},
            {"q": "What about a key without '='?", "a": "Its value is the empty string.", "keywords": ["without =", "no equals", "no value", "flag", "bare key"]},
            {"q": "Can a value contain '='?", "a": "Yes; only the first '=' splits the key from the value.", "keywords": ["contain =", "equals in the value", "second ="]},
            {"q": "Can I use URLSearchParams or urllib?", "a": "Please write the parsing yourself; you may use the language's percent-decoding function.", "keywords": ["urlsearchparams", "urllib", "library", "built-in", "parse_qs"]},
            {"q": "Will there be malformed percent escapes?", "a": "No, every escape is valid.", "keywords": ["malformed", "invalid", "bad escape", "broken"]},
        ],
        "hint_ladder": [
            "What separates one key-value pair from the next?",
            "Split on '&', skip empty pieces, then split each piece once on '='.",
            "Replace '+' with a space before percent-decoding, and append to a list per key.",
            "Strip a leading '?'; for each non-empty piece take key = before the first '=', value = after it or \"\"; decode both and append.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Now support nested keys like filter[color]=red. How would you represent them?", "escalation": 2, "expectedAnswer": "Parse bracket paths into nested objects; decide list vs object for []; guard against __proto__ keys."},
            {"id": "fu2", "spoken": "Why must you replace '+' before decoding, not after?", "escalation": 1, "expectedAnswer": "A literal plus arrives as %2B; decoding first would turn it into '+', which would then wrongly become a space."},
            {"id": "fu3", "spoken": "What security problem can a naive parser that builds plain objects run into?", "escalation": 3, "expectedAnswer": "Prototype pollution via __proto__/constructor keys; use Map or Object.create(null) and reject those keys."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Correct split/decode with lists per key, at most a direction hint.", "5": "Unaided, and explains the '+' ordering and prototype pollution."},
            "verification": {"3": "Tests repeated keys and a bare key.", "5": "Also tests '=' inside a value and encoded '+'."},
        },
        "pitfalls": ["Decoding before replacing '+'", "Splitting on every '='", "Keeping only the last value of a repeated key"],
        "signature": {"python": "parse_query", "javascript": "parseQuery", "params": ["query"], "compare": "exact"},
        "starter_code": {
            "python": "def parse_query(query: str) -> dict[str, list[str]]:\n    # Write your solution here\n    pass\n",
            "javascript": "function parseQuery(query) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Split on '&', partition on the first '=', '+' → space, then percent-decode.",
            "complexity": "O(n) time and space",
            "python": (
                "def parse_query(query):\n"
                "    from urllib.parse import unquote_plus\n"
                "    if query.startswith('?'):\n"
                "        query = query[1:]\n"
                "    out = {}\n"
                "    for part in query.split('&'):\n"
                "        if not part:\n"
                "            continue\n"
                "        key, _, value = part.partition('=')\n"
                "        out.setdefault(unquote_plus(key), []).append(unquote_plus(value))\n"
                "    return out\n"
            ),
            "javascript": (
                "function parseQuery(query) {\n"
                "  if (query.startsWith('?')) query = query.slice(1);\n"
                "  const out = {};\n"
                "  const dec = (s) => decodeURIComponent(s.replace(/\\+/g, ' '));\n"
                "  for (const part of query.split('&')) {\n"
                "    if (!part) continue;\n"
                "    const i = part.indexOf('=');\n"
                "    const key = dec(i < 0 ? part : part.slice(0, i)), value = i < 0 ? '' : dec(part.slice(i + 1));\n"
                "    (out[key] = out[key] || []).push(value);\n"
                "  }\n"
                "  return out;\n"
                "}\n"
            ),
        },
        "tests": [
            {"args": ["?tag=a&tag=b&q=hello+world"], "visible": True},
            {"args": ["debug&x=1=2"], "visible": True, "category": "edge"},
            {"args": [""], "category": "edge"},
            {"args": ["a=1&&b=2&"], "category": "edge"},
            {"args": ["sum=1%2B1&name=J%C3%BCrgen"], "category": "trap"},
            {"args": ["?q=caf%C3%A9+au+lait&q=&empty="]},
            {"args": ["first%20name=Ada&first+name=Grace"], "category": "trap"},
        ],
    },
    {
        "id": "edit_text_history",
        "title": "Text editor with undo and redo",
        "statement": (
            "Simulate a text editor that starts empty. Each operation is one of: \"type:<text>\" appends the text, "
            "\"delete:<n>\" removes the last n characters (or all of them if fewer), \"undo\" reverts the last change, "
            "and \"redo\" re-applies the last undone change. Typing or deleting after an undo clears the redo history. "
            "Undo or redo with nothing to undo or redo does nothing. Return the final text."
        ),
        "constraints": ["0 ≤ operations ≤ 10^4", "typed text never contains a newline"],
        "examples": [
            {"input": "[\"type:hello\", \"type: world\", \"undo\", \"type:!\"]", "output": "\"hello!\""},
            {"input": "[\"type:abc\", \"delete:2\", \"undo\", \"redo\"]", "output": "\"a\""},
        ],
        "difficulty": 3, "topics": ["stack", "simulation", "state"], "levels": ["L3", "L4", "L5"], "roles": ["frontend"],
        "expected_minutes": 20,
        "optimal_complexity": {"time": "O(total text) with snapshots; O(change size) with an operation log", "space": "O(history)"},
        "clarifications": [
            {"q": "Does a delete count as a change I can undo?", "a": "Yes, typing and deleting are both undoable changes.", "keywords": ["delete undo", "undo a delete", "counts as a change"]},
            {"q": "What happens to redo after I type something new?", "a": "The redo history is cleared.", "keywords": ["clear redo", "after typing", "new change", "redo history"]},
            {"q": "What if I delete more characters than exist?", "a": "Everything is deleted; the text becomes empty.", "keywords": ["more than", "too many", "fewer characters", "longer than"]},
            {"q": "Can the typed text contain a colon?", "a": "Yes; only the first colon separates the command from its text.", "keywords": ["colon", ":", "contains"]},
            {"q": "What if I undo with nothing to undo?", "a": "Nothing happens.", "keywords": ["nothing to undo", "empty history", "extra undo"]},
        ],
        "hint_ladder": [
            "What do you need to remember to go back one step?",
            "Keep two stacks: one of states (or changes) you can undo, one you can redo.",
            "On a change push the current text onto undo and clear redo; undo pops from undo and pushes onto redo; redo does the reverse.",
            "Parse 'cmd:arg' at the first colon; for type/delete push text to undo, clear redo, apply; for undo/redo move the current text between the stacks.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Storing a full copy of the text for every change uses a lot of memory. How would you store changes instead?", "escalation": 2, "expectedAnswer": "Store inverse operations (deleted text and position, inserted length) and apply them on undo/redo."},
            {"id": "fu2", "spoken": "Users expect typing a word to undo as one step, not letter by letter. How would you group changes?", "escalation": 2, "expectedAnswer": "Coalesce consecutive typing within a time window or until whitespace/cursor move into one entry."},
            {"id": "fu3", "spoken": "Two people edit the same document at once. What does undo mean now?", "escalation": 3, "expectedAnswer": "Undo only your own changes, transformed against others' (OT/CRDT); selective undo."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Two-stack history, at most a direction hint.", "5": "Unaided, and an operation-log design for memory."},
            "verification": {"3": "Tests undo past the start and redo after a new change.", "5": "Also tests over-long deletes and colons in text."},
        },
        "pitfalls": ["Not clearing redo after a new change", "Splitting on every colon", "Treating undo itself as an undoable change"],
        "signature": {"python": "edit_text", "javascript": "editText", "params": ["operations"], "compare": "exact"},
        "starter_code": {
            "python": "def edit_text(operations: list[str]) -> str:\n    # Write your solution here\n    pass\n",
            "javascript": "function editText(operations) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Undo and redo stacks of text snapshots.",
            "complexity": "O(ops × text length) time",
            "python": (
                "def edit_text(operations):\n"
                "    text, undo, redo = '', [], []\n"
                "    for op in operations:\n"
                "        if op == 'undo':\n"
                "            if undo:\n"
                "                redo.append(text)\n"
                "                text = undo.pop()\n"
                "        elif op == 'redo':\n"
                "            if redo:\n"
                "                undo.append(text)\n"
                "                text = redo.pop()\n"
                "        else:\n"
                "            cmd, _, arg = op.partition(':')\n"
                "            undo.append(text)\n"
                "            redo.clear()\n"
                "            if cmd == 'type':\n"
                "                text += arg\n"
                "            elif cmd == 'delete':\n"
                "                text = text[:max(0, len(text) - int(arg))]\n"
                "    return text\n"
            ),
            "javascript": (
                "function editText(operations) {\n"
                "  let text = ''; const undo = [], redo = [];\n"
                "  for (const op of operations) {\n"
                "    if (op === 'undo') { if (undo.length) { redo.push(text); text = undo.pop(); } }\n"
                "    else if (op === 'redo') { if (redo.length) { undo.push(text); text = redo.pop(); } }\n"
                "    else {\n"
                "      const i = op.indexOf(':'), cmd = op.slice(0, i), arg = op.slice(i + 1);\n"
                "      undo.push(text); redo.length = 0;\n"
                "      if (cmd === 'type') text += arg;\n"
                "      else if (cmd === 'delete') text = text.slice(0, Math.max(0, text.length - Number(arg)));\n"
                "    }\n"
                "  }\n"
                "  return text;\n"
                "}\n"
            ),
        },
        "tests": [
            {"args": [["type:hello", "type: world", "undo", "type:!"]], "visible": True},
            {"args": [["type:abc", "delete:2", "undo", "redo"]], "visible": True},
            {"args": [[]], "category": "edge"},
            {"args": [["undo", "redo", "type:x"]], "category": "edge"},
            {"args": [["type:ab", "delete:10", "type:c"]], "category": "edge"},
            {"args": [["type:a", "type:b", "undo", "undo", "type:z", "redo"]], "category": "trap"},
            {"args": [["type:time: 10:30", "delete:3", "undo", "undo", "redo"]], "category": "trap"},
        ],
    },
    {
        "id": "visible_range",
        "title": "Visible rows in a virtualized list",
        "statement": (
            "A virtualized list renders only the rows on screen. Row i has height heights[i] pixels and rows are "
            "stacked from y = 0, so row i covers [top_i, top_i + heights[i]). For each scroll position in `queries` "
            "the viewport covers [scroll, scroll + viewport). Return, for each query, [first, last]: the first and last "
            "rows that overlap the viewport, widened by `overscan` rows on each side and kept within the list."
        ),
        "constraints": ["1 ≤ rows ≤ 10^5", "1 ≤ heights[i] ≤ 10^4", "1 ≤ queries ≤ 10^5", "0 ≤ scroll < total height",
                        "1 ≤ viewport ≤ 10^7", "0 ≤ overscan ≤ 50"],
        "examples": [
            {"input": "heights = [50, 50, 100, 50], viewport = 80, queries = [0, 60], overscan = 0", "output": "[[0, 1], [1, 2]]"},
            {"input": "heights = [50, 50, 100, 50], viewport = 80, queries = [0], overscan = 1", "output": "[[0, 2]]"},
        ],
        "difficulty": 4, "topics": ["prefix_sums", "binary_search"], "levels": ["L4", "L5", "L6"], "roles": ["frontend"],
        "expected_minutes": 30,
        "optimal_complexity": {"time": "O(n + q log n)", "space": "O(n)"},
        "clarifications": [
            {"q": "Does a row that touches the viewport edge count?", "a": "Only if it overlaps: a row ending exactly at the scroll position, or starting exactly at scroll + viewport, does not.", "keywords": ["edge", "touch", "exactly", "boundary", "partially"]},
            {"q": "What does overscan do?", "a": "Adds that many extra rows before first and after last, without going past the list.", "keywords": ["overscan", "extra rows", "buffer"]},
            {"q": "Can the viewport go past the end of the list?", "a": "Yes; last is then simply the final row.", "keywords": ["past the end", "bottom", "beyond", "end of the list"]},
            {"q": "Are heights all the same?", "a": "No, rows have different heights.", "keywords": ["same height", "fixed height", "different heights", "variable"]},
            {"q": "How many queries are there?", "a": "Up to 100,000, so each one must be fast.", "keywords": ["how many queries", "how many scroll", "performance", "how fast"]},
        ],
        "hint_ladder": [
            "If every row had the same height, how would you find the first visible row?",
            "With varying heights, what can you precompute so a row's top is one lookup away?",
            "Build prefix sums of the heights, then binary-search them for the scroll position and for scroll + viewport.",
            "first = the last prefix ≤ scroll; last = the last row whose top < scroll + viewport (bisect_left on the prefix array, minus one, capped at n-1); then widen by overscan and clamp.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Row heights are not known until a row renders. How would you handle that?", "escalation": 2, "expectedAnswer": "Estimate heights, measure on render, update prefix sums (Fenwick tree for O(log n) updates), and adjust scroll to keep the anchor row still."},
            {"id": "fu2", "spoken": "The user scrolls very fast. What would you change so it does not flicker?", "escalation": 2, "expectedAnswer": "Larger overscan in the scroll direction, requestAnimationFrame batching, placeholders, avoid layout thrash."},
            {"id": "fu3", "spoken": "How would you keep the list accessible to screen readers when most rows are not in the DOM?", "escalation": 3, "expectedAnswer": "aria-rowcount/aria-rowindex (or setsize/posinset), keep focus row mounted, announce position."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Prefix sums plus binary search, at most a direction hint.", "5": "Unaided, and a sound plan for measured heights."},
            "complexity": {"3": "States O(n + q log n).", "5": "Compares a linear scan per query with binary search using the limits."},
        },
        "pitfalls": ["Linear scan per query (too slow)", "Counting a row that only touches the edge", "Not clamping after overscan"],
        "signature": {"python": "visible_range", "javascript": "visibleRange", "params": ["heights", "viewport", "queries", "overscan"], "compare": "exact"},
        "starter_code": {
            "python": "def visible_range(heights: list[int], viewport: int, queries: list[int], overscan: int) -> list[list[int]]:\n    # Write your solution here\n    pass\n",
            "javascript": "function visibleRange(heights, viewport, queries, overscan) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Prefix sums of heights; binary search for the first and last overlapping rows; widen and clamp.",
            "complexity": "O(n + q log n) time, O(n) space",
            "python": (
                "def visible_range(heights, viewport, queries, overscan):\n"
                "    import bisect\n"
                "    pre = [0]\n"
                "    for h in heights:\n"
                "        pre.append(pre[-1] + h)\n"
                "    n = len(heights)\n"
                "    out = []\n"
                "    for top in queries:\n"
                "        first = bisect.bisect_right(pre, top) - 1\n"
                "        last = min(n - 1, bisect.bisect_left(pre, top + viewport) - 1)\n"
                "        out.append([max(0, first - overscan), min(n - 1, last + overscan)])\n"
                "    return out\n"
            ),
            "javascript": (
                "function visibleRange(heights, viewport, queries, overscan) {\n"
                "  const pre = [0]; for (const h of heights) pre.push(pre[pre.length - 1] + h);\n"
                "  const n = heights.length;\n"
                "  const lower = (x) => { let lo = 0, hi = pre.length; while (lo < hi) { const m = (lo + hi) >> 1; if (pre[m] < x) lo = m + 1; else hi = m; } return lo; };\n"
                "  const upper = (x) => { let lo = 0, hi = pre.length; while (lo < hi) { const m = (lo + hi) >> 1; if (pre[m] <= x) lo = m + 1; else hi = m; } return lo; };\n"
                "  return queries.map((top) => {\n"
                "    const first = upper(top) - 1, last = Math.min(n - 1, lower(top + viewport) - 1);\n"
                "    return [Math.max(0, first - overscan), Math.min(n - 1, last + overscan)];\n"
                "  });\n"
                "}\n"
            ),
        },
        "tests": [
            {"args": [[50, 50, 100, 50], 80, [0, 60], 0], "visible": True},
            {"args": [[50, 50, 100, 50], 80, [0], 1], "visible": True},
            {"args": [[50, 50, 100, 50], 50, [50], 0], "category": "trap"},
            {"args": [[50, 50, 100, 50], 1000, [10], 2], "category": "edge"},
            {"args": [[10], 5, [0, 9], 3], "category": "edge"},
            {"args": [[30, 20, 10, 40, 25], 35, [0, 29, 30, 55, 99], 0]},
            {"gen": _visible_large, "category": "large", "weight": 2},
        ],
    },
    # ══ backend ══════════════════════════════════════════════════════════════
    {
        "id": "worst_endpoint",
        "title": "Endpoint with the worst error rate",
        "statement": (
            "Each access-log line looks like \"GET /orders 200\": method, path and status code separated by single "
            "spaces. An endpoint is the method plus the path, e.g. \"GET /orders\". Among endpoints with at least "
            "`min_requests` requests and at least one 5xx status (500-599), return the one with the highest share of "
            "5xx responses. On a tie return the alphabetically smallest endpoint. Return \"\" when no endpoint qualifies."
        ),
        "constraints": ["0 ≤ lines ≤ 10^5", "status codes are 3-digit integers", "1 ≤ min_requests ≤ 10^5"],
        "examples": [
            {"input": "[\"GET /a 200\", \"GET /a 500\", \"POST /b 503\", \"POST /b 200\", \"POST /b 200\"], min_requests = 2", "output": "\"GET /a\""},
        ],
        "difficulty": 2, "topics": ["hashing", "strings", "aggregation"], "levels": ["L3", "L4"], "roles": ["backend", "platform"],
        "expected_minutes": 15,
        "optimal_complexity": {"time": "O(n + k log k)", "space": "O(k) endpoints"},
        "clarifications": [
            {"q": "Do 4xx errors count?", "a": "No, only 500-599.", "keywords": ["4xx", "404", "400", "client error", "which errors"]},
            {"q": "Is GET /a the same endpoint as POST /a?", "a": "No, the method is part of the endpoint.", "keywords": ["method", "post and get", "same path"]},
            {"q": "What if no endpoint has errors?", "a": "Return the empty string.", "keywords": ["no errors", "none", "no endpoint", "nothing qualifies"]},
            {"q": "How are ties broken?", "a": "The alphabetically smallest endpoint string wins.", "keywords": ["tie", "same rate", "equal", "alphabetical"]},
            {"q": "Can a line be malformed?", "a": "No, every line has exactly three fields.", "keywords": ["malformed", "invalid line", "bad line", "missing field"]},
        ],
        "hint_ladder": [
            "What do you need to know about each endpoint at the end?",
            "Count total requests and 5xx requests per endpoint.",
            "A map from \"METHOD path\" to [total, errors], then compare errors/total.",
            "Fill the map in one pass; then over endpoints sorted by name keep the first with the strictly highest rate among those with total >= min_requests and errors > 0.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Paths contain ids like /orders/123. How would you group them into one endpoint?", "escalation": 2, "expectedAnswer": "Normalize path segments (numeric/uuid → :id) or use the router's route template."},
            {"id": "fu2", "spoken": "An endpoint with 1 request and 1 error beats one with 1000 requests and 300 errors. Is that what an on-call engineer wants?", "escalation": 2, "expectedAnswer": "No; rank by error count or a confidence bound (Wilson score), and keep the min_requests floor."},
            {"id": "fu3", "spoken": "Logs stream in from fifty servers. How would you alert on this in real time?", "escalation": 3, "expectedAnswer": "Per-endpoint counters in sliding windows, aggregated centrally (metrics system), alert on rate with minimum volume and a duration."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Per-endpoint counts with the filters, at most a nudge.", "5": "Unaided, and a statistically sound ranking."},
            "verification": {"3": "Tests ties and the no-qualifying case.", "5": "Also tests 4xx not counting and method separation."},
        },
        "pitfalls": ["Counting 4xx as errors", "Ignoring the method", "Integer division of rates", "Not applying min_requests"],
        "signature": {"python": "worst_endpoint", "javascript": "worstEndpoint", "params": ["logs", "min_requests"], "compare": "exact"},
        "starter_code": {
            "python": "def worst_endpoint(logs: list[str], min_requests: int) -> str:\n    # Write your solution here\n    pass\n",
            "javascript": "function worstEndpoint(logs, minRequests) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Count totals and 5xx per endpoint; best strictly-higher rate over endpoints in name order.",
            "complexity": "O(n + k log k) time",
            "python": (
                "def worst_endpoint(logs, min_requests):\n"
                "    stats = {}\n"
                "    for line in logs:\n"
                "        method, path, status = line.split()\n"
                "        key = method + ' ' + path\n"
                "        total, errors = stats.get(key, (0, 0))\n"
                "        stats[key] = (total + 1, errors + (1 if 500 <= int(status) <= 599 else 0))\n"
                "    best, best_rate = '', -1.0\n"
                "    for key in sorted(stats):\n"
                "        total, errors = stats[key]\n"
                "        if total >= min_requests and errors > 0 and errors / total > best_rate:\n"
                "            best, best_rate = key, errors / total\n"
                "    return best\n"
            ),
            "javascript": (
                "function worstEndpoint(logs, minRequests) {\n"
                "  const stats = new Map();\n"
                "  for (const line of logs) {\n"
                "    const [method, path, status] = line.split(' ');\n"
                "    const key = method + ' ' + path, s = stats.get(key) || [0, 0];\n"
                "    const code = Number(status);\n"
                "    stats.set(key, [s[0] + 1, s[1] + (code >= 500 && code <= 599 ? 1 : 0)]);\n"
                "  }\n"
                "  let best = '', rate = -1;\n"
                "  for (const key of [...stats.keys()].sort()) {\n"
                "    const [total, errors] = stats.get(key);\n"
                "    if (total >= minRequests && errors > 0 && errors / total > rate) { best = key; rate = errors / total; }\n"
                "  }\n"
                "  return best;\n"
                "}\n"
            ),
        },
        "tests": [
            {"args": [["GET /a 200", "GET /a 500", "POST /b 503", "POST /b 200", "POST /b 200"], 2], "visible": True},
            {"args": [[], 1], "visible": True, "category": "edge"},
            {"args": [["GET /a 404", "GET /a 404"], 1], "category": "trap"},
            {"args": [["GET /x 500", "POST /x 200", "POST /x 200"], 1], "category": "trap"},
            {"args": [["GET /b 500", "GET /b 200", "GET /a 500", "GET /a 200"], 2], "category": "trap"},
            {"args": [["GET /a 500", "GET /c 502", "GET /c 200", "GET /c 200"], 2]},
            {"args": [["PUT /z 599", "PUT /z 600", "PUT /z 499"], 3], "category": "edge"},
        ],
    },
    {
        "id": "sliding_rate_limit",
        "title": "Per-client rate limiter",
        "statement": (
            "Requests arrive as [time, client], sorted by time in seconds. Each client may make at most `limit` "
            "ACCEPTED requests in any window of `window` seconds: a request at time t is accepted if that client had "
            "fewer than `limit` accepted requests in the interval (t - window, t]. Rejected requests do not count. "
            "Return a list of booleans, one per request: true if accepted."
        ),
        "constraints": ["0 ≤ n ≤ 10^5", "times are integers and sorted", "1 ≤ limit ≤ 10^4", "1 ≤ window ≤ 10^6"],
        "examples": [
            {"input": "requests = [[0,'a'],[1,'a'],[2,'a'],[3,'a']], limit = 2, window = 3", "output": "[true, true, false, true]"},
        ],
        "difficulty": 3, "topics": ["queue", "sliding_window", "hashing"], "levels": ["L3", "L4", "L5"], "roles": ["backend", "platform"],
        "expected_minutes": 25,
        "optimal_complexity": {"time": "O(n) amortized", "space": "O(clients × limit)"},
        "clarifications": [
            {"q": "Do rejected requests count toward the limit?", "a": "No, only accepted ones.", "keywords": ["rejected count", "denied count", "count rejected", "blocked requests"]},
            {"q": "Is the window inclusive at both ends?", "a": "It is (t - window, t]: a request exactly `window` seconds ago no longer counts.", "keywords": ["inclusive", "exclusive", "boundary", "exactly", "edge of the window"]},
            {"q": "Are limits per client or global?", "a": "Per client.", "keywords": ["per client", "global", "shared", "all clients"]},
            {"q": "Can several requests share a timestamp?", "a": "Yes.", "keywords": ["same time", "same timestamp", "simultaneous", "duplicate time"]},
            {"q": "Is this a fixed window or sliding?", "a": "Sliding, as defined.", "keywords": ["fixed window", "sliding", "bucket"]},
        ],
        "hint_ladder": [
            "For one client, which past requests still matter at time t?",
            "Only accepted requests newer than t - window; older ones can be thrown away.",
            "Keep a queue of accepted times per client; drop from the front while the oldest ≤ t - window.",
            "For each request: pop expired times from that client's deque; accept and append t if its length < limit, else reject.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Storing every timestamp costs memory for a limit of 10,000. What cheaper approximation would you use?", "escalation": 2, "expectedAnswer": "Sliding window counter (current + previous fixed window weighted) or token bucket; O(1) per client."},
            {"id": "fu2", "spoken": "The API runs on twenty servers behind a load balancer. How do you enforce one limit?", "escalation": 3, "expectedAnswer": "Shared store (Redis with atomic Lua/INCR + expiry), or sticky routing by client, or local limits of limit/N with tolerance."},
            {"id": "fu3", "spoken": "What should the response look like when a request is rejected?", "escalation": 1, "expectedAnswer": "HTTP 429 with Retry-After and rate-limit headers (limit, remaining, reset)."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Per-client deque of accepted times, at most a direction hint.", "5": "Unaided, and a distributed design with trade-offs."},
            "verification": {"3": "Tests the window boundary.", "5": "Also tests that rejections don't count and several clients interleaved."},
        },
        "pitfalls": ["Counting rejected requests", "Off-by-one at the window boundary", "A global counter instead of per client"],
        "signature": {"python": "rate_limit", "javascript": "rateLimit", "params": ["requests", "limit", "window"], "compare": "exact"},
        "starter_code": {
            "python": "def rate_limit(requests: list[list], limit: int, window: int) -> list[bool]:\n    # Write your solution here\n    pass\n",
            "javascript": "function rateLimit(requests, limit, window) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "A deque of accepted times per client; expire from the front.",
            "complexity": "O(n) amortized time",
            "python": (
                "def rate_limit(requests, limit, window):\n"
                "    from collections import defaultdict, deque\n"
                "    accepted = defaultdict(deque)\n"
                "    out = []\n"
                "    for t, client in requests:\n"
                "        q = accepted[client]\n"
                "        while q and q[0] <= t - window:\n"
                "            q.popleft()\n"
                "        if len(q) < limit:\n"
                "            q.append(t)\n"
                "            out.append(True)\n"
                "        else:\n"
                "            out.append(False)\n"
                "    return out\n"
            ),
            "javascript": (
                "function rateLimit(requests, limit, window) {\n"
                "  const accepted = new Map(), out = [];\n"
                "  for (const [t, client] of requests) {\n"
                "    if (!accepted.has(client)) accepted.set(client, { times: [], head: 0 });\n"
                "    const q = accepted.get(client);\n"
                "    while (q.head < q.times.length && q.times[q.head] <= t - window) q.head++;\n"
                "    if (q.times.length - q.head < limit) { q.times.push(t); out.push(true); } else out.push(false);\n"
                "  }\n"
                "  return out;\n"
                "}\n"
            ),
        },
        "tests": [
            {"args": [[[0, "a"], [1, "a"], [2, "a"], [3, "a"]], 2, 3], "visible": True},
            {"args": [[], 1, 1], "visible": True, "category": "edge"},
            {"args": [[[0, "a"], [0, "b"], [0, "a"], [0, "b"], [0, "a"]], 2, 10], "category": "trap"},
            {"args": [[[0, "a"], [1, "a"], [1, "a"], [2, "a"], [5, "a"]], 2, 5], "category": "trap"},
            {"args": [[[0, "a"], [10, "a"], [10, "a"], [11, "a"]], 2, 10], "category": "edge"},
            {"args": [[[1, "x"], [2, "y"], [3, "x"], [4, "x"], [9, "x"]], 3, 6]},
            {"gen": _rate_large, "category": "large", "weight": 2},
        ],
    },
    {
        "id": "idempotent_payments",
        "title": "Idempotent payment requests",
        "statement": (
            "A payment API receives requests [idempotency_key, account, amount] in order; amounts are positive "
            "integers in cents. The first request with a key is processed: \"unknown_account\" if the account is not "
            "in `balances`, \"declined\" if the balance is lower than the amount, otherwise the amount is debited and "
            "the result is \"ok\". A key is remembered whatever the result. A later request with the same key returns "
            "\"duplicate\" if its account and amount match the first one, and \"conflict\" if they differ; neither "
            "changes any balance. Return the list of results."
        ),
        "constraints": ["0 ≤ requests ≤ 10^5", "balances map account → non-negative integer", "1 ≤ amount ≤ 10^9"],
        "examples": [
            {"input": "balances = {\"acc1\": 100}, requests = [[\"k1\",\"acc1\",60],[\"k1\",\"acc1\",60],[\"k2\",\"acc1\",60],[\"k1\",\"acc1\",5]]",
             "output": "[\"ok\", \"duplicate\", \"declined\", \"conflict\"]"},
        ],
        "difficulty": 3, "topics": ["hashing", "state_machine", "simulation"], "levels": ["L3", "L4", "L5"], "roles": ["backend"],
        "expected_minutes": 20,
        "optimal_complexity": {"time": "O(n)", "space": "O(keys)"},
        "clarifications": [
            {"q": "Is a declined request's key remembered?", "a": "Yes; every first request's key is remembered, whatever its result.", "keywords": ["declined key", "remember", "failed request", "retry after decline"]},
            {"q": "What makes a retry a duplicate rather than a conflict?", "a": "Same key with the same account and amount is a duplicate; any difference is a conflict.", "keywords": ["duplicate", "conflict", "same payload", "different amount"]},
            {"q": "Can a balance go negative?", "a": "No; a payment larger than the balance is declined.", "keywords": ["negative", "overdraft", "below zero"]},
            {"q": "Should I return the final balances too?", "a": "No, only the list of results.", "keywords": ["final balance", "return balances", "output"]},
            {"q": "Should I change the balances input?", "a": "Treat it as the starting balances; changing your own copy is fine.", "keywords": ["mutate", "modify the input", "copy"]},
        ],
        "hint_ladder": [
            "What must you remember about a key to answer a retry?",
            "Store each key's original account and amount when you first see it.",
            "A map key → (account, amount); look it up before doing anything else.",
            "If the key is known: duplicate when the payload matches, else conflict. Otherwise remember it, then check the account, then the balance, and debit on ok.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "A retry should return the ORIGINAL response, including the transaction id, not just 'duplicate'. What would you store?", "escalation": 1, "expectedAnswer": "Store the full response with the key and replay it; key scoped per client."},
            {"id": "fu2", "spoken": "Two retries with the same key arrive at the same moment on different servers. How do you avoid charging twice?", "escalation": 3, "expectedAnswer": "Atomic insert of the key (unique constraint) in the same transaction as the debit; in-progress state; the loser waits or gets 409."},
            {"id": "fu3", "spoken": "How long would you keep idempotency keys, and why?", "escalation": 2, "expectedAnswer": "Longer than the client's retry horizon (e.g. 24h), with expiry to bound storage; document it."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Key map checked first, correct status order.", "5": "Unaided, and a correct concurrent design."},
            "verification": {"3": "Tests duplicate vs conflict.", "5": "Also tests a retried decline and an unknown account."},
        },
        "pitfalls": ["Checking the balance before the key", "Not remembering declined keys", "Debiting on a duplicate"],
        "signature": {"python": "process_payments", "javascript": "processPayments", "params": ["balances", "requests"], "compare": "exact"},
        "starter_code": {
            "python": "def process_payments(balances: dict[str, int], requests: list[list]) -> list[str]:\n    # Write your solution here\n    pass\n",
            "javascript": "function processPayments(balances, requests) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Remember each key's payload; duplicates and conflicts never touch balances.",
            "complexity": "O(n) time",
            "python": (
                "def process_payments(balances, requests):\n"
                "    bal = dict(balances)\n"
                "    seen = {}\n"
                "    out = []\n"
                "    for key, account, amount in requests:\n"
                "        if key in seen:\n"
                "            out.append('duplicate' if seen[key] == (account, amount) else 'conflict')\n"
                "            continue\n"
                "        seen[key] = (account, amount)\n"
                "        if account not in bal:\n"
                "            out.append('unknown_account')\n"
                "        elif bal[account] < amount:\n"
                "            out.append('declined')\n"
                "        else:\n"
                "            bal[account] -= amount\n"
                "            out.append('ok')\n"
                "    return out\n"
            ),
            "javascript": (
                "function processPayments(balances, requests) {\n"
                "  const bal = new Map(Object.entries(balances)), seen = new Map(), out = [];\n"
                "  for (const [key, account, amount] of requests) {\n"
                "    if (seen.has(key)) { const [a, m] = seen.get(key); out.push(a === account && m === amount ? 'duplicate' : 'conflict'); continue; }\n"
                "    seen.set(key, [account, amount]);\n"
                "    if (!bal.has(account)) out.push('unknown_account');\n"
                "    else if (bal.get(account) < amount) out.push('declined');\n"
                "    else { bal.set(account, bal.get(account) - amount); out.push('ok'); }\n"
                "  }\n"
                "  return out;\n"
                "}\n"
            ),
        },
        "tests": [
            {"args": [{"acc1": 100}, [["k1", "acc1", 60], ["k1", "acc1", 60], ["k2", "acc1", 60], ["k1", "acc1", 5]]], "visible": True},
            {"args": [{}, []], "visible": True, "category": "edge"},
            {"args": [{"a": 10}, [["k", "a", 50], ["k", "a", 50], ["k2", "a", 10]]], "category": "trap"},
            {"args": [{"a": 10}, [["k", "b", 5], ["k", "a", 5]]], "category": "trap"},
            {"args": [{"a": 30, "b": 5}, [["1", "a", 30], ["2", "b", 5], ["3", "a", 1], ["2", "b", 6]]]},
            {"args": [{"a": 0}, [["z", "a", 1]]], "category": "edge"},
        ],
    },
    # ══ platform ═════════════════════════════════════════════════════════════
    {
        "id": "token_bucket",
        "title": "Token bucket admission",
        "statement": (
            "A token bucket holds at most `capacity` tokens and starts full. Tokens refill continuously at `rate` "
            "tokens per second (fractions count), never above capacity. Requests arrive at the given times in "
            "milliseconds (sorted). A request is admitted if at least one whole token is available, and then uses one "
            "token. Return a list of booleans, one per request."
        ),
        "constraints": ["0 ≤ n ≤ 10^5", "times sorted, integers", "1 ≤ capacity ≤ 10^6", "0 < rate ≤ 10^6"],
        "examples": [
            {"input": "times = [0, 0, 0, 500, 1000], capacity = 2, rate = 1", "output": "[true, true, false, false, true]"},
        ],
        "difficulty": 3, "topics": ["simulation", "rate_limiting"], "levels": ["L3", "L4", "L5"], "roles": ["platform", "backend"],
        "expected_minutes": 20,
        "optimal_complexity": {"time": "O(n)", "space": "O(1)"},
        "clarifications": [
            {"q": "Does the bucket start full?", "a": "Yes, with `capacity` tokens.", "keywords": ["start full", "initial", "starts empty", "begin"]},
            {"q": "Do partial tokens count?", "a": "They accumulate, but a request needs at least one whole token.", "keywords": ["partial", "fraction", "half token", "continuous"]},
            {"q": "Are times in seconds or milliseconds?", "a": "Milliseconds; the rate is per second.", "keywords": ["seconds", "milliseconds", "units", "ms"]},
            {"q": "Does a rejected request use a token?", "a": "No.", "keywords": ["rejected", "denied", "use a token"]},
            {"q": "Can two requests have the same time?", "a": "Yes.", "keywords": ["same time", "simultaneous", "same timestamp"]},
        ],
        "hint_ladder": [
            "Do you need a timer that adds tokens, or can you compute them when a request arrives?",
            "Compute the refill lazily from the time since the previous request.",
            "tokens = min(capacity, tokens + elapsed_ms * rate / 1000) at each request.",
            "Start tokens = capacity, last = first time; per request refill lazily, then admit and subtract one if tokens >= 1.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "How is a token bucket different from the sliding-window limiter, and when would you pick each?", "escalation": 1, "expectedAnswer": "Token bucket allows bursts up to capacity with an average rate and O(1) state; sliding window is a strict count per window."},
            {"id": "fu2", "spoken": "Floating-point tokens drift over a long time. How would you avoid that?", "escalation": 2, "expectedAnswer": "Store time in integer units and tokens scaled (e.g. milli-tokens), or keep the 'theoretical arrival time' (GCRA)."},
            {"id": "fu3", "spoken": "You need one bucket shared by a hundred gateway instances. How?", "escalation": 3, "expectedAnswer": "Central store with atomic update (Redis script / GCRA), or split capacity per instance and rebalance."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Lazy refill with the cap, at most a direction hint.", "5": "Unaided, and GCRA or a distributed design."},
            "verification": {"3": "Tests a burst at one timestamp.", "5": "Also tests refill to the cap after a long gap."},
        },
        "pitfalls": ["Refilling above capacity", "Mixing seconds and milliseconds", "Starting the bucket empty"],
        "signature": {"python": "token_bucket", "javascript": "tokenBucket", "params": ["times", "capacity", "rate"], "compare": "exact"},
        "starter_code": {
            "python": "def token_bucket(times: list[int], capacity: int, rate: float) -> list[bool]:\n    # Write your solution here\n    pass\n",
            "javascript": "function tokenBucket(times, capacity, rate) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Lazy refill between requests, capped at capacity.",
            "complexity": "O(n) time, O(1) space",
            "python": (
                "def token_bucket(times, capacity, rate):\n"
                "    tokens = float(capacity)\n"
                "    last = None\n"
                "    out = []\n"
                "    for t in times:\n"
                "        if last is not None:\n"
                "            tokens = min(capacity, tokens + (t - last) * rate / 1000)\n"
                "        last = t\n"
                "        if tokens >= 1 - 1e-9:  # small steps add up to a hair under 1\n"
                "            tokens -= 1\n"
                "            out.append(True)\n"
                "        else:\n"
                "            out.append(False)\n"
                "    return out\n"
            ),
            "javascript": (
                "function tokenBucket(times, capacity, rate) {\n"
                "  let tokens = capacity, last = null; const out = [];\n"
                "  for (const t of times) {\n"
                "    if (last !== null) tokens = Math.min(capacity, tokens + (t - last) * rate / 1000);\n"
                "    last = t;\n"
                "    if (tokens >= 1 - 1e-9) { tokens -= 1; out.push(true); } else out.push(false);\n"
                "  }\n"
                "  return out;\n"
                "}\n"
            ),
        },
        "tests": [
            {"args": [[0, 0, 0, 500, 1000], 2, 1], "visible": True},
            {"args": [[], 5, 1], "visible": True, "category": "edge"},
            {"args": [[0, 1, 2, 3], 1, 1000], "category": "edge"},
            {"args": [[0, 0, 100000, 100000, 100000], 2, 1], "category": "trap"},
            {"args": [[0, 250, 500, 750, 1000, 1250], 1, 2]},
            {"args": [[0, 0, 0, 0, 2000, 2000, 2000], 3, 0.5], "category": "trap"},
        ],
    },
    {
        "id": "ring_owners",
        "title": "Consistent hashing: which node owns each key?",
        "statement": (
            "Servers sit on a hash ring at given positions: nodes = [[name, position], ...], positions distinct. Each "
            "key (already hashed to a position) belongs to the first node at or after its position going clockwise; a "
            "key past the last node wraps around to the node with the smallest position. Return the owning node's name "
            "for each key, in order."
        ),
        "constraints": ["1 ≤ nodes ≤ 10^4", "0 ≤ keys ≤ 10^5", "0 ≤ positions ≤ 10^9"],
        "examples": [
            {"input": "nodes = [[\"a\", 100], [\"b\", 300]], keys = [50, 100, 200, 301]", "output": "[\"a\", \"a\", \"b\", \"a\"]"},
        ],
        "difficulty": 3, "topics": ["binary_search", "sorting", "hashing"], "levels": ["L3", "L4", "L5"], "roles": ["platform", "backend"],
        "expected_minutes": 20,
        "optimal_complexity": {"time": "O((n + k) log n)", "space": "O(n)"},
        "clarifications": [
            {"q": "Does a node own a key at exactly its position?", "a": "Yes, 'at or after' includes equal.", "keywords": ["exactly", "same position", "equal", "on the node"]},
            {"q": "What happens past the last node?", "a": "Wrap around to the node with the smallest position.", "keywords": ["wrap", "past the last", "end of the ring", "after the largest"]},
            {"q": "Are node positions sorted in the input?", "a": "No.", "keywords": ["sorted", "order of the nodes", "unsorted"]},
            {"q": "Do I need to hash the keys?", "a": "No, keys are already ring positions.", "keywords": ["hash function", "hash the key", "md5", "already hashed"]},
            {"q": "Can two nodes share a position?", "a": "No, positions are distinct.", "keywords": ["same position", "collision", "duplicate position"]},
        ],
        "hint_ladder": [
            "Checking every node for every key is n × k. What would make one lookup faster?",
            "If node positions were sorted, the owner is the first position ≥ the key.",
            "Sort nodes by position once and binary-search each key.",
            "Sort nodes; for each key i = bisect_left(positions, key); owner = nodes[i % n].",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "With three nodes the load is very uneven. How do virtual nodes fix that?", "escalation": 2, "expectedAnswer": "Each server gets many ring positions (hash of name#i); load spreads more evenly; weight capacity by vnode count."},
            {"id": "fu2", "spoken": "A node is added. Which keys move, and roughly how many?", "escalation": 2, "expectedAnswer": "Only keys between the new node's predecessor and itself; about k/n on average."},
            {"id": "fu3", "spoken": "How would you add replication so each key lives on three nodes?", "escalation": 3, "expectedAnswer": "Walk clockwise to the next 3 distinct physical servers, skipping vnodes of the same server; consider racks/zones."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Sort plus binary search with wrap-around, at most a direction hint.", "5": "Unaided, and explains vnodes and key movement."},
            "verification": {"3": "Tests the wrap-around and an exact hit.", "5": "Also tests a single node and unsorted input."},
        },
        "pitfalls": ["Forgetting the wrap-around", "Using bisect_right (misses exact hits)", "Linear scan per key"],
        "signature": {"python": "ring_owners", "javascript": "ringOwners", "params": ["nodes", "keys"], "compare": "exact"},
        "starter_code": {
            "python": "def ring_owners(nodes: list[list], keys: list[int]) -> list[str]:\n    # Write your solution here\n    pass\n",
            "javascript": "function ringOwners(nodes, keys) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Sort nodes by position; binary search the first position ≥ key, wrapping.",
            "complexity": "O((n + k) log n)",
            "python": (
                "def ring_owners(nodes, keys):\n"
                "    import bisect\n"
                "    ring = sorted(nodes, key=lambda n: n[1])\n"
                "    pos = [p for _, p in ring]\n"
                "    return [ring[bisect.bisect_left(pos, k) % len(ring)][0] for k in keys]\n"
            ),
            "javascript": (
                "function ringOwners(nodes, keys) {\n"
                "  const ring = [...nodes].sort((a, b) => a[1] - b[1]);\n"
                "  return keys.map((k) => {\n"
                "    let lo = 0, hi = ring.length;\n"
                "    while (lo < hi) { const m = (lo + hi) >> 1; if (ring[m][1] < k) lo = m + 1; else hi = m; }\n"
                "    return ring[lo % ring.length][0];\n"
                "  });\n"
                "}\n"
            ),
        },
        "tests": [
            {"args": [[["a", 100], ["b", 300]], [50, 100, 200, 301]], "visible": True},
            {"args": [[["only", 5]], [0, 5, 6]], "visible": True, "category": "edge"},
            {"args": [[["z", 900], ["x", 10], ["y", 500]], [10, 11, 501, 901]], "category": "trap"},
            {"args": [[["a", 0], ["b", 1000000000]], [0, 1, 1000000000]], "category": "edge"},
            {"args": [[["a", 1]], []], "category": "edge"},
            {"args": [[["n1", 250], ["n2", 750], ["n3", 500]], [0, 250, 251, 499, 500, 749, 750, 751]]},
            {"gen": _ring_large, "category": "large", "weight": 2},
        ],
    },
    {
        "id": "critical_path",
        "title": "Shortest build time for a task graph",
        "statement": (
            "A build has tasks [name, duration, [dependencies]]. A task can start once all its dependencies have "
            "finished, and any number of tasks can run at the same time. Return the shortest time to finish every task. "
            "Return -1 if the dependencies contain a cycle. Every dependency names a task in the list."
        ),
        "constraints": ["0 ≤ tasks ≤ 10^4", "0 ≤ duration ≤ 10^6", "dependencies total ≤ 10^5"],
        "examples": [
            {"input": "[[\"fetch\",2,[]],[\"compile\",5,[\"fetch\"]],[\"lint\",1,[\"fetch\"]],[\"package\",3,[\"compile\",\"lint\"]]]", "output": "10"},
        ],
        "difficulty": 4, "topics": ["graphs", "topological_sort", "dynamic_programming"], "levels": ["L4", "L5", "L6"], "roles": ["platform", "data"],
        "expected_minutes": 30,
        "optimal_complexity": {"time": "O(V + E)", "space": "O(V + E)"},
        "clarifications": [
            {"q": "Is there a limit on parallel workers?", "a": "No, any number of tasks can run at once.", "keywords": ["workers", "parallel", "machines", "how many at once", "cpus"]},
            {"q": "What should I return for a cycle?", "a": "-1.", "keywords": ["cycle", "circular", "loop", "deadlock"]},
            {"q": "Can a task have zero duration?", "a": "Yes.", "keywords": ["zero duration", "duration 0", "instant"]},
            {"q": "Can the list be empty?", "a": "Yes; the answer is 0.", "keywords": ["empty", "no tasks"]},
            {"q": "Can a dependency be listed twice?", "a": "Possibly; it means the same as once.", "keywords": ["twice", "duplicate dependency", "listed twice"]},
        ],
        "hint_ladder": [
            "When is the earliest a task can start?",
            "A task starts when its slowest dependency finishes, so finish = duration + max(finish of dependencies).",
            "Process tasks in topological order (Kahn's algorithm) carrying each task's earliest start.",
            "Kahn: indegrees, queue of zero-indegree tasks; pop, finish = start + duration, push start of children = max(start, finish); answer is the max finish, or -1 if not every task was processed.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Now you have only k build machines. Does your answer still hold?", "escalation": 2, "expectedAnswer": "No; it becomes a scheduling problem (NP-hard in general); list scheduling with critical-path priority is a good heuristic."},
            {"id": "fu2", "spoken": "Return the tasks on the critical path, the ones that make the build take that long.", "escalation": 2, "expectedAnswer": "Track the predecessor that set each start; walk back from the task with the max finish."},
            {"id": "fu3", "spoken": "Builds are cached: unchanged tasks take zero time. How would your tool decide what is unchanged?", "escalation": 3, "expectedAnswer": "Content hash of inputs + dependency outputs (like Bazel); a change invalidates downstream tasks."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Topological order with max over dependencies and cycle detection, at most a direction hint.", "5": "Unaided, and the critical-path follow-up."},
            "verification": {"3": "Tests a cycle and the empty graph.", "5": "Also tests zero durations and a diamond."},
        },
        "pitfalls": ["Summing all durations", "Recursion without cycle detection", "Recomputing paths exponentially without memoization"],
        "signature": {"python": "critical_path", "javascript": "criticalPath", "params": ["tasks"], "compare": "exact"},
        "starter_code": {
            "python": "def critical_path(tasks: list[list]) -> int:\n    # Write your solution here\n    pass\n",
            "javascript": "function criticalPath(tasks) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Kahn's topological order carrying earliest start times; -1 if a cycle leaves tasks unprocessed.",
            "complexity": "O(V + E) time and space",
            "python": (
                "def critical_path(tasks):\n"
                "    from collections import deque\n"
                "    dur = {name: d for name, d, _ in tasks}\n"
                "    indeg = {name: 0 for name in dur}\n"
                "    children = {name: [] for name in dur}\n"
                "    for name, _, deps in tasks:\n"
                "        for dep in deps:\n"
                "            indeg[name] += 1\n"
                "            children[dep].append(name)\n"
                "    start = {name: 0 for name in dur}\n"
                "    q = deque(name for name in dur if indeg[name] == 0)\n"
                "    done, best = 0, 0\n"
                "    while q:\n"
                "        name = q.popleft()\n"
                "        done += 1\n"
                "        finish = start[name] + dur[name]\n"
                "        best = max(best, finish)\n"
                "        for child in children[name]:\n"
                "            start[child] = max(start[child], finish)\n"
                "            indeg[child] -= 1\n"
                "            if indeg[child] == 0:\n"
                "                q.append(child)\n"
                "    return best if done == len(dur) else -1\n"
            ),
            "javascript": (
                "function criticalPath(tasks) {\n"
                "  const dur = new Map(), indeg = new Map(), children = new Map(), start = new Map();\n"
                "  for (const [n, d] of tasks) { dur.set(n, d); indeg.set(n, 0); children.set(n, []); start.set(n, 0); }\n"
                "  for (const [n, , deps] of tasks) for (const d of deps) { indeg.set(n, indeg.get(n) + 1); children.get(d).push(n); }\n"
                "  const q = [...dur.keys()].filter((n) => indeg.get(n) === 0);\n"
                "  let head = 0, best = 0;\n"
                "  while (head < q.length) {\n"
                "    const n = q[head++], finish = start.get(n) + dur.get(n);\n"
                "    best = Math.max(best, finish);\n"
                "    for (const c of children.get(n)) { start.set(c, Math.max(start.get(c), finish)); indeg.set(c, indeg.get(c) - 1); if (indeg.get(c) === 0) q.push(c); }\n"
                "  }\n"
                "  return head === dur.size ? best : -1;\n"
                "}\n"
            ),
        },
        "tests": [
            {"args": [[["fetch", 2, []], ["compile", 5, ["fetch"]], ["lint", 1, ["fetch"]], ["package", 3, ["compile", "lint"]]]], "visible": True},
            {"args": [[]], "visible": True, "category": "edge"},
            {"args": [[["a", 1, ["b"]], ["b", 1, ["a"]]]], "category": "trap"},
            {"args": [[["a", 3, []], ["b", 4, []], ["c", 0, ["a", "b"]]]], "category": "edge"},
            {"args": [[["x", 2, []], ["y", 2, ["x", "x"]]]], "category": "trap"},
            {"args": [[["a", 1, []], ["b", 2, ["a"]], ["c", 3, ["b"]], ["d", 10, []], ["e", 1, ["c", "d"]], ["f", 1, ["e", "f"]]]], "category": "trap"},
            {"args": [[["s", 1, []], ["l", 4, ["s"]], ["r", 2, ["s"]], ["m", 1, ["l", "r"]], ["t", 6, ["s"]]]]},
        ],
    },
    # ══ data ═════════════════════════════════════════════════════════════════
    {
        "id": "daily_totals",
        "title": "Daily revenue totals",
        "statement": (
            "Given payment events [date, user, amount_cents], with dates as \"YYYY-MM-DD\" strings, return the total "
            "amount per date as [[date, total], ...] sorted by date. Only dates that appear in the input are listed."
        ),
        "constraints": ["0 ≤ n ≤ 10^5", "amounts are integers and may be negative (refunds)"],
        "examples": [
            {"input": "[[\"2024-03-02\",\"u1\",500],[\"2024-03-01\",\"u2\",300],[\"2024-03-02\",\"u3\",-100]]", "output": "[[\"2024-03-01\", 300], [\"2024-03-02\", 400]]"},
        ],
        "difficulty": 2, "topics": ["hashing", "sorting", "aggregation"], "levels": ["L3", "L4"], "roles": ["data"],
        "expected_minutes": 15,
        "optimal_complexity": {"time": "O(n + d log d)", "space": "O(d)"},
        "clarifications": [
            {"q": "Can amounts be negative?", "a": "Yes, refunds are negative.", "keywords": ["negative", "refund", "minus"]},
            {"q": "Should dates with no events appear with 0?", "a": "No, only dates in the input.", "keywords": ["missing dates", "no events", "fill", "zero days", "gaps"]},
            {"q": "Is a date with a total of 0 listed?", "a": "Yes, if it appears in the input.", "keywords": ["total of zero", "sums to zero", "zero total"]},
            {"q": "Are the events sorted?", "a": "No.", "keywords": ["sorted", "order", "unsorted"]},
            {"q": "Does the user matter?", "a": "Not for this question.", "keywords": ["user", "per user", "group by user"]},
        ],
        "hint_ladder": [
            "What would you group by?",
            "Group by the date and add up the amounts.",
            "A map date → total, then sort the dates.",
            "Accumulate totals in a dict, then return [[d, totals[d]] for d in sorted(totals)]; the date format sorts correctly as text.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Write the same thing in SQL.", "escalation": 1, "expectedAnswer": "SELECT date, SUM(amount) FROM payments GROUP BY date ORDER BY date;"},
            {"id": "fu2", "spoken": "The events have timestamps in UTC but the business reports in New York time. What changes?", "escalation": 2, "expectedAnswer": "Convert to local time before taking the date; beware DST; store the reporting timezone explicitly."},
            {"id": "fu3", "spoken": "There are ten billion events. How would you compute this every day?", "escalation": 3, "expectedAnswer": "Partition by date, incremental aggregation of new partitions only, map-reduce/Spark, late-arriving events handling."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Group-and-sum with sorting.", "5": "Also handles timezones and incremental processing."},
            "verification": {"3": "Tests negative amounts and empty input.", "5": "Also tests a zero-total date."},
        },
        "pitfalls": ["Dropping zero-total dates", "Sorting dates numerically in a broken way", "Floating-point money"],
        "signature": {"python": "daily_totals", "javascript": "dailyTotals", "params": ["events"], "compare": "exact"},
        "starter_code": {
            "python": "def daily_totals(events: list[list]) -> list[list]:\n    # Write your solution here\n    pass\n",
            "javascript": "function dailyTotals(events) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Sum per date in a map; output sorted by date.",
            "complexity": "O(n + d log d)",
            "python": (
                "def daily_totals(events):\n"
                "    totals = {}\n"
                "    for date, _user, amount in events:\n"
                "        totals[date] = totals.get(date, 0) + amount\n"
                "    return [[d, totals[d]] for d in sorted(totals)]\n"
            ),
            "javascript": (
                "function dailyTotals(events) {\n"
                "  const totals = new Map();\n"
                "  for (const [date, , amount] of events) totals.set(date, (totals.get(date) || 0) + amount);\n"
                "  return [...totals.keys()].sort().map((d) => [d, totals.get(d)]);\n"
                "}\n"
            ),
        },
        "tests": [
            {"args": [[["2024-03-02", "u1", 500], ["2024-03-01", "u2", 300], ["2024-03-02", "u3", -100]]], "visible": True},
            {"args": [[]], "visible": True, "category": "edge"},
            {"args": [[["2024-01-05", "a", 100], ["2024-01-05", "b", -100]]], "category": "trap"},
            {"args": [[["2023-12-31", "a", 1], ["2024-01-01", "a", 2], ["2023-02-28", "b", 3]]]},
            {"args": [[["2024-06-01", "x", 7]]], "category": "edge"},
        ],
    },
    {
        "id": "count_sessions",
        "title": "Sessions per user",
        "statement": (
            "Given click events [user, timestamp_seconds] in no particular order, split each user's events into "
            "sessions: a new session starts when the gap since that user's previous event is strictly greater than "
            "`gap` seconds. Return an object mapping each user to their number of sessions."
        ),
        "constraints": ["0 ≤ n ≤ 10^5", "0 ≤ timestamp ≤ 10^9", "1 ≤ gap ≤ 10^6"],
        "examples": [
            {"input": "events = [[\"a\",100],[\"a\",10],[\"b\",5],[\"a\",40]], gap = 30", "output": "{\"a\": 2, \"b\": 1}"},
        ],
        "difficulty": 3, "topics": ["sorting", "hashing", "grouping"], "levels": ["L3", "L4", "L5"], "roles": ["data", "ml"],
        "expected_minutes": 20,
        "optimal_complexity": {"time": "O(n log n)", "space": "O(n)"},
        "clarifications": [
            {"q": "Is a gap of exactly `gap` seconds a new session?", "a": "No, only a gap strictly greater than `gap`.", "keywords": ["exactly", "equal", "boundary", "greater or equal"]},
            {"q": "Are events sorted by time?", "a": "No, in no particular order.", "keywords": ["sorted", "order", "unsorted"]},
            {"q": "Can a user have two events at the same second?", "a": "Yes; that is a gap of 0.", "keywords": ["same second", "same timestamp", "duplicate"]},
            {"q": "Do users with no events appear?", "a": "Only users in the input appear.", "keywords": ["no events", "missing users", "zero sessions"]},
        ],
        "hint_ladder": [
            "What do you need to look at for one user?",
            "Group each user's timestamps and put them in time order.",
            "Sort each user's times and count gaps larger than `gap`; sessions = 1 + that count.",
            "dict user → list of times; for each, sort numerically and count consecutive differences > gap, plus one.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Write this as a SQL query with window functions.", "escalation": 2, "expectedAnswer": "LAG(ts) OVER (PARTITION BY user ORDER BY ts); flag ts - prev > gap OR prev IS NULL; SUM(flag) GROUP BY user."},
            {"id": "fu2", "spoken": "Events arrive as a stream and some arrive late. How would you assign sessions?", "escalation": 3, "expectedAnswer": "Session windows with allowed lateness/watermarks; merge sessions when a late event bridges two; emit updates."},
            {"id": "fu3", "spoken": "How would you choose the gap value?", "escalation": 1, "expectedAnswer": "Look at the distribution of inter-event gaps (elbow), product meaning (30 min convention), sensitivity analysis."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Group, sort, count gaps.", "5": "Also the SQL window-function version."},
            "verification": {"3": "Tests the exact-gap boundary.", "5": "Also tests unsorted input and duplicate timestamps."},
        },
        "pitfalls": ["Not sorting each user's events", "JavaScript's default sort compares numbers as text", "Using >= instead of >"],
        "signature": {"python": "count_sessions", "javascript": "countSessions", "params": ["events", "gap"], "compare": "exact"},
        "starter_code": {
            "python": "def count_sessions(events: list[list], gap: int) -> dict[str, int]:\n    # Write your solution here\n    pass\n",
            "javascript": "function countSessions(events, gap) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Group times per user, sort, count gaps above the threshold.",
            "complexity": "O(n log n)",
            "python": (
                "def count_sessions(events, gap):\n"
                "    by_user = {}\n"
                "    for user, t in events:\n"
                "        by_user.setdefault(user, []).append(t)\n"
                "    out = {}\n"
                "    for user, times in by_user.items():\n"
                "        times.sort()\n"
                "        out[user] = 1 + sum(1 for a, b in zip(times, times[1:]) if b - a > gap)\n"
                "    return out\n"
            ),
            "javascript": (
                "function countSessions(events, gap) {\n"
                "  const byUser = new Map();\n"
                "  for (const [u, t] of events) { if (!byUser.has(u)) byUser.set(u, []); byUser.get(u).push(t); }\n"
                "  const out = {};\n"
                "  for (const [u, times] of byUser) {\n"
                "    times.sort((a, b) => a - b);\n"
                "    let n = 1; for (let i = 1; i < times.length; i++) if (times[i] - times[i - 1] > gap) n++;\n"
                "    out[u] = n;\n"
                "  }\n"
                "  return out;\n"
                "}\n"
            ),
        },
        "tests": [
            {"args": [[["a", 100], ["a", 10], ["b", 5], ["a", 40]], 30], "visible": True},
            {"args": [[], 30], "visible": True, "category": "edge"},
            {"args": [[["a", 0], ["a", 30], ["a", 61]], 30], "category": "trap"},
            {"args": [[["u", 9], ["u", 100], ["u", 10], ["u", 1000]], 50], "category": "trap"},
            {"args": [[["x", 5], ["x", 5], ["y", 1], ["y", 2000]], 1800]},
            {"gen": _sessions_large, "category": "large", "weight": 2},
        ],
    },
    {
        "id": "validate_rows",
        "title": "Validate an uploaded CSV",
        "statement": (
            "A partner uploads a file as a list of lines, split by `delimiter`. Line 1 is a header naming the columns, "
            "which include id, email and amount in any order (other columns may exist). Check every later line, "
            "skipping blank lines, and report the FIRST problem on each bad line as [line_number, code], line numbers "
            "starting at 1. Checks, in order: \"column_count\" (not the header's number of fields); \"bad_id\" (id is "
            "not digits 0-9 only); \"bad_email\" (email does not contain exactly one '@' with text on both sides); "
            "\"bad_amount\" (amount is not an optional '-', digits, then optionally '.' and one or two digits); "
            "\"duplicate_id\" (the id, as a number, was already used by an earlier VALID line). Fields are trimmed of "
            "surrounding spaces. A line with no problem is valid."
        ),
        "constraints": ["1 ≤ lines ≤ 10^5", "fields never contain the delimiter or quotes"],
        "examples": [
            {"input": "lines = [\"id,email,amount\", \"1,a@x.com,10.50\", \"x,b@x.com,1\", \"1,c@x.com,2\"], delimiter = \",\"",
             "output": "[[3, \"bad_id\"], [4, \"duplicate_id\"]]"},
        ],
        "difficulty": 3, "topics": ["strings", "parsing", "validation", "hashing"], "levels": ["L3", "L4", "L5"], "roles": ["data", "backend"],
        "expected_minutes": 25,
        "optimal_complexity": {"time": "O(total characters)", "space": "O(valid ids)"},
        "clarifications": [
            {"q": "Which problem do I report if a line has several?", "a": "Only the first, in the order the checks are listed.", "keywords": ["several", "multiple errors", "more than one", "which error"]},
            {"q": "Does a duplicate of an invalid line count?", "a": "No; only ids from earlier valid lines count as used.", "keywords": ["invalid line", "earlier line", "duplicate of", "used id"]},
            {"q": "Are 007 and 7 the same id?", "a": "Yes, ids are compared as numbers.", "keywords": ["leading zero", "007", "as numbers", "string compare"]},
            {"q": "How are blank lines handled?", "a": "Skipped; they still count for line numbers.", "keywords": ["blank", "empty line", "whitespace line"]},
            {"q": "Can the header have extra columns or a different order?", "a": "Yes, look columns up by name.", "keywords": ["order", "extra column", "header", "column position"]},
            {"q": "Is a negative amount valid?", "a": "Yes, a leading '-' is allowed.", "keywords": ["negative", "minus", "refund"]},
        ],
        "hint_ladder": [
            "How will you find the id, email and amount fields on each line?",
            "Read the header once to map column names to positions.",
            "For each line, run the checks in the stated order and stop at the first failure; remember ids of valid lines in a set.",
            "Header → index map; for i, line from line 2: skip blank; split and trim; check count, then id digits, then email, then amount regex, then int(id) in the valid set; record [i, code] or add the id.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Real CSV has quoted fields that contain commas. How would that change your parser?", "escalation": 2, "expectedAnswer": "A small state machine for quotes and escaped quotes, or a proper CSV library; split is no longer enough."},
            {"id": "fu2", "spoken": "The file has five million rows. How would you validate it without loading it all, and report progress?", "escalation": 2, "expectedAnswer": "Stream line by line; ids in a set (or a disk-backed/bloom structure); cap reported errors; periodic progress."},
            {"id": "fu3", "spoken": "Ops wants to fix the bad rows and re-upload only those. How would you design that?", "escalation": 3, "expectedAnswer": "Keep a run record with row-level errors keyed by id; accept a partial re-upload; idempotent upsert by id; audit history."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Header map, ordered checks, valid-id set.", "5": "Unaided, with a streaming/quoted-CSV plan."},
            "verification": {"3": "Tests the check order and a duplicate.", "5": "Also tests leading zeros, blank lines and reordered columns."},
        },
        "pitfalls": ["Assuming a fixed column order", "Counting ids from invalid lines as used", "str.isdigit accepting non-ASCII digits", "Renumbering lines after skipping blanks"],
        "signature": {"python": "validate_rows", "javascript": "validateRows", "params": ["lines", "delimiter"], "compare": "exact"},
        "starter_code": {
            "python": "def validate_rows(lines: list[str], delimiter: str) -> list[list]:\n    # Write your solution here\n    pass\n",
            "javascript": "function validateRows(lines, delimiter) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Header index map; ordered checks per line; a set of ids from valid lines.",
            "complexity": "O(total characters)",
            "python": (
                "def validate_rows(lines, delimiter):\n"
                "    import re\n"
                "    header = [h.strip() for h in lines[0].split(delimiter)]\n"
                "    col = {name: i for i, name in enumerate(header)}\n"
                "    used, errors = set(), []\n"
                "    for number, line in enumerate(lines[1:], start=2):\n"
                "        if not line.strip():\n"
                "            continue\n"
                "        cells = [c.strip() for c in line.split(delimiter)]\n"
                "        if len(cells) != len(header):\n"
                "            errors.append([number, 'column_count'])\n"
                "            continue\n"
                "        rid, email, amount = cells[col['id']], cells[col['email']], cells[col['amount']]\n"
                "        if not re.fullmatch(r'[0-9]+', rid):\n"
                "            errors.append([number, 'bad_id'])\n"
                "        elif not re.fullmatch(r'[^@]+@[^@]+', email):\n"
                "            errors.append([number, 'bad_email'])\n"
                "        elif not re.fullmatch(r'-?[0-9]+(\\.[0-9]{1,2})?', amount):\n"
                "            errors.append([number, 'bad_amount'])\n"
                "        elif int(rid) in used:\n"
                "            errors.append([number, 'duplicate_id'])\n"
                "        else:\n"
                "            used.add(int(rid))\n"
                "    return errors\n"
            ),
            "javascript": (
                "function validateRows(lines, delimiter) {\n"
                "  const header = lines[0].split(delimiter).map((h) => h.trim());\n"
                "  const col = {}; header.forEach((h, i) => { col[h] = i; });\n"
                "  const used = new Set(), errors = [];\n"
                "  for (let i = 1; i < lines.length; i++) {\n"
                "    const line = lines[i], number = i + 1;\n"
                "    if (!line.trim()) continue;\n"
                "    const cells = line.split(delimiter).map((c) => c.trim());\n"
                "    if (cells.length !== header.length) { errors.push([number, 'column_count']); continue; }\n"
                "    const id = cells[col.id], email = cells[col.email], amount = cells[col.amount];\n"
                "    if (!/^[0-9]+$/.test(id)) errors.push([number, 'bad_id']);\n"
                "    else if (!/^[^@]+@[^@]+$/.test(email)) errors.push([number, 'bad_email']);\n"
                "    else if (!/^-?[0-9]+(\\.[0-9]{1,2})?$/.test(amount)) errors.push([number, 'bad_amount']);\n"
                "    else if (used.has(BigInt(id))) errors.push([number, 'duplicate_id']);\n"
                "    else used.add(BigInt(id));\n"
                "  }\n"
                "  return errors;\n"
                "}\n"
            ),
        },
        "tests": [
            {"args": [["id,email,amount", "1,a@x.com,10.50", "x,b@x.com,1", "1,c@x.com,2"], ","], "visible": True},
            {"args": [["id,email,amount"], ","], "visible": True, "category": "edge"},
            {"args": [["amount;id;email", "5;1;a@b", "5.123;2;b@c", "-3;3;c@d"], ";"], "category": "trap"},
            {"args": [["id,email,amount", "1,bad,1", "1,a@b,1", "01,c@d,2"], ","], "category": "trap"},
            {"args": [["id,email,amount,note", "1,a@b,1,x", "2,a@b,1", "", "3,@b,1,y", "4,a@@b,1,z"], ","], "category": "edge"},
            {"args": [["id | email | amount", " 7 | a@b | 3 ", "8|a@b|.5", "9|a@b|5."], "|"]},
        ],
    },
    {
        "id": "funnel_counts",
        "title": "Funnel conversion counts",
        "statement": (
            "A product funnel is a list of step names, e.g. [\"view\", \"cart\", \"pay\"]. Given events [user, "
            "timestamp, step], count for each step how many users reached it IN ORDER: starting from one of their "
            "steps[0] events at time t0, they did steps[1], then steps[2], and so on, each later than the previous one "
            "and all at most `window` seconds after t0. A user counts at the furthest step they reach from their best "
            "starting event. Return the list of counts, one per step. One user's events all have different timestamps."
        ),
        "constraints": ["0 ≤ events ≤ 10^4", "1 ≤ steps ≤ 10", "1 ≤ window ≤ 10^7"],
        "examples": [
            {"input": "events = [[\"u1\",1,\"view\"],[\"u1\",5,\"cart\"],[\"u1\",9,\"pay\"],[\"u2\",2,\"view\"],[\"u2\",3,\"pay\"]], steps = [\"view\",\"cart\",\"pay\"], window = 100",
             "output": "[2, 1, 1]"},
        ],
        "difficulty": 4, "topics": ["sorting", "two_pointers", "grouping"], "levels": ["L4", "L5", "L6"], "roles": ["data", "ml"],
        "expected_minutes": 30,
        "optimal_complexity": {"time": "O(n log n + n × s) per reasonable data", "space": "O(n)"},
        "clarifications": [
            {"q": "Must the steps happen in order?", "a": "Yes; a later step only counts after the previous one.", "keywords": ["order", "sequence", "out of order", "skip a step"]},
            {"q": "What if a user starts the funnel several times?", "a": "Use their best start: the one reaching the furthest step.", "keywords": ["several times", "restart", "multiple views", "best attempt"]},
            {"q": "Is the window measured from the first step?", "a": "Yes, every step must be at most `window` seconds after that start.", "keywords": ["window", "measured from", "time limit", "within"]},
            {"q": "Can events with other step names appear?", "a": "Yes; ignore them.", "keywords": ["other events", "unknown step", "irrelevant", "noise"]},
            {"q": "Are counts cumulative?", "a": "Yes; a user who paid also counts for view and cart.", "keywords": ["cumulative", "counted at each", "also count", "reached pay"]},
        ],
        "hint_ladder": [
            "Can you answer the question for one user at a time?",
            "Sort a user's events by time; from each steps[0] event, walk forward looking for the next step you need.",
            "Greedily take the first matching next step within the window; the furthest step from any start is that user's result.",
            "Group by user and sort; for each start index with steps[0], scan forward while t - t0 <= window advancing k when step == steps[k]; best = max k; add 1 to counts[0..best-1].",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Why is taking the first matching next step greedily always safe?", "escalation": 2, "expectedAnswer": "Taking the earliest occurrence leaves the most time and events for later steps (exchange argument)."},
            {"id": "fu2", "spoken": "How would you write this in SQL on a warehouse with billions of events?", "escalation": 3, "expectedAnswer": "Window functions per user ordered by time, or a funnel UDF / MATCH_RECOGNIZE; pre-filter to funnel steps; partition by user."},
            {"id": "fu3", "spoken": "The cart-to-pay rate dropped 5% last week. How would you check whether that is real?", "escalation": 2, "expectedAnswer": "Confidence intervals / test for proportions, tracking changes, segment breakdown, seasonality, instrumentation bugs."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Per-user greedy walk from each start, at most a direction hint.", "5": "Unaided, and justifies the greedy choice."},
            "verification": {"3": "Tests out-of-order steps and the window.", "5": "Also tests multiple starts and irrelevant events."},
        },
        "pitfalls": ["Counting steps that happened out of order", "Measuring the window between consecutive steps", "Using only the user's first start"],
        "signature": {"python": "funnel_counts", "javascript": "funnelCounts", "params": ["events", "steps", "window"], "compare": "exact"},
        "starter_code": {
            "python": "def funnel_counts(events: list[list], steps: list[str], window: int) -> list[int]:\n    # Write your solution here\n    pass\n",
            "javascript": "function funnelCounts(events, steps, window) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Per user, sorted by time; greedy walk from every steps[0] event within the window.",
            "complexity": "O(n log n + per-user starts × events)",
            "python": (
                "def funnel_counts(events, steps, window):\n"
                "    by_user = {}\n"
                "    for user, t, step in events:\n"
                "        by_user.setdefault(user, []).append((t, step))\n"
                "    counts = [0] * len(steps)\n"
                "    for evs in by_user.values():\n"
                "        evs.sort(key=lambda e: e[0])\n"
                "        best = 0\n"
                "        for i, (t0, s0) in enumerate(evs):\n"
                "            if s0 != steps[0]:\n"
                "                continue\n"
                "            k = 1\n"
                "            for t, s in evs[i + 1:]:\n"
                "                if t - t0 > window or k == len(steps):\n"
                "                    break\n"
                "                if s == steps[k]:\n"
                "                    k += 1\n"
                "            best = max(best, k)\n"
                "        for j in range(best):\n"
                "            counts[j] += 1\n"
                "    return counts\n"
            ),
            "javascript": (
                "function funnelCounts(events, steps, window) {\n"
                "  const byUser = new Map();\n"
                "  for (const [u, t, s] of events) { if (!byUser.has(u)) byUser.set(u, []); byUser.get(u).push([t, s]); }\n"
                "  const counts = steps.map(() => 0);\n"
                "  for (const evs of byUser.values()) {\n"
                "    evs.sort((a, b) => a[0] - b[0]);\n"
                "    let best = 0;\n"
                "    for (let i = 0; i < evs.length; i++) {\n"
                "      if (evs[i][1] !== steps[0]) continue;\n"
                "      let k = 1;\n"
                "      for (let j = i + 1; j < evs.length; j++) {\n"
                "        if (evs[j][0] - evs[i][0] > window || k === steps.length) break;\n"
                "        if (evs[j][1] === steps[k]) k++;\n"
                "      }\n"
                "      best = Math.max(best, k);\n"
                "    }\n"
                "    for (let j = 0; j < best; j++) counts[j]++;\n"
                "  }\n"
                "  return counts;\n"
                "}\n"
            ),
        },
        "tests": [
            {"args": [[["u1", 1, "view"], ["u1", 5, "cart"], ["u1", 9, "pay"], ["u2", 2, "view"], ["u2", 3, "pay"]], ["view", "cart", "pay"], 100], "visible": True},
            {"args": [[], ["view", "pay"], 10], "visible": True, "category": "edge"},
            {"args": [[["a", 1, "cart"], ["a", 2, "view"], ["a", 3, "pay"]], ["view", "cart", "pay"], 100], "category": "trap"},
            {"args": [[["a", 0, "view"], ["a", 50, "cart"], ["a", 200, "view"], ["a", 210, "cart"], ["a", 220, "pay"]], ["view", "cart", "pay"], 60], "category": "trap"},
            {"args": [[["a", 0, "view"], ["a", 61, "cart"]], ["view", "cart"], 60], "category": "edge"},
            {"args": [[["x", 5, "view"], ["x", 6, "search"], ["x", 7, "cart"], ["y", 1, "view"], ["z", 9, "pay"]], ["view", "cart", "pay"], 10]},
        ],
    },
    # ══ ML ═══════════════════════════════════════════════════════════════════
    {
        "id": "mean_recall_at_k",
        "title": "Mean recall@k for search results",
        "statement": (
            "For each query you have the ranked list of returned document ids and the list of relevant ids. "
            "recall@k for a query is the number of DISTINCT relevant ids among the first k results divided by the "
            "number of distinct relevant ids. Return the mean recall@k over queries that have at least one relevant "
            "id; return 0 if none do."
        ),
        "constraints": ["0 ≤ queries ≤ 10^4", "1 ≤ k ≤ 1000", "Answers within 1e-6 are accepted"],
        "examples": [
            {"input": "ranked = [[1,2,3],[4,5,6]], relevant = [[2,9],[7]], k = 2", "output": "0.25"},
        ],
        "difficulty": 2, "topics": ["hashing", "metrics"], "levels": ["L3", "L4"], "roles": ["ml", "data"],
        "expected_minutes": 15,
        "optimal_complexity": {"time": "O(total ids)", "space": "O(relevant per query)"},
        "clarifications": [
            {"q": "What about queries with no relevant documents?", "a": "Leave them out of the mean.", "keywords": ["no relevant", "empty relevant", "skip query", "zero relevant"]},
            {"q": "Can a result list be shorter than k?", "a": "Yes; use what is there.", "keywords": ["shorter than k", "fewer than k", "less than k"]},
            {"q": "Can the same id appear twice in the results?", "a": "Yes; count it once.", "keywords": ["duplicate", "twice", "same id", "repeated"]},
            {"q": "Is this recall or precision?", "a": "Recall: found relevant / all relevant.", "keywords": ["precision", "recall", "denominator", "divide by k"]},
        ],
        "hint_ladder": [
            "For one query, what is the numerator and the denominator?",
            "Numerator: relevant ids in the top k; denominator: all relevant ids.",
            "Use a set of relevant ids and a set of the top-k results; intersect.",
            "Sum len(set(r[:k]) & rel) / len(rel) over queries with rel non-empty, then divide by how many there were.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "Recall@k ignores where in the top k the document is. Which metric would you add and why?", "escalation": 1, "expectedAnswer": "MRR or nDCG, which reward ranking relevant documents higher."},
            {"id": "fu2", "spoken": "Recall went up four points offline but groundedness of answers fell. How would you investigate?", "escalation": 3, "expectedAnswer": "Hold generation fixed, compare with oracle passages, slice by query type, check context assembly/truncation, paired evaluation."},
            {"id": "fu3", "spoken": "Your relevance labels come from a few annotators. How does that affect the metric?", "escalation": 2, "expectedAnswer": "Missing labels bias recall; measure agreement; pool results from several systems for labeling; confidence intervals."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Correct recall with sets and the skip rule.", "5": "Also knows when to prefer nDCG/MRR."},
            "verification": {"3": "Tests a query with no relevant ids.", "5": "Also tests duplicates and short result lists."},
        },
        "pitfalls": ["Dividing by k (that is precision)", "Counting duplicate hits twice", "Including empty-relevance queries as 0"],
        "signature": {"python": "mean_recall_at_k", "javascript": "meanRecallAtK", "params": ["ranked", "relevant", "k"], "compare": "float"},
        "starter_code": {
            "python": "def mean_recall_at_k(ranked: list[list[int]], relevant: list[list[int]], k: int) -> float:\n    # Write your solution here\n    pass\n",
            "javascript": "function meanRecallAtK(ranked, relevant, k) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Per query: |set(top k) ∩ relevant| / |relevant|; mean over queries with relevant ids.",
            "complexity": "O(total ids)",
            "python": (
                "def mean_recall_at_k(ranked, relevant, k):\n"
                "    total, n = 0.0, 0\n"
                "    for results, rel in zip(ranked, relevant):\n"
                "        rel = set(rel)\n"
                "        if not rel:\n"
                "            continue\n"
                "        total += len(set(results[:k]) & rel) / len(rel)\n"
                "        n += 1\n"
                "    return total / n if n else 0.0\n"
            ),
            "javascript": (
                "function meanRecallAtK(ranked, relevant, k) {\n"
                "  let total = 0, n = 0;\n"
                "  for (let i = 0; i < Math.min(ranked.length, relevant.length); i++) {\n"
                "    const rel = new Set(relevant[i]);\n"
                "    if (!rel.size) continue;\n"
                "    const top = new Set(ranked[i].slice(0, k));\n"
                "    let hit = 0; for (const id of top) if (rel.has(id)) hit++;\n"
                "    total += hit / rel.size; n++;\n"
                "  }\n"
                "  return n ? total / n : 0;\n"
                "}\n"
            ),
        },
        "tests": [
            {"args": [[[1, 2, 3], [4, 5, 6]], [[2, 9], [7]], 2], "visible": True},
            {"args": [[], [], 5], "visible": True, "category": "edge"},
            {"args": [[[1, 2], [3]], [[], [3]], 1], "category": "trap"},
            {"args": [[[5, 5, 6]], [[5, 6]], 2], "category": "trap"},
            {"args": [[[1]], [[1, 2, 2]], 10], "category": "edge"},
            {"args": [[[1, 2, 3, 4], [9, 8, 7], [1]], [[4, 1], [7, 8, 10], [2]], 3]},
        ],
    },
    {
        "id": "best_f1_threshold",
        "title": "Choose a classifier threshold by F1",
        "statement": (
            "A classifier gives each example a score; you predict positive when score >= threshold. Given scores and "
            "true labels (1 positive, 0 negative), return the threshold, chosen from the scores themselves, that "
            "gives the highest F1 score for the positive class. If several thresholds tie, return the highest one. "
            "There is at least one positive label."
        ),
        "constraints": ["1 ≤ n ≤ 10^5", "0 ≤ score ≤ 1", "Answers within 1e-6 are accepted"],
        "examples": [
            {"input": "scores = [0.9, 0.8, 0.3, 0.1], labels = [1, 0, 1, 0]", "output": "0.3"},
        ],
        "difficulty": 3, "topics": ["sorting", "metrics", "prefix_sums"], "levels": ["L3", "L4", "L5"], "roles": ["ml"],
        "expected_minutes": 25,
        "optimal_complexity": {"time": "O(n log n)", "space": "O(n)"},
        "clarifications": [
            {"q": "Is the threshold inclusive?", "a": "Yes, score >= threshold is positive.", "keywords": ["inclusive", ">=", "greater than or equal", "strictly"]},
            {"q": "Which thresholds should I consider?", "a": "Only values that appear in the scores.", "keywords": ["which thresholds", "candidate", "any value", "between scores"]},
            {"q": "How are ties broken?", "a": "Return the highest threshold among the best.", "keywords": ["tie", "same f1", "equal", "several thresholds"]},
            {"q": "Can scores repeat?", "a": "Yes; equal scores are always on the same side of a threshold.", "keywords": ["repeat", "duplicate score", "same score"]},
            {"q": "What is F1 exactly here?", "a": "2·TP / (2·TP + FP + FN) for the positive class.", "keywords": ["f1", "formula", "precision and recall", "harmonic"]},
        ],
        "hint_ladder": [
            "Trying each threshold and recounting is O(n^2). What can you reuse between thresholds?",
            "If you sort scores from high to low, lowering the threshold only adds examples to the positive side.",
            "Sort descending and sweep, keeping running true and false positives; FN = total positives - TP.",
            "Sort pairs by score descending; process each group of equal scores, update TP/FP, compute 2TP/(TP+FP+P), keep the first strictly best.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "False negatives cost the business ten times more than false positives. How would you choose the threshold?", "escalation": 2, "expectedAnswer": "Minimize expected cost (10·FN + FP) over the same sweep, or use F-beta with beta > 1."},
            {"id": "fu2", "spoken": "You picked the threshold on the test set. What is wrong with that?", "escalation": 2, "expectedAnswer": "Overfits the test set; choose on validation (or cross-validation) and report on held-out test."},
            {"id": "fu3", "spoken": "The positive rate in production is far lower than in your data. What happens to precision?", "escalation": 3, "expectedAnswer": "Precision falls at the same threshold; recalibrate with the true prior; monitor drift."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Sorted sweep with running counts, at most a direction hint.", "5": "Unaided, and a cost-based choice."},
            "verification": {"3": "Tests repeated scores.", "5": "Also tests the tie-breaking rule and all-positive labels."},
        },
        "pitfalls": ["O(n^2) recount per threshold", "Splitting equal scores across the threshold", "Choosing on the test set"],
        "signature": {"python": "best_threshold", "javascript": "bestThreshold", "params": ["scores", "labels"], "compare": "float"},
        "starter_code": {
            "python": "def best_threshold(scores: list[float], labels: list[int]) -> float:\n    # Write your solution here\n    pass\n",
            "javascript": "function bestThreshold(scores, labels) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Sort descending; sweep groups of equal scores with running TP/FP; keep the first strictly best F1.",
            "complexity": "O(n log n)",
            "python": (
                "def best_threshold(scores, labels):\n"
                "    pairs = sorted(zip(scores, labels), key=lambda p: -p[0])\n"
                "    positives = sum(labels)\n"
                "    tp = fp = i = 0\n"
                "    best_t, best_f1 = None, -1.0\n"
                "    while i < len(pairs):\n"
                "        t = pairs[i][0]\n"
                "        while i < len(pairs) and pairs[i][0] == t:\n"
                "            if pairs[i][1]:\n"
                "                tp += 1\n"
                "            else:\n"
                "                fp += 1\n"
                "            i += 1\n"
                "        f1 = 2 * tp / (tp + fp + positives)\n"
                "        if f1 > best_f1:\n"
                "            best_t, best_f1 = t, f1\n"
                "    return best_t\n"
            ),
            "javascript": (
                "function bestThreshold(scores, labels) {\n"
                "  const pairs = scores.map((s, i) => [s, labels[i]]).sort((a, b) => b[0] - a[0]);\n"
                "  const positives = labels.reduce((a, b) => a + b, 0);\n"
                "  let tp = 0, fp = 0, i = 0, bestT = null, bestF1 = -1;\n"
                "  while (i < pairs.length) {\n"
                "    const t = pairs[i][0];\n"
                "    while (i < pairs.length && pairs[i][0] === t) { if (pairs[i][1]) tp++; else fp++; i++; }\n"
                "    const f1 = 2 * tp / (tp + fp + positives);\n"
                "    if (f1 > bestF1) { bestT = t; bestF1 = f1; }\n"
                "  }\n"
                "  return bestT;\n"
                "}\n"
            ),
        },
        "tests": [
            {"args": [[0.9, 0.8, 0.3, 0.1], [1, 0, 1, 0]], "visible": True},
            {"args": [[0.5], [1]], "visible": True, "category": "edge"},
            {"args": [[0.7, 0.7, 0.2], [1, 0, 1]], "category": "trap"},
            {"args": [[0.9, 0.6, 0.6, 0.4, 0.2], [1, 1, 0, 1, 0]]},
            {"args": [[0.1, 0.2, 0.3], [1, 1, 1]], "category": "edge"},
            {"args": [[0.95, 0.85, 0.75, 0.65], [0, 1, 0, 1]], "category": "trap"},
        ],
    },
    {
        "id": "dynamic_batches",
        "title": "Dynamic batching for model inference",
        "statement": (
            "An inference server groups requests into batches. Requests arrive as [arrival_ms, tokens], sorted by "
            "arrival, and each has tokens ≤ max_tokens. A batch opens when a request arrives and nothing is waiting, "
            "and is sent at open_time + max_wait_ms unless sent sooner. Rules, applied to each arriving request in "
            "order: (1) if a batch is open and this arrival is at or after its deadline, the batch was sent at the "
            "deadline; (2) if the request's tokens would push the open batch over max_tokens, the open batch is sent "
            "at this arrival time; (3) the request joins the open batch (opening one if needed); (4) if the batch now "
            "has exactly max_tokens, it is sent at this arrival time. A batch still open at the end is sent at its "
            "deadline. Return the batches as [send_time, number_of_requests] in the order they are sent."
        ),
        "constraints": ["0 ≤ n ≤ 10^5", "1 ≤ tokens ≤ max_tokens ≤ 10^6", "1 ≤ max_wait_ms ≤ 10^6"],
        "examples": [
            {"input": "requests = [[0,300],[5,300],[8,500],[100,10]], max_tokens = 1000, max_wait_ms = 20", "output": "[[8, 2], [28, 1], [120, 1]]"},
        ],
        "difficulty": 4, "topics": ["simulation", "queue", "scheduling"], "levels": ["L4", "L5", "L6"], "roles": ["ml", "platform"],
        "expected_minutes": 30,
        "optimal_complexity": {"time": "O(n)", "space": "O(1) beyond the output"},
        "clarifications": [
            {"q": "If a request arrives exactly at the deadline, does it join?", "a": "No; the batch was sent at the deadline, and the request opens a new one.", "keywords": ["exactly", "at the deadline", "same time", "boundary"]},
            {"q": "When the request does not fit, where does it go?", "a": "The open batch is sent at this arrival; the request starts the next batch.", "keywords": ["does not fit", "overflow", "too big", "next batch"]},
            {"q": "Is a batch sent as soon as it is exactly full?", "a": "Yes, at that arrival time.", "keywords": ["exactly full", "full batch", "immediately"]},
            {"q": "Can one request be larger than max_tokens?", "a": "No.", "keywords": ["larger than", "bigger than max", "single request"]},
            {"q": "Do I return the requests in each batch?", "a": "No, just the send time and how many requests.", "keywords": ["which requests", "return ids", "batch contents"]},
        ],
        "hint_ladder": [
            "What state does the open batch need?",
            "Its open time (for the deadline), its token total and its request count.",
            "For each arrival, first close an expired batch, then close a batch the request would overflow, then add it, then close a full batch.",
            "State: count, tokens, deadline. Apply the four rules in order per request; at the end emit [deadline, count] if count > 0.",
        ],
        "follow_ups": [
            {"id": "fu1", "spoken": "How do max_tokens and max_wait trade throughput against latency?", "escalation": 1, "expectedAnswer": "Larger batches raise GPU utilization/throughput but add queueing delay; max_wait bounds tail latency at low load."},
            {"id": "fu2", "spoken": "Generation requests finish at different times. Why do servers use continuous batching instead?", "escalation": 3, "expectedAnswer": "Static batches wait for the longest sequence; continuous (in-flight) batching adds/removes sequences per decoding step, keeping the GPU busy."},
            {"id": "fu3", "spoken": "How would you pick max_wait for a service with a 200 ms p99 latency target?", "escalation": 2, "expectedAnswer": "Measure service time vs batch size, budget p99 = queueing + compute, load test, adapt max_wait to load."},
        ],
        "rubric_anchors": {
            "problem_solving": {"3": "Correct rule order with batch state, at most a direction hint.", "5": "Unaided, and explains continuous batching."},
            "verification": {"3": "Tests the exact-deadline and exact-full cases.", "5": "Also tests overflow and a final open batch."},
        },
        "pitfalls": ["Wrong rule order (adding before checking the deadline)", "Forgetting the final open batch", "Sending at the arrival time instead of the deadline"],
        "signature": {"python": "dynamic_batches", "javascript": "dynamicBatches", "params": ["requests", "max_tokens", "max_wait_ms"], "compare": "exact"},
        "starter_code": {
            "python": "def dynamic_batches(requests: list[list[int]], max_tokens: int, max_wait_ms: int) -> list[list[int]]:\n    # Write your solution here\n    pass\n",
            "javascript": "function dynamicBatches(requests, maxTokens, maxWaitMs) {\n  // Write your solution here\n}\n",
        },
        "reference_solution": {
            "approach": "Track the open batch (count, tokens, deadline) and apply the four rules per arrival.",
            "complexity": "O(n)",
            "python": (
                "def dynamic_batches(requests, max_tokens, max_wait_ms):\n"
                "    out = []\n"
                "    count = tokens = 0\n"
                "    deadline = None\n"
                "    for t, tok in requests:\n"
                "        if count and t >= deadline:\n"
                "            out.append([deadline, count])\n"
                "            count = tokens = 0\n"
                "        if count and tokens + tok > max_tokens:\n"
                "            out.append([t, count])\n"
                "            count = tokens = 0\n"
                "        if not count:\n"
                "            deadline = t + max_wait_ms\n"
                "        count += 1\n"
                "        tokens += tok\n"
                "        if tokens == max_tokens:\n"
                "            out.append([t, count])\n"
                "            count = tokens = 0\n"
                "    if count:\n"
                "        out.append([deadline, count])\n"
                "    return out\n"
            ),
            "javascript": (
                "function dynamicBatches(requests, maxTokens, maxWaitMs) {\n"
                "  const out = []; let count = 0, tokens = 0, deadline = 0;\n"
                "  for (const [t, tok] of requests) {\n"
                "    if (count && t >= deadline) { out.push([deadline, count]); count = 0; tokens = 0; }\n"
                "    if (count && tokens + tok > maxTokens) { out.push([t, count]); count = 0; tokens = 0; }\n"
                "    if (!count) deadline = t + maxWaitMs;\n"
                "    count++; tokens += tok;\n"
                "    if (tokens === maxTokens) { out.push([t, count]); count = 0; tokens = 0; }\n"
                "  }\n"
                "  if (count) out.push([deadline, count]);\n"
                "  return out;\n"
                "}\n"
            ),
        },
        "tests": [
            {"args": [[[0, 300], [5, 300], [8, 500], [100, 10]], 1000, 20], "visible": True},
            {"args": [[], 100, 10], "visible": True, "category": "edge"},
            {"args": [[[0, 10], [10, 10]], 100, 10], "category": "trap"},
            {"args": [[[0, 60], [1, 40], [2, 100]], 100, 50], "category": "trap"},
            {"args": [[[0, 1], [1, 1], [2, 1]], 3, 100], "category": "edge"},
            {"args": [[[0, 50], [3, 60], [4, 40], [30, 10], [31, 95]], 100, 25]},
            {"gen": _batches_large, "category": "large", "weight": 2},
        ],
    },
]
