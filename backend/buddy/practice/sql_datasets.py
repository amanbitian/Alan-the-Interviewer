"""Practice datasets for SQL.

Each dataset is a schema plus a seeded generator. Seed 0 is the sample data the
user sees; answers are also checked on the `HIDDEN_SEEDS` variants, so a query
that hard-codes the sample's result does not pass. Generators keep the cases
that catch wrong queries: NULLs, ties, customers without orders, empty
departments. Money is stored as integers so sums and ties are exact.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import lru_cache
from random import Random
from typing import Any, Callable

HIDDEN_SEEDS = (1, 2, 3)

Tables = dict[str, list[tuple[Any, ...]]]

FIRST = ["Aarav", "Bella", "Carlos", "Diya", "Ethan", "Fatima", "George", "Hana", "Ivan", "Julia", "Kabir", "Lena",
         "Mateo", "Nora", "Omar", "Priya", "Quinn", "Rosa", "Samir", "Tara", "Uma", "Victor", "Wendy", "Xavier",
         "Yara", "Zane", "Anika", "Bruno", "Clara", "Dev"]
LAST = ["Shah", "Lopez", "Kim", "Patel", "Brown", "Khan", "Silva", "Tanaka", "Petrov", "Rossi", "Mehta", "Novak",
        "Garcia", "Olsen", "Haddad", "Rao", "Murphy", "Costa", "Ali", "Singh"]


def _people(r: Random, n: int) -> list[str]:
    firsts = r.sample(FIRST, n)
    return [f"{f} {r.choice(LAST)}" for f in firsts]


def _between(r: Random, start: date, end: date) -> date:
    return start + timedelta(days=r.randint(0, (end - start).days))


# ── company: employees and projects ──────────────────────────────────────────
COMPANY = """
CREATE TABLE departments (id INTEGER PRIMARY KEY, name TEXT NOT NULL, location TEXT NOT NULL);
CREATE TABLE employees (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, title TEXT NOT NULL,
  dept_id INTEGER REFERENCES departments(id), manager_id INTEGER REFERENCES employees(id),
  salary INTEGER NOT NULL, hire_date TEXT NOT NULL
);
CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT NOT NULL, budget INTEGER NOT NULL);
CREATE TABLE project_members (
  project_id INTEGER NOT NULL REFERENCES projects(id), employee_id INTEGER NOT NULL REFERENCES employees(id),
  hours INTEGER NOT NULL, PRIMARY KEY (project_id, employee_id)
);
"""


def _company(r: Random) -> Tables:
    departments = [(1, "Engineering", "Bengaluru"), (2, "Sales", "London"), (3, "Finance", "New York"),
                   (4, "Marketing", "London"), (5, "Legal", "Singapore")]
    size = r.randint(20, 24)
    names = _people(r, size)
    titles = {1: ["Engineer", "Senior Engineer"], 2: ["Account Executive", "Sales Manager"],
              3: ["Analyst", "Accountant"], 4: ["Designer", "Content Writer"]}
    employees: list[tuple[Any, ...]] = [(1, names[0], "CEO", None, None, 210000, "2015-03-02")]
    for i, dept in enumerate((1, 2, 3, 4), start=2):  # one head per department
        # Sometimes a head earns as much as the CEO, so the top salary is shared.
        pay = 210000 if dept == 3 and r.random() < 0.5 else r.randrange(120, 171, 10) * 1000
        employees.append((i, names[i - 1], "Head of " + departments[dept - 1][1], dept, 1, pay,
                          _between(r, date(2015, 6, 1), date(2019, 12, 31)).isoformat()))
    for i in range(6, size + 1):
        dept = r.choice([1, 1, 1, 2, 2, 3, 3, 4]) if i < size else None  # the newest joiner has no department yet
        in_dept = [e for e in employees if e[3] == dept and dept is not None]
        manager = r.choice(in_dept)[0] if in_dept else None
        employees.append((i, names[i - 1], r.choice(titles[dept]) if dept else "Contractor", dept, manager,
                          r.randrange(45, 136, 5) * 1000, _between(r, date(2018, 1, 1), date(2025, 5, 31)).isoformat()))
    projects = [(1, "Atlas", 250000), (2, "Beacon", 90000), (3, "Comet", 140000), (4, "Delta", 60000)]
    members = []
    for p in (1, 2, 3):  # Delta has not started
        for e in sorted(r.sample(range(2, size + 1), r.randint(4, 8))):
            members.append((p, e, r.randrange(10, 121, 10)))
    return {"departments": departments, "employees": employees, "projects": projects, "project_members": members}


# ── shop: customers, products and orders ─────────────────────────────────────
SHOP = """
CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL, city TEXT, signup_date TEXT NOT NULL);
CREATE TABLE products (id INTEGER PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL, price INTEGER NOT NULL);
CREATE TABLE orders (
  id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id),
  order_date TEXT NOT NULL, status TEXT NOT NULL
);
CREATE TABLE order_items (
  order_id INTEGER NOT NULL REFERENCES orders(id), product_id INTEGER NOT NULL REFERENCES products(id),
  quantity INTEGER NOT NULL, unit_price INTEGER NOT NULL, PRIMARY KEY (order_id, product_id)
);
"""
_PRODUCTS = [("Laptop", "Electronics", 900), ("Headphones", "Electronics", 120), ("Keyboard", "Electronics", 60),
             ("Monitor", "Electronics", 240), ("Desk", "Furniture", 310), ("Chair", "Furniture", 180),
             ("Lamp", "Furniture", 45), ("Novel", "Books", 15), ("Cookbook", "Books", 30), ("Atlas", "Books", 55),
             ("Running Shoes", "Sports", 95), ("Yoga Mat", "Sports", 25), ("Tennis Racket", "Sports", 120),
             ("Bookshelf", "Furniture", 150)]


def _shop(r: Random) -> Tables:
    n = 16
    cities = ["Mumbai", "London", "Berlin", "Toronto", "Austin", None]
    domains = ["gmail.com", "outlook.com", "acme.io"]
    customers = []
    for i, name in enumerate(_people(r, n), start=1):
        handle = name.lower().replace(" ", ".")
        customers.append((i, name, f"{handle}@{r.choice(domains)}", cities[(i - 1) % 6] if i <= 6 else r.choice(cities),
                          _between(r, date(2024, 1, 1), date(2024, 6, 30)).isoformat()))
    prices = r.sample(range(len(_PRODUCTS)), 2)  # two products had a price change since some orders
    products = [(i, name, cat, price) for i, (name, cat, price) in enumerate(_PRODUCTS, start=1)]
    buyers = list(range(1, n - 1))  # the last two customers never order
    dates = sorted(_between(r, date(2024, 7, 1), date(2025, 6, 30)) for _ in range(64))
    orders, items = [], []
    # Two customers with two orders on one day: one starts that way, one ends that way.
    dates[1], dates[-1] = dates[0], dates[-2]
    same_day = {1: buyers[1], 2: buyers[1], len(dates) - 1: buyers[2], len(dates): buyers[2]}
    returner, returned = buyers[-1], False  # returns something but never cancels
    for oid, day in enumerate(dates, start=1):
        customer = buyers[0] if oid % 7 == 0 else r.choice(buyers)  # one very frequent buyer
        customer = same_day.get(oid, customer)
        status = r.choice(["completed"] * 6 + ["cancelled", "returned"])
        if customer == returner:
            status, returned = ("completed" if returned else "returned"), True
        orders.append((oid, customer, day.isoformat(), status))
        # The frequent buyer also works through every category, so "bought from all" has an answer.
        picks = {(oid // 7 * 5) % 12 + 1} if oid % 7 == 0 else set()
        picks |= set(r.sample(range(1, 13), r.choice([1, 1, 2, 3])))
        if status != "completed" and r.random() < 0.6:
            picks.add(13)  # only ever in cancelled or returned orders; product 14 is never ordered
        for pid in sorted(picks):
            price = products[pid - 1][3]
            if pid - 1 in prices and day < date(2025, 1, 1):
                price = price * 4 // 5
            items.append((oid, pid, r.choice([1, 1, 1, 2, 3]), price))
    return {"customers": customers, "products": products, "orders": orders, "order_items": items}


# ── app: users, logins, events and follows ───────────────────────────────────
APP = """
CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT NOT NULL, country TEXT NOT NULL, plan TEXT NOT NULL, signup_date TEXT NOT NULL);
CREATE TABLE logins (user_id INTEGER NOT NULL REFERENCES users(id), login_date TEXT NOT NULL, PRIMARY KEY (user_id, login_date));
CREATE TABLE events (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), event_type TEXT NOT NULL, event_time TEXT NOT NULL);
CREATE TABLE follows (follower_id INTEGER NOT NULL REFERENCES users(id), followee_id INTEGER NOT NULL REFERENCES users(id), PRIMARY KEY (follower_id, followee_id));
CREATE TABLE posts (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), posted_at TEXT NOT NULL);
CREATE TABLE likes (user_id INTEGER NOT NULL REFERENCES users(id), post_id INTEGER NOT NULL REFERENCES posts(id), PRIMARY KEY (user_id, post_id));
"""


def _app(r: Random) -> Tables:
    n = 15
    users = []
    for i, first in enumerate(r.sample(FIRST, n), start=1):
        users.append((i, first.lower() + str(r.randint(10, 99)), r.choice(["IN", "US", "GB", "BR"]),
                      r.choice(["free", "free", "pro"]), _between(r, date(2025, 1, 1), date(2025, 2, 20)).isoformat()))
    logins: set[tuple[int, str]] = set()
    for uid, _, _, _, signup in users:
        start = date.fromisoformat(signup)
        logins.add((uid, signup))
        if r.random() < 0.55:
            logins.add((uid, (start + timedelta(days=1)).isoformat()))
        for _ in range(r.randint(0, 4)):  # bursts of consecutive days
            first_day = start + timedelta(days=r.randint(2, 75))
            for k in range(r.randint(1, 5)):
                logins.add((uid, (first_day + timedelta(days=k)).isoformat()))
    events = []
    for uid, _, _, _, signup in users[:-1]:  # the last user never does anything
        for _ in range(r.randint(1, 3)):  # visits
            at = datetime.fromisoformat(signup) + timedelta(days=r.randint(0, 25), minutes=r.randint(480, 1300))
            for step in r.choice([["view"], ["view", "view"], ["view", "add_to_cart"], ["view", "add_to_cart", "purchase"],
                                  ["add_to_cart", "view"], ["purchase"], ["view", "view", "add_to_cart", "purchase"]]):
                events.append((uid, step, at.strftime("%Y-%m-%d %H:%M:%S")))
                at += timedelta(minutes=r.choice([2, 5, 11, 29, 30, 31, 48]))
    events.sort(key=lambda e: (e[2], e[0]))
    follows = {(a, b) for a in range(1, n) for b in r.sample(range(1, n), 4) if a != b and r.random() < 0.7}
    follows |= {(1, 2), (2, 1), (2, 3), (3, 4)}
    posts = [(i, r.randint(1, 9), (datetime(2025, 3, 1) + timedelta(hours=r.randint(0, 700))).strftime("%Y-%m-%d %H:%M:%S"))
             for i in range(1, 23)]
    likes = {(r.randint(4, n - 1), r.randint(1, 22)) for _ in range(48)}
    return {"users": users, "logins": sorted(logins), "events": [(i, *e) for i, e in enumerate(events, start=1)],
            "follows": sorted(follows), "posts": posts, "likes": sorted(likes)}


# ── rides: drivers, riders and trips ─────────────────────────────────────────
RIDES = """
CREATE TABLE drivers (id INTEGER PRIMARY KEY, name TEXT NOT NULL, city TEXT NOT NULL, rating REAL);
CREATE TABLE riders (id INTEGER PRIMARY KEY, name TEXT NOT NULL, city TEXT NOT NULL);
CREATE TABLE trips (
  id INTEGER PRIMARY KEY, rider_id INTEGER NOT NULL REFERENCES riders(id), driver_id INTEGER REFERENCES drivers(id),
  city TEXT NOT NULL, requested_at TEXT NOT NULL, status TEXT NOT NULL, distance_km INTEGER, fare INTEGER
);
"""


def _rides(r: Random) -> Tables:
    cities = ["Delhi", "Lagos", "Lima"]
    names = _people(r, 20)
    drivers = [(i, names[i - 1], (cities + ["Oslo"])[(i - 1) % 4], r.choice([None, 4.1, 4.4, 4.7, 4.9])) for i in range(1, 9)]
    riders = [(i, names[7 + i], r.choice(cities + ["Cairo"])) for i in range(1, 13)]
    trips = []
    times = sorted(datetime(2025, 5, 1) + timedelta(days=r.randint(0, 30), hours=r.choice([7, 8, 8, 9, 13, 18, 18, 19, 23]),
                                                    minutes=r.randint(0, 59)) for _ in range(70))
    for i, at in enumerate(times, start=1):
        city = r.choice(cities)
        status = r.choice(["completed"] * 5 + ["cancelled_by_rider", "cancelled_by_driver", "no_driver"])
        here = [d[0] for d in drivers if d[2] == city]
        driver = None if status == "no_driver" else r.choice(here + here[:1])
        done = status == "completed"
        km = r.randint(2, 30) if done else None
        trips.append((i, r.randint(1, 11), driver, city, at.strftime("%Y-%m-%d %H:%M:%S"), status, km,
                      40 + 12 * km if done else None))
    return {"drivers": drivers, "riders": riders, "trips": trips}


# ── finance: accounts, transactions and stock prices ─────────────────────────
FINANCE = """
CREATE TABLE accounts (id INTEGER PRIMARY KEY, owner TEXT NOT NULL, type TEXT NOT NULL, opened_on TEXT NOT NULL);
CREATE TABLE transactions (
  id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL REFERENCES accounts(id),
  txn_date TEXT NOT NULL, category TEXT NOT NULL, amount INTEGER NOT NULL
);
CREATE TABLE stock_prices (ticker TEXT NOT NULL, trade_date TEXT NOT NULL, close INTEGER NOT NULL, PRIMARY KEY (ticker, trade_date));
"""


def _finance(r: Random) -> Tables:
    accounts = [(i, name, r.choice(["checking", "savings"]), _between(r, date(2023, 1, 1), date(2024, 12, 31)).isoformat())
                for i, name in enumerate(_people(r, 7), start=1)]
    txns = []
    for day in sorted(_between(r, date(2025, 1, 1), date(2025, 4, 30)) for _ in range(75)):
        category = r.choice(["salary", "groceries", "groceries", "rent", "travel", "refund"])
        size = {"salary": (1500, 4000), "groceries": (-180, -20), "rent": (-1200, -600), "travel": (-700, -60),
                "refund": (10, 120)}[category]
        txns.append((len(txns) + 1, r.randint(1, 6), day.isoformat(), category, r.randrange(size[0], size[1] + 1, 10)))
    prices = []
    for ticker, level in (("ACME", 120), ("GLOBX", 45), ("INITK", 300)):
        day = date(2025, 3, 3)
        for _ in range(18):
            while day.weekday() > 4:
                day += timedelta(days=1)
            prices.append((ticker, day.isoformat(), level))
            level = max(10, level + r.choice([-9, -5, -3, 0, 2, 4, 7, 10]))
            day += timedelta(days=1)
    return {"accounts": accounts, "transactions": txns, "stock_prices": prices}


# ── classics: small tables behind well-known questions ───────────────────────
CLASSICS = """
CREATE TABLE contacts (id INTEGER PRIMARY KEY, full_name TEXT NOT NULL, email TEXT, phone TEXT);
CREATE TABLE weather (day TEXT PRIMARY KEY, temperature INTEGER NOT NULL);
CREATE TABLE logs (id INTEGER PRIMARY KEY, num INTEGER NOT NULL);
CREATE TABLE seats (id INTEGER PRIMARY KEY, student TEXT NOT NULL);
CREATE TABLE matches (id INTEGER PRIMARY KEY, home_team TEXT NOT NULL, away_team TEXT NOT NULL, home_goals INTEGER NOT NULL, away_goals INTEGER NOT NULL);
"""


def _classics(r: Random) -> Tables:
    contacts: list[tuple[Any, ...]] = []
    for i, name in enumerate(_people(r, 14), start=1):
        email: Any = f"{name.split()[0].lower()}@{r.choice(['mail.com', 'work.co.uk', 'uni.edu'])}"
        if i in (5, 9):  # the same person again, typed differently
            email = r.choice([str.upper, lambda e: f"  {e} ", str.title])(contacts[r.randint(0, 3)][2].strip())
        elif i in (7, 11):
            email = None
        elif i in (6, 12, 13):
            email = r.choice(["no-at-sign.com", "two@@mail.com", "@mail.com", "user@localhost", "a b@mail.com"])
        digits = "".join(r.choice("0123456789") for _ in range(10))
        phone = r.choice([f"({digits[:3]}) {digits[3:6]}-{digits[6:]}", f"+1 {digits[:3]}-{digits[3:6]}-{digits[6:]}",
                          f"{digits[:3]} {digits[3:]}", digits, None])
        contacts.append((i, name, email, phone))
    day, weather, temperature = date(2025, 1, 1), [], 14
    for _ in range(22):
        weather.append((day.isoformat(), temperature))
        temperature += r.choice([-4, -2, -1, 0, 1, 3, 5])
        day += timedelta(days=r.choice([1, 1, 1, 1, 2, 3]))
    weather[7] = (weather[7][0], weather[6][1] + 3)
    num, logs, log_id = 1, [], 0
    for _ in range(26):
        log_id += r.choice([1, 1, 1, 2])  # ids have gaps
        num = num if r.random() < 0.55 else r.randint(1, 4)
        logs.append((log_id, num))
    seats = [(i, n.split()[0]) for i, n in enumerate(_people(r, 7 + r.randint(0, 1)), start=1)]
    teams = ["Ajax", "Boca", "Celtic", "Dynamo", "Everton"]
    pairs = [(a, b) for a in teams for b in teams if a != b]
    matches = [(i, a, b, r.choice([0, 1, 1, 2, 3]), r.choice([0, 0, 1, 2])) for i, (a, b) in enumerate(r.sample(pairs, 13), start=1)]
    return {"contacts": contacts, "weather": weather, "logs": logs, "seats": seats, "matches": matches}


# ── registry ─────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Dataset:
    id: str
    label: str
    blurb: str
    schema: str
    build: Callable[[Random], Tables]


DATASETS: dict[str, Dataset] = {d.id: d for d in (
    Dataset("company", "Company", "Departments, employees with managers, projects and hours.", COMPANY, _company),
    Dataset("shop", "Online shop", "Customers, products, orders and order items.", SHOP, _shop),
    Dataset("app", "Social app", "Users, logins, product events, follows, posts and likes.", APP, _app),
    Dataset("rides", "Ride sharing", "Drivers, riders and trips across cities.", RIDES, _rides),
    Dataset("finance", "Finance", "Accounts, signed transactions and daily stock prices.", FINANCE, _finance),
    Dataset("classics", "Classics", "Messy contacts, weather, logs, seats and football matches.", CLASSICS, _classics),
)}


@lru_cache(maxsize=64)
def tables(dataset_id: str, seed: int = 0) -> Tables:
    return DATASETS[dataset_id].build(Random(1000 + seed))


def _literal(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, (int, float)):
        return repr(value)
    return "'" + str(value).replace("'", "''") + "'"


def to_script(schema: str, data: Tables) -> str:
    parts = [schema.strip()]
    for table, rows in data.items():
        if rows:
            values = ",\n  ".join("(" + ", ".join(_literal(v) for v in row) + ")" for row in rows)
            parts.append(f"INSERT INTO {table} VALUES\n  {values};")
    # Rows may arrive in any order (a manager after a report), so check links at the end.
    return "BEGIN;\nPRAGMA defer_foreign_keys = ON;\n" + "\n".join(parts) + "\nCOMMIT;\n"


@lru_cache(maxsize=64)
def setup_script(dataset_id: str, seed: int = 0) -> str:
    """SQL that creates and fills one variant of a dataset."""
    return to_script(DATASETS[dataset_id].schema, tables(dataset_id, seed))
