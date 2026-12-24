"""SQL interview questions for data and analyst jobs, on the datasets of SQL practice.

Each question has a small case that is shown, hand-written special cases, and three generated variants of the
practice data. As in `sql_coding`, the expected rows come from the reference query, so they are never typed.
`extra.wrongSolutions` holds queries with a common mistake: tests/test_blueprint_coding_bank.py checks that the
cases catch every one of them. Rows and texts are written for this app.
"""
from __future__ import annotations

import re
from typing import Any

from buddy.practice.sql_datasets import DATASETS, tables
from buddy.tech.bank.sql_coding import SQL_ROLES, sql_problem
from buddy.tech.sandbox import SQL_CORE

Rows = dict[str, list[list[Any]]]
_core: dict[str, Any] = {}
exec(SQL_CORE, _core)  # noqa: S102 - our own code: the same runner that grades the candidate

SMALL: dict[str, Rows] = {
    "shop": {
        "customers": [[1, "Ana Rao", "ana@acme.io", "London", "2025-01-05"], [2, "Ben Kim", "ben@gmail.com", "Berlin", "2025-01-20"],
                      [3, "Cleo Diaz", "cleo@gmail.com", None, "2025-02-02"], [4, "Dev Shah", "dev@acme.io", "London", "2025-02-11"]],
        "products": [[1, "Lamp", "Furniture", 40], [2, "Desk", "Furniture", 300], [3, "Novel", "Books", 15], [4, "Cookbook", "Books", 30]],
        "orders": [[1, 1, "2025-02-01", "completed"], [2, 2, "2025-02-03", "cancelled"], [3, 1, "2025-03-02", "completed"],
                   [4, 3, "2025-03-10", "returned"], [5, 3, "2025-04-15", "completed"], [6, 1, "2025-04-20", "completed"]],
        "order_items": [[1, 1, 2, 40], [1, 3, 1, 15], [2, 2, 1, 300], [3, 2, 1, 280], [4, 4, 1, 30], [5, 3, 3, 15], [6, 1, 1, 40], [6, 3, 2, 15],
                        [6, 4, 2, 25]],
    },
    "company": {
        "departments": [[1, "Engineering", "Pune"], [2, "Sales", "London"], [3, "Legal", "London"]],
        "employees": [[1, "Mia", "CEO", None, None, 200000, "2015-01-10"], [2, "Leo", "Engineer", 1, 1, 90000, "2019-05-01"],
                      [3, "Zoe", "Engineer", 1, 2, 115000, "2020-02-01"], [4, "Raj", "Seller", 2, 1, 70000, "2021-07-15"],
                      [5, "Ida", "Seller", 2, 4, 60000, "2022-03-01"], [6, "Tom", "Engineer", 1, 2, 90000, "2023-09-09"]],
        "projects": [[1, "Atlas", 1000], [2, "Beacon", 2000], [3, "Comet", 500]],
        "project_members": [[1, 1, 5], [1, 2, 40], [1, 3, 10], [1, 4, 20], [2, 2, 15], [2, 3, 30], [2, 5, 5], [3, 2, 10], [3, 6, 60]],
    },
    "app": {
        "users": [[1, "ana1", "IN", "free", "2025-01-01"], [2, "bo22", "IN", "pro", "2025-01-03"], [3, "cy33", "US", "free", "2025-01-10"],
                  [4, "di44", "IN", "free", "2025-02-01"]],
        "logins": [[1, "2025-01-01"], [1, "2025-01-02"], [1, "2025-01-05"], [1, "2025-03-04"], [2, "2025-01-03"], [2, "2025-02-10"],
                   [3, "2025-01-10"], [3, "2025-01-17"], [4, "2025-02-01"], [4, "2025-03-02"]],
        "events": [[1, 1, "view", "2025-01-02 10:00:00"], [2, 1, "purchase", "2025-01-20 09:00:00"], [3, 2, "view", "2025-01-04 08:00:00"],
                   [4, 2, "purchase", "2025-01-05 12:00:00"], [5, 3, "view", "2025-01-12 19:30:00"], [6, 2, "purchase", "2025-02-06 10:10:00"],
                   [7, 4, "purchase", "2025-02-15 23:00:00"]],
        "posts": [[1, 1, "2025-03-01 08:00:00"], [2, 1, "2025-03-02 09:00:00"], [3, 2, "2025-03-02 10:00:00"], [4, 1, "2025-03-05 11:00:00"]],
        "likes": [[1, 3], [2, 1], [3, 1], [3, 3], [4, 1], [4, 2]],
    },
    "rides": {
        "drivers": [[1, "Ada", "Lima", 4.9], [2, "Bob", "Lima", None], [3, "Cem", "Oslo", 4.1]],
        "riders": [[1, "Eva", "Lima"], [2, "Finn", "Oslo"], [3, "Gia", "Lima"]],
        "trips": [[1, 1, 1, "Lima", "2025-05-01 08:00:00", "completed", 10, 160], [2, 2, 3, "Oslo", "2025-05-01 09:00:00", "completed", 4, 90],
                  [3, 1, 2, "Lima", "2025-05-02 08:10:00", "cancelled_by_driver", None, None], [4, 3, 2, "Lima", "2025-05-02 18:00:00", "completed", 5, 100],
                  [5, 1, 1, "Lima", "2025-05-03 08:05:00", "completed", 2, 65], [6, 2, None, "Oslo", "2025-05-03 23:00:00", "no_driver", None, None],
                  [7, 1, 2, "Lima", "2025-05-04 08:00:00", "completed", 3, 75], [8, 3, 1, "Lima", "2025-05-05 18:30:00", "cancelled_by_rider", None, None]],
    },
    "finance": {
        "accounts": [[1, "Noa", "checking", "2024-01-01"], [2, "Per", "savings", "2024-03-01"], [3, "Sol", "checking", "2024-09-01"]],
        "transactions": [[1, 1, "2025-01-02", "salary", 2000], [2, 1, "2025-01-05", "groceries", -50], [3, 2, "2025-01-09", "refund", 30],
                         [4, 1, "2025-01-20", "groceries", -70], [5, 1, "2025-02-03", "travel", -400], [6, 2, "2025-03-01", "rent", -600],
                         [7, 1, "2025-03-04", "groceries", -60]],
        "stock_prices": [["ACME", "2025-03-03", 100], ["ACME", "2025-03-04", 90], ["ACME", "2025-03-05", 104], ["ACME", "2025-03-06", 110],
                         ["GLOBX", "2025-03-03", 50], ["GLOBX", "2025-03-04", 45], ["GLOBX", "2025-03-05", 45]],
    },
}
SQL_INTERVIEW_PROBLEMS: list[dict[str, Any]] = []
_LEVELS = {1: ["L3"], 2: ["L3", "L4"], 3: ["L3", "L4", "L5"], 4: ["L4", "L5"]}
_MINUTES = {1: 10, 2: 15, 3: 20, 4: 30}


def _schema(dataset: str, names: list[str]) -> str:
    """The CREATE TABLE lines of the tables in use, without links to tables that are left out."""
    found = [part for part in re.findall(r"CREATE TABLE.*?\);\n", DATASETS[dataset].schema, re.S) if re.match(r"CREATE TABLE (\w+)", part)[1] in names]
    return re.sub(r" REFERENCES (\w+)\(\w+\)", lambda m: m[0] if m[1] in names else "", "".join(found))


def _show(rows: Rows) -> str:
    def cell(v: Any) -> str:
        return "NULL" if v is None else f"'{v}'" if isinstance(v, str) else str(v)

    return "; ".join(f"{name}: " + ", ".join(f"({', '.join(map(cell, row))})" for row in data) for name, data in rows.items())


def _add(id: str, title: str, difficulty: int, source: str, *, gist: str, text: str, columns: str, order: str, sql: str, approach: str,
         facts: list[tuple[str, str, list[str]]], hints: tuple[str, str], trap: tuple[str, str], scale: str, simple: str,
         follow: list[tuple[str, str]], edge: list[Rows], wrong: list[tuple[str, str]], topics: tuple[str, ...] = ()) -> None:
    """`source` = "dataset: table table". `order` = "" when the rows may come in any order."""
    dataset, names = source.split(": ")
    use = names.split()
    schema = _schema(dataset, use)
    shown = {name: SMALL[dataset][name] for name in use}
    generated = [{name: [list(row) for row in tables(dataset, seed)[name]] for name in use} for seed in (0, 1, 2)]
    out = _core["_sql_rows"](_core["_sql_db"](schema, shown), sql)
    points = [{"point": f"Finds the key idea. {approach}", "probe": "Which steps does your query need, and in which order?"},
              {"point": trap[0], "probe": trap[1]},
              {"point": f"Knows what happens with a very large table. {scale}", "probe": "What would make this query slow on a hundred million rows?"},
              {"point": f"Compares it with another way. {simple}", "probe": "Is there another way to write this, and which one do you prefer?"}]
    SQL_INTERVIEW_PROBLEMS.append(sql_problem(
        id=id, title=title, difficulty=difficulty, topics=["sql", *topics], levels=_LEVELS[difficulty], roles=SQL_ROLES,
        expected_minutes=_MINUTES[difficulty], schema=schema, reference_sql=sql, ordered=bool(order), approach=approach,
        statement=f"{text} Return the columns {columns}. {order or 'The rows can be in any order.'}",
        constraints=["Write one query that starts with SELECT or WITH", "It runs on SQLite", "The hidden tests use other rows in the same tables"],
        examples=[{"input": _show(shown), "output": ", ".join(str(tuple(row)) for row in out) or "no rows"}],
        clarifications=[*({"q": q, "a": a, "keywords": keys} for q, a, keys in facts),
                        {"q": "Does the order of the rows matter?", "a": order or "No, any order is fine.", "keywords": ["order", "sort", "sorted"]},
                        {"q": "Which columns should I return?", "a": f"The columns {columns}.", "keywords": ["columns", "return", "output"]}],
        hint_ladder=[*hints, approach, f"The full query: {sql}"],
        follow_ups=[{"id": f"fu{i}", "spoken": q, "escalation": i, "expectedAnswer": a} for i, (q, a) in enumerate(follow, 1)],
        rubric_anchors={"coding": {"3": "The query is right for the normal rows.", "5": f"It is right for the special rows too: {trap[0]}"}},
        pitfalls=[why.rstrip(".") for why, _ in wrong],
        tests=[{"args": [shown], "visible": True}, {"args": [edge[0]], "visible": True, "category": "edge"},
               *({"args": [rows], "category": "edge"} for rows in edge[1:]), *({"args": [rows]} for rows in generated)],
        extra={"gist": gist, "points": points[:max(2, difficulty)], "bruteForce": {"approach": simple},
               "wrongSolutions": [{"why": why, "sql": query} for why, query in wrong]},
    ))


# ── easy ─────────────────────────────────────────────────────────────────────
_add("sql_completed_orders_per_customer", "Completed orders per customer, zero included", 2, "shop: customers orders", topics=("aggregation",),
     gist="you get customers and orders and need the number of completed orders of every customer, also when it is zero",
     text="Count the completed orders of every customer. A customer without any completed order must appear with 0.",
     columns="name and completed_orders", order="Sort by completed_orders from high to low, then by name from A to Z.",
     sql="SELECT c.name, COUNT(o.id) AS completed_orders FROM customers c LEFT JOIN orders o ON o.customer_id = c.id AND o.status = 'completed' "
         "GROUP BY c.id, c.name ORDER BY completed_orders DESC, c.name",
     approach="Start from the customers, attach only completed orders with a left join, and count the order ids.",
     facts=[("Do customers without orders appear?", "Yes, with 0.", ["without", "zero", "no orders"]),
            ("Do cancelled or returned orders count?", "No, only the status completed.", ["cancelled", "returned", "status"])],
     hints=("Which table must every row of the result come from?", "What happens to a customer without orders in a normal join?"),
     trap=("Keeps the status condition in the join and counts order ids, so customers with zero stay.", "What happens to a customer who has only cancelled orders?"),
     scale="An index on the customer and status of the orders lets the database count without reading whole rows.",
     simple="A small query in the SELECT list that counts the orders of each customer gives the same result.",
     follow=[("How would you also show the date of the last completed order?", "Add MAX of the order date. It is NULL for customers without a completed order."),
             ("How would you show only customers with none?", "Add HAVING with a count of zero, or use NOT EXISTS.")],
     edge=[{"customers": [[1, "Ivo", "i@x.io", None, "2025-01-01"], [2, "Aya", "a@x.io", None, "2025-01-01"]], "orders": []},
           {"customers": [[1, "Ivo", "i@x.io", None, "2025-01-01"]], "orders": [[1, 1, "2025-01-02", "cancelled"], [2, 1, "2025-01-03", "returned"]]}],
     wrong=[("Filters in WHERE, so customers with zero disappear.", "SELECT c.name, COUNT(o.id) n FROM customers c LEFT JOIN orders o ON o.customer_id = c.id WHERE o.status = 'completed' GROUP BY c.id ORDER BY n DESC, c.name"),
            ("Counts rows, so a customer without orders gets 1.", "SELECT c.name, COUNT(*) n FROM customers c LEFT JOIN orders o ON o.customer_id = c.id AND o.status = 'completed' GROUP BY c.id ORDER BY n DESC, c.name")])

_add("sql_average_salary_by_title", "Average salary of shared job titles", 1, "company: employees", topics=("aggregation",),
     gist="you get a table of employees and need the average salary for each job title that at least two people share",
     text="Find the average salary for each job title. Show only titles that at least two employees have. Round the average to 2 decimals.",
     columns="title, people and average_salary", order="Sort by title from A to Z.",
     sql="SELECT title, COUNT(*) AS people, ROUND(AVG(salary), 2) AS average_salary FROM employees GROUP BY title HAVING COUNT(*) >= 2 ORDER BY title",
     approach="Group the employees by title, keep groups with at least two rows, and take the average.",
     facts=[("Do titles with one person appear?", "No, at least two people must have the title.", ["one person", "single", "minimum"]),
            ("Should the average be rounded?", "Yes, to 2 decimals.", ["round", "rounded", "decimals"])],
     hints=("What should one row of the result stand for?", "Can you filter on a count before you group?"),
     trap=("Filters the groups after grouping, with HAVING.", "Why can the count not be tested in WHERE?"),
     scale="It is one pass over the table with one group per title.",
     simple="Group in a sub query and filter outside with WHERE.",
     follow=[("How would you also show the highest salary per title?", "Add MAX of the salary to the same groups."),
             ("How would you compare each person with the average of the title?", "Use AVG as a window function with PARTITION BY title.")],
     edge=[{"employees": [[1, "A", "CEO", None, None, 100, "2020-01-01"]]},
           {"employees": [[1, "A", "Analyst", 1, None, 100, "2020-01-01"], [2, "B", "Analyst", 2, None, 101, "2020-01-01"], [3, "C", "Buyer", 2, None, 7, "2020-01-01"]]}],
     wrong=[("Shows titles that only one person has.", "SELECT title, COUNT(*), ROUND(AVG(salary), 2) FROM employees GROUP BY title ORDER BY title"),
            ("Asks for more than two people.", "SELECT title, COUNT(*), ROUND(AVG(salary), 2) FROM employees GROUP BY title HAVING COUNT(*) > 2 ORDER BY title")])

_add("sql_drivers_to_review", "Drivers with a low or missing rating", 1, "rides: drivers",
     gist="you get a table of drivers and need the ones whose rating is low or missing",
     text="Find the drivers whose rating is below 4.5 or who have no rating yet. A missing rating is NULL.",
     columns="name, city and rating", order="Sort by name from A to Z.",
     sql="SELECT name, city, rating FROM drivers WHERE rating < 4.5 OR rating IS NULL ORDER BY name",
     approach="Keep a row when the rating is below the limit, or when it is missing, which needs its own test.",
     facts=[("How is a missing rating stored?", "As NULL.", ["missing", "null", "stored"]),
            ("Is a rating of exactly 4.5 low?", "No, only values below 4.5.", ["exactly", "4.5", "equal"])],
     hints=("What does a comparison with NULL give?", "How do you test for a missing value?"),
     trap=("Tests for NULL with IS NULL, because a comparison never finds it.", "What does the condition rating below 4.5 say about a missing rating?"),
     scale="An index on the rating helps when only a few drivers match.",
     simple="COALESCE can turn a missing rating into 0, but then an index on the rating is not used.",
     follow=[("How would you put drivers without a rating last?", "Sort first by whether the rating is NULL, and then by name."),
             ("How would you count both kinds per city?", "Group by city and use one conditional sum for each kind.")],
     edge=[{"drivers": [[1, "Zed", "Lima", None], [2, "Kay", "Lima", 4.5], [3, "Bea", "Oslo", 4.4]]}, {"drivers": [[1, "Zed", "Lima", 5.0]]}],
     wrong=[("Forgets missing ratings.", "SELECT name, city, rating FROM drivers WHERE rating < 4.5 ORDER BY name"),
            ("Compares with NULL by an equals sign.", "SELECT name, city, rating FROM drivers WHERE rating < 4.5 OR rating = NULL ORDER BY name")])

_add("sql_money_in_and_out", "Money in and money out per account", 2, "finance: accounts transactions", topics=("aggregation",),
     gist="you get bank accounts and their transactions and need the money that came in and went out for every account",
     text="For every account, add up the money that came in and the money that went out. A positive amount came in and a negative amount went out. "
          "Show money that went out as a positive number. An account without transactions shows 0 for both.",
     columns="owner, money_in and money_out", order="Sort by owner from A to Z.",
     sql="SELECT a.owner, COALESCE(SUM(CASE WHEN t.amount > 0 THEN t.amount END), 0) AS money_in, COALESCE(SUM(CASE WHEN t.amount < 0 THEN -t.amount END), 0) AS money_out "
         "FROM accounts a LEFT JOIN transactions t ON t.account_id = a.id GROUP BY a.id, a.owner ORDER BY a.owner",
     approach="Attach the transactions to the accounts with a left join, and add up positive and negative amounts in two conditional sums.",
     facts=[("What about accounts without transactions?", "They appear with 0 and 0.", ["without transactions", "empty", "zero"]),
            ("Is money out a negative number?", "In the table yes. In the result show it as a positive number.", ["negative", "sign", "positive"])],
     hints=("How can one query add up two different groups of rows?", "What does SUM give when there is no row to add?"),
     trap=("Turns a missing sum into 0, because SUM without rows gives NULL.", "What does your query show for an account that never had a transaction?"),
     scale="An index on the account of the transactions helps. For old months a table with monthly sums saves work.",
     simple="Two sub queries, one for each direction, also work but read the transactions twice.",
     follow=[("How would you do this per month?", "Add the month of the transaction to the select list and the grouping."),
             ("How would you list only accounts that spend more than they receive?", "Add HAVING that compares the total amount with zero.")],
     edge=[{"accounts": [[1, "Uma", "savings", "2025-01-01"]], "transactions": []},
           {"accounts": [[1, "Uma", "savings", "2025-01-01"], [2, "Bo", "savings", "2025-01-01"]], "transactions": [[1, 1, "2025-01-03", "rent", -5], [2, 2, "2025-01-03", "refund", 5]]}],
     wrong=[("Loses accounts without transactions.", "SELECT a.owner, SUM(MAX(t.amount, 0)), SUM(MAX(-t.amount, 0)) FROM accounts a JOIN transactions t ON t.account_id = a.id GROUP BY a.id ORDER BY a.owner"),
            ("Shows NULL in place of 0.", "SELECT a.owner, SUM(CASE WHEN t.amount > 0 THEN t.amount END), SUM(CASE WHEN t.amount < 0 THEN -t.amount END) FROM accounts a LEFT JOIN transactions t ON t.account_id = a.id GROUP BY a.id ORDER BY a.owner")])

_add("sql_biggest_countries", "Countries with several users", 1, "app: users", topics=("aggregation",),
     gist="you get a table of users and need the countries that have at least three of them, with the largest first",
     text="Count the users of each country. Show only countries with at least 3 users.",
     columns="country and users", order="Sort by users from high to low, then by country from A to Z.",
     sql="SELECT country, COUNT(*) AS users FROM users GROUP BY country HAVING COUNT(*) >= 3 ORDER BY users DESC, country",
     approach="Group by country, keep groups with at least three rows, and sort by the count and then the name.",
     facts=[("Is a country with exactly 3 users shown?", "Yes.", ["exactly", "three", "at least"]),
            ("What if two countries have the same number?", "The one that comes first in the alphabet is first.", ["tie", "same number", "equal"])],
     hints=("What should one row of the result stand for?", "Where do you put a condition on a count?"),
     trap=("Says how ties are sorted, so the result is always the same.", "What happens when two countries have the same number of users?"),
     scale="It is one pass over the table. An index on the country alone is enough to count.",
     simple="Count in a sub query and filter outside.",
     follow=[("How would you show the share of all users too?", "Divide by the total count, for example with a window sum over all groups."),
             ("How would you put all small countries into one row called other?", "Group by a CASE expression on top of the counts.")],
     edge=[{"users": [[i, f"u{i}", c, "free", "2025-01-01"] for i, c in enumerate(["US", "BR", "US", "BR", "US", "BR", "IN", "IN"], 1)]}, {"users": []}],
     wrong=[("Leaves out countries with exactly three users.", "SELECT country, COUNT(*) n FROM users GROUP BY country HAVING n > 3 ORDER BY n DESC, country"),
            ("Sorts ties the wrong way round.", "SELECT country, COUNT(*) n FROM users GROUP BY country HAVING n >= 3 ORDER BY n DESC, country DESC")])

_add("sql_sold_below_price", "Items sold below today's price", 2, "shop: products order_items",
     gist="you get products and sold items and need every sale where the item was cheaper than its price today",
     text="Each row of order_items holds the price that was paid for one piece. Find the items that were sold for less than the price of the product today, and show the difference for one piece.",
     columns="order_id, name and difference", order="Sort by difference from high to low, then by order_id, then by name.",
     sql="SELECT i.order_id, p.name, p.price - i.unit_price AS difference FROM order_items i JOIN products p ON p.id = i.product_id "
         "WHERE i.unit_price < p.price ORDER BY difference DESC, i.order_id, p.name",
     approach="Join each sold item with its product, compare the two prices, and keep the rows with a lower paid price.",
     facts=[("Is the difference for one piece or for the whole row?", "For one piece. Ignore the quantity.", ["one piece", "quantity", "whole row"]),
            ("What if the paid price was higher?", "Leave the row out.", ["higher", "more expensive"])],
     hints=("In which table is each of the two prices?", "Which columns connect the two tables?"),
     trap=("Leaves out rows with the same price or a higher one.", "What happens to items that were sold for exactly the price of today?"),
     scale="The product table is small, so the database can keep it in memory and read the items once.",
     simple="A sub query can look up the price for each item, but a join is easier to read.",
     follow=[("How would you find the total money lost through lower prices?", "Multiply the difference by the quantity and add everything up."),
             ("The price of a product changes often. How would you store it?", "Keep a price table with a start date, and join on the price that was valid on the order date.")],
     edge=[{"products": [[1, "Mug", "Home", 10], [2, "Cup", "Home", 8]], "order_items": [[1, 1, 5, 10], [1, 2, 3, 9], [2, 1, 1, 7], [2, 2, 2, 5]]},
           {"products": [[1, "Mug", "Home", 10]], "order_items": []}],
     wrong=[("Multiplies by the quantity.", "SELECT i.order_id, p.name, (p.price - i.unit_price) * i.quantity d FROM order_items i JOIN products p ON p.id = i.product_id WHERE i.unit_price < p.price ORDER BY d DESC, i.order_id, p.name"),
            ("Also shows items with another price in the other direction.", "SELECT i.order_id, p.name, p.price - i.unit_price d FROM order_items i JOIN products p ON p.id = i.product_id WHERE i.unit_price <> p.price ORDER BY d DESC, i.order_id, p.name")])

_add("sql_fare_per_kilometre", "Fare per kilometre by city", 2, "rides: trips", topics=("aggregation",),
     gist="you get taxi trips and need the average fare for one kilometre in each city",
     text="For each city, divide the total fare of all completed trips by their total distance. Round to 2 decimals. Cities without a completed trip do not appear.",
     columns="city and fare_per_km", order="Sort by city from A to Z.",
     sql="SELECT city, ROUND(1.0 * SUM(fare) / SUM(distance_km), 2) AS fare_per_km FROM trips WHERE status = 'completed' GROUP BY city ORDER BY city",
     approach="Keep the completed trips, group by city, and divide the sum of the fares by the sum of the distances as decimal numbers.",
     facts=[("Is it the average of each trip's rate?", "No. Divide the total fare by the total distance.", ["average of", "per trip", "rate"]),
            ("Which trips count?", "Only completed ones. The others have no fare.", ["completed", "status", "cancelled"])],
     hints=("Which two totals do you need for each city?", "What does the database do when it divides two whole numbers?"),
     trap=("Avoids the division of whole numbers, which cuts off the decimals.", "What is seven divided by two in this database?"),
     scale="It is one pass. An index on status and city that also holds fare and distance avoids reading whole rows.",
     simple="The average of all single rates is a different number, because short trips would count as much as long ones.",
     follow=[("When would the average rate per trip be the better number?", "When you want to know what a typical trip looks like, and not where the money comes from."),
             ("How would you compare weekdays with weekends?", "Add the kind of day to the grouping, taken from the request time.")],
     edge=[{"trips": [[1, 1, 1, "Rome", "2025-05-01 08:00:00", "completed", 1, 10], [2, 1, 1, "Rome", "2025-05-01 09:00:00", "completed", 9, 45],
                      [3, 1, None, "Bern", "2025-05-01 09:00:00", "no_driver", None, None]]}, {"trips": []}],
     wrong=[("Divides whole numbers and loses the decimals.", "SELECT city, ROUND(SUM(fare) / SUM(distance_km), 2) FROM trips WHERE status = 'completed' GROUP BY city ORDER BY city"),
            ("Takes the average of the single rates.", "SELECT city, ROUND(AVG(1.0 * fare / distance_km), 2) FROM trips WHERE status = 'completed' GROUP BY city ORDER BY city")])

_add("sql_on_several_projects", "People on more than one project", 2, "company: employees project_members", topics=("aggregation",),
     gist="you get employees and their projects and need the people who work on more than one project",
     text="Find the employees who are members of at least two projects. Show the number of their projects and their total hours.",
     columns="name, projects and total_hours", order="Sort by total_hours from high to low, then by name from A to Z.",
     sql="SELECT e.name, COUNT(*) AS projects, SUM(m.hours) AS total_hours FROM project_members m JOIN employees e ON e.id = m.employee_id "
         "GROUP BY e.id, e.name HAVING COUNT(*) >= 2 ORDER BY total_hours DESC, e.name",
     approach="Join members with employees, group by employee, and keep groups with at least two projects.",
     facts=[("Can a person be on the same project twice?", "No, each pair of project and person appears once.", ["twice", "duplicate", "same project"]),
            ("Can two employees have the same name?", "It is possible, so group by the id.", ["same name", "names"])],
     hints=("What should one row of the result stand for?", "What tells you the number of projects of one person?"),
     trap=("Groups by the id and not only by the name, because two people can share a name.", "What happens if two employees have the same name?"),
     scale="Group the member table by employee id first, and join the names at the end for the few people who are left.",
     simple="First find the ids with at least two projects in a sub query, and then join the names.",
     follow=[("How would you also list people without any project?", "Start from the employees with a left join and count the project ids."),
             ("How would you show the names of the projects in one column?", "Join the projects and use group_concat.")],
     edge=[{"employees": [[1, "Sam", "Dev", 1, None, 10, "2020-01-01"], [2, "Sam", "Dev", 1, None, 10, "2020-01-01"], [3, "Kim", "Dev", 1, None, 10, "2020-01-01"], [4, "Al", "Dev", 1, None, 10, "2020-01-01"]],
            "project_members": [[1, 1, 5], [1, 2, 5], [1, 3, 9], [2, 3, 1], [1, 4, 4], [2, 4, 6]]},
           {"employees": [[1, "Sam", "Dev", 1, None, 10, "2020-01-01"]], "project_members": [[1, 1, 5]]}],
     wrong=[("Groups by the name, so two people become one.", "SELECT e.name, COUNT(*) n, SUM(m.hours) h FROM project_members m JOIN employees e ON e.id = m.employee_id GROUP BY e.name HAVING n >= 2 ORDER BY h DESC, e.name"),
            ("Shows everyone who has a project.", "SELECT e.name, COUNT(*) n, SUM(m.hours) h FROM project_members m JOIN employees e ON e.id = m.employee_id GROUP BY e.id ORDER BY h DESC, e.name")])

_add("sql_posts_without_likes", "Posts that nobody liked", 1, "app: users posts likes",
     gist="you get posts and likes and need the posts that nobody liked, with the name of the author",
     text="Find the posts that have no like at all, and show who wrote them.",
     columns="post_id and username", order="Sort by post_id.",
     sql="SELECT p.id AS post_id, u.username FROM posts p JOIN users u ON u.id = p.user_id WHERE NOT EXISTS (SELECT 1 FROM likes l WHERE l.post_id = p.id) ORDER BY p.id",
     approach="Take all posts with their author, and keep a post only if no like for it exists.",
     facts=[("Does a like from the author count?", "Yes, every like counts.", ["author", "own", "self"]),
            ("Can one user like a post twice?", "No, only once.", ["twice", "duplicate"])],
     hints=("How do you ask for something that does not exist?", "What does a left join show for a post without likes?"),
     trap=("Looks for missing rows, because a post without likes has no row in the likes table.", "Which rows does the likes table have for such a post?"),
     scale="It needs an index on the post of the likes, so each test is one quick look.",
     simple="A left join with a test for NULL gives the same rows.",
     follow=[("Why can NOT IN be a risk?", "If the list contains NULL, NOT IN gives no rows at all."),
             ("How would you find authors where no post has a like?", "Group by author and keep the ones with a total of zero likes.")],
     edge=[{"users": [[1, "a", "IN", "free", "2025-01-01"], [2, "b", "IN", "free", "2025-01-01"]],
            "posts": [[7, 2, "2025-03-01 08:00:00"], [9, 1, "2025-03-01 08:00:00"], [1, 1, "2025-03-01 08:00:00"]], "likes": [[2, 1]]},
           {"users": [[1, "a", "IN", "free", "2025-01-01"]], "posts": [], "likes": []}],
     wrong=[("Shows the posts that have a like.", "SELECT DISTINCT p.id, u.username FROM posts p JOIN users u ON u.id = p.user_id JOIN likes l ON l.post_id = p.id ORDER BY p.id"),
            ("Looks for authors who never liked anything.", "SELECT p.id, u.username FROM posts p JOIN users u ON u.id = p.user_id WHERE u.id NOT IN (SELECT user_id FROM likes) ORDER BY p.id")])

# ── medium ───────────────────────────────────────────────────────────────────
_add("sql_favourite_category", "Favourite category of each customer", 3, "shop: customers products orders order_items", topics=("aggregation",),
     gist="you get orders of an online shop and need the category from which each customer bought the most pieces",
     text="For each customer, find the category with the most pieces bought in completed orders. If two categories have the same number of pieces, take the one that comes first in the alphabet. "
          "Customers without a completed order do not appear.",
     columns="name, category and pieces", order="Sort by name from A to Z.",
     sql="WITH bought AS (SELECT o.customer_id, p.category, SUM(i.quantity) AS pieces FROM orders o JOIN order_items i ON i.order_id = o.id JOIN products p ON p.id = i.product_id "
         "WHERE o.status = 'completed' GROUP BY o.customer_id, p.category), "
         "ranked AS (SELECT *, ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY pieces DESC, category) AS place FROM bought) "
         "SELECT c.name, r.category, r.pieces FROM ranked r JOIN customers c ON c.id = r.customer_id WHERE r.place = 1 ORDER BY c.name",
     approach="First add up the pieces per customer and category. Then number the categories of each customer from the most pieces down, and keep number one.",
     facts=[("Do I count orders or pieces?", "Pieces, so use the quantity.", ["pieces", "quantity", "count orders"]),
            ("What if two categories are equal?", "Take the one that comes first in the alphabet.", ["tie", "equal", "same"]),
            ("Which orders count?", "Only completed ones.", ["completed", "status", "cancelled"])],
     hints=("Which numbers do you need before you can choose a favourite?", "How can you number the rows inside each customer?"),
     trap=("Breaks ties in the numbering, so every customer has exactly one row.", "What does your query show if two categories have the same number of pieces?"),
     scale="Most of the work is the join of orders and items. Keep a table with sums per customer and category if this runs often.",
     simple="Compare each sum with the highest sum of the customer in a second query, but then ties need extra care.",
     follow=[("How would you show the top two categories?", "Keep the first two places."),
             ("What changes if ties should all be shown?", "Use RANK and do not sort by the category inside it.")],
     edge=[{"customers": [[1, "Ola", "o@x.io", None, "2025-01-01"], [2, "Jon", "j@x.io", None, "2025-01-01"]], "products": [[1, "Pen", "Office", 1], [2, "Ball", "Games", 5], [3, "Ink", "Office", 2]],
            "orders": [[1, 1, "2025-01-02", "completed"], [2, 2, "2025-01-02", "cancelled"], [3, 1, "2025-01-03", "completed"]], "order_items": [[1, 1, 1, 1], [1, 2, 2, 5], [3, 3, 1, 2], [2, 1, 9, 1]]},
           {"customers": [[1, "Ola", "o@x.io", None, "2025-01-01"]], "products": [[1, "Pen", "Office", 1], [2, "Ball", "Games", 5], [3, "Dice", "Games", 5]],
            "orders": [[1, 1, "2025-01-02", "completed"]], "order_items": [[1, 1, 5, 1], [1, 2, 1, 5], [1, 3, 1, 5]]}],
     wrong=[("Counts rows and not pieces.", "WITH b AS (SELECT o.customer_id k, p.category, COUNT(*) n FROM orders o JOIN order_items i ON i.order_id = o.id JOIN products p ON p.id = i.product_id WHERE o.status = 'completed' GROUP BY 1, 2), r AS (SELECT *, ROW_NUMBER() OVER (PARTITION BY k ORDER BY n DESC, category) z FROM b) SELECT c.name, r.category, r.n FROM r JOIN customers c ON c.id = r.k WHERE z = 1 ORDER BY c.name"),
            ("Shows all categories that share the first place.", "WITH b AS (SELECT o.customer_id k, p.category, SUM(i.quantity) n FROM orders o JOIN order_items i ON i.order_id = o.id JOIN products p ON p.id = i.product_id WHERE o.status = 'completed' GROUP BY 1, 2), r AS (SELECT *, RANK() OVER (PARTITION BY k ORDER BY n DESC) z FROM b) SELECT c.name, r.category, r.n FROM r JOIN customers c ON c.id = r.k WHERE z = 1 ORDER BY c.name, r.category"),
            ("Counts cancelled orders too.", "WITH b AS (SELECT o.customer_id k, p.category, SUM(i.quantity) n FROM orders o JOIN order_items i ON i.order_id = o.id JOIN products p ON p.id = i.product_id GROUP BY 1, 2), r AS (SELECT *, ROW_NUMBER() OVER (PARTITION BY k ORDER BY n DESC, category) z FROM b) SELECT c.name, r.category, r.n FROM r JOIN customers c ON c.id = r.k WHERE z = 1 ORDER BY c.name")])

_add("sql_second_order_within_30_days", "Customers who come back within 30 days", 3, "shop: orders",
     gist="you get a table of orders and need the share of customers who order again within thirty days of their first order",
     text="Look at all customers who have at least one order. Find the percentage of them whose second order came at most 30 days after their first order. Orders of every status count. "
          "A second order on the same day counts too. Round to 1 decimal. If there are no orders, the result is NULL.",
     columns="percentage, in a single row", order="There is only one row.",
     sql="WITH numbered AS (SELECT customer_id, order_date, ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY order_date, id) AS place FROM orders), "
         "pairs AS (SELECT customer_id, MAX(CASE WHEN place = 1 THEN order_date END) AS first_day, MAX(CASE WHEN place = 2 THEN order_date END) AS second_day FROM numbered GROUP BY customer_id) "
         "SELECT ROUND(100.0 * SUM(CASE WHEN julianday(second_day) - julianday(first_day) <= 30 THEN 1 ELSE 0 END) / COUNT(*), 1) AS percentage FROM pairs",
     approach="Number the orders of each customer by date. Put the first and the second date in one row per customer, and count the customers with a gap of at most 30 days.",
     facts=[("Do customers with one order count?", "Yes, they are part of the total, but they did not come back.", ["one order", "single", "total"]),
            ("Does a second order on the same day count?", "Yes.", ["same day", "same date"]),
            ("Is exactly 30 days still inside?", "Yes, at most 30 days.", ["exactly", "30", "thirty"])],
     hints=("How do you find the second order of each customer?", "What is the total that you divide by?"),
     trap=("Divides by all customers with an order, not only by those with a second one.", "Which customers are in the number you divide by?"),
     scale="An index on customer and order date gives the orders already in the right order.",
     simple="Join each first order with any later order inside 30 days, and count different customers.",
     follow=[("How would you show this per month of the first order?", "Group the pairs by the month of the first date."),
             ("The newest customers had no 30 days yet. What would you do?", "Leave out customers whose first order is less than 30 days old, or the number looks too low.")],
     edge=[{"orders": [[1, 1, "2025-01-01", "completed"], [2, 1, "2025-01-31", "completed"], [3, 2, "2025-01-01", "completed"], [4, 2, "2025-02-01", "completed"], [5, 3, "2025-01-01", "cancelled"]]},
           {"orders": [[1, 1, "2025-01-01", "completed"], [2, 1, "2025-01-01", "returned"], [3, 2, "2025-01-01", "completed"], [4, 2, "2025-03-05", "completed"], [5, 2, "2025-03-06", "completed"]]}, {"orders": []}],
     wrong=[("Divides only by customers with a second order.", "WITH n AS (SELECT customer_id, order_date, LEAD(order_date) OVER w d2, ROW_NUMBER() OVER w z FROM orders WINDOW w AS (PARTITION BY customer_id ORDER BY order_date, id)) SELECT ROUND(100.0 * SUM(julianday(d2) - julianday(order_date) <= 30) / COUNT(d2), 1) FROM n WHERE z = 1"),
            ("Accepts any two orders within 30 days, not only the first two.", "WITH n AS (SELECT customer_id, order_date, LEAD(order_date) OVER (PARTITION BY customer_id ORDER BY order_date, id) d2 FROM orders) SELECT ROUND(100.0 * COUNT(DISTINCT CASE WHEN julianday(d2) - julianday(order_date) <= 30 THEN customer_id END) / COUNT(DISTINCT customer_id), 1) FROM n"),
            ("Leaves out a gap of exactly 30 days.", "WITH n AS (SELECT customer_id, order_date, LEAD(order_date) OVER w d2, ROW_NUMBER() OVER w z FROM orders WINDOW w AS (PARTITION BY customer_id ORDER BY order_date, id)) SELECT ROUND(100.0 * COUNT(CASE WHEN julianday(d2) - julianday(order_date) < 30 THEN 1 END) / COUNT(*), 1) FROM n WHERE z = 1")])

_add("sql_drivers_who_cancel_often", "Drivers who cancel too often", 3, "rides: drivers trips", topics=("aggregation",),
     gist="you get taxi trips and need the drivers who cancel a large part of the trips they get",
     text="Look at all trips that were given to a driver. Find the drivers with at least 3 such trips who cancelled 20 percent of them or more themselves. "
          "The status of such a trip is cancelled_by_driver. Show the share as a percentage with 1 decimal.",
     columns="name, trips and cancelled_percent", order="Sort by cancelled_percent from high to low, then by name from A to Z.",
     sql="SELECT d.name, COUNT(*) AS trips, ROUND(100.0 * SUM(t.status = 'cancelled_by_driver') / COUNT(*), 1) AS cancelled_percent FROM trips t JOIN drivers d ON d.id = t.driver_id "
         "GROUP BY d.id, d.name HAVING COUNT(*) >= 3 AND 1.0 * SUM(t.status = 'cancelled_by_driver') / COUNT(*) >= 0.2 ORDER BY cancelled_percent DESC, d.name",
     approach="Group all trips by driver, count the trips and the ones the driver cancelled, and test both conditions on the groups.",
     facts=[("Do trips that the rider cancelled count?", "They count as trips, but not as cancelled by the driver.", ["rider", "passenger"]),
            ("What about trips without a driver?", "Leave them out.", ["without a driver", "no driver", "null"]),
            ("Is exactly 20 percent included?", "Yes.", ["exactly", "20", "twenty"])],
     hints=("How can one group give you two different counts?", "Can you filter for cancelled trips before you group?"),
     trap=("Does not filter the cancelled trips first, because then the total is lost.", "What happens to the share if you keep only cancelled trips in WHERE?"),
     scale="An index on driver and status is enough to answer it without reading whole rows.",
     simple="Two sub queries, one for all trips and one for cancelled ones, joined by driver.",
     follow=[("Why is the minimum number of trips useful?", "With one or two trips a share says very little."),
             ("How would you find drivers who got worse?", "Work out the share per month and compare it with the month before, with LAG.")],
     edge=[{"drivers": [[1, "Ray", "Lima", 4.0], [2, "Pia", "Lima", 4.0], [3, "Lu", "Lima", None]],
            "trips": [[i, 1, 1, "Lima", f"2025-05-0{i} 08:00:00", "cancelled_by_driver" if i == 1 else "completed", 1, 52] for i in range(1, 6)]
            + [[6, 1, 2, "Lima", "2025-05-06 08:00:00", "cancelled_by_driver", None, None], [7, 1, 2, "Lima", "2025-05-07 08:00:00", "cancelled_by_driver", None, None]]
            + [[8 + i, 1, 3, "Lima", f"2025-05-0{i + 1} 09:00:00", "cancelled_by_rider", None, None] for i in range(3)]}],
     wrong=[("Filters the cancelled trips first, so the share is always 100.", "SELECT d.name, COUNT(*) n, 100 s FROM trips t JOIN drivers d ON d.id = t.driver_id WHERE t.status = 'cancelled_by_driver' GROUP BY d.id HAVING n >= 3 ORDER BY s DESC, d.name"),
            ("Counts trips that the rider cancelled.", "SELECT d.name, COUNT(*) n, ROUND(100.0 * SUM(t.status LIKE 'cancelled%') / COUNT(*), 1) s FROM trips t JOIN drivers d ON d.id = t.driver_id GROUP BY d.id HAVING n >= 3 AND s >= 20 ORDER BY s DESC, d.name"),
            ("Forgets the minimum of three trips.", "SELECT d.name, COUNT(*) n, ROUND(100.0 * SUM(t.status = 'cancelled_by_driver') / COUNT(*), 1) s FROM trips t JOIN drivers d ON d.id = t.driver_id GROUP BY d.id HAVING s >= 20 ORDER BY s DESC, d.name")])

_add("sql_balance_after_each_month", "Balance after each month", 3, "finance: accounts transactions", topics=("aggregation",),
     gist="you get bank transactions and need the balance of each account at the end of every month",
     text="Each account starts with a balance of 0, and every transaction changes it. Show the balance of each account at the end of each month in which it has a transaction. Write the month as 2025-01.",
     columns="owner, month and balance", order="Sort by owner from A to Z, then by month.",
     sql="WITH monthly AS (SELECT account_id, substr(txn_date, 1, 7) AS month, SUM(amount) AS change FROM transactions GROUP BY account_id, month) "
         "SELECT a.owner, m.month, SUM(m.change) OVER (PARTITION BY m.account_id ORDER BY m.month) AS balance FROM monthly m JOIN accounts a ON a.id = m.account_id ORDER BY a.owner, m.month",
     approach="First add up the change per account and month. Then use a running sum over the months of each account.",
     facts=[("Does a month without transactions appear?", "No, only months with at least one.", ["without", "empty month", "missing"]),
            ("What is the balance at the start?", "0 for every account.", ["start", "opening", "first"])],
     hints=("What do you get if you only group by account and month?", "How can a later month include all the earlier ones?"),
     trap=("Starts the running sum again for each account.", "What keeps the balances of two accounts apart?"),
     scale="First make the monthly sums, so the running sum has only a few rows per account.",
     simple="For each account and month, a sub query can add up everything up to that month. It is easy to read but reads the same rows many times.",
     follow=[("How would you fill in months without transactions?", "Make a list of all months, join it with the accounts, and use 0 as the change."),
             ("How would you find accounts that were ever below zero?", "Keep a running sum per transaction and look for a value below 0. Month ends can hide it.")],
     edge=[{"accounts": [[1, "Yan", "checking", "2024-01-01"], [2, "Bo", "checking", "2024-01-01"]],
            "transactions": [[1, 1, "2024-12-30", "salary", 100], [2, 1, "2025-01-01", "rent", -150], [3, 2, "2025-01-05", "refund", 10], [4, 1, "2025-01-09", "refund", 20], [5, 2, "2025-04-01", "rent", -10]]},
           {"accounts": [[1, "Yan", "checking", "2024-01-01"]], "transactions": []}],
     wrong=[("Shows only the change of the month.", "SELECT a.owner, substr(t.txn_date, 1, 7) m, SUM(t.amount) FROM transactions t JOIN accounts a ON a.id = t.account_id GROUP BY a.id, m ORDER BY a.owner, m"),
            ("Runs one sum over all accounts.", "WITH q AS (SELECT account_id k, substr(txn_date, 1, 7) m, SUM(amount) c FROM transactions GROUP BY 1, 2) SELECT a.owner, m, SUM(c) OVER (ORDER BY m, k) FROM q JOIN accounts a ON a.id = q.k ORDER BY a.owner, m")])

_add("sql_best_day_of_each_stock", "Best day of each stock", 3, "finance: stock_prices",
     gist="you get daily prices of some stocks and need the day with the largest rise for each of them",
     text="For each stock, compare every closing price with the one of the trading day before. Find the day with the largest change. The change can be negative if the stock never rose. "
          "If two days have the same change, take the earlier one. A stock with only one price does not appear.",
     columns="ticker, trade_date and change", order="Sort by ticker from A to Z.",
     sql="WITH changes AS (SELECT ticker, trade_date, close - LAG(close) OVER (PARTITION BY ticker ORDER BY trade_date) AS change FROM stock_prices), "
         "ranked AS (SELECT *, ROW_NUMBER() OVER (PARTITION BY ticker ORDER BY change DESC, trade_date) AS place FROM changes WHERE change IS NOT NULL) "
         "SELECT ticker, trade_date, change FROM ranked WHERE place = 1 ORDER BY ticker",
     approach="Get the price of the day before with LAG inside each stock. Then number the changes from the largest down and keep the first one.",
     facts=[("What is the day before after a weekend?", "The last trading day in the table, for example Friday.", ["weekend", "monday", "gap"]),
            ("What if two days have the same change?", "Take the earlier day.", ["tie", "same change", "equal"]),
            ("Can the largest change be negative?", "Yes, if the stock never rose.", ["negative", "never rose", "fall"])],
     hints=("How do you reach the price of the row before?", "How do you keep one row per stock after that?"),
     trap=("Uses the row before and not the calendar day before, because weekends have no price.", "What is the day before a Monday in this table?"),
     scale="The key on ticker and date already has the right order, so no extra sorting is needed for LAG.",
     simple="Join each price with the latest earlier price of the same stock. It works, but it is longer and slower.",
     follow=[("How would you use percent and not the plain change?", "Divide by the price before. The best day can then be another one."),
             ("How would you show the three best days?", "Keep the places one to three.")],
     edge=[{"stock_prices": [["X", "2025-03-07", 10], ["X", "2025-03-10", 13], ["X", "2025-03-11", 12], ["X", "2025-03-12", 15], ["Y", "2025-03-07", 9], ["Y", "2025-03-10", 7], ["Y", "2025-03-11", 6], ["Z", "2025-03-07", 5]]}],
     wrong=[("Needs the calendar day before, so a Monday has no change.", "WITH c AS (SELECT a.ticker, a.trade_date, a.close - b.close ch FROM stock_prices a JOIN stock_prices b ON b.ticker = a.ticker AND b.trade_date = date(a.trade_date, '-1 day')), r AS (SELECT *, ROW_NUMBER() OVER (PARTITION BY ticker ORDER BY ch DESC, trade_date) z FROM c) SELECT ticker, trade_date, ch FROM r WHERE z = 1 ORDER BY ticker"),
            ("Takes the later day when two are equal.", "WITH c AS (SELECT ticker, trade_date, close - LAG(close) OVER (PARTITION BY ticker ORDER BY trade_date) ch FROM stock_prices), r AS (SELECT *, ROW_NUMBER() OVER (PARTITION BY ticker ORDER BY ch DESC, trade_date DESC) z FROM c WHERE ch IS NOT NULL) SELECT ticker, trade_date, ch FROM r WHERE z = 1 ORDER BY ticker"),
            ("Mixes the stocks, so the first day is compared with another stock.", "WITH c AS (SELECT ticker, trade_date, close - LAG(close) OVER (ORDER BY ticker, trade_date) ch FROM stock_prices), r AS (SELECT *, ROW_NUMBER() OVER (PARTITION BY ticker ORDER BY ch DESC, trade_date) z FROM c WHERE ch IS NOT NULL) SELECT ticker, trade_date, ch FROM r WHERE z = 1 ORDER BY ticker")])

_add("sql_active_in_first_week", "Users who come back in their first week", 3, "app: users logins",
     gist="you get users and their logins and need the people who were active on several days in their first week",
     text="The first week of a user is the day of the sign-up and the six days after it. Find the users who logged in on at least two different days in their first week.",
     columns="username and active_days", order="Sort by active_days from high to low, then by username from A to Z.",
     sql="SELECT u.username, COUNT(DISTINCT l.login_date) AS active_days FROM users u JOIN logins l ON l.user_id = u.id AND l.login_date BETWEEN u.signup_date AND date(u.signup_date, '+6 day') "
         "GROUP BY u.id, u.username HAVING COUNT(DISTINCT l.login_date) >= 2 ORDER BY active_days DESC, u.username",
     approach="Join each user with the logins from the sign-up day to six days later, count the days, and keep users with at least two.",
     facts=[("Is the day of the sign-up part of the week?", "Yes, it is the first of the seven days.", ["sign-up day", "first day", "included"]),
            ("Can a user have two logins on one day?", "No, the table has one row per user and day.", ["two logins", "same day", "twice"])],
     hints=("How is the week different for every user?", "Which dates are the first and the last day of that week?"),
     trap=("Uses seven days in total, so the last day is the sign-up day plus six.", "Is the day exactly one week after the sign-up still inside?"),
     scale="An index on user and date finds the few logins of the first week directly.",
     simple="Work out the number of days between login and sign-up, and keep values from 0 to 6.",
     follow=[("How would you get the share of all users?", "Divide by the number of users, and leave out users whose first week is not over."),
             ("How would you compare the plans?", "Group the result by plan.")],
     edge=[{"users": [[1, "kay", "IN", "free", "2025-01-28"], [2, "lea", "IN", "free", "2025-01-28"], [3, "max", "IN", "free", "2025-01-28"]],
            "logins": [[1, "2025-01-28"], [1, "2025-02-03"], [2, "2025-01-28"], [2, "2025-02-04"], [3, "2025-02-01"], [3, "2025-02-02"], [3, "2025-02-03"]]}, {"users": [], "logins": []}],
     wrong=[("Counts eight days as a week.", "SELECT u.username, COUNT(*) n FROM users u JOIN logins l ON l.user_id = u.id AND l.login_date BETWEEN u.signup_date AND date(u.signup_date, '+7 day') GROUP BY u.id HAVING n >= 2 ORDER BY n DESC, u.username"),
            ("Counts all logins, not only the first week.", "SELECT u.username, COUNT(*) n FROM users u JOIN logins l ON l.user_id = u.id GROUP BY u.id HAVING n >= 2 ORDER BY n DESC, u.username")])

_add("sql_posts_above_own_average", "Posts that beat the author's average", 3, "app: users posts likes", topics=("aggregation",),
     gist="you get posts and likes and need the posts with more likes than the average post of the same author",
     text="For each post, count its likes. Then find the posts with more likes than the average of all posts by the same author. Posts without likes count as 0 in the average.",
     columns="post_id, username and likes", order="Sort by likes from high to low, then by post_id.",
     sql="WITH counted AS (SELECT p.id, p.user_id, COUNT(l.user_id) AS likes FROM posts p LEFT JOIN likes l ON l.post_id = p.id GROUP BY p.id, p.user_id), "
         "compared AS (SELECT *, AVG(likes) OVER (PARTITION BY user_id) AS usual FROM counted) "
         "SELECT c.id AS post_id, u.username, c.likes FROM compared c JOIN users u ON u.id = c.user_id WHERE c.likes > c.usual ORDER BY c.likes DESC, c.id",
     approach="First count the likes per post, with zero for posts without any. Then add the average of the author with a window function and compare.",
     facts=[("Do posts without likes count in the average?", "Yes, as 0.", ["without likes", "zero", "none"]),
            ("What about an author with one post?", "That post is equal to the average, so it does not appear.", ["one post", "single"])],
     hints=("Which two steps of counting do you need?", "How can each post see the average of its author?"),
     trap=("Keeps posts without likes, because they pull the average down.", "Which posts are missing if you use a normal join with the likes?"),
     scale="Count the likes per post once. If this runs often, store the number of likes on the post.",
     simple="Work out the average per author in a second query and join it.",
     follow=[("Why can you not put the window function in WHERE?", "Window functions run after WHERE, so you need one more step around it."),
             ("How would you find posts with twice the usual number?", "Compare with two times the average.")],
     edge=[{"users": [[1, "a", "IN", "free", "2025-01-01"], [2, "b", "IN", "free", "2025-01-01"], [3, "c", "IN", "free", "2025-01-01"]],
            "posts": [[1, 1, "2025-03-01 08:00:00"], [2, 1, "2025-03-01 08:00:00"], [3, 2, "2025-03-01 08:00:00"]], "likes": [[2, 1], [2, 3], [3, 3]]},
           {"users": [[1, "a", "IN", "free", "2025-01-01"]], "posts": [[1, 1, "2025-03-01 08:00:00"]], "likes": []}],
     wrong=[("Forgets posts without likes in the average.", "WITH c AS (SELECT p.id, p.user_id, COUNT(*) n FROM posts p JOIN likes l ON l.post_id = p.id GROUP BY p.id), a AS (SELECT *, AVG(n) OVER (PARTITION BY user_id) m FROM c) SELECT a.id, u.username, n FROM a JOIN users u ON u.id = a.user_id WHERE n > m ORDER BY n DESC, a.id"),
            ("Compares with the average of all posts.", "WITH c AS (SELECT p.id, p.user_id, COUNT(l.user_id) n FROM posts p LEFT JOIN likes l ON l.post_id = p.id GROUP BY p.id) SELECT c.id, u.username, n FROM c JOIN users u ON u.id = c.user_id WHERE n > (SELECT AVG(n) FROM c) ORDER BY n DESC, c.id")])

_add("sql_managers_and_their_teams", "Managers and the pay of their teams", 3, "company: employees", topics=("aggregation",),
     gist="you get a table of employees with their managers and need the team size and the average pay of each team",
     text="In the table employees, manager_id points to the id of the manager in the same table. For each manager with at least 2 direct reports, show the number of direct reports and their average salary, rounded to 2 decimals. "
          "Do not count the salary of the manager.",
     columns="manager, reports and average_salary", order="Sort by manager from A to Z.",
     sql="SELECT m.name AS manager, COUNT(*) AS reports, ROUND(AVG(e.salary), 2) AS average_salary FROM employees e JOIN employees m ON m.id = e.manager_id "
         "GROUP BY m.id, m.name HAVING COUNT(*) >= 2 ORDER BY m.name",
     approach="Join the table with itself, once as the employee and once as the manager, and group by the manager.",
     facts=[("Do indirect reports count?", "No, only people who report straight to the manager.", ["indirect", "direct", "levels"]),
            ("Is the manager part of the average?", "No, only the direct reports.", ["manager's salary", "included", "part of"]),
            ("What about people without a manager?", "They are in no team.", ["without a manager", "null", "top"])],
     hints=("Where in the data is the name of the manager?", "Which of the two roles do you group by?"),
     trap=("Takes the salary from the employee side of the join.", "From which side of the join does each column come?"),
     scale="An index on the manager id helps. The names of managers are only needed after grouping.",
     simple="Group by the manager id first, and look up the name of the manager after that.",
     follow=[("How would you count everyone below a manager, on all levels?", "Use a recursive query that starts with the direct reports."),
             ("How would you find managers who earn less than the average of their team?", "Compare the salary of the manager with the average in HAVING.")],
     edge=[{"employees": [[1, "Boss", "CEO", None, None, 900, "2020-01-01"], [2, "Ann", "Dev", 1, 1, 100, "2020-01-01"], [3, "Ann", "Dev", 1, 1, 201, "2020-01-01"],
                          [4, "Cy", "Dev", 1, 2, 50, "2020-01-01"], [5, "Di", "Dev", 1, 3, 70, "2020-01-01"], [6, "Ed", "Dev", 1, 3, 75, "2020-01-01"]]}],
     wrong=[("Shows the salary of the manager.", "SELECT m.name, COUNT(*) n, ROUND(AVG(m.salary), 2) FROM employees e JOIN employees m ON m.id = e.manager_id GROUP BY m.id HAVING n >= 2 ORDER BY m.name"),
            ("Joins the wrong way round.", "SELECT m.name, COUNT(*) n, ROUND(AVG(e.salary), 2) FROM employees e JOIN employees m ON e.id = m.manager_id GROUP BY m.id HAVING n >= 2 ORDER BY m.name"),
            ("Also shows managers with one report.", "SELECT m.name, COUNT(*) n, ROUND(AVG(e.salary), 2) FROM employees e JOIN employees m ON m.id = e.manager_id GROUP BY m.id ORDER BY m.name")])

_add("sql_projects_across_departments", "Projects that join several departments", 3, "company: employees projects project_members", topics=("aggregation",),
     gist="you get projects and their members and need the projects where people from different departments work together",
     text="Find the projects whose members come from at least two different departments. People without a department do not add a department.",
     columns="project and departments, where departments is the number of different departments", order="Sort by departments from high to low, then by project from A to Z.",
     sql="SELECT p.name AS project, COUNT(DISTINCT e.dept_id) AS departments FROM projects p JOIN project_members m ON m.project_id = p.id JOIN employees e ON e.id = m.employee_id "
         "GROUP BY p.id, p.name HAVING COUNT(DISTINCT e.dept_id) >= 2 ORDER BY departments DESC, p.name",
     approach="Join projects, members and employees, group by project, and count each department once.",
     facts=[("Do I count people or departments?", "Departments. Five people from one department count as one.", ["people", "members", "count"]),
            ("What about people without a department?", "They do not add a department.", ["without a department", "null", "missing"])],
     hints=("Which tables connect a project with a department?", "How do you count a department only once?"),
     trap=("Counts different departments, and knows that NULL is not counted.", "What happens with two members from the same department?"),
     scale="The member table is the large one. It needs an index on the project.",
     simple="First make a list of different pairs of project and department, and then count its rows.",
     follow=[("How would you show the names of the departments?", "Join the departments and use group_concat with DISTINCT."),
             ("How would you find projects that include every department?", "Compare the count with the number of all departments.")],
     edge=[{"employees": [[1, "A", "x", None, None, 1, "2020-01-01"], [2, "B", "x", 1, None, 1, "2020-01-01"], [3, "C", "x", 1, None, 1, "2020-01-01"], [4, "D", "x", 2, None, 1, "2020-01-01"]],
            "projects": [[1, "Sun", 1], [2, "Moon", 1], [3, "Star", 1], [4, "Fog", 1]], "project_members": [[1, 1, 1], [1, 2, 1], [2, 2, 1], [2, 3, 1], [3, 2, 1], [3, 3, 1], [3, 4, 1]]}],
     wrong=[("Counts members and not departments.", "SELECT p.name, COUNT(e.dept_id) n FROM projects p JOIN project_members m ON m.project_id = p.id JOIN employees e ON e.id = m.employee_id GROUP BY p.id HAVING n >= 2 ORDER BY n DESC, p.name"),
            ("Counts a missing department as one more.", "SELECT p.name, COUNT(DISTINCT COALESCE(e.dept_id, 0)) n FROM projects p JOIN project_members m ON m.project_id = p.id JOIN employees e ON e.id = m.employee_id GROUP BY p.id HAVING n >= 2 ORDER BY n DESC, p.name")])

# ── hard ─────────────────────────────────────────────────────────────────────
_add("sql_bought_together", "Products that are bought together", 4, "shop: products orders order_items", topics=("aggregation",),
     gist="you get the orders of a shop and need the pairs of products that appear together in the same order most often",
     text="Two products are bought together when they are in the same completed order. Find the three pairs that are bought together most often. Show each pair once, with the name that comes first in the alphabet as product_a. "
          "No two products have the same name.",
     columns="product_a, product_b and orders", order="Sort by orders from high to low, then by product_a, then by product_b. Return at most 3 rows.",
     sql="WITH sold AS (SELECT i.order_id, p.name FROM order_items i JOIN orders o ON o.id = i.order_id AND o.status = 'completed' JOIN products p ON p.id = i.product_id) "
         "SELECT a.name AS product_a, b.name AS product_b, COUNT(*) AS orders FROM sold a JOIN sold b ON b.order_id = a.order_id AND a.name < b.name "
         "GROUP BY a.name, b.name ORDER BY orders DESC, product_a, product_b LIMIT 3",
     approach="List the products of each completed order. Join this list with itself on the order, keep pairs where the first name is smaller, and count them.",
     facts=[("Does the quantity matter?", "No, each order counts once for a pair.", ["quantity", "pieces", "how many"]),
            ("Is lamp and desk the same pair as desk and lamp?", "Yes, show it only once.", ["same pair", "twice", "both ways"]),
            ("Which orders count?", "Only completed ones.", ["completed", "status", "cancelled"])],
     hints=("How can you put two items of the same order in one row?", "How do you make sure that a pair appears only once and never with itself?"),
     trap=("Uses a smaller than condition, so each pair appears once and no product is paired with itself.", "What does your join give for a single product on its own?"),
     scale="An order with many items makes very many pairs. Look only at products that sell often, and work on a limited time.",
     simple="A join with a not equal condition gives every pair twice, so you would have to halve the counts and remove copies.",
     follow=[("Popular products appear in many pairs by chance. How would you correct that?", "Compare the count with what you expect from how often each product is sold. This is called lift."),
             ("How would you find groups of three products?", "Join a third time, with the names in rising order again.")],
     edge=[{"products": [[1, "Tea", "Food", 3], [2, "Cup", "Home", 5], [3, "Milk", "Food", 1]], "orders": [[1, 1, "2025-01-01", "completed"], [2, 1, "2025-01-02", "cancelled"], [3, 2, "2025-01-03", "completed"]],
            "order_items": [[1, 1, 5, 3], [1, 2, 1, 5], [2, 1, 1, 3], [2, 3, 1, 1], [3, 3, 1, 1]]},
           {"products": [[1, "D", "x", 1], [2, "C", "x", 1], [3, "B", "x", 1], [4, "A", "x", 1]], "orders": [[1, 1, "2025-01-01", "completed"], [2, 1, "2025-01-02", "completed"]],
            "order_items": [[1, 1, 1, 1], [1, 2, 1, 1], [1, 3, 1, 1], [1, 4, 1, 1], [2, 1, 1, 1], [2, 2, 1, 1]]}],
     wrong=[("Shows every pair twice.", "WITH s AS (SELECT i.order_id k, p.name FROM order_items i JOIN orders o ON o.id = i.order_id AND o.status = 'completed' JOIN products p ON p.id = i.product_id) SELECT a.name x, b.name y, COUNT(*) n FROM s a JOIN s b ON b.k = a.k AND a.name <> b.name GROUP BY 1, 2 ORDER BY n DESC, x, y LIMIT 3"),
            ("Orders the pair by the product id and not by the name.", "SELECT p.name x, q.name y, COUNT(*) n FROM order_items a JOIN order_items b ON b.order_id = a.order_id AND a.product_id < b.product_id JOIN orders o ON o.id = a.order_id AND o.status = 'completed' JOIN products p ON p.id = a.product_id JOIN products q ON q.id = b.product_id GROUP BY 1, 2 ORDER BY n DESC, x, y LIMIT 3"),
            ("Counts cancelled orders.", "WITH s AS (SELECT i.order_id k, p.name FROM order_items i JOIN products p ON p.id = i.product_id) SELECT a.name x, b.name y, COUNT(*) n FROM s a JOIN s b ON b.k = a.k AND a.name < b.name GROUP BY 1, 2 ORDER BY n DESC, x, y LIMIT 3")])

_add("sql_new_kept_returned_users", "New, kept and returned users per month", 4, "app: logins", topics=("aggregation",),
     gist="you get the logins of an app and need to split the active users of each month into new, kept and returned ones",
     text="A user is active in a month with at least one login. For each month with logins, count three groups of active users. New: it is their first active month. "
          "Kept: they were active in the calendar month before. Returned: they were active earlier, but not in the calendar month before.",
     columns="month (as 2025-01), new_users, kept_users and returned_users", order="Sort by month.",
     sql="WITH months AS (SELECT DISTINCT user_id, substr(login_date, 1, 7) AS month FROM logins), "
         "steps AS (SELECT month, LAG(month) OVER (PARTITION BY user_id ORDER BY month) AS earlier, strftime('%Y-%m', month || '-01', '-1 month') AS month_before FROM months) "
         "SELECT month, COUNT(CASE WHEN earlier IS NULL THEN 1 END) AS new_users, COUNT(CASE WHEN earlier = month_before THEN 1 END) AS kept_users, "
         "COUNT(CASE WHEN earlier < month_before THEN 1 END) AS returned_users FROM steps GROUP BY month ORDER BY month",
     approach="Reduce the logins to one row per user and month. Get the active month before with LAG, and compare it with the calendar month before.",
     facts=[("What makes a user active?", "At least one login in the month.", ["active", "login"]),
            ("Does the sign-up date matter?", "No, only the logins.", ["sign-up", "signup", "registered"]),
            ("Can a user be in two groups in one month?", "No, exactly one.", ["two groups", "both"])],
     hints=("What should one row stand for before you count?", "What do you need to know about the earlier months of each user?"),
     trap=("Compares with the calendar month before, also across the end of a year.", "What is the month before January in your query?"),
     scale="Store one row per user and month in a table, and add only the newest month each time.",
     simple="Join the monthly rows with themselves on the month before, and look up the first month of each user.",
     follow=[("How would you add the users who left?", "Count users who were active in the month before and have no row in this month."),
             ("How do these numbers help a product team?", "They show if growth comes from new people or from people who stay.")],
     edge=[{"logins": [[1, "2024-12-05"], [1, "2024-12-06"], [1, "2025-01-01"], [2, "2024-12-31"], [2, "2025-02-01"], [3, "2025-02-02"], [3, "2025-02-20"]]}, {"logins": []}],
     wrong=[("Counts logins and not users.", "WITH s AS (SELECT substr(login_date, 1, 7) m, LAG(substr(login_date, 1, 7)) OVER (PARTITION BY user_id ORDER BY login_date) e FROM logins) SELECT m, COUNT(CASE WHEN e IS NULL THEN 1 END), COUNT(CASE WHEN e = strftime('%Y-%m', m || '-01', '-1 month') THEN 1 END), COUNT(CASE WHEN e < strftime('%Y-%m', m || '-01', '-1 month') OR e = m THEN 1 END) FROM s GROUP BY m ORDER BY m"),
            ("Calls every earlier user kept.", "WITH q AS (SELECT DISTINCT user_id, substr(login_date, 1, 7) m FROM logins), s AS (SELECT m, LAG(m) OVER (PARTITION BY user_id ORDER BY m) e FROM q) SELECT m, COUNT(CASE WHEN e IS NULL THEN 1 END), COUNT(e), 0 FROM s GROUP BY m ORDER BY m"),
            ("Compares only the number of the month, so January has no month before.", "WITH q AS (SELECT DISTINCT user_id, substr(login_date, 1, 7) m FROM logins), s AS (SELECT m, LAG(m) OVER (PARTITION BY user_id ORDER BY m) e FROM q) SELECT m, COUNT(CASE WHEN e IS NULL THEN 1 END), COUNT(CASE WHEN substr(e, 1, 4) = substr(m, 1, 4) AND substr(m, 6) - substr(e, 6) = 1 THEN 1 END), COUNT(CASE WHEN NOT (substr(e, 1, 4) = substr(m, 1, 4) AND substr(m, 6) - substr(e, 6) = 1) THEN 1 END) FROM s GROUP BY m ORDER BY m")])

_add("sql_longest_run_of_completed_trips", "Longest run of completed trips", 4, "rides: riders trips",
     gist="you get taxi trips and need the longest series of completed trips in a row for each rider",
     text="Put the trips of each rider in the order of requested_at, and by id when the time is the same. Find the largest number of completed trips in a row, without any other trip of the same rider in between. "
          "Riders without a completed trip do not appear.",
     columns="name and longest_run", order="Sort by longest_run from high to low, then by name from A to Z.",
     sql="WITH numbered AS (SELECT rider_id, status, ROW_NUMBER() OVER (PARTITION BY rider_id ORDER BY requested_at, id) "
         "- ROW_NUMBER() OVER (PARTITION BY rider_id, status ORDER BY requested_at, id) AS run FROM trips), "
         "runs AS (SELECT rider_id, COUNT(*) AS size FROM numbered WHERE status = 'completed' GROUP BY rider_id, run) "
         "SELECT r.name, MAX(size) AS longest_run FROM runs JOIN riders r ON r.id = runs.rider_id GROUP BY r.id, r.name ORDER BY longest_run DESC, r.name",
     approach="Number all trips of a rider, and number only the completed ones too. Inside one run the difference of the two numbers stays the same, so it can be used as a group.",
     facts=[("What breaks a run?", "Any trip of the same rider that is not completed.", ["breaks", "between", "interrupt"]),
            ("What if two trips have the same time?", "The smaller id comes first.", ["same time", "tie", "equal"]),
            ("Do riders without completed trips appear?", "No.", ["without", "zero"])],
     hints=("What do the trips of one run have in common?", "What happens if you number all trips, and also only the completed ones?"),
     trap=("Numbers all trips of the rider before it filters, because the filter would hide the breaks.", "What goes wrong if you keep only completed trips in the first step?"),
     scale="It needs the trips sorted by rider and time, so an index on these columns saves the sorting.",
     simple="Mark each trip that starts a new run with LAG, and add up the marks to get a run number.",
     follow=[("How would you also show when the run started?", "Take the smallest time inside each run, and keep the longest run with ROW_NUMBER."),
             ("Which other questions have the same shape?", "Login streaks, days without errors, or days on which a price rose.")],
     edge=[{"riders": [[1, "Abe", "Lima"], [2, "Cat", "Lima"]],
            "trips": [[i, 1, 1, "Lima", f"2025-05-0{i} 08:00:00", s, None, None] for i, s in enumerate(["completed", "completed", "no_driver", "completed", "completed", "completed", "cancelled_by_rider", "completed"], 1)]
            + [[9, 2, 1, "Lima", "2025-05-01 08:00:00", "no_driver", None, None]]},
           {"riders": [[1, "Abe", "Lima"]], "trips": [[1, 1, 1, "Lima", "2025-05-01 08:00:00", "completed", 1, 52], [2, 1, 1, "Lima", "2025-05-01 08:00:00", "cancelled_by_rider", None, None], [3, 1, 1, "Lima", "2025-05-01 08:00:00", "completed", 1, 52]]}],
     wrong=[("Counts all completed trips.", "SELECT r.name, COUNT(*) n FROM trips t JOIN riders r ON r.id = t.rider_id WHERE t.status = 'completed' GROUP BY r.id ORDER BY n DESC, r.name"),
            ("Does not separate the riders when it numbers the trips.", "WITH q AS (SELECT rider_id, status, ROW_NUMBER() OVER (ORDER BY requested_at, id) - ROW_NUMBER() OVER (PARTITION BY rider_id, status ORDER BY requested_at, id) g FROM trips), s AS (SELECT rider_id, COUNT(*) n FROM q WHERE status = 'completed' GROUP BY rider_id, g) SELECT r.name, MAX(n) m FROM s JOIN riders r ON r.id = s.rider_id GROUP BY r.id ORDER BY m DESC, r.name")])

_add("sql_best_single_trade", "Best single buy and sell", 4, "finance: stock_prices",
     gist="you get daily stock prices and need the best profit from buying once and selling later, for each stock",
     text="For each stock, find the largest profit from buying one share on one day and selling it on a later day, both at the closing price. If the price never rises, the profit is 0.",
     columns="ticker and profit", order="Sort by profit from high to low, then by ticker from A to Z.",
     sql="WITH lows AS (SELECT ticker, close - MIN(close) OVER (PARTITION BY ticker ORDER BY trade_date) AS profit FROM stock_prices) "
         "SELECT ticker, MAX(profit) AS profit FROM lows GROUP BY ticker ORDER BY profit DESC, ticker",
     approach="For each day, find the lowest price so far with a running minimum. The best sale on that day earns the price minus this minimum. Then take the largest value per stock.",
     facts=[("Must the sale come after the purchase?", "Yes, on a later day.", ["after", "later", "before"]),
            ("What if the price only falls?", "Then the profit is 0.", ["falls", "never rises", "loss"]),
            ("Is it one share?", "Yes, one share and one trade.", ["one share", "how many", "shares"])],
     hints=("If you sell on a certain day, on which day would you like to have bought?", "How can each row see the lowest price up to that day?"),
     trap=("Looks only at earlier prices, not at the lowest price of all days.", "Why is the highest price minus the lowest price not the answer?"),
     scale="A running minimum reads the rows once in date order. A join of every day with every later day grows with the square of the days.",
     simple="Join each day with all later days of the same stock and take the largest difference. It is easy to explain, but slow for long histories.",
     follow=[("How would you also show the two dates?", "Keep the date of the running minimum too, or join back to the first day with this price."),
             ("What if every trade costs a fee of two?", "Take 2 off the profit, but never go below 0.")],
     edge=[{"stock_prices": [["UP", "2025-01-01", 5], ["UP", "2025-01-02", 9], ["LOW", "2025-01-01", 9], ["LOW", "2025-01-02", 4], ["LOW", "2025-01-03", 3], ["MIX", "2025-01-01", 20], ["MIX", "2025-01-02", 2], ["MIX", "2025-01-03", 6], ["ONE", "2025-01-01", 7]]}],
     wrong=[("Uses the highest and the lowest price in any order.", "SELECT ticker, MAX(close) - MIN(close) p FROM stock_prices GROUP BY ticker ORDER BY p DESC, ticker"),
            ("Compares only the first and the last day.", "SELECT DISTINCT ticker, MAX(0, LAST_VALUE(close) OVER w - FIRST_VALUE(close) OVER w) p FROM stock_prices WINDOW w AS (PARTITION BY ticker ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING) ORDER BY p DESC, ticker"),
            ("Leaves out stocks without a profit.", "SELECT a.ticker, MAX(b.close - a.close) p FROM stock_prices a JOIN stock_prices b ON b.ticker = a.ticker AND b.trade_date > a.trade_date GROUP BY a.ticker HAVING p > 0 ORDER BY p DESC, a.ticker")])

_add("sql_unusual_spending", "Spending far above normal", 4, "finance: transactions",
     gist="you get bank transactions and need the payments that are much larger than what the account spent before",
     text="A payment is a transaction with a negative amount. Its size is the amount without the minus sign. Order the payments of each account by txn_date, and by id on the same day. "
          "Find the payments that are more than 3 times as large as the average of all earlier payments of the same account. A payment needs at least 2 earlier payments to be tested.",
     columns="id, account_id and size", order="Sort by id.",
     sql="WITH payments AS (SELECT id, account_id, -amount AS size, AVG(-amount) OVER earlier AS usual, COUNT(*) OVER earlier AS known FROM transactions WHERE amount < 0 "
         "WINDOW earlier AS (PARTITION BY account_id ORDER BY txn_date, id ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING)) "
         "SELECT id, account_id, size FROM payments WHERE known >= 2 AND size > 3 * usual ORDER BY id",
     approach="Keep the payments, and give each one the average and the number of all payments before it, with a window that ends one row earlier. Then compare.",
     facts=[("Is the payment itself part of the average?", "No, only earlier payments.", ["itself", "current", "included"]),
            ("Do incoming amounts count?", "No, only negative amounts are payments.", ["incoming", "salary", "positive"]),
            ("What if there are fewer than two earlier payments?", "Then the payment is not tested and does not appear.", ["fewer", "first payment", "enough"])],
     hints=("Which rows belong to the normal spending of one payment?", "Where should the window end, so that the payment does not count itself?"),
     trap=("Ends the window one row before the payment, so a large payment does not raise its own average.", "Why should the payment itself not be in the average?"),
     scale="It needs the payments sorted by account and date. For live checks, keep a running total and count per account.",
     simple="A sub query for each payment can read all earlier ones. It is correct, but it reads the same rows many times.",
     follow=[("Old payments may say little about today. What would you change?", "Use only the last 20 payments or the last 90 days in the window."),
             ("One huge payment changes the average for ever. What could you use?", "The median, or a value that very large payments cannot move much.")],
     edge=[{"transactions": [[1, 1, "2025-01-01", "groceries", -10], [2, 1, "2025-01-02", "groceries", -20], [3, 1, "2025-01-03", "travel", -46], [4, 1, "2025-01-04", "salary", 900], [5, 1, "2025-01-05", "rent", -76],
                             [6, 2, "2025-01-01", "groceries", -10], [7, 2, "2025-01-02", "rent", -900]]},
           {"transactions": [[9, 1, "2025-01-01", "groceries", -10], [2, 1, "2025-01-02", "groceries", -10], [5, 1, "2025-01-03", "rent", -30], [1, 1, "2025-01-04", "rent", -51]]}],
     wrong=[("Counts the payment in its own average.", "WITH p AS (SELECT id, account_id, -amount s, AVG(-amount) OVER w a, COUNT(*) OVER w n FROM transactions WHERE amount < 0 WINDOW w AS (PARTITION BY account_id ORDER BY txn_date, id)) SELECT id, account_id, s FROM p WHERE n >= 3 AND s > 3 * a ORDER BY id"),
            ("Compares with the average of all payments, also later ones.", "WITH p AS (SELECT id, account_id, -amount s, AVG(-amount) OVER (PARTITION BY account_id) a, ROW_NUMBER() OVER (PARTITION BY account_id ORDER BY txn_date, id) n FROM transactions WHERE amount < 0) SELECT id, account_id, s FROM p WHERE n >= 3 AND s > 3 * a ORDER BY id"),
            ("Tests a payment with only one earlier payment.", "WITH p AS (SELECT id, account_id, -amount s, AVG(-amount) OVER (PARTITION BY account_id ORDER BY txn_date, id ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) a FROM transactions WHERE amount < 0) SELECT id, account_id, s FROM p WHERE s > 3 * a ORDER BY id")])

_add("sql_people_who_share_projects", "People who share two or more projects", 4, "company: employees project_members", topics=("aggregation",),
     gist="you get project members and need the pairs of people who work together on at least two projects",
     text="Find the pairs of employees who are members of at least two common projects. Show each pair once, with the smaller employee id as person_a.",
     columns="person_a and person_b (the names) and shared_projects", order="Sort by shared_projects from high to low, then by person_a, then by person_b.",
     sql="SELECT a.name AS person_a, b.name AS person_b, COUNT(*) AS shared_projects FROM project_members x JOIN project_members y ON y.project_id = x.project_id AND x.employee_id < y.employee_id "
         "JOIN employees a ON a.id = x.employee_id JOIN employees b ON b.id = y.employee_id GROUP BY a.id, a.name, b.id, b.name HAVING COUNT(*) >= 2 ORDER BY shared_projects DESC, person_a, person_b",
     approach="Join the member table with itself on the project, keep pairs with a smaller first id, and count the projects of each pair.",
     facts=[("Is a pair shown in both directions?", "No, only once, with the smaller id first.", ["both directions", "twice", "once"]),
            ("Do the hours matter?", "No, being a member is enough.", ["hours", "time"]),
            ("Can two employees have the same name?", "It is possible, so group by the ids.", ["same name", "names"])],
     hints=("How can one row hold two members of the same project?", "How do you stop a person from being paired with themselves?"),
     trap=("Groups by both ids, because two people can have the same name.", "What do you group by, and why not only by the names?"),
     scale="A project with very many members makes very many pairs. Filter such projects or build the pairs per project ahead of time.",
     simple="Join employees with employees first and count common projects for each pair. That looks at many pairs that never meet.",
     follow=[("How would you find pairs who share all of their projects?", "Compare the shared count with the number of projects of each person."),
             ("How would you suggest people who should meet?", "Look for pairs without a common project who share a colleague.")],
     edge=[{"employees": [[1, "Sam", "x", 1, None, 1, "2020-01-01"], [2, "Kim", "x", 1, None, 1, "2020-01-01"], [3, "Sam", "x", 1, None, 1, "2020-01-01"], [4, "Al", "x", 1, None, 1, "2020-01-01"]],
            "project_members": [[1, 1, 1], [1, 2, 1], [2, 2, 1], [2, 3, 1], [3, 2, 1], [3, 4, 1], [4, 2, 1], [4, 4, 1]]}],
     wrong=[("Shows each pair twice.", "SELECT a.name p, b.name q, COUNT(*) n FROM project_members x JOIN project_members y ON y.project_id = x.project_id AND x.employee_id <> y.employee_id JOIN employees a ON a.id = x.employee_id JOIN employees b ON b.id = y.employee_id GROUP BY a.id, b.id HAVING n >= 2 ORDER BY n DESC, p, q"),
            ("Groups by the names, so two different people become one.", "SELECT MIN(a.name, b.name) p, MAX(a.name, b.name) q, COUNT(*) n FROM project_members x JOIN project_members y ON y.project_id = x.project_id AND x.employee_id < y.employee_id JOIN employees a ON a.id = x.employee_id JOIN employees b ON b.id = y.employee_id GROUP BY 1, 2 HAVING n >= 2 ORDER BY n DESC, p, q")])

_add("sql_new_and_returning_revenue", "Revenue from new and returning customers", 4, "shop: orders order_items", topics=("aggregation",),
     gist="you get the orders of a shop and need the monthly revenue, split into new customers and returning ones",
     text="Use only completed orders. The revenue of an order is the sum of quantity times unit_price over its items. A customer is new in the month of their first completed order, and returning in every later month. "
          "For each month with completed orders, show the revenue from new customers and from returning customers.",
     columns="month (as 2025-01), new_revenue and returning_revenue", order="Sort by month.",
     sql="WITH sales AS (SELECT o.customer_id, substr(o.order_date, 1, 7) AS month, SUM(i.quantity * i.unit_price) AS revenue FROM orders o JOIN order_items i ON i.order_id = o.id "
         "WHERE o.status = 'completed' GROUP BY o.customer_id, month), "
         "marked AS (SELECT *, MIN(month) OVER (PARTITION BY customer_id) AS first_month FROM sales) "
         "SELECT month, SUM(CASE WHEN month = first_month THEN revenue ELSE 0 END) AS new_revenue, SUM(CASE WHEN month > first_month THEN revenue ELSE 0 END) AS returning_revenue "
         "FROM marked GROUP BY month ORDER BY month",
     approach="Add up the revenue per customer and month. Find the first month of each customer with a window function, and split the sums with two CASE expressions.",
     facts=[("What about a second order in the first month?", "It still counts as new.", ["second order", "same month", "first month"]),
            ("Does a cancelled first order make a customer old?", "No, only completed orders count.", ["cancelled", "status", "completed"]),
            ("What if a month has only one kind?", "Show 0 for the other one.", ["only one", "zero", "empty"])],
     hints=("What do you need to know about each customer before you can split the revenue?", "How can every row of a customer see the first month?"),
     trap=("Finds the first month only from completed orders.", "What if the first order of a customer was cancelled?"),
     scale="The first month of a customer never changes, so store it with the customer. Then each month can be worked out alone.",
     simple="Find the first month per customer in its own query, and join it with the sales.",
     follow=[("How would you show the share of returning customers in percent?", "Divide by the sum of both, and protect against a month with zero revenue."),
             ("The table starts in 2024, but the shop is older. What is the problem?", "Old customers look new at the start of the data. Leave out the first months or load the older orders.")],
     edge=[{"orders": [[1, 1, "2024-12-01", "cancelled"], [2, 1, "2025-01-05", "completed"], [3, 1, "2025-01-20", "completed"], [4, 1, "2025-03-01", "completed"], [5, 2, "2025-03-02", "completed"], [6, 2, "2025-04-02", "returned"]],
            "order_items": [[1, 1, 1, 100], [2, 1, 2, 10], [2, 2, 1, 5], [3, 1, 1, 10], [4, 1, 3, 10], [5, 2, 1, 7], [6, 1, 1, 10]]}, {"orders": [], "order_items": []}],
     wrong=[("Finds the first month from cancelled orders too.", "WITH f AS (SELECT customer_id, MIN(substr(order_date, 1, 7)) f FROM orders GROUP BY 1), s AS (SELECT o.customer_id, substr(o.order_date, 1, 7) m, i.quantity * i.unit_price v FROM orders o JOIN order_items i ON i.order_id = o.id WHERE o.status = 'completed') SELECT m, SUM(CASE WHEN m = f THEN v ELSE 0 END), SUM(CASE WHEN m > f THEN v ELSE 0 END) FROM s JOIN f USING (customer_id) GROUP BY m ORDER BY m"),
            ("Counts only the first order as new, not the whole month.", "WITH s AS (SELECT o.id, substr(o.order_date, 1, 7) m, i.quantity * i.unit_price v, MIN(o.order_date || printf('%09d', o.id)) OVER (PARTITION BY o.customer_id) f, o.order_date || printf('%09d', o.id) k FROM orders o JOIN order_items i ON i.order_id = o.id WHERE o.status = 'completed') SELECT m, SUM(CASE WHEN k = f THEN v ELSE 0 END), SUM(CASE WHEN k > f THEN v ELSE 0 END) FROM s GROUP BY m ORDER BY m"),
            ("Forgets the quantity.", "WITH s AS (SELECT o.customer_id c, substr(o.order_date, 1, 7) m, i.unit_price v FROM orders o JOIN order_items i ON i.order_id = o.id WHERE o.status = 'completed'), k AS (SELECT *, MIN(m) OVER (PARTITION BY c) f FROM s) SELECT m, SUM(CASE WHEN m = f THEN v ELSE 0 END), SUM(CASE WHEN m > f THEN v ELSE 0 END) FROM k GROUP BY m ORDER BY m")])

_add("sql_purchase_within_two_weeks", "Buyers within two weeks, by plan", 4, "app: users events", topics=("aggregation",),
     gist="you get users and their actions and need the share of people who buy something within two weeks after they sign up, for each plan",
     text="For each plan, find how many users have it and how many of them made a purchase at most 14 days after the day of their sign-up. A purchase is an event with the event_type purchase. "
          "Use only the date of the event, not the time. Show the share as a percentage with 1 decimal.",
     columns="plan, users, buyers and percentage", order="Sort by plan from A to Z.",
     sql="SELECT u.plan, COUNT(*) AS users, COUNT(b.user_id) AS buyers, ROUND(100.0 * COUNT(b.user_id) / COUNT(*), 1) AS percentage FROM users u "
         "LEFT JOIN (SELECT DISTINCT e.user_id FROM events e JOIN users s ON s.id = e.user_id WHERE e.event_type = 'purchase' AND date(e.event_time) <= date(s.signup_date, '+14 day')) b "
         "ON b.user_id = u.id GROUP BY u.plan ORDER BY u.plan",
     approach="First make a list with each early buyer once. Then attach it to all users with a left join, and count both sides per plan.",
     facts=[("Does a user with two purchases count twice?", "No, each user counts once.", ["twice", "two purchases", "several"]),
            ("Do users without events count?", "Yes, they are part of the total of their plan.", ["without events", "inactive", "total"]),
            ("Is day 14 still inside?", "Yes, at any time of that day.", ["day 14", "exactly", "last day"])],
     hints=("What is the total that you divide by?", "How do you make sure that a user with many purchases is counted once?"),
     trap=("Compares dates and not times, so the whole last day counts.", "What happens with a purchase late in the evening of day 14?"),
     scale="Purchases are a small part of all events, so an index on the event type, user and time helps most.",
     simple="Use EXISTS for each user to test for an early purchase, and take the average of the result.",
     follow=[("Some users signed up last week. How do they change the number?", "They had less time to buy, so leave out users who signed up less than 14 days ago."),
             ("The pro plan has a higher share. Does the plan cause more purchases?", "Not for sure. People who want to buy may choose the plan. You would need a fair test.")],
     edge=[{"users": [[1, "a", "IN", "free", "2025-01-01"], [2, "b", "IN", "free", "2025-01-01"], [3, "c", "IN", "pro", "2025-01-01"], [4, "d", "IN", "team", "2025-01-01"]],
            "events": [[1, 1, "purchase", "2025-01-15 23:30:00"], [2, 1, "purchase", "2025-01-02 10:00:00"], [3, 2, "purchase", "2025-01-16 00:10:00"], [4, 3, "purchase", "2025-01-15 12:00:00"], [5, 4, "view", "2025-01-02 10:00:00"]]}],
     wrong=[("Compares the time, so most of day 14 is lost.", "SELECT u.plan, COUNT(DISTINCT u.id), COUNT(DISTINCT e.user_id), ROUND(100.0 * COUNT(DISTINCT e.user_id) / COUNT(DISTINCT u.id), 1) FROM users u LEFT JOIN events e ON e.user_id = u.id AND e.event_type = 'purchase' AND e.event_time <= date(u.signup_date, '+14 day') GROUP BY u.plan ORDER BY u.plan"),
            ("Counts purchases and not people.", "SELECT u.plan, COUNT(*), COUNT(e.id), ROUND(100.0 * COUNT(e.id) / COUNT(*), 1) FROM users u LEFT JOIN events e ON e.user_id = u.id AND e.event_type = 'purchase' AND date(e.event_time) <= date(u.signup_date, '+14 day') GROUP BY u.plan ORDER BY u.plan"),
            ("Leaves out users without a purchase.", "SELECT u.plan, COUNT(DISTINCT u.id) n, COUNT(DISTINCT u.id), 100 FROM users u JOIN events e ON e.user_id = u.id AND e.event_type = 'purchase' AND date(e.event_time) <= date(u.signup_date, '+14 day') GROUP BY u.plan ORDER BY u.plan")])

_add("sql_top_rider_per_city", "Top rider of each city and their share", 4, "rides: riders trips", topics=("aggregation",),
     gist="you get taxi trips and need the rider who spent the most in each city, and their share of all the money there",
     text="Add up the fares of completed trips for each city of the trip and each rider. For each city, show the rider who spent the most and their share of all fares in that city, as a percentage with 1 decimal. "
          "If several riders share the first place, show all of them.",
     columns="city, name, spent and percentage", order="Sort by city from A to Z, then by name from A to Z.",
     sql="WITH spent AS (SELECT city, rider_id, SUM(fare) AS total FROM trips WHERE status = 'completed' GROUP BY city, rider_id), "
         "ranked AS (SELECT *, RANK() OVER (PARTITION BY city ORDER BY total DESC) AS place, SUM(total) OVER (PARTITION BY city) AS city_total FROM spent) "
         "SELECT k.city, r.name, k.total AS spent, ROUND(100.0 * k.total / k.city_total, 1) AS percentage FROM ranked k JOIN riders r ON r.id = k.rider_id WHERE k.place = 1 ORDER BY k.city, r.name",
     approach="Add up the fares per city and rider. Then rank the riders inside each city and work out the total of the city, both with window functions, and keep the first place.",
     facts=[("Is it the home city of the rider?", "No, the city of the trip.", ["home city", "which city", "lives"]),
            ("What if two riders spent the same?", "Show both of them.", ["same", "tie", "equal"]),
            ("Which trips count?", "Only completed ones.", ["completed", "cancelled", "status"])],
     hints=("Which sums do you need first?", "How can you see the city total and the place of a rider in the same row?"),
     trap=("Uses RANK, so riders with the same amount are all shown.", "What is the difference between ROW_NUMBER and RANK here?"),
     scale="After the first grouping only one row per rider and city is left, so the window steps are cheap.",
     simple="Work out the highest sum and the total per city in one query, and join it with the sums of the riders.",
     follow=[("How would you show the three best riders per city?", "Keep places up to 3, and decide with RANK or DENSE_RANK how ties count."),
             ("One rider pays for a third of a city. Is that good news?", "It is a risk. If this person leaves, much of the money is gone, and it can also be a sign of fraud.")],
     edge=[{"riders": [[1, "Pam", "Rome"], [2, "Gus", "Rome"], [3, "Ari", "Bern"]],
            "trips": [[1, 1, 1, "Rome", "2025-05-01 08:00:00", "completed", 5, 100], [2, 2, 1, "Rome", "2025-05-01 09:00:00", "completed", 5, 60], [3, 2, 1, "Rome", "2025-05-02 09:00:00", "completed", 2, 40],
                      [4, 3, 1, "Rome", "2025-05-02 09:00:00", "completed", 2, 50], [5, 1, 1, "Bern", "2025-05-02 09:00:00", "completed", 2, 64], [6, 3, None, "Oslo", "2025-05-02 09:00:00", "no_driver", None, None]]}],
     wrong=[("Shows only one rider when two are equal.", "WITH s AS (SELECT city, rider_id, SUM(fare) t FROM trips WHERE status = 'completed' GROUP BY 1, 2), k AS (SELECT *, ROW_NUMBER() OVER (PARTITION BY city ORDER BY t DESC, rider_id) z, SUM(t) OVER (PARTITION BY city) c FROM s) SELECT k.city, r.name, t, ROUND(100.0 * t / c, 1) FROM k JOIN riders r ON r.id = k.rider_id WHERE z = 1 ORDER BY 1, 2"),
            ("Uses the home city of the rider.", "WITH s AS (SELECT r.city, r.name, SUM(t.fare) t FROM trips t JOIN riders r ON r.id = t.rider_id WHERE t.status = 'completed' GROUP BY r.id), k AS (SELECT *, RANK() OVER (PARTITION BY city ORDER BY t DESC) z, SUM(t) OVER (PARTITION BY city) c FROM s) SELECT city, name, t, ROUND(100.0 * t / c, 1) FROM k WHERE z = 1 ORDER BY 1, 2"),
            ("Takes the largest single fare.", "SELECT t.city, r.name, MAX(t.fare), 0 FROM trips t JOIN riders r ON r.id = t.rider_id WHERE t.status = 'completed' GROUP BY t.city ORDER BY 1, 2")])
