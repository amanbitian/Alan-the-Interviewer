"""Seed system-design scenarios and behavioral competencies.

Conversational sections have no tests. `extra.requirements` is the design
scenario's clarification table (answered verbatim, like coding
clarifications), `extra.deepDives` lists what Buddy may dig into, and
`follow_ups` are the probes Buddy works through in order.
"""
from __future__ import annotations

from typing import Any

DESIGN_PROBLEMS: list[dict[str, Any]] = [
    {
        "id": "design_url_shortener",
        "kind": "design",
        "title": "Design a URL shortener",
        "statement": (
            "Design a service like bit.ly: users submit a long URL and get a short link; visiting the short link "
            "redirects to the original URL. Walk me through requirements, an estimate of scale, a high-level "
            "design, and then we'll go deeper on one part."
        ),
        "difficulty": 3,
        "topics": ["system_design", "storage", "caching", "hashing"],
        "levels": ["L4", "L5", "L6"],
        "expected_minutes": 40,
        "clarifications": [
            {"q": "How many new links per day?", "a": "About 100 million new links per day.", "keywords": ["how many links", "writes per", "new links", "per day", "traffic", "scale"]},
            {"q": "What is the read to write ratio?", "a": "Roughly 100 redirects for every link created.", "keywords": ["read", "ratio", "redirects per", "reads"]},
            {"q": "Do links expire?", "a": "By default they live for 5 years; users can set a shorter expiry.", "keywords": ["expire", "expiry", "ttl", "how long", "retention"]},
            {"q": "Can users pick a custom alias?", "a": "Yes, optionally, if it's free.", "keywords": ["custom", "alias", "vanity", "choose the short"]},
            {"q": "Do we need analytics?", "a": "Basic click counts per link, viewable within a few minutes.", "keywords": ["analytics", "click count", "stats", "metrics", "tracking"]},
            {"q": "What latency do redirects need?", "a": "Under 50 milliseconds at the 99th percentile.", "keywords": ["latency", "fast", "p99", "response time"]},
            {"q": "How available must it be?", "a": "Redirects must be highly available; creation can tolerate brief degradation.", "keywords": ["availability", "uptime", "available", "downtime", "consistency"]},
            {"q": "Is this global?", "a": "Yes, users are worldwide.", "keywords": ["global", "region", "worldwide", "geograph"]},
        ],
        "hint_ladder": [
            "Before drawing boxes, what numbers would shape the design?",
            "Reads dominate; think about what sits on the redirect path and how fast it must be.",
            "A key-value store for code→URL with a cache in front covers redirects; generating unique codes is the interesting part.",
            "Use a counter or pre-allocated ID ranges encoded in base62 for codes, a replicated key-value store, a CDN/cache for hot links, and async click logging.",
        ],
        "follow_ups": [
            {"id": "d1", "spoken": "How do you generate short codes so that two servers never hand out the same one?", "escalation": 1},
            {"id": "d2", "spoken": "Walk me through what happens, step by step, when someone clicks a short link.", "escalation": 1},
            {"id": "d3", "spoken": "How would you count clicks without slowing down redirects?", "escalation": 2},
            {"id": "d4", "spoken": "What breaks first at ten times the traffic, and what would you change?", "escalation": 3,
             "coveredIf": {"keywords": ["ten times", "10x", "10 times", "times the traffic", "break first", "bottleneck"], "min": 1}},
        ],
        "rubric_anchors": {
            "requirements": {"3": "Asks about scale, read/write ratio and expiry before designing.", "5": "Turns answers into numbers (QPS, storage) and prioritises."},
            "depth": {"3": "Explains code generation with collision handling.", "5": "Compares counter/range, hash and random approaches with failure modes."},
        },
        "pitfalls": ["Designing before asking about scale", "Hash truncation without collision handling", "Synchronous analytics on the redirect path"],
        "extra": {
            "deepDives": ["code generation", "redirect path and caching", "analytics pipeline", "multi-region replication"],
        },
    },
    {
        "id": "design_rate_limiter",
        "kind": "design",
        "title": "Design a distributed rate limiter",
        "statement": (
            "Design a rate limiter that an API gateway uses to cap each client at a configurable number of "
            "requests per time window, across a fleet of gateway servers."
        ),
        "difficulty": 4,
        "topics": ["system_design", "distributed_systems", "algorithms"],
        "levels": ["L5", "L6"],
        "expected_minutes": 40,
        "clarifications": [
            {"q": "How many requests per second?", "a": "About 2 million requests per second across the fleet.", "keywords": ["requests per second", "qps", "traffic", "scale", "how many requests"]},
            {"q": "How many gateway servers?", "a": "Around 300, in three regions.", "keywords": ["how many servers", "gateway servers", "fleet", "nodes", "region"]},
            {"q": "How strict must the limit be?", "a": "Small overshoot (a few percent) is acceptable; never block a client that is well under its limit.", "keywords": ["strict", "exact", "accurate", "overshoot", "precise"]},
            {"q": "What are typical limits?", "a": "From 10 per second to 100,000 per hour, per API key.", "keywords": ["typical limits", "limit values", "per api key", "window size"]},
            {"q": "What should happen when the limiter itself is down?", "a": "Fail open: let traffic through and alert.", "keywords": ["down", "fails", "failure", "unavailable", "fail open", "fail closed"]},
            {"q": "How much latency can it add?", "a": "At most 2 milliseconds per request.", "keywords": ["latency", "overhead", "milliseconds", "fast"]},
        ],
        "hint_ladder": [
            "Which counting algorithm would you start from, and what does it get wrong at window edges?",
            "Think about where the counters live so 300 servers agree closely enough without a round trip per request.",
            "A sliding-window counter or token bucket per key in a fast shared store, with local batching, is a common shape.",
            "Token bucket per API key in Redis with Lua for atomic refill-and-take, plus local in-memory pre-allocation of tokens to cut round trips; fail open on store errors.",
        ],
        "follow_ups": [
            {"id": "r1", "spoken": "Compare fixed window, sliding window and token bucket for this case.", "escalation": 1},
            {"id": "r2", "spoken": "How do you keep counts accurate enough across three regions?", "escalation": 2},
            {"id": "r3", "spoken": "One customer suddenly sends fifty times their normal traffic. Walk me through what happens.", "escalation": 2},
            {"id": "r4", "spoken": "How would you test that the limiter behaves correctly before rolling it out?", "escalation": 3},
        ],
        "rubric_anchors": {
            "tradeoffs": {"3": "Picks an algorithm and explains its edge behaviour.", "5": "Quantifies accuracy vs latency vs cost across regions."},
        },
        "pitfalls": ["Central counter on every request (latency, hot key)", "Ignoring clock skew", "Fail closed taking down the API"],
        "extra": {"deepDives": ["algorithm choice", "shared counter store", "multi-region accuracy", "failure handling"]},
    },
]

BEHAVIORAL_PROBLEMS: list[dict[str, Any]] = [
    {
        "id": "beh_ownership",
        "kind": "behavioral",
        "title": "Ownership",
        "statement": "Tell me about something you owned end to end that went wrong. What happened, and what did you do?",
        "difficulty": 3,
        "topics": ["behavioral", "ownership"],
        "levels": ["L3", "L4", "L5", "L6"],
        "expected_minutes": 8,
        "follow_ups": [
            {"id": "o1", "spoken": "What was the specific decision you made, as opposed to the team?", "escalation": 1},
            {"id": "o2", "spoken": "How did you find out it had gone wrong, and what did you do first?", "escalation": 1},
            {"id": "o3", "spoken": "Looking back, what would you do differently?", "escalation": 1},
        ],
        "extra": {"competency": "ownership"},
    },
    {
        "id": "beh_conflict",
        "kind": "behavioral",
        "title": "Disagreement",
        "statement": "Describe a time you disagreed with a more senior engineer or your manager on a technical decision.",
        "difficulty": 3,
        "topics": ["behavioral", "collaboration"],
        "levels": ["L3", "L4", "L5", "L6"],
        "expected_minutes": 8,
        "follow_ups": [
            {"id": "c1", "spoken": "How did you make your case?", "escalation": 1},
            {"id": "c2", "spoken": "How was it resolved, and what was the outcome?", "escalation": 1},
            {"id": "c3", "spoken": "How did the relationship look afterwards?", "escalation": 1},
        ],
        "extra": {"competency": "collaboration"},
    },
    {
        "id": "beh_impact",
        "kind": "behavioral",
        "title": "Impact",
        "statement": "What's the most impactful project you've worked on? Walk me through your part in it.",
        "difficulty": 3,
        "topics": ["behavioral", "impact"],
        "levels": ["L3", "L4", "L5", "L6"],
        "expected_minutes": 8,
        "follow_ups": [
            {"id": "i1", "spoken": "How did you measure the impact?", "escalation": 1},
            {"id": "i2", "spoken": "What was the hardest technical decision you made on it?", "escalation": 1},
            {"id": "i3", "spoken": "What would have happened if you hadn't been on the project?", "escalation": 2},
        ],
        "extra": {"competency": "impact"},
    },
    {
        "id": "beh_learning",
        "kind": "behavioral",
        "title": "Learning fast",
        "statement": "Tell me about a time you had to get productive in an unfamiliar technology or codebase quickly.",
        "difficulty": 3,
        "topics": ["behavioral", "reflection"],
        "levels": ["L3", "L4", "L5", "L6"],
        "expected_minutes": 8,
        "follow_ups": [
            {"id": "l1", "spoken": "What did you do in the first few days?", "escalation": 1},
            {"id": "l2", "spoken": "How did you know you'd learned it well enough?", "escalation": 1},
            {"id": "l3", "spoken": "What would you do differently next time?", "escalation": 1},
        ],
        "extra": {"competency": "reflection"},
    },
]

# Verbal technical screen (`tech_discussion` sections): concepts and practical
# experience, no editor. Follow-ups are level-tagged like coding follow-ups
# (L3 gets escalation 1, L4 up to 2, L5+ up to 3); the first statement is the
# opening question.
DISCUSSION_PROBLEMS: list[dict[str, Any]] = [
    {
        "id": "disc_concurrency",
        "kind": "discussion",
        "title": "Concurrency in backend services",
        "statement": "In a backend service you know well, how do you handle work that runs concurrently — threads, async, or separate processes — and how do you decide which to use?",
        "difficulty": 3,
        "topics": ["concurrency", "backend"],
        "levels": ["L3", "L4", "L5", "L6"],
        "expected_minutes": 10,
        "follow_ups": [
            {"id": "cc1", "spoken": "Can you give me an example from your own work where you chose one of those, and why?", "escalation": 1},
            {"id": "cc2", "spoken": "How do you protect shared state, and what problems have you actually run into with it?", "escalation": 2},
            {"id": "cc3", "spoken": "The service is CPU-bound under load and latency is climbing. Walk me through how you'd diagnose and fix it.", "escalation": 3},
        ],
        "pitfalls": ["Confusing concurrency with parallelism", "No mention of shared-state hazards"],
        "extra": {"competency": "knowledge"},
    },
    {
        "id": "disc_databases",
        "kind": "discussion",
        "title": "Databases: indexes and transactions",
        "statement": "Tell me how you approach making a slow database query fast. What do you look at first?",
        "difficulty": 3,
        "topics": ["databases", "performance"],
        "levels": ["L3", "L4", "L5", "L6"],
        "expected_minutes": 10,
        "follow_ups": [
            {"id": "db1", "spoken": "How does an index actually speed up a lookup, and when can an index make things worse?", "escalation": 1},
            {"id": "db2", "spoken": "When have you needed a transaction, and which isolation level did you rely on?", "escalation": 2},
            {"id": "db3", "spoken": "How would you add a column with a default to a table with hundreds of millions of rows without downtime?", "escalation": 3},
        ],
        "pitfalls": ["Adding indexes everywhere", "Not reading the query plan"],
        "extra": {"competency": "knowledge"},
    },
    {
        "id": "disc_api_design",
        "kind": "discussion",
        "title": "API design",
        "statement": "How do you design an HTTP API that other teams will depend on? Walk me through the decisions you make.",
        "difficulty": 3,
        "topics": ["api_design", "backend"],
        "levels": ["L3", "L4", "L5", "L6"],
        "expected_minutes": 10,
        "follow_ups": [
            {"id": "api1", "spoken": "How do you handle a client retrying a request that creates something, like a payment?", "escalation": 1},
            {"id": "api2", "spoken": "How do you change an API without breaking the clients that already use it?", "escalation": 2},
            {"id": "api3", "spoken": "One client starts sending fifty times its usual traffic. What protects the API and the other clients?", "escalation": 3},
        ],
        "pitfalls": ["No idempotency for retries", "Breaking changes without versioning"],
        "extra": {"competency": "practical_experience"},
    },
    {
        "id": "disc_debugging",
        "kind": "discussion",
        "title": "Debugging a production regression",
        "statement": "After a deploy, the 99th-percentile latency of a service doubles. Walk me through what you do, step by step.",
        "difficulty": 3,
        "topics": ["debugging", "operations"],
        "levels": ["L3", "L4", "L5", "L6"],
        "expected_minutes": 10,
        "clarifications": [
            {"q": "Did error rates change?", "a": "No, error rates look normal.", "keywords": ["error rate", "errors"]},
            {"q": "Did traffic change?", "a": "Traffic is about the same as last week.", "keywords": ["traffic", "load", "requests per"]},
            {"q": "Is it every endpoint?", "a": "It's mostly one endpoint that reads from the database.", "keywords": ["every endpoint", "all endpoints", "which endpoint", "one endpoint"]},
            {"q": "Can we roll back?", "a": "Yes, a rollback takes about ten minutes.", "keywords": ["roll back", "rollback", "revert"]},
        ],
        "follow_ups": [
            {"id": "dbg1", "spoken": "Would you roll back first or investigate first, and why?", "escalation": 1},
            {"id": "dbg2", "spoken": "Which metrics or traces would you look at to find the cause?", "escalation": 2},
            {"id": "dbg3", "spoken": "It turns out a new query is missing an index. How do you make sure this doesn't happen again?", "escalation": 3},
        ],
        "pitfalls": ["Guessing without data", "Never considering a rollback"],
        "extra": {"competency": "practical_experience"},
    },
    {
        "id": "disc_testing",
        "kind": "discussion",
        "title": "Testing strategy",
        "statement": "How do you decide what to test in a service you own, and at which level — unit, integration, end to end?",
        "difficulty": 3,
        "topics": ["testing", "quality"],
        "levels": ["L3", "L4", "L5", "L6"],
        "expected_minutes": 10,
        "follow_ups": [
            {"id": "t1", "spoken": "Tell me about a bug that got past your tests. What changed afterwards?", "escalation": 1},
            {"id": "t2", "spoken": "How do you keep integration tests fast and not flaky?", "escalation": 2},
            {"id": "t3", "spoken": "How would you test a service that depends on three other teams' services?", "escalation": 3},
        ],
        "pitfalls": ["Only unit tests or only end-to-end tests", "No answer for flakiness"],
        "extra": {"competency": "practical_experience"},
    },
]


# ── key points ───────────────────────────────────────────────────────────────
# What a strong answer covers, per topic. Code tracks which ones the candidate
# has touched (keyword match, no LLM); Buddy's probe targets one they have NOT
# covered, and scoring sees covered vs missed. `probe` is the human-written
# fallback question when the model is unavailable.
KEY_POINTS: dict[str, list[dict[str, Any]]] = {
    "disc_concurrency": [
        {"id": "io_vs_cpu", "point": "Distinguishes I/O-bound from CPU-bound work", "keywords": ["i/o", "io bound", "io-bound", "cpu bound", "cpu-bound", "cpu heavy", "blocking", "network call", "waiting on"], "probe": "How does whether the work is I/O-bound or CPU-bound change your choice?"},
        {"id": "runtime_limits", "point": "Knows the runtime's limits (GIL, blocking the event loop)", "keywords": ["gil", "global interpreter", "event loop", "block the loop", "blocking the loop", "single thread"], "probe": "What limits does your language's runtime put on running things in parallel?"},
        {"id": "shared_state", "point": "Protects shared state (locks, queues, immutability)", "keywords": ["lock", "mutex", "race", "queue", "atomic", "immutable", "thread-safe", "thread safe", "semaphore"], "probe": "If two of those workers touch the same data, how do you keep it consistent?"},
        {"id": "measurement", "point": "Measures before and after choosing", "keywords": ["profil", "measure", "benchmark", "p99", "p95", "latency", "throughput", "metrics"], "probe": "How did you know the approach actually helped? What did you measure?"},
    ],
    "disc_databases": [
        {"id": "query_plan", "point": "Reads the query plan", "keywords": ["explain", "query plan", "execution plan", "analyze", "full scan", "table scan", "seq scan"], "probe": "How would you see what the database is actually doing with that query?"},
        {"id": "indexes", "point": "Chooses indexes deliberately (columns, order, covering)", "keywords": ["index", "composite", "covering", "b-tree", "btree"], "probe": "How would you decide which index to add, and on which columns?"},
        {"id": "index_cost", "point": "Knows indexes cost writes and storage", "keywords": ["slower writes", "write cost", "write overhead", "storage", "insert", "maintain"], "probe": "What does adding an index cost you?"},
        {"id": "transactions", "point": "Understands transactions and isolation", "keywords": ["transaction", "isolation", "commit", "deadlock", "read committed", "serializable", "repeatable read"], "probe": "When would you need a transaction around these queries, and what can go wrong with concurrent writes?"},
        {"id": "app_side", "point": "Considers the application side (N+1, caching, batching)", "keywords": ["n+1", "n plus one", "cache", "caching", "batch", "join"], "probe": "Could the problem be in how the application calls the database rather than the query itself?"},
    ],
    "disc_api_design": [
        {"id": "contract", "point": "Defines a clear contract (resources, schemas, status codes)", "keywords": ["resource", "endpoint", "rest", "schema", "contract", "openapi", "status code", "http method", "verb"], "probe": "How do you define the contract so other teams know exactly what to send and expect?"},
        {"id": "idempotency", "point": "Makes retries safe (idempotency keys)", "keywords": ["idempoten", "retry", "retries", "duplicate", "request id", "dedup"], "probe": "What happens if a client sends the same create request twice?"},
        {"id": "versioning", "point": "Evolves without breaking clients (versioning, deprecation)", "keywords": ["version", "backward", "backwards", "breaking", "deprecat", "compatib"], "probe": "How do you evolve it later without breaking existing clients?"},
        {"id": "errors_paging", "point": "Errors, validation and pagination", "keywords": ["error", "pagination", "paginate", "cursor", "validation"], "probe": "How do clients find out what went wrong, or page through large results?"},
        {"id": "auth", "point": "Authentication and authorisation", "keywords": ["auth", "token", "oauth", "permission", "api key"], "probe": "How do you control who can call it?"},
    ],
    "disc_debugging": [
        {"id": "mitigate", "point": "Considers mitigating first (rollback, flag)", "keywords": ["roll back", "rollback", "revert", "mitigate", "feature flag"], "probe": "Would you mitigate first or investigate first, and why?"},
        {"id": "what_changed", "point": "Correlates with what changed in the deploy", "keywords": ["diff", "what changed", "change log", "changelog", "commit", "release notes"], "probe": "How would you find out what in the deploy could have caused it?"},
        {"id": "data", "point": "Uses data: metrics, traces, logs, profiles", "keywords": ["metric", "dashboard", "trace", "tracing", "log", "apm", "profil", "span"], "probe": "Which data would you look at to narrow it down?"},
        {"id": "scope", "point": "Scopes the problem (which endpoints, hosts, requests)", "keywords": ["which endpoint", "endpoint", "subset", "region", "host", "only some", "which requests"], "probe": "How would you work out whether it's everything or just some requests?"},
        {"id": "prevent", "point": "Prevents recurrence (alerts, tests, canaries)", "keywords": ["alert", "canary", "load test", "postmortem", "post-mortem", "prevent", "regression test"], "probe": "Once it's fixed, how do you stop it happening again?"},
    ],
    "disc_testing": [
        {"id": "levels", "point": "Balances unit, integration and end-to-end tests", "keywords": ["unit", "integration", "end to end", "end-to-end", "e2e", "pyramid"], "probe": "How do you split effort between unit, integration and end-to-end tests?"},
        {"id": "risk", "point": "Prioritises by risk (critical paths, edge cases)", "keywords": ["edge case", "boundary", "critical path", "risk", "business logic", "failure"], "probe": "How do you decide which behaviour is most important to test?"},
        {"id": "isolation", "point": "Isolates dependencies (fakes, mocks, contract tests)", "keywords": ["mock", "fake", "stub", "contract test", "test double", "fixture", "container"], "probe": "How do you test code that talks to a database or another service?"},
        {"id": "ci_flaky", "point": "Runs them reliably in CI and handles flakiness", "keywords": ["ci", "pipeline", "flaky", "flake", "deterministic", "parallel"], "probe": "How do the tests run day to day, and what do you do about flaky ones?"},
    ],
    "design_url_shortener": [
        {"id": "estimates", "point": "Puts numbers on load and storage", "keywords": ["per second", "qps", "rps", "storage", "terabyte", "gigabyte", "estimate", "back of"], "probe": "Can you put rough numbers on the read and write load, and on storage?"},
        {"id": "id_generation", "point": "Generates unique short codes safely", "keywords": ["base62", "base 62", "counter", "hash", "unique id", "snowflake", "collision", "id range", "key generation"], "probe": "How exactly would you generate the short codes?"},
        {"id": "caching", "point": "Keeps the read path fast (cache, CDN)", "keywords": ["cache", "cdn", "redis", "memcache", "hot"], "probe": "Reads dominate. What keeps redirects fast?"},
        {"id": "storage", "point": "Chooses and scales storage", "keywords": ["key-value", "key value", "nosql", "dynamo", "cassandra", "postgres", "mysql", "database", "shard", "partition"], "probe": "Where would you store the mappings, and how would that scale?"},
        {"id": "async_analytics", "point": "Keeps analytics off the redirect path", "keywords": ["queue", "kafka", "async", "asynchronous", "stream", "event"], "probe": "How would you count clicks without slowing the redirect?"},
    ],
    "design_rate_limiter": [
        {"id": "algorithm", "point": "Chooses a limiting algorithm and knows its edge behaviour", "keywords": ["token bucket", "leaky", "sliding window", "fixed window"], "probe": "Which limiting algorithm would you use, and how does it behave at window edges?"},
        {"id": "shared_counts", "point": "Shares counts across servers", "keywords": ["redis", "shared", "central", "distributed counter", "sync", "gossip"], "probe": "Where does the count live so 300 servers agree?"},
        {"id": "failure", "point": "Defines the failure mode (fail open)", "keywords": ["fail open", "fail closed", "fallback", "unavailable", "degrade"], "probe": "What happens if the limiter's store goes down?"},
        {"id": "latency", "point": "Stays inside the latency budget", "keywords": ["latency", "millisecond", "local", "batch", "pre-allocat", "lua", "atomic"], "probe": "How do you keep it within the 2 millisecond budget?"},
    ],
}

for _p in [*DESIGN_PROBLEMS, *DISCUSSION_PROBLEMS]:
    _p.setdefault("extra", {})["keyPoints"] = KEY_POINTS.get(_p["id"], [])
