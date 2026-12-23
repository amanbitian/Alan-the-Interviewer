"""Local addition — SQL problems for data analyst (and data) roles.

The candidate writes ONE SQL query; it runs on a fresh in-memory SQLite
database per test case, built from the problem's schema and the case's rows
(sandbox.SQL_HARNESS). Expected results come from the reference query run
through the same code (sandbox.SQL_CORE), so grading cannot drift from the
runner. Floats are rounded to 4 places on both sides.

Tests: args = [{table: [[row values in schema column order], ...]}].
"""
from __future__ import annotations

import random
from typing import Any

from buddy.tech.sandbox import SQL_CORE


def _reference(schema: str, query: str) -> str:
    return (SQL_CORE + f"\nSCHEMA = {schema!r}\nQUERY = {query!r}\n\n"
            "def run_query(tables):\n    return _sql_rows(_sql_db(SCHEMA, tables), QUERY)\n")


def sql_problem(*, schema: str, reference_sql: str, ordered: bool = True, **entry: Any) -> dict[str, Any]:
    """A bank entry for a SQL problem (fills the fields every coding problem needs)."""
    starter = entry.pop("starter_sql", "-- Write one SELECT query.\nSELECT\n")
    approach = entry.pop("approach")
    return {
        "kind": "coding",
        "expected_minutes": entry.pop("expected_minutes", 20),
        "optimal_complexity": {},
        "signature": {"python": "run_query", "sql": "query", "params": ["tables"], "schema": schema.strip() + "\n",
                      "compare": "exact" if ordered else "unordered"},
        "starter_code": {"sql": starter},
        "reference_solution": {"approach": approach, "complexity": "One pass with grouping; indexes on the join keys at scale.",
                               "python": _reference(schema, reference_sql), "sql": reference_sql},
        **entry,
    }


def _rng(seed: int) -> random.Random:
    return random.Random(seed)


# ── large-input generators (deterministic) ───────────────────────────────────
def _orders_large() -> list[Any]:
    r = _rng(41)
    names = [f"c{i:03d}" for i in range(400)]
    statuses = ["completed", "completed", "completed", "refunded", "pending"]
    return [{"orders": [[i + 1, r.choice(names), round(r.uniform(5, 500), 2), r.choice(statuses)] for i in range(20000)]}]


def _events_large() -> list[Any]:
    r = _rng(42)
    rows = []
    for i in range(20000):
        rows.append([r.randint(1, 3000), f"2026-{r.randint(1, 12):02d}-{r.randint(1, 28):02d}"])
    return [{"events": rows}]


def _funnel_large() -> list[Any]:
    r = _rng(43)
    channels = ["ads", "organic", "referral", "email", "partner"]
    signups = [[u, r.choice(channels)] for u in range(1, 8001)]
    purchases = [[r.randint(1, 8000), round(r.uniform(1, 200), 2)] for _ in range(6000)]
    return [{"signups": signups, "purchases": purchases}]


def _salaries_large() -> list[Any]:
    r = _rng(44)
    depts = [f"d{i:02d}" for i in range(60)]
    return [{"employees": [[i + 1, f"e{i}", r.choice(depts), r.randrange(40, 200) * 1000] for i in range(15000)]}]


def _retention_large() -> list[Any]:
    r = _rng(45)
    users = [[u, f"2026-03-{r.randint(1, 20):02d}"] for u in range(1, 3001)]
    events = []
    for u, day in users:
        for _ in range(r.randint(0, 4)):
            d = int(day[-2:]) + r.randint(0, 12)
            events.append([u, f"2026-03-{d:02d}" if d <= 31 else f"2026-04-{d - 31:02d}"])
    return [{"users": users, "events": events}]


SQL_ROLES = ["analyst", "data"]

SQL_CODING_PROBLEMS: list[dict[str, Any]] = [
    sql_problem(
        id="sql_top_customers",
        title="Top customers by revenue",
        statement=(
            "Table orders(id, customer, amount, status). Return the three customers with the highest total revenue "
            "from COMPLETED orders only, as rows (customer, revenue), highest revenue first. Break ties by customer "
            "name A→Z. If fewer than three customers have completed orders, return the ones there are."
        ),
        schema="CREATE TABLE orders (id INTEGER PRIMARY KEY, customer TEXT NOT NULL, amount REAL NOT NULL, status TEXT NOT NULL);",
        reference_sql=(
            "SELECT customer, ROUND(SUM(amount), 2) AS revenue FROM orders WHERE status = 'completed' "
            "GROUP BY customer ORDER BY revenue DESC, customer ASC LIMIT 3"
        ),
        approach="Filter to completed orders, group by customer, order by the sum then the name, limit 3.",
        constraints=["Up to 10^5 orders", "status is 'completed', 'refunded' or 'pending'", "Round revenue to 2 decimals"],
        examples=[{"input": "orders: (1,'ana',50,'completed'), (2,'bo',80,'completed'), (3,'ana',40,'completed'), (4,'bo',100,'refunded')",
                   "output": "('ana', 90.0), ('bo', 80.0)"}],
        difficulty=2, topics=["sql", "aggregation"], levels=["L3", "L4"], roles=SQL_ROLES, expected_minutes=15,
        clarifications=[
            {"q": "Do refunded or pending orders count?", "a": "No. Only status = 'completed'.", "keywords": ["refund", "pending", "status", "completed only"]},
            {"q": "How are ties ordered?", "a": "Equal revenue: customer name A to Z.", "keywords": ["tie", "same revenue", "equal"]},
            {"q": "Should revenue be rounded?", "a": "Yes, to 2 decimals.", "keywords": ["round", "decimal", "precision"]},
            {"q": "What if fewer than three customers qualify?", "a": "Return the ones there are.", "keywords": ["fewer", "less than three", "only two"]},
        ],
        hint_ladder=[
            "Which orders should be in the total at all?",
            "Filter first, then total per customer.",
            "WHERE status = 'completed', GROUP BY customer, SUM(amount).",
            "ORDER BY the sum DESC, then customer ASC, and LIMIT 3.",
        ],
        follow_ups=[
            {"id": "fu1", "spoken": "The orders table has a hundred million rows. What would make this query fast?", "escalation": 2,
             "expectedAnswer": "An index on (status, customer, amount) or a pre-aggregated daily revenue table; partition by date."},
            {"id": "fu2", "spoken": "How would you show the top three customers per region instead of overall?", "escalation": 3,
             "expectedAnswer": "Aggregate per region and customer, then ROW_NUMBER() OVER (PARTITION BY region ORDER BY revenue DESC) <= 3."},
        ],
        rubric_anchors={"coding": {"3": "Correct filter, grouping and ordering.", "5": "Also handles ties and explains indexing."}},
        pitfalls=["Including refunded orders", "Ordering by name before revenue", "Forgetting the tie-break"],
        tests=[
            {"args": [{"orders": [[1, "ana", 50, "completed"], [2, "bo", 80, "completed"], [3, "ana", 40, "completed"], [4, "bo", 100, "refunded"]]}], "visible": True},
            {"args": [{"orders": []}], "visible": True, "category": "edge"},
            {"args": [{"orders": [[1, "zed", 10, "completed"], [2, "amy", 10, "completed"], [3, "kim", 10, "completed"], [4, "bob", 10, "completed"]]}], "category": "trap"},
            {"args": [{"orders": [[1, "ana", 5.555, "completed"], [2, "ana", 4.445, "completed"], [3, "bo", 9.99, "pending"]]}], "category": "edge"},
            {"args": [{"orders": [[1, "a", 1, "completed"], [2, "b", 3, "completed"], [3, "c", 2, "completed"], [4, "d", 7, "completed"], [5, "a", 9, "refunded"]]}]},
            {"gen": _orders_large, "category": "large", "weight": 2},
        ],
    ),
    sql_problem(
        id="sql_monthly_active_users",
        title="Monthly active users",
        statement=(
            "Table events(user_id, event_date) where event_date is 'YYYY-MM-DD'. Return one row per month that has "
            "events: (month as 'YYYY-MM', active_users) where active_users counts DISTINCT users with at least one "
            "event that month. Order by month."
        ),
        schema="CREATE TABLE events (user_id INTEGER NOT NULL, event_date TEXT NOT NULL);",
        reference_sql=(
            "SELECT substr(event_date, 1, 7) AS month, COUNT(DISTINCT user_id) AS active_users "
            "FROM events GROUP BY month ORDER BY month"
        ),
        approach="Take the month from the date, count distinct users per month, order by month.",
        constraints=["Up to 10^5 events", "Dates are valid 'YYYY-MM-DD' strings", "A user can have many events a month"],
        examples=[{"input": "events: (1,'2026-01-03'), (1,'2026-01-20'), (2,'2026-01-05'), (1,'2026-02-01')",
                   "output": "('2026-01', 2), ('2026-02', 1)"}],
        difficulty=3, topics=["sql", "aggregation", "dates"], levels=["L3", "L4", "L5"], roles=SQL_ROLES, expected_minutes=15,
        clarifications=[
            {"q": "Does a user with several events in a month count once?", "a": "Yes, distinct users.", "keywords": ["distinct", "once", "duplicate", "several events"]},
            {"q": "Should months with no events appear?", "a": "No, only months that have events.", "keywords": ["empty month", "no events", "zero", "missing month"]},
            {"q": "What format is the month?", "a": "'YYYY-MM'.", "keywords": ["format", "yyyy-mm", "month format"]},
            {"q": "Can the same month appear in different years?", "a": "Yes; 2025-01 and 2026-01 are different months.", "keywords": ["year", "different years"]},
        ],
        hint_ladder=[
            "What identifies a month in these date strings?",
            "The first seven characters are 'YYYY-MM'.",
            "GROUP BY substr(event_date, 1, 7).",
            "COUNT(DISTINCT user_id) per month, ORDER BY month.",
        ],
        follow_ups=[
            {"id": "fu1", "spoken": "How would you also show the change from the previous month?", "escalation": 2,
             "expectedAnswer": "Wrap it and use LAG(active_users) OVER (ORDER BY month)."},
            {"id": "fu2", "spoken": "Product says daily active users went up but monthly went down. How can both be true?", "escalation": 3,
             "expectedAnswer": "The same users came more often (engagement up) while fewer distinct users came at all; DAU/MAU stickiness."},
        ],
        rubric_anchors={"coding": {"3": "Correct month key and distinct count.", "5": "Also explains DAU/MAU and month-over-month."}},
        pitfalls=["COUNT(user_id) instead of COUNT(DISTINCT user_id)", "Grouping by month number only (mixing years)"],
        tests=[
            {"args": [{"events": [[1, "2026-01-03"], [1, "2026-01-20"], [2, "2026-01-05"], [1, "2026-02-01"]]}], "visible": True},
            {"args": [{"events": []}], "visible": True, "category": "edge"},
            {"args": [{"events": [[1, "2025-01-10"], [1, "2026-01-10"], [2, "2026-01-11"]]}], "category": "trap"},
            {"args": [{"events": [[7, "2026-05-01"], [7, "2026-05-02"], [7, "2026-05-03"]]}], "category": "edge"},
            {"args": [{"events": [[1, "2026-03-31"], [2, "2026-04-01"], [3, "2026-04-30"], [2, "2026-04-15"]]}]},
            {"gen": _events_large, "category": "large", "weight": 2},
        ],
    ),
    sql_problem(
        id="sql_conversion_by_channel",
        title="Conversion rate by channel",
        statement=(
            "Tables signups(user_id, channel) and purchases(user_id, amount). For every channel with signups, return "
            "(channel, signups, buyers, conversion) where buyers is the number of signed-up users with at least one "
            "purchase and conversion = buyers / signups rounded to 2 decimals. Include channels with no buyers. "
            "Order by conversion high to low, then channel A→Z."
        ),
        schema=(
            "CREATE TABLE signups (user_id INTEGER PRIMARY KEY, channel TEXT NOT NULL);\n"
            "CREATE TABLE purchases (user_id INTEGER NOT NULL, amount REAL NOT NULL);"
        ),
        reference_sql=(
            "SELECT s.channel, COUNT(*) AS signups, SUM(CASE WHEN p.user_id IS NOT NULL THEN 1 ELSE 0 END) AS buyers, "
            "ROUND(1.0 * SUM(CASE WHEN p.user_id IS NOT NULL THEN 1 ELSE 0 END) / COUNT(*), 2) AS conversion "
            "FROM signups s LEFT JOIN (SELECT DISTINCT user_id FROM purchases) p ON p.user_id = s.user_id "
            "GROUP BY s.channel ORDER BY conversion DESC, s.channel ASC"
        ),
        approach="LEFT JOIN signups to the DISTINCT set of buyers, count both per channel, divide as a real number.",
        constraints=["Up to 10^5 rows per table", "A user can buy many times", "Purchases may include users who never signed up (ignore them)"],
        examples=[{"input": "signups: (1,'ads'),(2,'ads'),(3,'organic'); purchases: (1,20),(1,5)",
                   "output": "('ads', 2, 1, 0.5), ('organic', 1, 0, 0.0)"}],
        difficulty=3, topics=["sql", "joins", "aggregation"], levels=["L3", "L4", "L5"], roles=SQL_ROLES, expected_minutes=20,
        clarifications=[
            {"q": "Does a user who bought twice count as two buyers?", "a": "No, a buyer counts once.", "keywords": ["twice", "many purchases", "distinct", "once"]},
            {"q": "Should channels with no purchases appear?", "a": "Yes, with 0 buyers and 0 conversion.", "keywords": ["no buyers", "zero", "left join", "no purchase"]},
            {"q": "What about purchases by users who never signed up?", "a": "Ignore them.", "keywords": ["never signed", "unknown user", "orphan"]},
            {"q": "How is conversion rounded?", "a": "To 2 decimals.", "keywords": ["round", "decimal", "percent"]},
        ],
        hint_ladder=[
            "Which channels must appear even with no purchases?",
            "Start from signups and LEFT JOIN purchases.",
            "Join to SELECT DISTINCT user_id FROM purchases so repeat buyers count once.",
            "Count buyers with CASE WHEN p.user_id IS NOT NULL; divide 1.0 * buyers / signups.",
        ],
        follow_ups=[
            {"id": "fu1", "spoken": "Referral converts best but has only twenty signups. How much would you trust that?", "escalation": 2,
             "expectedAnswer": "Small sample: wide confidence interval; show the interval or require a minimum sample before comparing."},
            {"id": "fu2", "spoken": "How would you measure conversion within seven days of signup instead of ever?", "escalation": 3,
             "expectedAnswer": "Add signup and purchase timestamps; join on purchase_time <= signup_time + 7 days."},
        ],
        rubric_anchors={"coding": {"3": "LEFT JOIN with distinct buyers and real division.", "5": "Also reasons about sample size."}},
        pitfalls=["INNER JOIN drops channels with no buyers", "Repeat purchases counted as extra buyers", "Integer division gives 0"],
        tests=[
            {"args": [{"signups": [[1, "ads"], [2, "ads"], [3, "organic"]], "purchases": [[1, 20], [1, 5]]}], "visible": True},
            {"args": [{"signups": [[1, "ads"]], "purchases": []}], "visible": True, "category": "edge"},
            {"args": [{"signups": [[1, "ads"], [2, "ads"], [3, "ads"]], "purchases": [[1, 1], [1, 2], [1, 3], [9, 5]]}], "category": "trap"},
            {"args": [{"signups": [[1, "b"], [2, "a"], [3, "b"], [4, "a"]], "purchases": [[1, 1], [2, 1]]}], "category": "trap"},
            {"args": [{"signups": [[1, "x"], [2, "y"], [3, "y"]], "purchases": [[2, 9], [3, 9], [1, 9]]}]},
            {"gen": _funnel_large, "category": "large", "weight": 2},
        ],
    ),
    sql_problem(
        id="sql_second_salary_by_dept",
        title="Second-highest salary per department",
        statement=(
            "Table employees(id, name, dept, salary). For each department return (dept, second_salary): the second-"
            "highest DISTINCT salary in that department. Leave out departments with fewer than two distinct salaries. "
            "Order by dept."
        ),
        schema="CREATE TABLE employees (id INTEGER PRIMARY KEY, name TEXT NOT NULL, dept TEXT NOT NULL, salary INTEGER NOT NULL);",
        reference_sql=(
            "SELECT dept, salary AS second_salary FROM ("
            "SELECT dept, salary, DENSE_RANK() OVER (PARTITION BY dept ORDER BY salary DESC) AS rk "
            "FROM (SELECT DISTINCT dept, salary FROM employees)) WHERE rk = 2 ORDER BY dept"
        ),
        approach="Rank distinct salaries per department (DENSE_RANK) and keep rank 2.",
        constraints=["Up to 10^5 employees", "Salaries are whole numbers", "Several people can share a salary"],
        examples=[{"input": "employees: (1,'a','eng',100),(2,'b','eng',100),(3,'c','eng',90),(4,'d','ops',70)",
                   "output": "('eng', 90)"}],
        difficulty=4, topics=["sql", "window_functions"], levels=["L4", "L5", "L6"], roles=SQL_ROLES, expected_minutes=20,
        clarifications=[
            {"q": "If two people share the top salary, is the second one the same number?", "a": "No; use the second-highest DISTINCT salary.", "keywords": ["share", "same salary", "tie", "distinct"]},
            {"q": "What if a department has only one salary level?", "a": "Leave that department out.", "keywords": ["only one", "single", "fewer than two"]},
            {"q": "How should the output be ordered?", "a": "By department name.", "keywords": ["order", "sort"]},
            {"q": "Can I use window functions?", "a": "Yes; SQLite supports them.", "keywords": ["window", "rank", "dense_rank", "row_number"]},
        ],
        hint_ladder=[
            "What should happen when several people share the top salary?",
            "Work with the distinct (dept, salary) pairs.",
            "DENSE_RANK() OVER (PARTITION BY dept ORDER BY salary DESC).",
            "Keep the rows where the rank is 2, ordered by dept.",
        ],
        follow_ups=[
            {"id": "fu1", "spoken": "How would you write this without window functions?", "escalation": 2,
             "expectedAnswer": "MAX(salary) per dept WHERE salary < (SELECT MAX(salary) FROM employees e2 WHERE e2.dept = e.dept)."},
            {"id": "fu2", "spoken": "What is the difference between RANK, DENSE_RANK and ROW_NUMBER here?", "escalation": 3,
             "expectedAnswer": "ROW_NUMBER breaks ties arbitrarily, RANK leaves gaps after ties, DENSE_RANK has no gaps — needed for 'distinct' semantics."},
        ],
        rubric_anchors={"coding": {"3": "Correct distinct second salary.", "5": "Also explains the ranking functions and a non-window version."}},
        pitfalls=["ROW_NUMBER returns the top salary again when it is shared", "Including single-level departments", "Ordering by salary instead of dept"],
        tests=[
            {"args": [{"employees": [[1, "a", "eng", 100], [2, "b", "eng", 100], [3, "c", "eng", 90], [4, "d", "ops", 70]]}], "visible": True},
            {"args": [{"employees": []}], "visible": True, "category": "edge"},
            {"args": [{"employees": [[1, "a", "x", 50], [2, "b", "x", 50], [3, "c", "x", 50]]}], "category": "trap"},
            {"args": [{"employees": [[1, "a", "b", 10], [2, "b", "b", 30], [3, "c", "b", 20], [4, "d", "a", 5], [5, "e", "a", 6]]}]},
            {"args": [{"employees": [[1, "a", "z", 90], [2, "b", "z", 90], [3, "c", "z", 80], [4, "d", "z", 80], [5, "e", "z", 70]]}], "category": "trap"},
            {"gen": _salaries_large, "category": "large", "weight": 2},
        ],
    ),
    sql_problem(
        id="sql_seven_day_retention",
        title="Seven-day retention",
        statement=(
            "Tables users(user_id, signup_date) and events(user_id, event_date), dates as 'YYYY-MM-DD'. For each "
            "signup date return (signup_date, users, retained, retention): users who signed up that day, how many of "
            "them had an event 1 to 7 days AFTER their signup date, and retention = retained / users rounded to 2 "
            "decimals. Events on the signup day itself do not count. Order by signup_date."
        ),
        schema=(
            "CREATE TABLE users (user_id INTEGER PRIMARY KEY, signup_date TEXT NOT NULL);\n"
            "CREATE TABLE events (user_id INTEGER NOT NULL, event_date TEXT NOT NULL);"
        ),
        reference_sql=(
            "SELECT u.signup_date, COUNT(*) AS users, SUM(CASE WHEN r.user_id IS NOT NULL THEN 1 ELSE 0 END) AS retained, "
            "ROUND(1.0 * SUM(CASE WHEN r.user_id IS NOT NULL THEN 1 ELSE 0 END) / COUNT(*), 2) AS retention "
            "FROM users u LEFT JOIN (SELECT DISTINCT e.user_id FROM events e JOIN users u2 ON u2.user_id = e.user_id "
            "WHERE julianday(e.event_date) - julianday(u2.signup_date) BETWEEN 1 AND 7) r ON r.user_id = u.user_id "
            "GROUP BY u.signup_date ORDER BY u.signup_date"
        ),
        approach="Find the distinct users with an event 1-7 days after signup, LEFT JOIN to users, aggregate per signup date.",
        constraints=["Up to 10^5 rows per table", "Dates are valid; months have different lengths", "A user can have many events"],
        examples=[{"input": "users: (1,'2026-03-01'),(2,'2026-03-01'); events: (1,'2026-03-03'),(2,'2026-03-01')",
                   "output": "('2026-03-01', 2, 1, 0.5)"}],
        difficulty=4, topics=["sql", "joins", "dates", "cohorts"], levels=["L4", "L5", "L6"], roles=SQL_ROLES, expected_minutes=25,
        clarifications=[
            {"q": "Does an event on the signup day count?", "a": "No, only 1 to 7 days after.", "keywords": ["same day", "signup day", "day zero", "day 0"]},
            {"q": "Is day 7 included?", "a": "Yes, 1 through 7 inclusive.", "keywords": ["inclusive", "day 7", "seventh"]},
            {"q": "Does a user with several qualifying events count once?", "a": "Yes.", "keywords": ["several", "many events", "once", "distinct"]},
            {"q": "Do month boundaries matter?", "a": "Use real date differences; March 30 to April 2 is 3 days.", "keywords": ["month", "boundary", "julianday", "date diff"]},
        ],
        hint_ladder=[
            "For one user, what makes them 'retained'?",
            "An event whose date is between signup + 1 and signup + 7 days.",
            "julianday(event_date) - julianday(signup_date) BETWEEN 1 AND 7, per user, DISTINCT.",
            "LEFT JOIN that set to users and aggregate per signup_date with real division.",
        ],
        follow_ups=[
            {"id": "fu1", "spoken": "Retention for last week's signups looks low. What might be wrong with the number?", "escalation": 2,
             "expectedAnswer": "Their 7-day window has not finished (right-censoring); only include cohorts at least 7 days old."},
            {"id": "fu2", "spoken": "How would you turn this into weekly cohorts with day-1, day-7 and day-30 retention?", "escalation": 3,
             "expectedAnswer": "Group signups by week; compute retained flags per window with conditional aggregation; one row per cohort."},
        ],
        rubric_anchors={"coding": {"3": "Correct window, distinct users, keeps zero-retention cohorts.", "5": "Also spots right-censoring."}},
        pitfalls=["Counting the signup day", "Comparing date strings by day number across months", "INNER JOIN drops cohorts with no retention"],
        tests=[
            {"args": [{"users": [[1, "2026-03-01"], [2, "2026-03-01"]], "events": [[1, "2026-03-03"], [2, "2026-03-01"]]}], "visible": True},
            {"args": [{"users": [[1, "2026-03-05"]], "events": []}], "visible": True, "category": "edge"},
            {"args": [{"users": [[1, "2026-03-30"], [2, "2026-03-30"]], "events": [[1, "2026-04-02"], [2, "2026-04-07"]]}], "category": "trap"},
            {"args": [{"users": [[1, "2026-03-01"]], "events": [[1, "2026-03-08"], [1, "2026-03-02"], [1, "2026-03-09"]]}], "category": "edge"},
            {"args": [{"users": [[1, "2026-03-01"], [2, "2026-03-02"], [3, "2026-03-02"]], "events": [[2, "2026-03-03"], [3, "2026-03-10"], [1, "2026-03-01"]]}]},
            {"gen": _retention_large, "category": "large", "weight": 2},
        ],
    ),
]
