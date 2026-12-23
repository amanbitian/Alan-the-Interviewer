"""SQL practice: the question bank, answer checking, and the locked-down runner."""
from __future__ import annotations

from random import Random

import pytest
from fastapi.testclient import TestClient

from buddy.api import sql_practice as api
from buddy.practice import sql_runner as runner
from buddy.practice.sql_cheatsheets import EXAMPLES, SHEETS
from buddy.practice.sql_datasets import DATASETS, HIDDEN_SEEDS, setup_script, tables, to_script
from buddy.practice.sql_questions import BY_ID, QUESTIONS, TOPICS

SEEDS = (0, *HIDDEN_SEEDS)
BY_TITLE = {q.title: q for q in QUESTIONS}
USER = {"userId": 1}


def check(title: str, sql: str) -> dict:
    import json

    body = json.loads(api.check(BY_TITLE[title].id, api.SqlBody(sql=sql), USER).body)
    return body.get("data", body)


# ── the bank ─────────────────────────────────────────────────────────────────
def test_bank_shape():
    assert 50 <= len(QUESTIONS) <= 100
    assert len(BY_ID) == len(BY_TITLE) == len(QUESTIONS)
    for topic, _ in TOPICS:
        assert sum(q.topic == topic for q in QUESTIONS) >= 8
    for q in QUESTIONS:
        assert q.tags and q.companies and q.hint and q.dataset in DATASETS
        assert not q.ordered or "sort" in q.statement.lower() or "order" in q.statement.lower(), q.title


@pytest.mark.parametrize("q", QUESTIONS, ids=lambda q: q.id)
def test_reference_is_accepted_and_shows_a_result(q):
    assert check(q.title, q.solution)["correct"]
    _, rows = runner.query_rows(setup_script(q.dataset), q.solution)
    assert rows, "the sample result is empty, so the user has nothing to compare with"


@pytest.mark.parametrize("q", QUESTIONS, ids=lambda q: q.id)
def test_answer_does_not_depend_on_physical_row_order(q):
    """If it did, the statement would leave a tie open and reject valid answers."""
    for seed in SEEDS:
        columns, want = runner.query_rows(setup_script(q.dataset, seed), q.solution)
        shuffled = {t: Random(9).sample(rows, len(rows)) for t, rows in tables(q.dataset, seed).items()}
        script = to_script(DATASETS[q.dataset].schema, shuffled) + "PRAGMA reverse_unordered_selects = ON;"
        _, got = runner.query_rows(script, q.solution)
        assert runner.compare(got, want, columns, columns, q.ordered) is None


@pytest.mark.parametrize("title, sql", [
    ("Employees Without a Department", "SELECT name FROM employees WHERE dept_id = NULL"),
    ("Trips Not Driven by Driver 3", "SELECT id FROM trips WHERE driver_id <> 3"),
    ("Mixing AND with OR", "SELECT name, dept_id, salary FROM employees WHERE dept_id = 1 OR dept_id = 2 AND salary >= 100000"),
    ("Revenue per Category", """SELECT p.category, SUM(oi.quantity * p.price) r FROM order_items oi JOIN orders o ON o.id = oi.order_id
        JOIN products p ON p.id = oi.product_id WHERE o.status = 'completed' GROUP BY 1 ORDER BY r DESC, 1"""),
    ("Average Order Value", """SELECT ROUND(AVG(quantity * unit_price), 2) FROM order_items JOIN orders ON id = order_id
        WHERE status = 'completed'"""),
    ("Contributors and Total Hours per Project", """SELECT p.name, COUNT(*), COALESCE(SUM(hours), 0) FROM projects p
        LEFT JOIN project_members m ON m.project_id = p.id GROUP BY p.id"""),
    ("Employees With Their Department", "SELECT e.name, d.name FROM employees e JOIN departments d ON d.id = e.dept_id"),
    ("Departments With No Employees", "SELECT name FROM departments WHERE id NOT IN (SELECT dept_id FROM employees)"),
    ("Products Without a Completed Sale", "SELECT id, name FROM products WHERE id NOT IN (SELECT product_id FROM order_items)"),
    ("Mutual Follows", """SELECT ua.username, ub.username FROM follows f JOIN follows g ON g.follower_id = f.followee_id
        AND g.followee_id = f.follower_id JOIN users ua ON ua.id = f.follower_id JOIN users ub ON ub.id = f.followee_id"""),
    ("Second Highest Salary", "SELECT salary FROM employees ORDER BY salary DESC LIMIT 1 OFFSET 1"),
    ("Latest Order per Customer", """SELECT customer_id, id, order_date FROM (SELECT *, RANK() OVER (PARTITION BY customer_id
        ORDER BY order_date DESC, id) n FROM orders) WHERE n = 1"""),
    ("Connections per User", """SELECT u, COUNT(*) FROM (SELECT follower_id u, followee_id v FROM follows UNION ALL
        SELECT followee_id, follower_id FROM follows) GROUP BY u"""),
    ("League Table From Match Results", BY_TITLE["League Table From Match Results"].solution.replace("UNION ALL", "UNION")),
    ("Cancellation Rate by City", "SELECT city, 100 * SUM(status LIKE 'cancelled%') / COUNT(*) FROM trips GROUP BY city"),
    ("Driver Activity Labels", BY_TITLE["Driver Activity Labels"].solution.replace("AND t.status", "WHERE t.status")),
    ("Warmer Than the Day Before", """SELECT day FROM (SELECT *, LAG(temperature) OVER (ORDER BY day) y FROM weather)
        WHERE temperature > y"""),
    ("Duplicate Email Addresses", "SELECT email, COUNT(*) FROM contacts GROUP BY email HAVING COUNT(*) > 1"),
    ("Keep One Row per Contact", "SELECT MIN(id) id, full_name FROM contacts GROUP BY lower(trim(email)) ORDER BY id"),
    ("Top Three Salaries per Department", BY_TITLE["Top Three Salaries per Department"].solution.replace("DENSE_RANK", "ROW_NUMBER")),
    ("Running Account Balance", """SELECT account_id, id, SUM(amount) OVER (PARTITION BY account_id ORDER BY txn_date) FROM transactions
        ORDER BY account_id, txn_date, id"""),
    ("Numbers Repeated Three Times in a Row", """SELECT DISTINCT a.num FROM logs a JOIN logs b ON b.id = a.id + 1 AND b.num = a.num
        JOIN logs c ON c.id = a.id + 2 AND c.num = a.num"""),
    ("Big Spenders and Their Orders", """SELECT c.name, COUNT(*), SUM(quantity * unit_price) FROM customers c JOIN orders o ON
        o.customer_id = c.id JOIN order_items i ON i.order_id = o.id WHERE status = 'completed' GROUP BY c.id
        HAVING SUM(quantity * unit_price) >= 1500"""),
    ("Ordered Funnel: View, Cart, Purchase", """SELECT user_id FROM events GROUP BY user_id HAVING COUNT(DISTINCT event_type) = 3"""),
    ("Count Sessions With a 30-Minute Gap", BY_TITLE["Count Sessions With a 30-Minute Gap"].solution.replace("> 30", ">= 30")),
    ("Orders per Status", "SELECT status, 10 FROM orders GROUP BY status"),
])
def test_common_mistakes_are_rejected(title, sql):
    result = check(title, sql)
    assert not result["correct"] and not result["error"], result["message"]


@pytest.mark.parametrize("title, sql", [
    ("Customers Who Never Ordered", "SELECT name FROM customers WHERE id NOT IN (SELECT customer_id FROM orders)"),
    ("Latest Order per Customer", """SELECT customer_id, id, order_date FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY
        customer_id ORDER BY order_date DESC, id DESC) n FROM orders) t WHERE n = 1;"""),
    ("Cancellation Rate by City", "SELECT city, 100.0 * SUM(status LIKE 'cancelled%') / COUNT(*) FROM trips GROUP BY city"),
    ("Median Salary", "SELECT MEDIAN(salary) FROM employees"),
    ("Days Between First and Second Order", """SELECT customer_id, DATEDIFF(nxt, order_date) FROM (SELECT *,
        LEAD(order_date) OVER w nxt, ROW_NUMBER() OVER w n FROM orders WINDOW w AS (PARTITION BY customer_id ORDER BY order_date, id))
        WHERE n = 1 AND nxt IS NOT NULL"""),
    ("Products per Category as a List", "SELECT category, STRING_AGG(name, ', ' ORDER BY name) FROM products GROUP BY category"),
    ("Full Years of Service", """SELECT name, YEAR('2025-06-30') - YEAR(hire_date) - CASE WHEN strftime('%m%d', hire_date) > '0630'
        THEN 1 ELSE 0 END FROM employees"""),
])
def test_other_correct_solutions_are_accepted(title, sql):
    result = check(title, sql)
    assert result["correct"], result["message"]


def test_wrong_order_is_named():
    result = check("Cities We Serve", "SELECT DISTINCT city FROM customers WHERE city IS NOT NULL ORDER BY city DESC")
    assert not result["correct"] and "order" in result["message"]


def test_column_count_is_named():
    assert "2 column" in check("Orders per Status", "SELECT status FROM orders GROUP BY status")["message"]


# ── cheatsheets and examples ─────────────────────────────────────────────────
def test_every_topic_has_a_cheatsheet():
    assert list(SHEETS) == [topic for topic, _ in TOPICS]


@pytest.mark.parametrize("pattern", [p for s in SHEETS.values() for p in s.patterns if p.code], ids=lambda p: p.name)
def test_cheatsheet_code_runs(pattern):
    out = run(pattern.code, pattern.dataset)
    assert out["error"] is None, out["error"]
    assert out["results"][-1]["rows"]


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda e: e.label)
def test_playground_example_runs(example):
    con = runner.open_database("" if example.dataset == "empty" else setup_script(example.dataset))
    out = runner.run_script(con, example.sql)
    con.close()
    assert out["error"] is None, out["error"]
    assert out["results"][-1]["rows"]


# ── the runner ───────────────────────────────────────────────────────────────
def run(sql: str, dataset: str = "company") -> dict:
    con = runner.open_database(setup_script(dataset))
    try:
        return runner.run_script(con, sql)
    finally:
        con.close()


def rows(sql: str) -> list:
    out = run(sql)
    assert out["error"] is None, out["error"]
    return out["results"][-1]["rows"]


def test_script_runs_every_statement_and_reports_the_failing_line():
    out = run("CREATE TABLE t (a INT);\nINSERT INTO t VALUES (1), (2);\n-- a comment; with a semicolon\nSELECT ';' AS s, a FROM t;\n\nSELECT nope;")
    assert [r["message"] for r in out["results"]] == ["Done", "2 rows changed", None]
    assert out["results"][2]["rows"] == [[";", 1], [";", 2]]
    assert out["error"]["statement"] == 4 and out["error"]["line"] == 6 and "nope" in out["error"]["message"]


@pytest.mark.parametrize("sql, want", [
    ("SELECT 1 UNION SELECT 1 UNION ALL SELECT 2", [[1], [2]]),
    ("SELECT 1 INTERSECT SELECT 2", []),
    ("WITH t(x) AS (VALUES (1), (2), (3)) SELECT SUM(x) OVER (ORDER BY x ROWS 1 PRECEDING) FROM t", [[1], [3], [5]]),
    ("WITH t(x) AS (VALUES (2), (4), (9)) SELECT MEDIAN(x) OVER (ORDER BY x ROWS 1 PRECEDING) FROM t", [[2.0], [3.0], [6.5]]),
    ("WITH a(x) AS (VALUES (1), (2)), b(y) AS (VALUES (2), (3)) SELECT x, y FROM a FULL JOIN b ON x = y ORDER BY 1, 2",
     [[None, 3], [1, None], [2, 2]]),
    ("SELECT LEFT('hello', 2), RIGHT('hello', 3), LPAD('7', 3, '0'), SPLIT_PART('a-b-c', '-', 2), CONCAT('x', 1)", [["he", "llo", "007", "b", "x1"]]),
    ("SELECT DATEDIFF('2025-03-01', '2025-02-27'), DATE_TRUNC('month', '2025-02-27 10:00:00'), QUARTER('2025-05-01'), YEAR(NULL)",
     [[2, "2025-02-01", 2, None]]),
    ("SELECT ROUND(STDDEV(x), 3) FROM (SELECT 1 x UNION ALL SELECT 3)", [[1.414]]),
    ("SELECT GREATEST(1, 5, 3), LEAST(4, 2), IF(1 > 2, 'a', 'b'), 9e999, x'ff'", [[5, 2, "b", "Infinity", "x'ff'"]]),
])
def test_supported_sql(sql, want):
    assert rows(sql) == want


@pytest.mark.parametrize("sql", [
    "ATTACH DATABASE 'stolen.db' AS x", "VACUUM INTO 'copy.db'", "PRAGMA writable_schema = ON", "PRAGMA temp_store_directory = 'x'",
    "PRAGMA hard_heap_limit = 1000", "SELECT load_extension('x')",
])
def test_nothing_outside_the_practice_database_is_reachable(sql, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert run(sql)["error"] is not None
    assert list(tmp_path.iterdir()) == []


def test_endless_query_is_stopped(monkeypatch):
    monkeypatch.setattr(runner, "TIMEOUT_S", 0.2)
    out = run("WITH RECURSIVE t(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM t) SELECT COUNT(*) FROM t")
    assert "Stopped" in out["error"]["message"]


def test_large_results_are_cut():
    out = run("WITH RECURSIVE t(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM t WHERE n < 2000) SELECT n FROM t")
    assert len(out["results"][0]["rows"]) == runner.MAX_ROWS and out["results"][0]["truncated"]


# ── the API ──────────────────────────────────────────────────────────────────
@pytest.fixture
def client():
    from buddy.api.auth import get_current_user
    from buddy.main import app

    app.dependency_overrides[get_current_user] = lambda: USER
    yield TestClient(app)  # no lifespan: these routes need neither the app database nor its workers
    app.dependency_overrides.pop(get_current_user)


def data(response) -> dict:
    assert response.status_code == 200, response.text
    body = response.json()
    return body.get("data", body)


def test_catalog_does_not_leak_solutions(client):
    text = client.get("/api/practice/sql/catalog").text
    assert "solution" not in text and all(q.solution not in text for q in QUESTIONS)
    assert len(data(client.get("/api/practice/sql/catalog"))["questions"]) == len(QUESTIONS)


def test_playground_keeps_changes_until_reset(client):
    body = {"dataset": "shop", "workspaceId": "w1"}
    post = lambda path, **extra: data(client.post(f"/api/practice/sql/playground/{path}", json={**body, **extra}))  # noqa: E731
    post("run", sql="CREATE TABLE mine (a INT); INSERT INTO mine VALUES (7); DELETE FROM order_items;")
    out = post("run", sql="SELECT a, (SELECT COUNT(*) FROM order_items) FROM mine")
    assert out["results"][0]["rows"] == [[7, 0]] and "mine" in [t["name"] for t in out["tables"]]
    other = data(client.post("/api/practice/sql/playground/tables", json={**body, "workspaceId": "w2"}))
    assert "mine" not in [t["name"] for t in other["tables"]]
    assert "mine" not in [t["name"] for t in post("reset")["tables"]]


def test_empty_playground(client):
    body = {"dataset": "empty", "workspaceId": "w3"}
    assert data(client.post("/api/practice/sql/playground/tables", json=body))["tables"] == []
    out = data(client.post("/api/practice/sql/playground/run", json={**body, "sql": "BEGIN; CREATE TABLE t (a); INSERT INTO t VALUES (1)"}))
    assert out["error"] is None
    assert data(client.post("/api/practice/sql/playground/tables", json=body))["tables"][0]["rowCount"] == 1


def test_unknown_ids(client):
    assert client.get("/api/practice/sql/questions/nope/solution").status_code == 404
    assert client.post("/api/practice/sql/playground/run", json={"dataset": "nope", "workspaceId": "w", "sql": "SELECT 1"}).status_code == 400
