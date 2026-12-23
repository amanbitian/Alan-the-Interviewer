"""Cheatsheets for the SQL practice topics, and the playground's example scripts.

Every code sample names the dataset it runs on; the tests execute all of them.
The keys match the frontend's `Cheatsheet` type (pages/practice/types.ts).
"""
from __future__ import annotations

from dataclasses import dataclass
from textwrap import dedent
from typing import Any, Optional


@dataclass(frozen=True)
class Pattern:
    name: str
    idea: str
    code: Optional[str] = None
    dataset: str = "company"


@dataclass(frozen=True)
class Sheet:
    blurb: str
    color: str
    summary: str
    recognise: list[str]
    patterns: list[Pattern]
    methods: list[tuple[str, str]]
    complexity: list[tuple[str, str]]
    pitfalls: list[str]
    roadmap: list[str]

    def payload(self) -> dict[str, Any]:
        return {
            "summary": self.summary, "recognise": self.recognise,
            "patterns": [{"name": p.name, "idea": p.idea, "code": dedent(p.code).strip() if p.code else None} for p in self.patterns],
            "methods": self.methods, "complexity": self.complexity, "pitfalls": self.pitfalls, "roadmap": self.roadmap,
        }


SHEETS: dict[str, Sheet] = {
    "sql-basics": Sheet(
        blurb="WHERE, NULL, IN, BETWEEN, sorting and paging.",
        color="#1971c2",
        summary="A SELECT picks columns, WHERE keeps rows, ORDER BY sorts and LIMIT cuts. The database evaluates them in the order "
                "FROM, WHERE, GROUP BY, HAVING, SELECT, ORDER BY, LIMIT, which explains most 'why can't I use this here' errors.",
        recognise=["'List all ... where ...' about a single table.", "'Top 5', 'page 2', 'most recent': ORDER BY with LIMIT.",
                   "'Without a ...', 'missing', 'not assigned': IS NULL."],
        patterns=[
            Pattern("Filter and sort", "Give each sort key its own direction and end with a unique column so the order is fixed.", """
                SELECT name, salary
                FROM employees
                WHERE salary BETWEEN 60000 AND 100000
                ORDER BY salary DESC, id"""),
            Pattern("NULL-safe conditions", "Comparing with NULL gives unknown, and WHERE only keeps true.", """
                SELECT name
                FROM employees
                WHERE dept_id <> 1 OR dept_id IS NULL"""),
            Pattern("Paging", "Page n of size k is LIMIT k OFFSET (n - 1) * k. Always with an ORDER BY.", """
                SELECT id, name FROM employees ORDER BY id LIMIT 5 OFFSET 10"""),
            Pattern("Groups of conditions", "AND binds tighter than OR, so use brackets.", """
                SELECT name FROM employees
                WHERE (dept_id = 1 OR dept_id = 2) AND hire_date >= '2020-01-01'"""),
        ],
        methods=[("x IN (a, b, c)", "Matches any value in the list"), ("x BETWEEN a AND b", "Both ends included"),
                 ("x LIKE 'A%'", "% is any text, _ is one character"), ("x IS NULL / IS NOT NULL", "The only NULL tests"),
                 ("COALESCE(a, b)", "The first value that is not NULL"), ("SELECT DISTINCT a, b", "Unique combinations of a and b"),
                 ("LIMIT n OFFSET m", "TOP n in SQL Server, FETCH FIRST n ROWS in Oracle")],
        complexity=[("Filter on an indexed column", "Index lookup"), ("Filter on a function of a column", "Usually a full scan"),
                    ("LIKE 'abc%' / LIKE '%abc'", "Can use an index / cannot"), ("Large OFFSET", "Reads and discards the skipped rows")],
        pitfalls=["Writing = NULL instead of IS NULL.", "Forgetting that <> and NOT IN drop NULL rows.", "Mixing AND and OR without brackets.",
                  "LIMIT without ORDER BY: the rows are arbitrary.", "Using a SELECT alias in WHERE: standard SQL does not allow it."],
        roadmap=["Filters: Above 90,000, Mumbai or London, Mid-Range Products.", "Sorting, DISTINCT and paging: Cities We Serve, Second Page.",
                 "NULL logic: Without a Department, then Not Driven by Driver 3."],
    ),
    "sql-aggregation": Sheet(
        blurb="COUNT, SUM, AVG, GROUP BY and HAVING.",
        color="#0ca678",
        summary="GROUP BY turns many rows into one per group, and aggregates summarise each group. Decide first what one output row "
                "stands for: that is your GROUP BY.",
        recognise=["'Per', 'for each', 'by month': GROUP BY.", "'At least five orders', 'more than once': HAVING.",
                   "'Average order value': aggregate twice.", "'How many different': COUNT(DISTINCT)."],
        patterns=[
            Pattern("Group and filter groups", "WHERE filters rows before grouping, HAVING filters groups after.", """
                SELECT customer_id, COUNT(*) AS orders
                FROM orders
                WHERE status = 'completed'
                GROUP BY customer_id
                HAVING COUNT(*) >= 3""", "shop"),
            Pattern("Aggregate of an aggregate", "Total each order first, then average the totals.", """
                SELECT AVG(total)
                FROM (SELECT order_id, SUM(quantity * unit_price) AS total
                      FROM order_items GROUP BY order_id) AS t""", "shop"),
            Pattern("Conditional count", "Count a condition inside a group without filtering the group.", """
                SELECT customer_id, COUNT(*) AS orders,
                       SUM(CASE WHEN status = 'returned' THEN 1 ELSE 0 END) AS returns
                FROM orders GROUP BY customer_id""", "shop"),
            Pattern("Keep empty groups", "LEFT JOIN from the full list and count a column of the right table.", """
                SELECT d.name, COUNT(e.id) AS people
                FROM departments d
                LEFT JOIN employees e ON e.dept_id = d.id
                GROUP BY d.id, d.name"""),
        ],
        methods=[("COUNT(*)", "Rows, NULLs included"), ("COUNT(col)", "Rows where col is not NULL"), ("COUNT(DISTINCT col)", "Different values"),
                 ("SUM / AVG / MIN / MAX", "All ignore NULL"), ("COALESCE(SUM(x), 0)", "SUM over no rows is NULL, not 0"),
                 ("ROUND(x, 2)", "Two decimals"), ("STDDEV(x), VARIANCE(x), MEDIAN(x)", "Added to this practice engine")],
        complexity=[("GROUP BY with a hash table", "O(n)"), ("GROUP BY by sorting", "O(n log n)"), ("COUNT(DISTINCT x)", "Keeps every value: heavy on big groups")],
        pitfalls=["Selecting a column that is neither grouped nor aggregated.", "Averaging averages: groups of different size need weights.",
                  "Integer division: use 100.0 * a / b.", "COUNT(*) after a LEFT JOIN counts the empty row as 1.",
                  "Joining before aggregating and counting the same order several times."],
        roadmap=["One table: Orders per Status, Headcount, Price Range.", "Filter groups: At Least Five Orders.",
                 "With joins: Revenue per Category, Contributors per Project.", "Two levels: Average Order Value, Monthly Active Buyers."],
    ),
    "sql-joins": Sheet(
        blurb="Inner, left, full and self joins, and anti joins.",
        color="#7048e8",
        summary="A join matches rows of two tables. Ask two questions: what happens to rows without a match, and can one row match "
                "several? The first picks the join type, the second warns you about duplicates.",
        recognise=["Columns from more than one table.", "'Including those without': LEFT JOIN.", "'Never', 'no ...': anti join.",
                   "Rows compared with rows of the same table (manager, pairs): self join."],
        patterns=[
            Pattern("Anti join", "Keep the rows that have no match.", """
                SELECT c.name
                FROM customers c
                WHERE NOT EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.id)""", "shop"),
            Pattern("Self join", "Two aliases of one table play two roles.", """
                SELECT e.name, m.name AS manager
                FROM employees e
                JOIN employees m ON m.id = e.manager_id"""),
            Pattern("Unique pairs", "a.id < b.id removes self-pairs and mirrored pairs.", """
                SELECT a.name, b.name
                FROM employees a
                JOIN employees b ON b.dept_id = a.dept_id AND a.id < b.id"""),
            Pattern("Filter the right table in ON", "In WHERE, the same condition turns a LEFT JOIN into an inner join.", """
                SELECT c.name, COUNT(o.id) AS returns
                FROM customers c
                LEFT JOIN orders o ON o.customer_id = c.id AND o.status = 'returned'
                GROUP BY c.id, c.name""", "shop"),
            Pattern("Has all of them", "Count the distinct matches and compare with the full count.", """
                SELECT user_id
                FROM events
                GROUP BY user_id
                HAVING COUNT(DISTINCT event_type) = (SELECT COUNT(DISTINCT event_type) FROM events)""", "app"),
        ],
        methods=[("JOIN ... ON", "Only matching rows"), ("LEFT JOIN", "All left rows, NULLs where nothing matches"),
                 ("FULL OUTER JOIN", "All rows of both sides (MySQL lacks it: UNION two outer joins)"),
                 ("CROSS JOIN", "Every combination: n x m rows"), ("USING (col)", "Shortcut when the column name is the same")],
        complexity=[("Hash join", "O(n + m)"), ("Nested loop with an index", "O(n log m)"), ("Nested loop without an index", "O(n x m)")],
        pitfalls=["A WHERE condition on the right table undoes the LEFT JOIN.", "NOT IN returns nothing if the subquery contains a NULL.",
                  "One-to-many joins multiply rows and inflate SUM and COUNT.", "NULL keys never match each other."],
        roadmap=["Outer joins: Employees With Their Department, Complete Roster.", "Anti joins: Never Ordered, Departments With No Employees, Without a Completed Sale.",
                 "Self joins: More Than Their Manager, Same Year, Mutual Follows.", "Finish with Every Category."],
    ),
    "sql-subqueries": Sheet(
        blurb="Scalar, correlated, IN and EXISTS subqueries.",
        color="#e8590c",
        summary="A subquery is a query used as a value, a list or a table. A correlated subquery refers to the outer row and is "
                "evaluated for each of them.",
        recognise=["Compare each row with an overall number: scalar subquery.", "Compare with its own group: correlated subquery.",
                   "'Has at least one' or 'has none': EXISTS / NOT EXISTS.", "'The row with the maximum': groupwise maximum."],
        patterns=[
            Pattern("Compare with an aggregate", "Aggregates cannot be in WHERE, so compute them inside.", """
                SELECT name FROM products WHERE price > (SELECT AVG(price) FROM products)""", "shop"),
            Pattern("Correlated comparison", "The inner query uses the outer row's group.", """
                SELECT p.name, p.category
                FROM products p
                WHERE p.price = (SELECT MAX(x.price) FROM products x WHERE x.category = p.category)""", "shop"),
            Pattern("EXISTS", "Stops at the first match and is safe with NULLs.", """
                SELECT u.username
                FROM users u
                WHERE EXISTS (SELECT 1 FROM posts p WHERE p.user_id = u.id)""", "app"),
            Pattern("Tuple IN", "Match on two columns at once.", """
                SELECT ticker, trade_date, close
                FROM stock_prices
                WHERE (ticker, close) IN (SELECT ticker, MAX(close) FROM stock_prices GROUP BY ticker)""", "finance"),
        ],
        methods=[("(SELECT ...) as a value", "Must give one column and one row; no row means NULL"), ("x IN (SELECT ...)", "Membership"),
                 ("EXISTS (SELECT 1 ...)", "True if any row comes back"), ("FROM (SELECT ...) AS t", "A derived table; most databases need the alias")],
        complexity=[("Uncorrelated subquery", "Runs once"), ("Correlated subquery", "Per outer row, unless the planner rewrites it"),
                    ("EXISTS with an index", "One lookup per outer row")],
        pitfalls=["A scalar subquery that returns several rows: an error in most databases, silently the first row in SQLite.",
                  "NOT IN with NULLs.", "LIMIT 1 when ties should all be returned.", "Rewriting everything as a subquery when a join reads better."],
        roadmap=["Scalar: Above the Company Average, Second Highest Salary.", "Correlated: Above Their Department's Average, Highest Paid.",
                 "EXISTS: Returned Something, Latest Order.", "Two levels: Largest Payroll, Outspend the Average."],
    ),
    "sql-sets": Sheet(
        blurb="UNION, UNION ALL, INTERSECT and EXCEPT.",
        color="#c2255c",
        summary="Joins put tables side by side; set operations stack them. Both queries need the same number of columns in the same "
                "order, and the column names come from the first one.",
        recognise=["One list from two sources: UNION.", "'Both ... and ...': INTERSECT.", "'... but not ...': EXCEPT.",
                   "A relation stored in one direction but needed in both (matches, follows): UNION ALL with the columns swapped."],
        patterns=[
            Pattern("Stack with a label", "UNION ALL keeps every row and does not need to look for duplicates.", """
                SELECT name, 'driver' AS role FROM drivers
                UNION ALL
                SELECT name, 'rider' FROM riders""", "rides"),
            Pattern("Both directions", "Turn each match into one row per team.", """
                SELECT team, SUM(goals) AS goals
                FROM (SELECT home_team AS team, home_goals AS goals FROM matches
                      UNION ALL
                      SELECT away_team, away_goals FROM matches) AS g
                GROUP BY team""", "classics"),
            Pattern("Difference", "Rows of the first query that the second lacks.", """
                SELECT user_id FROM logins
                EXCEPT
                SELECT user_id FROM posts""", "app"),
            Pattern("Total row", "Append the total and sort it last with a flag.", """
                SELECT status, orders
                FROM (SELECT status, COUNT(*) AS orders, 0 AS last FROM orders GROUP BY status
                      UNION ALL
                      SELECT 'TOTAL', COUNT(*), 1 FROM orders) AS t
                ORDER BY last, status""", "shop"),
        ],
        methods=[("UNION", "Stack and remove duplicates"), ("UNION ALL", "Stack and keep everything"), ("INTERSECT", "Rows in both, once"),
                 ("EXCEPT", "Rows only in the first (MINUS in Oracle)"), ("ORDER BY at the end", "Sorts the combined result")],
        complexity=[("UNION ALL", "O(n + m)"), ("UNION, INTERSECT, EXCEPT", "Extra sort or hash to compare rows")],
        pitfalls=["UNION silently drops real duplicates, such as two identical results.", "Columns match by position, not by name.",
                  "ORDER BY or LIMIT inside one half needs a subquery.", "Mixed set operations: precedence differs between databases, so wrap them in subqueries."],
        roadmap=["Stack: Drivers and Riders, Every City.", "Compare: Post and Like, Never Posted, January or February.",
                 "Reshape: Connections per User, Total Row, League Table."],
    ),
    "sql-case": Sheet(
        blurb="Labels, conditional totals and rows to columns.",
        color="#f08c00",
        summary="CASE is SQL's if/else and works anywhere a value does. Inside SUM or COUNT it counts by condition, which is how "
                "you pivot rows into columns in any database.",
        recognise=["'Label each ... as': CASE in SELECT.", "'In separate columns': SUM(CASE ...).", "'Percentage of ... that': AVG or SUM of a flag.",
                   "A custom sort order: CASE in ORDER BY."],
        patterns=[
            Pattern("Bands", "Branches are checked from top to bottom.", """
                SELECT name, CASE WHEN price < 50 THEN 'budget' WHEN price < 200 THEN 'mid' ELSE 'premium' END AS band
                FROM products""", "shop"),
            Pattern("Pivot", "One SUM(CASE) per column.", """
                SELECT city,
                       SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed,
                       SUM(CASE WHEN status <> 'completed' THEN 1 ELSE 0 END) AS other
                FROM trips GROUP BY city""", "rides"),
            Pattern("Rate", "The average of a 1/0 flag is a share.", """
                SELECT ROUND(100.0 * AVG(CASE WHEN plan = 'pro' THEN 1 ELSE 0 END), 2) AS pro_pct FROM users""", "app"),
            Pattern("Custom order", "Sort by a number you make up.", """
                SELECT id, status FROM orders
                ORDER BY CASE status WHEN 'returned' THEN 1 WHEN 'cancelled' THEN 2 ELSE 3 END, id""", "shop"),
        ],
        methods=[("CASE WHEN c THEN x ELSE y END", "Without ELSE the result is NULL"), ("COUNT(CASE WHEN c THEN 1 END)", "Counts only the matches"),
                 ("SUM(x) FILTER (WHERE c)", "The same, in SQLite and PostgreSQL"), ("COALESCE(x, 0)", "Replace NULL"),
                 ("NULLIF(x, 0)", "Turns 0 into NULL: avoids division by zero"), ("IF(c, x, y)", "MySQL short form, works here")],
        complexity=[("CASE per row", "Constant"), ("Pivot with k columns", "One pass over the table")],
        pitfalls=["Leaving out ELSE 0, so an empty group sums to NULL.", "COUNT(CASE ... ELSE 0 END) counts everything: 0 is not NULL.",
                  "Branches in the wrong order.", "Integer division in rates."],
        roadmap=["Labels: Salary Bands, Electronics First.", "Rates: Cancellation Rate, Pro Users.", "Pivots: Statuses as Columns, Quarterly Revenue.",
                 "Combine: Activity Labels, Swap Seats."],
    ),
    "sql-dates": Sheet(
        blurb="Buckets, ranges, differences and calendars.",
        color="#1098ad",
        summary="Most date questions are one of four: filter a range, put dates into buckets, measure a difference, or fill in the days "
                "that are missing. Syntax differs between databases; the ideas do not.",
        recognise=["'Per month', 'by hour', 'on weekends': bucket the date.", "'Within 7 days', 'days between': date difference.",
                   "'Every day, even with zero': build a calendar."],
        patterns=[
            Pattern("Half-open range", "Works for dates and timestamps and can use an index.", """
                SELECT COUNT(*) FROM trips
                WHERE requested_at >= '2025-05-01' AND requested_at < '2025-06-01'""", "rides"),
            Pattern("Month bucket", "PostgreSQL: DATE_TRUNC('month', d). MySQL: DATE_FORMAT(d, '%Y-%m').", """
                SELECT strftime('%Y-%m', order_date) AS month, COUNT(*) FROM orders GROUP BY month""", "shop"),
            Pattern("Difference in days", "PostgreSQL: a - b. MySQL: DATEDIFF(a, b), which also works here.", """
                SELECT id, julianday('2025-06-30') - julianday(order_date) AS days_ago FROM orders""", "shop"),
            Pattern("Calendar", "Generate the days, then LEFT JOIN the data.", """
                WITH RECURSIVE cal(day) AS (
                  SELECT '2025-01-01' UNION ALL SELECT date(day, '+1 day') FROM cal WHERE day < '2025-01-31')
                SELECT cal.day, w.temperature FROM cal LEFT JOIN weather w ON w.day = cal.day""", "classics"),
        ],
        methods=[("date(d, '+7 days')", "Add days; also '-1 month', 'start of month'"), ("strftime('%Y-%m', d)", "Format as text; %Y %m %d %H %w"),
                 ("julianday(d)", "Days as a number, for differences"), ("strftime('%s', t)", "Seconds, for minute gaps"),
                 ("YEAR(d), MONTH(d), DATEDIFF(a, b), DATE_TRUNC('month', d)", "Added to this practice engine")],
        complexity=[("Range on an indexed date", "Index range scan"), ("Function around the column in WHERE", "Full scan")],
        pitfalls=["BETWEEN with timestamps misses most of the last day.", "strftime returns text: '08' is not 8 until you convert it.",
                  "LAG gives the previous row, not yesterday.", "Dividing by 365 to get an age.", "Time zones: say which one you assume."],
        roadmap=["Filter and bucket: First Quarter, Signups per Month, Weekday or Weekend.", "Neighbours: Warmer Than the Day Before.",
                 "Differences: First and Second Order, Years of Service.", "Calendars and peaks: Missing Days, Busiest Hour."],
    ),
    "sql-strings": Sheet(
        blurb="Cutting, cleaning, matching and joining text.",
        color="#2f9e44",
        summary="Text questions are about cleaning a value until it can be compared: trim it, fix the case, cut out the part you need. "
                "Then group or filter by the clean value.",
        recognise=["'Domain', 'first name', 'initials': cut at a position.", "'Ignoring case and spaces': normalise first.",
                   "'Valid email': LIKE patterns.", "'As a comma-separated list': GROUP_CONCAT / STRING_AGG."],
        patterns=[
            Pattern("Cut at a separator", "Find the position, then take what is before or after it.", """
                SELECT substr(name, 1, instr(name, ' ') - 1) AS first_name,
                       substr(name, instr(name, ' ') + 1) AS last_name
                FROM customers""", "shop"),
            Pattern("Normalise, then group", "Group by the same expression you clean with.", """
                SELECT lower(trim(email)) AS email, COUNT(*)
                FROM contacts GROUP BY lower(trim(email))""", "classics"),
            Pattern("Rows to a list", "MySQL: GROUP_CONCAT(name ORDER BY name SEPARATOR ', ').", """
                SELECT city, group_concat(name, ', ' ORDER BY name) AS customers
                FROM customers GROUP BY city""", "shop"),
            Pattern("Pick one of the duplicates", "Number the copies and keep the first.", """
                SELECT id, full_name
                FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY lower(trim(email)) ORDER BY id) AS n FROM contacts) AS c
                WHERE n = 1""", "classics"),
        ],
        methods=[("substr(s, start, length)", "Positions start at 1"), ("instr(s, 'x')", "Position, or 0 (POSITION in PostgreSQL)"),
                 ("replace(s, 'a', 'b')", "Replace every match"), ("trim(s), lower(s), upper(s), length(s)", "Clean and measure"),
                 ("a || b, CONCAT(a, b)", "Join; || with NULL gives NULL, CONCAT skips it"), ("LEFT(s, n), RIGHT(s, n), SPLIT_PART(s, '-', 1)", "Added to this practice engine")],
        complexity=[("LIKE 'x%'", "Can use an index"), ("LIKE '%x%'", "Full scan"), ("GROUP BY lower(email)", "Full scan, unless you index the expression")],
        pitfalls=["LIKE ignores case in SQLite and usually in MySQL, but not in PostgreSQL.", "_ is a wildcard in LIKE.",
                  "All NULL emails fall into one group: they are not the same person.", "Forgetting the ORDER BY inside GROUP_CONCAT."],
        roadmap=["Cut: Email Domain, Starting With a Vowel, Surname First.", "Clean: Digits Only, Duplicate Emails.", "Match: Invalid Emails.",
                 "Combine: Products as a List, One Row per Contact."],
    ),
    "sql-ranking": Sheet(
        blurb="ROW_NUMBER, RANK, DENSE_RANK, NTILE and shares.",
        color="#5f3dc4",
        summary="A window function computes a value from a group of rows without merging them. PARTITION BY sets the group, ORDER BY "
                "the order inside it. Windows run after WHERE, GROUP BY and HAVING, so filter their result one level up.",
        recognise=["'Top N per group'.", "'The latest / first row of each'.", "'Second highest'.", "'Share of the total' next to each row."],
        patterns=[
            Pattern("Top N per group", "Rank in a CTE, filter outside.", """
                WITH ranked AS (
                  SELECT name, category, price, DENSE_RANK() OVER (PARTITION BY category ORDER BY price DESC) AS place
                  FROM products)
                SELECT category, name, price FROM ranked WHERE place <= 2""", "shop"),
            Pattern("One row per group", "ROW_NUMBER with a complete tie-break.", """
                SELECT customer_id, id, order_date
                FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY order_date DESC, id DESC) AS n FROM orders) AS o
                WHERE n = 1""", "shop"),
            Pattern("The three rankings side by side", "Ties: 1 2 3 4, then 1 2 2 4, then 1 2 2 3.", """
                SELECT salary, ROW_NUMBER() OVER w AS row_num, RANK() OVER w AS rnk, DENSE_RANK() OVER w AS dense
                FROM employees WINDOW w AS (ORDER BY salary DESC)"""),
            Pattern("Share of a total", "An aggregate with OVER keeps every row.", """
                SELECT name, ROUND(100.0 * budget / SUM(budget) OVER (), 1) AS pct FROM projects"""),
            Pattern("Rank an aggregate", "GROUP BY runs first, so the window can use its result.", """
                SELECT dept_id, SUM(salary) AS payroll, RANK() OVER (ORDER BY SUM(salary) DESC) AS place
                FROM employees GROUP BY dept_id"""),
        ],
        methods=[("ROW_NUMBER()", "1, 2, 3, 4: never ties"), ("RANK()", "1, 2, 2, 4: gaps after ties"), ("DENSE_RANK()", "1, 2, 2, 3: no gaps"),
                 ("NTILE(4)", "Four buckets of nearly equal size"), ("PERCENT_RANK(), CUME_DIST()", "Relative position from 0 to 1"),
                 ("SUM(x) OVER (PARTITION BY g)", "Group total on every row"), ("WINDOW w AS (...)", "Name a window and reuse it")],
        complexity=[("Window with ORDER BY", "O(n log n) sort per different window"), ("Same window used twice", "One sort")],
        pitfalls=["Using a window function in WHERE. Wrap it, or use QUALIFY where it exists (Snowflake, BigQuery).",
                  "ROW_NUMBER when ties should all be kept.", "No tie-break in ORDER BY, so results change between runs.", "RANK when the question says distinct salaries."],
        roadmap=["Learn the functions: Rank Salaries, Salary Quartiles.", "One per group: First Order, Best Seller.",
                 "Top N: Top Three Salaries, Second Highest per Department.", "Harder: Payroll Share, Median, Top Customer of Every Month."],
    ),
    "sql-running": Sheet(
        blurb="Running totals, moving averages, LAG, LEAD and frames.",
        color="#d6336c",
        summary="With ORDER BY, a window has a sequence, so you can look back (LAG), look ahead (LEAD) or add up to the current row. "
                "The frame says exactly which rows around the current one are included.",
        recognise=["'Running total', 'balance after each'.", "'Change from the previous', 'growth'.", "'Moving average', 'last 7 rows'.",
                   "'N times in a row'.", "'So far', 'record'."],
        patterns=[
            Pattern("Running total", "Order by something unique, or rows with equal keys are added together.", """
                SELECT id, SUM(amount) OVER (PARTITION BY account_id ORDER BY txn_date, id) AS balance
                FROM transactions""", "finance"),
            Pattern("Compare with the previous row", "LAG(x, 1, default) also takes an offset and a default.", """
                SELECT ticker, trade_date, close - LAG(close) OVER (PARTITION BY ticker ORDER BY trade_date) AS change
                FROM stock_prices""", "finance"),
            Pattern("Moving window", "ROWS counts rows; 6 PRECEDING to CURRENT ROW is 7 rows.", """
                SELECT ticker, trade_date,
                       AVG(close) OVER (PARTITION BY ticker ORDER BY trade_date ROWS BETWEEN 6 PRECEDING AND CURRENT ROW) AS avg7
                FROM stock_prices""", "finance"),
            Pattern("Everything before this row", "End the frame at 1 PRECEDING.", """
                SELECT trade_date, close,
                       MAX(close) OVER (ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS best_before
                FROM stock_prices WHERE ticker = 'ACME'""", "finance"),
        ],
        methods=[("LAG(x), LEAD(x)", "Previous and next row"), ("FIRST_VALUE(x), LAST_VALUE(x)", "Edges of the frame"),
                 ("ROWS BETWEEN a AND b", "Frame counted in rows"), ("RANGE BETWEEN a AND b", "Frame by value: equal keys stay together"),
                 ("UNBOUNDED PRECEDING, CURRENT ROW, 3 FOLLOWING", "Frame ends")],
        complexity=[("Running total", "O(n) after the sort"), ("Self join instead of a window", "O(n^2)")],
        pitfalls=["The default frame is RANGE up to the current row: rows with the same key are summed at once.",
                  "LAST_VALUE with the default frame returns the current row.", "Forgetting PARTITION BY, so the first row of one customer sees the last of another.",
                  "Rows are not days: a moving 7-row average is not a 7-day average if days are missing."],
        roadmap=["LAG: Daily Price Change, Days Since the Previous Order, Revenue Growth.", "Totals and frames: Account Balance, Moving Average, Record Prices.",
                 "Runs: Three Times in a Row.", "Finish with Products Behind 80% of Revenue."],
    ),
    "sql-cte": Sheet(
        blurb="WITH, readable steps, hierarchies and series.",
        color="#087f5b",
        summary="A CTE names a step of a query, so you can read it from top to bottom. A recursive CTE has a start and a step that "
                "refers to itself: it walks trees and generates series.",
        recognise=["The same subquery is needed twice.", "More than two levels of nesting.", "'All levels', 'direct and indirect', 'path': recursion.",
                   "'Every day', 'numbers 1 to n': a generated series."],
        patterns=[
            Pattern("Steps", "One CTE per idea; later ones can use earlier ones.", """
                WITH totals AS (
                  SELECT order_id, SUM(quantity * unit_price) AS total FROM order_items GROUP BY order_id),
                large AS (SELECT * FROM totals WHERE total > 500)
                SELECT o.customer_id, COUNT(*) FROM large JOIN orders o ON o.id = large.order_id GROUP BY o.customer_id""", "shop"),
            Pattern("Walk down a tree", "Start: the root. Step: children of the rows found so far.", """
                WITH RECURSIVE tree AS (
                  SELECT id, name, 1 AS level FROM employees WHERE id = 1
                  UNION ALL
                  SELECT e.id, e.name, tree.level + 1 FROM employees e JOIN tree ON e.manager_id = tree.id)
                SELECT * FROM tree"""),
            Pattern("Series", "Always stop with a WHERE in the step. PostgreSQL also has generate_series.", """
                WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 10)
                SELECT i FROM n"""),
            Pattern("Walk up a tree", "Swap the join direction to go from a person to the top.", """
                WITH RECURSIVE bosses AS (
                  SELECT id, name, manager_id FROM employees WHERE id = 10
                  UNION ALL
                  SELECT e.id, e.name, e.manager_id FROM employees e JOIN bosses b ON e.id = b.manager_id)
                SELECT name FROM bosses"""),
        ],
        methods=[("WITH a AS (...), b AS (...)", "Several CTEs, one WITH"), ("WITH RECURSIVE t(cols) AS", "SQL Server leaves out the word RECURSIVE"),
                 ("UNION in the recursion", "Drops repeats: protects against cycles"), ("CREATE VIEW v AS SELECT ...", "Keeps a step for later queries")],
        complexity=[("Plain CTE", "Usually the same as a subquery"), ("Recursive CTE", "Total number of rows produced")],
        pitfalls=["No stop condition, or a cycle in the data.", "Joining one-to-many tables before counting: reduce to one row per order first.",
                  "ORDER BY inside a CTE does not order the final result.", "Splitting a simple query into many CTEs."],
        roadmap=["Series: Number Series, Orders per Day.", "Steps: Big Spenders, People You May Know.", "Trees: Org Chart, Everyone Under a Manager.",
                 "Hard trees: Reporting Line, Whole Team Cost."],
    ),
    "sql-analytics": Sheet(
        blurb="Active users, retention, funnels, streaks and sessions.",
        color="#a61e4d",
        summary="Product analytics rounds reuse a few patterns: active users, retention, funnels, sessions and streaks. Define the metric "
                "aloud first (who is in the denominator, which days count), then write the query.",
        recognise=["'DAU', 'MAU', 'stickiness'.", "'Came back after n days': retention.", "'Reached step', 'conversion': funnel.",
                   "'Consecutive days': gaps and islands.", "'New session after 30 minutes': flag and sum."],
        patterns=[
            Pattern("Day-n retention", "LEFT JOIN the activity on the exact day, so the denominator stays complete.", """
                SELECT 100.0 * COUNT(l.user_id) / COUNT(*) AS day7_pct
                FROM users u
                LEFT JOIN logins l ON l.user_id = u.id AND l.login_date = date(u.signup_date, '+7 days')""", "app"),
            Pattern("Funnel in one pass", "First time of each step per user, then compare the times.", """
                SELECT user_id,
                       MIN(CASE WHEN event_type = 'view' THEN event_time END) AS first_view,
                       MIN(CASE WHEN event_type = 'purchase' THEN event_time END) AS first_purchase
                FROM events GROUP BY user_id""", "app"),
            Pattern("Gaps and islands", "Date minus row number is constant while days are consecutive.", """
                SELECT user_id, MIN(login_date) AS start, COUNT(*) AS days
                FROM (SELECT *, julianday(login_date) - ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY login_date) AS island
                      FROM logins) AS t
                GROUP BY user_id, island""", "app"),
            Pattern("Sessions", "Flag rows after a long gap; a running sum of the flags numbers the sessions.", """
                SELECT user_id, event_time,
                       SUM(is_new) OVER (PARTITION BY user_id ORDER BY event_time, id) AS session_no
                FROM (SELECT *, CASE WHEN strftime('%s', event_time) - strftime('%s', LAG(event_time) OVER
                        (PARTITION BY user_id ORDER BY event_time, id)) <= 1800 THEN 0 ELSE 1 END AS is_new
                      FROM events) AS t""", "app"),
        ],
        methods=[("COUNT(DISTINCT user_id)", "Users, not events"), ("MIN(date) per user", "Cohort or first action"),
                 ("COUNT(DISTINCT CASE WHEN ... THEN user_id END)", "Users who did a step"), ("date(d, '+n days')", "The day to look for"),
                 ("NULLIF(x, 0)", "Safe denominators")],
        complexity=[("Self join on events", "Grows with events per user, squared"), ("Window version", "One sort per user")],
        pitfalls=["An inner join removes the users who never came back from the denominator.", "Counting events instead of users.",
                  "Funnels that ignore the order of steps.", "Recent cohorts have not had time to come back yet.", "COUNT(DISTINCT) is not allowed in a window: use a self join."],
        roadmap=["Counts: Daily Active Users, Funnel Totals.", "Rates: Day-1 Retention, Repeat Purchase Rate.", "Sequences: Ordered Funnel, Sessions, Longest Streak.",
                 "Over time: Cohort Retention, Rolling Seven-Day Users."],
    ),
}


@dataclass(frozen=True)
class Example:
    label: str
    dataset: str
    sql: str


EXAMPLES: list[Example] = [Example(label, dataset, dedent(sql).strip() + "\n") for label, dataset, sql in [
    ("Look around a table", "shop", """
        SELECT * FROM orders LIMIT 10;
        SELECT status, COUNT(*) AS orders FROM orders GROUP BY status;"""),
    ("Join four tables", "shop", """
        SELECT c.name, o.order_date, p.name AS product, oi.quantity * oi.unit_price AS amount
        FROM customers c
        JOIN orders o ON o.customer_id = c.id
        JOIN order_items oi ON oi.order_id = o.id
        JOIN products p ON p.id = oi.product_id
        ORDER BY o.order_date DESC
        LIMIT 20;"""),
    ("UNION, INTERSECT, EXCEPT", "app", """
        -- everyone who posted or liked
        SELECT user_id FROM posts UNION SELECT user_id FROM likes;
        -- did both
        SELECT user_id FROM posts INTERSECT SELECT user_id FROM likes;
        -- posted but never liked
        SELECT user_id FROM posts EXCEPT SELECT user_id FROM likes;"""),
    ("RANK, DENSE_RANK, ROW_NUMBER", "company", """
        SELECT dept_id, name, salary,
               ROW_NUMBER() OVER w AS row_num,
               RANK()       OVER w AS rnk,
               DENSE_RANK() OVER w AS dense_rnk
        FROM employees
        WHERE dept_id IS NOT NULL
        WINDOW w AS (PARTITION BY dept_id ORDER BY salary DESC)
        ORDER BY dept_id, row_num;"""),
    ("Running total and moving average", "finance", """
        SELECT ticker, trade_date, close,
               close - LAG(close) OVER (PARTITION BY ticker ORDER BY trade_date) AS change,
               ROUND(AVG(close) OVER (PARTITION BY ticker ORDER BY trade_date
                                      ROWS BETWEEN 4 PRECEDING AND CURRENT ROW), 2) AS avg_5
        FROM stock_prices
        ORDER BY ticker, trade_date;"""),
    ("Recursive org chart", "company", """
        WITH RECURSIVE tree AS (
          SELECT id, name, 0 AS depth, name AS path FROM employees WHERE id = 1
          UNION ALL
          SELECT e.id, e.name, t.depth + 1, t.path || ' > ' || e.name
          FROM employees e JOIN tree t ON e.manager_id = t.id
        )
        SELECT REPEAT('    ', depth) || name AS org_chart, path
        FROM tree
        ORDER BY path;"""),
    ("Pivot with CASE", "rides", """
        SELECT city,
               SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed,
               SUM(CASE WHEN status LIKE 'cancelled%' THEN 1 ELSE 0 END) AS cancelled,
               SUM(CASE WHEN status = 'no_driver' THEN 1 ELSE 0 END) AS no_driver
        FROM trips
        GROUP BY city;"""),
    ("Create your own table", "empty", """
        CREATE TABLE scores (id INTEGER PRIMARY KEY, player TEXT NOT NULL, points INTEGER);

        INSERT INTO scores (player, points) VALUES
          ('Asha', 40), ('Ben', 55), ('Asha', 70), ('Chen', NULL);

        UPDATE scores SET points = 0 WHERE points IS NULL;

        SELECT player, SUM(points) AS total FROM scores GROUP BY player ORDER BY total DESC;"""),
    ("Transactions and ROLLBACK", "shop", """
        BEGIN;
        DELETE FROM order_items;
        SELECT COUNT(*) AS during FROM order_items;
        ROLLBACK;
        SELECT COUNT(*) AS after_rollback FROM order_items;"""),
    ("Upsert and RETURNING", "empty", """
        CREATE TABLE stock (item TEXT PRIMARY KEY, qty INTEGER);
        INSERT INTO stock VALUES ('pen', 5), ('book', 2);

        INSERT INTO stock VALUES ('pen', 10), ('lamp', 1)
        ON CONFLICT (item) DO UPDATE SET qty = qty + excluded.qty
        RETURNING item, qty;"""),
    ("See the query plan, add an index", "shop", """
        EXPLAIN QUERY PLAN SELECT * FROM orders WHERE customer_id = 3;
        CREATE INDEX idx_orders_customer ON orders (customer_id);
        EXPLAIN QUERY PLAN SELECT * FROM orders WHERE customer_id = 3;"""),
]]
