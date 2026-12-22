"""The SQL practice question bank.

Statements are written for this app around well-known interview patterns.
Company tags say where a pattern is commonly reported, not an official source.

Every question has a reference query, which is also the answer key: the
expected result is whatever it returns on each dataset variant. A question with
`ordered=True` must say its full sort order, tie-break included; the tests
read the tables backwards to prove that the statement determines every answer.
"""
from __future__ import annotations

from dataclasses import dataclass
from textwrap import dedent

TOPICS: list[tuple[str, str]] = [
    ("sql-basics", "SELECT & Filtering"),
    ("sql-aggregation", "Aggregation & GROUP BY"),
    ("sql-joins", "Joins"),
    ("sql-subqueries", "Subqueries & EXISTS"),
    ("sql-sets", "UNION & Set Operations"),
    ("sql-case", "CASE & Pivoting"),
    ("sql-dates", "Dates & Time"),
    ("sql-strings", "Strings & Cleaning"),
    ("sql-ranking", "Window Functions: Ranking"),
    ("sql-running", "Window Functions: Running & LAG"),
    ("sql-cte", "CTEs & Recursion"),
    ("sql-analytics", "Product Analytics"),
]


@dataclass(frozen=True)
class Question:
    id: str
    topic: str
    title: str
    difficulty: str
    tags: tuple[str, ...]
    companies: tuple[str, ...]
    dataset: str
    statement: str
    solution: str
    hint: str
    ordered: bool


_DIFFICULTY = {"E": "Easy", "M": "Medium", "H": "Hard"}
QUESTIONS: list[Question] = []


def _add(topic: str, title: str, difficulty: str, tags: str, companies: str, dataset: str, statement: str, solution: str,
         hint: str, ordered: bool = False) -> None:
    n = sum(1 for q in QUESTIONS if q.topic == topic) + 1
    QUESTIONS.append(Question(
        id=f"{topic}-{n}", topic=topic, title=title, difficulty=_DIFFICULTY[difficulty],
        tags=tuple(t.strip() for t in tags.split(",")), companies=tuple(c.strip() for c in companies.split(",")),
        dataset=dataset, statement=" ".join(statement.split()), solution=dedent(solution).strip(), hint=" ".join(hint.split()),
        ordered=ordered,
    ))


# ── SELECT & Filtering ───────────────────────────────────────────────────────
T = "sql-basics"
_add(T, "Employees Earning Above 90,000", "E", "WHERE, ORDER BY", "Amazon, Oracle, Infosys", "company",
     """Return the name and salary of every employee who earns more than 90000. Sort by salary, highest first, then by
     name.""",
     """
     SELECT name, salary
     FROM employees
     WHERE salary > 90000
     ORDER BY salary DESC, name
     """, "Each sort key has its own direction: DESC applies only to the column it follows.", ordered=True)
_add(T, "Customers in Mumbai or London", "E", "IN, ORDER BY", "Amazon, Adobe, TCS", "shop",
     "Return the name and city of customers who live in Mumbai or London, sorted by name.",
     """
     SELECT name, city
     FROM customers
     WHERE city IN ('Mumbai', 'London')
     ORDER BY name
     """, "IN is shorter than two equality checks joined with OR.", ordered=True)
_add(T, "Employees Without a Department", "E", "NULL", "Google, Microsoft, Wipro", "company",
     "Return the name of every employee who is not assigned to a department.",
     """
     SELECT name
     FROM employees
     WHERE dept_id IS NULL
     """, "Nothing is ever equal to NULL, so = NULL finds no rows.")
_add(T, "Cities We Serve", "E", "DISTINCT, NULL", "Uber, Amazon, Accenture", "shop",
     "List each city that has at least one customer once, in alphabetical order. Leave out missing cities.",
     """
     SELECT DISTINCT city
     FROM customers
     WHERE city IS NOT NULL
     ORDER BY city
     """, "DISTINCT keeps NULL as a value of its own, so filter it out.", ordered=True)
_add(T, "Second Page of a Price List", "E", "LIMIT, OFFSET", "Shopify, Amazon, Flipkart", "shop",
     """A shop page shows five products at a time, most expensive first; products with the same price are sorted by id.
     Return the id, name and price of the products on page 2.""",
     """
     SELECT id, name, price
     FROM products
     ORDER BY price DESC, id
     LIMIT 5 OFFSET 5
     """, "Skip the first page with OFFSET.", ordered=True)
_add(T, "Mid-Range Products, No Books", "E", "BETWEEN, AND", "Walmart, Amazon, Cognizant", "shop",
     "Return the name and price of products that cost from 50 to 200 (both included) and are not in the Books category.",
     """
     SELECT name, price
     FROM products
     WHERE price BETWEEN 50 AND 200
       AND category <> 'Books'
     """, "BETWEEN includes both ends.")
_add(T, "Mixing AND with OR", "E", "AND, OR, Precedence", "Microsoft, Oracle, Capgemini", "company",
     """Return the name, dept_id and salary of employees who work in department 1 or department 2 and earn at least
     100000. The salary rule applies to both departments.""",
     """
     SELECT name, dept_id, salary
     FROM employees
     WHERE (dept_id = 1 OR dept_id = 2)
       AND salary >= 100000
     """, "AND binds tighter than OR. Use parentheses, or IN.")
_add(T, "Trips Not Driven by Driver 3", "M", "NULL, Three-valued logic", "Uber, Lyft, Google", "rides",
     """Return the id of every trip that was not driven by driver 3. Trips that never got a driver (driver_id is NULL)
     count as not driven by driver 3.""",
     """
     SELECT id
     FROM trips
     WHERE driver_id <> 3
        OR driver_id IS NULL
     """, "NULL <> 3 is unknown, not true, so those rows disappear unless you ask for them.")

# ── Aggregation & GROUP BY ───────────────────────────────────────────────────
T = "sql-aggregation"
_add(T, "Orders per Status", "E", "COUNT, GROUP BY", "Amazon, Shopify, TCS", "shop",
     "Return each order status with its number of orders.",
     """
     SELECT status, COUNT(*) AS orders
     FROM orders
     GROUP BY status
     """, "One row per status means GROUP BY status.")
_add(T, "Headcount and Average Salary", "E", "COUNT, AVG, GROUP BY", "Amazon, Microsoft, Oracle", "company",
     """For each dept_id, return the number of employees and their average salary rounded to 2 decimals. Ignore employees
     without a department.""",
     """
     SELECT dept_id, COUNT(*) AS headcount, ROUND(AVG(salary), 2) AS avg_salary
     FROM employees
     WHERE dept_id IS NOT NULL
     GROUP BY dept_id
     """, "GROUP BY makes a group for NULL too, so filter it out before grouping.")
_add(T, "Customers With at Least Five Orders", "E", "HAVING, COUNT", "Amazon, Walmart, Flipkart", "shop",
     "Return customer_id and the number of orders for customers who placed five or more orders, whatever the order status.",
     """
     SELECT customer_id, COUNT(*) AS orders
     FROM orders
     GROUP BY customer_id
     HAVING COUNT(*) >= 5
     """, "WHERE filters rows before grouping; HAVING filters the groups.")
_add(T, "Price Range per Category", "E", "MIN, MAX", "Walmart, Amazon, Accenture", "shop",
     "For each category return the cheapest price, the highest price and the difference between them.",
     """
     SELECT category, MIN(price) AS cheapest, MAX(price) AS dearest, MAX(price) - MIN(price) AS spread
     FROM products
     GROUP BY category
     """, "You can do arithmetic on aggregates.")
_add(T, "Revenue per Category", "M", "SUM, Joins", "Amazon, Walmart, Meta", "shop",
     """Return each category with its revenue from completed orders. Revenue is quantity times the unit_price paid on the
     order, which can differ from today's product price. Sort by revenue, highest first, then by category.""",
     """
     SELECT p.category, SUM(oi.quantity * oi.unit_price) AS revenue
     FROM order_items oi
     JOIN orders o ON o.id = oi.order_id
     JOIN products p ON p.id = oi.product_id
     WHERE o.status = 'completed'
     GROUP BY p.category
     ORDER BY revenue DESC, p.category
     """, "Join three tables, filter on the order status, then sum quantity * unit_price.", ordered=True)
_add(T, "Average Order Value", "M", "AVG of SUM", "Shopify, Amazon, DoorDash", "shop",
     """Return one number: the average total of a completed order, rounded to 2 decimals. An order's total is the sum of
     quantity times unit_price over its items.""",
     """
     SELECT ROUND(AVG(total), 2) AS avg_order_value
     FROM (
       SELECT o.id, SUM(oi.quantity * oi.unit_price) AS total
       FROM orders o
       JOIN order_items oi ON oi.order_id = o.id
       WHERE o.status = 'completed'
       GROUP BY o.id
     ) AS order_totals
     """, "Averaging the items gives the wrong answer. Total each order first, then average the totals.")
_add(T, "Monthly Active Buyers", "M", "COUNT DISTINCT, Dates", "Amazon, Meta, Airbnb", "shop",
     """For each month with completed orders, return the month as YYYY-MM and how many different customers placed one,
     sorted by month.""",
     """
     SELECT strftime('%Y-%m', order_date) AS month, COUNT(DISTINCT customer_id) AS buyers
     FROM orders
     WHERE status = 'completed'
     GROUP BY month
     ORDER BY month
     """, "A customer with three orders in a month still counts once.", ordered=True)
_add(T, "Contributors and Total Hours per Project", "M", "LEFT JOIN, COALESCE", "Atlassian, Microsoft, IBM", "company",
     """For every project, including those nobody works on, return its name, the number of people on it and the total
     hours. Show 0, not NULL, for a project without people.""",
     """
     SELECT p.name, COUNT(m.employee_id) AS people, COALESCE(SUM(m.hours), 0) AS hours
     FROM projects p
     LEFT JOIN project_members m ON m.project_id = p.id
     GROUP BY p.id, p.name
     """, "After a LEFT JOIN, COUNT(*) counts the empty row as 1. Count a column of the right table.")

# ── Joins ────────────────────────────────────────────────────────────────────
T = "sql-joins"
_add(T, "Employees With Their Department", "E", "LEFT JOIN", "Amazon, Google, Infosys", "company",
     """Return each employee's name and department name. Keep employees without a department and show NULL for their
     department.""",
     """
     SELECT e.name, d.name AS department
     FROM employees e
     LEFT JOIN departments d ON d.id = e.dept_id
     """, "An inner join drops employees who have no match.")
_add(T, "Customers Who Never Ordered", "E", "Anti join", "Amazon, Apple, Adobe", "shop",
     "Return the names of customers who have never placed an order.",
     """
     SELECT c.name
     FROM customers c
     LEFT JOIN orders o ON o.customer_id = c.id
     WHERE o.id IS NULL
     """, "LEFT JOIN and keep the rows where the right side is missing, or use NOT EXISTS.")
_add(T, "Employees Earning More Than Their Manager", "E", "Self join", "Amazon, Microsoft, Bloomberg", "company",
     "Return the name of each employee whose salary is higher than their manager's salary.",
     """
     SELECT e.name
     FROM employees e
     JOIN employees m ON m.id = e.manager_id
     WHERE e.salary > m.salary
     """, "Join the table to itself: one copy for employees, one for managers.")
_add(T, "Departments With No Employees", "E", "Anti join", "Google, Oracle, Wipro", "company",
     "Return the names of departments that have no employees.",
     """
     SELECT d.name
     FROM departments d
     LEFT JOIN employees e ON e.dept_id = d.id
     WHERE e.id IS NULL
     """, "Careful with NOT IN here: employees.dept_id contains a NULL.")
_add(T, "Products Without a Completed Sale", "M", "Anti join, Join order", "Amazon, Walmart, eBay", "shop",
     """Return the id and name of products that never appear in a completed order. A product that was only in cancelled or
     returned orders belongs in the result.""",
     """
     SELECT p.id, p.name
     FROM products p
     WHERE NOT EXISTS (
       SELECT 1
       FROM order_items oi
       JOIN orders o ON o.id = oi.order_id
       WHERE oi.product_id = p.id
         AND o.status = 'completed'
     )
     """, "Putting status = 'completed' in the outer WHERE of a LEFT JOIN removes the very rows you want.")
_add(T, "Colleagues Hired in the Same Year", "M", "Self join, Pairs", "Google, Meta, Bloomberg", "company",
     """Return every pair of employees in the same department who were hired in the same calendar year, as two names. List
     each pair once, with the employee who has the lower id first.""",
     """
     SELECT a.name AS first_employee, b.name AS second_employee
     FROM employees a
     JOIN employees b
       ON b.dept_id = a.dept_id
      AND b.id > a.id
      AND strftime('%Y', b.hire_date) = strftime('%Y', a.hire_date)
     """, "Joining on a.id < b.id removes self-pairs and mirrored pairs in one go.")
_add(T, "Complete Department Roster", "M", "FULL OUTER JOIN", "Oracle, Microsoft, IBM", "company",
     """Return department name and employee name for every match, plus departments without employees (employee is NULL) and
     employees without a department (department is NULL).""",
     """
     SELECT d.name AS department, e.name AS employee
     FROM departments d
     FULL OUTER JOIN employees e ON e.dept_id = d.id
     """, "A FULL OUTER JOIN keeps the unmatched rows of both sides.")
_add(T, "Mutual Follows", "M", "Self join", "Meta, X, LinkedIn", "app",
     """Two users are mutuals when each follows the other. Return the usernames of every mutual pair once, with the user
     who has the lower id first.""",
     """
     SELECT ua.username AS user_a, ub.username AS user_b
     FROM follows f
     JOIN follows g ON g.follower_id = f.followee_id AND g.followee_id = f.follower_id
     JOIN users ua ON ua.id = f.follower_id
     JOIN users ub ON ub.id = f.followee_id
     WHERE f.follower_id < f.followee_id
     """, "Join follows to itself with the two columns swapped.")
_add(T, "Customers Who Bought From Every Category", "H", "Relational division", "Amazon, Google, Walmart", "shop",
     """Return the names of customers whose completed orders include at least one product from every category that exists
     in products.""",
     """
     SELECT c.name
     FROM customers c
     JOIN orders o ON o.customer_id = c.id AND o.status = 'completed'
     JOIN order_items oi ON oi.order_id = o.id
     JOIN products p ON p.id = oi.product_id
     GROUP BY c.id, c.name
     HAVING COUNT(DISTINCT p.category) = (SELECT COUNT(DISTINCT category) FROM products)
     """, "Count the distinct categories per customer and compare with the total number of categories.")

# ── Subqueries & EXISTS ──────────────────────────────────────────────────────
T = "sql-subqueries"
_add(T, "Above the Company Average", "E", "Scalar subquery", "Amazon, Microsoft, TCS", "company",
     "Return the name and salary of employees who earn more than the average salary of all employees.",
     """
     SELECT name, salary
     FROM employees
     WHERE salary > (SELECT AVG(salary) FROM employees)
     """, "An aggregate cannot sit directly in WHERE. Compute it in a subquery.")
_add(T, "Second Highest Salary", "M", "Scalar subquery, NULL", "Amazon, Google, Microsoft, Apple", "company",
     """Return the second highest distinct salary as one value. If two people share the top salary, the answer is the next
     lower amount. The result must be one row holding NULL if there is no second salary.""",
     """
     SELECT MAX(salary) AS second_highest
     FROM employees
     WHERE salary < (SELECT MAX(salary) FROM employees)
     """, "The second highest is the highest of everything below the highest.")
_add(T, "Above Their Department's Average", "M", "Correlated subquery", "Amazon, Google, Oracle", "company",
     "Return the name, dept_id and salary of employees who earn more than the average of their own department.",
     """
     SELECT e.name, e.dept_id, e.salary
     FROM employees e
     WHERE e.salary > (
       SELECT AVG(x.salary) FROM employees x WHERE x.dept_id = e.dept_id
     )
     """, "The inner query refers to the outer row's department.")
_add(T, "Highest Paid in Each Department", "M", "Tuple IN, Ties", "Amazon, Microsoft, Meta", "company",
     """Return department name, employee name and salary for the best-paid employee of each department. If several people
     share the top salary, return all of them.""",
     """
     SELECT d.name AS department, e.name AS employee, e.salary
     FROM employees e
     JOIN departments d ON d.id = e.dept_id
     WHERE (e.dept_id, e.salary) IN (
       SELECT dept_id, MAX(salary) FROM employees GROUP BY dept_id
     )
     """, "Find each department's maximum first, then look up who earns it.")
_add(T, "Returned Something, Never Cancelled", "M", "EXISTS, NOT EXISTS", "Amazon, Shopify, eBay", "shop",
     "Return the names of customers with at least one returned order and no cancelled orders.",
     """
     SELECT c.name
     FROM customers c
     WHERE EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.id AND o.status = 'returned')
       AND NOT EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.id AND o.status = 'cancelled')
     """, "Two independent yes/no questions about the customer: one EXISTS and one NOT EXISTS.")
_add(T, "Latest Order per Customer", "M", "Groupwise maximum", "Amazon, Uber, Walmart", "shop",
     """For each customer who has ordered, return customer_id, order id and order_date of their most recent order. If two
     orders share the latest date, take the one with the higher id.""",
     """
     SELECT o.customer_id, o.id AS order_id, o.order_date
     FROM orders o
     WHERE NOT EXISTS (
       SELECT 1
       FROM orders n
       WHERE n.customer_id = o.customer_id
         AND (n.order_date > o.order_date OR (n.order_date = o.order_date AND n.id > o.id))
     )
     """, "The latest order is the one for which no newer order exists. ROW_NUMBER works too.")
_add(T, "Department With the Largest Payroll", "M", "HAVING, Subquery", "Oracle, Amazon, SAP", "company",
     """Return the name and total salary of the department with the largest payroll. Return every department that ties for
     first place.""",
     """
     SELECT d.name, SUM(e.salary) AS payroll
     FROM departments d
     JOIN employees e ON e.dept_id = d.id
     GROUP BY d.id, d.name
     HAVING SUM(e.salary) = (
       SELECT MAX(total) FROM (SELECT SUM(salary) AS total FROM employees WHERE dept_id IS NOT NULL GROUP BY dept_id) AS t
     )
     """, "ORDER BY ... LIMIT 1 would hide a tie. Compare each total with the maximum total.")
_add(T, "Customers Who Outspend the Average", "H", "Nested aggregation", "Amazon, Meta, Stripe", "shop",
     """Spend is quantity times unit_price over a customer's completed orders. Return the name and spend of customers who
     spent more than the average spend of customers with at least one completed order.""",
     """
     WITH spend AS (
       SELECT o.customer_id, SUM(oi.quantity * oi.unit_price) AS total
       FROM orders o
       JOIN order_items oi ON oi.order_id = o.id
       WHERE o.status = 'completed'
       GROUP BY o.customer_id
     )
     SELECT c.name, s.total AS spend
     FROM spend s
     JOIN customers c ON c.id = s.customer_id
     WHERE s.total > (SELECT AVG(total) FROM spend)
     """, "You need the per-customer totals twice, which is what a CTE is for.")

# ── UNION & Set Operations ───────────────────────────────────────────────────
T = "sql-sets"
_add(T, "One List of Drivers and Riders", "E", "UNION ALL", "Uber, Lyft, Ola", "rides",
     """Return one list of everyone on the platform with two columns: name and role, where role is 'driver' or
     'rider'.""",
     """
     SELECT name, 'driver' AS role FROM drivers
     UNION ALL
     SELECT name, 'rider' AS role FROM riders
     """, "Add the role as a constant in each half. The two halves need the same number of columns.")
_add(T, "Every City on the Platform", "E", "UNION", "Uber, Lyft, Airbnb", "rides",
     "Return every city that appears for a driver or a rider, once each, in alphabetical order.",
     """
     SELECT city FROM drivers
     UNION
     SELECT city FROM riders
     ORDER BY city
     """, "UNION removes duplicates, UNION ALL keeps them. ORDER BY goes once, at the end.", ordered=True)
_add(T, "Users Who Both Post and Like", "E", "INTERSECT", "Meta, X, Reddit", "app",
     "Return the ids of users who have written at least one post and liked at least one post.",
     """
     SELECT user_id FROM posts
     INTERSECT
     SELECT user_id FROM likes
     """, "INTERSECT keeps the values found in both queries, without duplicates.")
_add(T, "Logged In but Never Posted", "E", "EXCEPT", "Meta, LinkedIn, Reddit", "app",
     "Return the ids of users who have logged in at least once but have never written a post.",
     """
     SELECT user_id FROM logins
     EXCEPT
     SELECT user_id FROM posts
     """, "EXCEPT keeps the rows of the first query that are missing from the second (Oracle calls it MINUS).")
_add(T, "Connections per User", "M", "UNION, Aggregation", "Meta, LinkedIn, Snap", "app",
     """A user's connections are the different people they follow or are followed by. Someone who does both counts once.
     Return user_id and the number of connections for users with at least one.""",
     """
     SELECT user_id, COUNT(*) AS connections
     FROM (
       SELECT follower_id AS user_id, followee_id AS other_id FROM follows
       UNION
       SELECT followee_id, follower_id FROM follows
     ) AS links
     GROUP BY user_id
     """, "Turn every follow into two rows, one per direction, and let UNION remove the repeats.")
_add(T, "Active in January or February, Not Both", "M", "EXCEPT, UNION, Symmetric difference", "Meta, Netflix, Spotify", "app",
     "Return the ids of users who logged in during January 2025 or during February 2025, but not in both months.",
     """
     WITH jan AS (
       SELECT DISTINCT user_id FROM logins WHERE login_date >= '2025-01-01' AND login_date < '2025-02-01'
     ),
     feb AS (
       SELECT DISTINCT user_id FROM logins WHERE login_date >= '2025-02-01' AND login_date < '2025-03-01'
     )
     SELECT user_id FROM (SELECT user_id FROM jan EXCEPT SELECT user_id FROM feb)
     UNION
     SELECT user_id FROM (SELECT user_id FROM feb EXCEPT SELECT user_id FROM jan)
     """, "Take January minus February, and February minus January. Wrap each EXCEPT in a subquery before the UNION.")
_add(T, "Category Report With a Total Row", "M", "UNION ALL, Totals", "Amazon, Walmart, Deloitte", "shop",
     """Return each product category and its number of products, sorted by category, followed by one last row with the
     label 'TOTAL' and the number of all products.""",
     """
     SELECT label, products
     FROM (
       SELECT category AS label, COUNT(*) AS products, 0 AS is_total FROM products GROUP BY category
       UNION ALL
       SELECT 'TOTAL', COUNT(*), 1 FROM products
     ) AS report
     ORDER BY is_total, label
     """, "A helper column that is 1 only for the total row keeps it last. (Other databases offer ROLLUP.)", ordered=True)
_add(T, "League Table From Match Results", "H", "UNION ALL, CASE", "Google, Amazon, ESPN", "classics",
     """A win gives 3 points, a draw 1, a defeat 0. For each team that has played, return team, matches played, points and
     goal difference (goals scored minus conceded). Sort by points, then goal difference, both highest first, then by team
     name.""",
     """
     WITH results AS (
       SELECT home_team AS team, home_goals AS scored, away_goals AS conceded FROM matches
       UNION ALL
       SELECT away_team, away_goals, home_goals FROM matches
     )
     SELECT team,
            COUNT(*) AS played,
            SUM(CASE WHEN scored > conceded THEN 3 WHEN scored = conceded THEN 1 ELSE 0 END) AS points,
            SUM(scored - conceded) AS goal_difference
     FROM results
     GROUP BY team
     ORDER BY points DESC, goal_difference DESC, team
     """, "First give every match two rows, one from each team's point of view. UNION would lose identical results.",
     ordered=True)

# ── CASE & Pivoting ──────────────────────────────────────────────────────────
T = "sql-case"
_add(T, "Salary Bands", "E", "CASE", "Amazon, IBM, Cognizant", "company",
     """Return each employee's name and a band: 'low' below 60000, 'mid' from 60000 up to but not including 100000, and
     'high' from 100000.""",
     """
     SELECT name,
            CASE WHEN salary < 60000 THEN 'low'
                 WHEN salary < 100000 THEN 'mid'
                 ELSE 'high' END AS band
     FROM employees
     """, "CASE takes the first branch that is true, so the second test does not need a lower bound.")
_add(T, "Electronics First", "E", "CASE in ORDER BY", "Shopify, Amazon, Flipkart", "shop",
     """Return category, name and price of all products with the Electronics category first and the other categories after
     it in alphabetical order. Within a category sort by price, highest first, then by name.""",
     """
     SELECT category, name, price
     FROM products
     ORDER BY CASE WHEN category = 'Electronics' THEN 0 ELSE 1 END, category, price DESC, name
     """, "ORDER BY accepts any expression, including CASE.", ordered=True)
_add(T, "Order Statuses as Columns", "M", "Pivot, SUM CASE", "Amazon, Microsoft, Deloitte", "shop",
     """For each month of order_date (YYYY-MM) return the number of completed, cancelled and returned orders in three
     separate columns, in that order. Show 0 where there are none. Sort by month.""",
     """
     SELECT strftime('%Y-%m', order_date) AS month,
            SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed,
            SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END) AS cancelled,
            SUM(CASE WHEN status = 'returned' THEN 1 ELSE 0 END) AS returned
     FROM orders
     GROUP BY month
     ORDER BY month
     """, "One SUM(CASE ...) per output column turns rows into columns.", ordered=True)
_add(T, "Cancellation Rate by City", "M", "Conditional rate", "Uber, Lyft, Ola", "rides",
     """For each trip city return the percentage of requested trips that were cancelled by the rider or by the driver,
     rounded to 2 decimals (for example 12.5). Trips with status no_driver count as requested but not as cancelled.""",
     """
     SELECT city,
            ROUND(100.0 * SUM(CASE WHEN status IN ('cancelled_by_rider', 'cancelled_by_driver') THEN 1 ELSE 0 END) / COUNT(*), 2)
              AS cancellation_pct
     FROM trips
     GROUP BY city
     """, "Multiply by 100.0, not 100: dividing two integers drops the decimals.")
_add(T, "Swap Neighbouring Seats", "M", "CASE, Odd and even", "Amazon, Google, Bloomberg", "classics",
     """Students sit on seats numbered 1, 2, 3 and so on without gaps. Swap every two neighbours (1 with 2, 3 with 4, ...).
     If the number of seats is odd, the last student stays. Return seat id and student, sorted by id.""",
     """
     SELECT CASE WHEN id % 2 = 0 THEN id - 1
                 WHEN id = (SELECT MAX(id) FROM seats) THEN id
                 ELSE id + 1 END AS id,
            student
     FROM seats
     ORDER BY 1
     """, "Change the ids, not the names: odd goes up, even goes down, and the last odd one stays.", ordered=True)
_add(T, "Quarterly Revenue Pivot", "M", "Pivot, Dates", "Amazon, Walmart, Microsoft", "shop",
     """For each category with completed sales between 2024-07-01 and 2025-06-30, return four revenue columns: Q3 2024, Q4
     2024, Q1 2025 and Q2 2025 (calendar quarters). Revenue is quantity times unit_price of completed orders; show 0 for a
     quarter without sales.""",
     """
     SELECT p.category,
            SUM(CASE WHEN o.order_date BETWEEN '2024-07-01' AND '2024-09-30' THEN oi.quantity * oi.unit_price ELSE 0 END) AS q3_2024,
            SUM(CASE WHEN o.order_date BETWEEN '2024-10-01' AND '2024-12-31' THEN oi.quantity * oi.unit_price ELSE 0 END) AS q4_2024,
            SUM(CASE WHEN o.order_date BETWEEN '2025-01-01' AND '2025-03-31' THEN oi.quantity * oi.unit_price ELSE 0 END) AS q1_2025,
            SUM(CASE WHEN o.order_date BETWEEN '2025-04-01' AND '2025-06-30' THEN oi.quantity * oi.unit_price ELSE 0 END) AS q2_2025
     FROM order_items oi
     JOIN orders o ON o.id = oi.order_id AND o.status = 'completed'
     JOIN products p ON p.id = oi.product_id
     WHERE o.order_date BETWEEN '2024-07-01' AND '2025-06-30'
     GROUP BY p.category
     """, "The same SUM(CASE ...) idea, with a date range as the condition and an amount as the value.")
_add(T, "Share of Pro Users by Country", "M", "AVG CASE", "Netflix, Spotify, Meta", "app",
     "For each country return the number of users and the percentage of them on the pro plan, rounded to 2 decimals.",
     """
     SELECT country,
            COUNT(*) AS users,
            ROUND(100.0 * AVG(CASE WHEN plan = 'pro' THEN 1.0 ELSE 0.0 END), 2) AS pro_pct
     FROM users
     GROUP BY country
     """, "The average of a 1/0 flag is a share.")
_add(T, "Driver Activity Labels", "M", "CASE, LEFT JOIN", "Uber, DoorDash, Lyft", "rides",
     """For every driver return name, number of completed trips, and a label: 'inactive' for 0 completed trips, 'casual' for
     1 to 5, 'regular' for 6 or more.""",
     """
     SELECT d.name,
            COUNT(t.id) AS completed_trips,
            CASE WHEN COUNT(t.id) = 0 THEN 'inactive'
                 WHEN COUNT(t.id) <= 5 THEN 'casual'
                 ELSE 'regular' END AS label
     FROM drivers d
     LEFT JOIN trips t ON t.driver_id = d.id AND t.status = 'completed'
     GROUP BY d.id, d.name
     """, "Put the status condition in ON, not WHERE, or inactive drivers disappear.")

# ── Dates & Time ─────────────────────────────────────────────────────────────
T = "sql-dates"
_add(T, "Orders in the First Quarter", "E", "Date range", "Amazon, Shopify, Infosys", "shop",
     "Return the number of orders placed in the first quarter of 2025 (January to March), whatever their status.",
     """
     SELECT COUNT(*) AS orders
     FROM orders
     WHERE order_date >= '2025-01-01' AND order_date < '2025-04-01'
     """, "A half-open range (>= start, < next start) stays right even when the column has a time part.")
_add(T, "Signups per Month", "E", "Month bucket", "Meta, Airbnb, Adobe", "shop",
     "Return each signup month as YYYY-MM with the number of customers who signed up, sorted by month.",
     """
     SELECT strftime('%Y-%m', signup_date) AS month, COUNT(*) AS signups
     FROM customers
     GROUP BY month
     ORDER BY month
     """, "Turn the date into its month, then group by that.", ordered=True)
_add(T, "Warmer Than the Day Before", "E", "Self join, Date arithmetic", "Amazon, Google, Adobe", "classics",
     """Return the day of each reading that was warmer than the reading of the previous calendar day. Some days are missing
     from the table; a day without a reading for the day before does not qualify.""",
     """
     SELECT w.day
     FROM weather w
     JOIN weather y ON y.day = date(w.day, '-1 day')
     WHERE w.temperature > y.temperature
     """, "The previous row is not always yesterday. Match on the date itself.")
_add(T, "Weekday or Weekend Trips", "M", "Day of week, CASE", "Uber, Lyft, DoorDash", "rides",
     """Group completed trips into 'weekend' (Saturday and Sunday) and 'weekday'. Return the group, the number of trips and
     the average fare rounded to 2 decimals.""",
     """
     SELECT CASE WHEN strftime('%w', requested_at) IN ('0', '6') THEN 'weekend' ELSE 'weekday' END AS day_type,
            COUNT(*) AS trips,
            ROUND(AVG(fare), 2) AS avg_fare
     FROM trips
     WHERE status = 'completed'
     GROUP BY day_type
     """, "strftime('%w', d) returns the weekday as text, from '0' (Sunday) to '6' (Saturday).")
_add(T, "Full Years of Service", "M", "Age calculation", "Oracle, SAP, IBM", "company",
     """Return each employee's name and the number of full years they have worked as of 2025-06-30. Someone hired on
     2020-07-01 has 4 full years.""",
     """
     SELECT name,
            strftime('%Y', '2025-06-30') - strftime('%Y', hire_date)
              - (strftime('%m-%d', '2025-06-30') < strftime('%m-%d', hire_date)) AS years
     FROM employees
     """, "Subtract the years, then take one off if this year's anniversary has not come yet.")
_add(T, "Days Between First and Second Order", "M", "ROW_NUMBER, Date difference", "Amazon, DoorDash, Instacart", "shop",
     """For each customer with at least two orders (any status), return customer_id and the number of days between their
     first and second order. Two orders on the same day are 0 days apart.""",
     """
     WITH numbered AS (
       SELECT customer_id, order_date, ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY order_date, id) AS n
       FROM orders
     )
     SELECT a.customer_id, CAST(julianday(b.order_date) - julianday(a.order_date) AS INTEGER) AS days
     FROM numbered a
     JOIN numbered b ON b.customer_id = a.customer_id AND b.n = 2
     WHERE a.n = 1
     """, "Number each customer's orders, then join number 1 to number 2.")
_add(T, "Missing Days in the Weather Log", "M", "Recursive calendar", "Google, Amazon, Palantir", "classics",
     "Return every date between the first and the last reading in weather that has no reading, in date order.",
     """
     WITH RECURSIVE calendar(day) AS (
       SELECT MIN(day) FROM weather
       UNION ALL
       SELECT date(day, '+1 day') FROM calendar WHERE day < (SELECT MAX(day) FROM weather)
     )
     SELECT day
     FROM calendar
     WHERE day NOT IN (SELECT day FROM weather)
     ORDER BY day
     """, "You cannot select rows that do not exist. Generate a calendar, then remove the days you have.", ordered=True)
_add(T, "Busiest Hour per City", "H", "Hour bucket, RANK", "Uber, Lyft, Grab", "rides",
     """For each trip city return the hour of day (0 to 23) with the most trip requests, counting every status, and the
     number of requests in that hour across all days. If hours tie, return all of them.""",
     """
     WITH hourly AS (
       SELECT city, CAST(strftime('%H', requested_at) AS INTEGER) AS hour, COUNT(*) AS requests
       FROM trips
       GROUP BY city, hour
     ),
     ranked AS (
       SELECT hourly.*, RANK() OVER (PARTITION BY city ORDER BY requests DESC) AS place
       FROM hourly
     )
     SELECT city, hour, requests
     FROM ranked
     WHERE place = 1
     """, "Count per city and hour first, then rank the hours inside each city.")

# ── Strings & Cleaning ───────────────────────────────────────────────────────
T = "sql-strings"
_add(T, "Customers per Email Domain", "E", "SUBSTR, INSTR", "Google, Amazon, Salesforce", "shop",
     "Return each email domain (the part after @) and its number of customers.",
     """
     SELECT substr(email, instr(email, '@') + 1) AS domain, COUNT(*) AS customers
     FROM customers
     GROUP BY domain
     """, "Find the position of @ and take everything after it.")
_add(T, "Names Starting With a Vowel", "E", "SUBSTR, IN", "Amazon, IBM, Infosys", "shop",
     "Return the names of customers whose name starts with a vowel (A, E, I, O or U).",
     """
     SELECT name
     FROM customers
     WHERE substr(name, 1, 1) IN ('A', 'E', 'I', 'O', 'U')
     """, "Test the first character, or use five LIKE patterns.")
_add(T, "Surname First", "M", "INSTR, UPPER", "Oracle, Accenture, Deloitte", "company",
     """Every employee name is one first name, a space and one last name. Return the names as 'LASTNAME, Firstname', with
     the last name in capitals (for example 'KIM, Hana').""",
     """
     SELECT upper(substr(name, instr(name, ' ') + 1)) || ', ' || substr(name, 1, instr(name, ' ') - 1) AS formatted
     FROM employees
     """, "Split at the position of the space. || joins text.")
_add(T, "Products per Category as a List", "M", "GROUP_CONCAT, STRING_AGG", "Amazon, Microsoft, Snowflake", "shop",
     """For each category return the names of its products in one text value, in alphabetical order and separated by a comma
     and a space.""",
     """
     SELECT category, group_concat(name, ', ' ORDER BY name) AS products
     FROM products
     GROUP BY category
     """, "GROUP_CONCAT (STRING_AGG in PostgreSQL) takes its own ORDER BY inside the brackets.")
_add(T, "Phone Numbers, Digits Only", "M", "REPLACE", "Twilio, Amazon, Salesforce", "classics",
     """Phone numbers in contacts mix digits with spaces, hyphens, brackets and plus signs. Return contact id and the
     number with only its digits. Leave out contacts without a phone number.""",
     """
     SELECT id,
            replace(replace(replace(replace(replace(phone, ' ', ''), '-', ''), '(', ''), ')', ''), '+', '') AS digits
     FROM contacts
     WHERE phone IS NOT NULL
     """, "Nest one REPLACE per unwanted character.")
_add(T, "Duplicate Email Addresses", "M", "LOWER, TRIM, HAVING", "Amazon, Google, Salesforce", "classics",
     """Two contacts have the same email if the addresses match after removing outer spaces and ignoring upper and lower
     case. Return each email that is used more than once, trimmed and in lower case, and how many contacts use it. Ignore
     missing emails.""",
     """
     SELECT lower(trim(email)) AS email, COUNT(*) AS contacts
     FROM contacts
     WHERE email IS NOT NULL
     GROUP BY lower(trim(email))
     HAVING COUNT(*) > 1
     """, "Clean the value first, then group by the cleaned value.")
_add(T, "Find Invalid Emails", "M", "LIKE, NULL", "Google, HubSpot, Mailchimp", "classics",
     """After trimming outer spaces, an email is valid if it has exactly one @ with at least one character before it, a dot
     somewhere after the @ with at least one character between the @ and the dot and after the dot, and no spaces. Return
     id and the original email of contacts whose email is present but not valid.""",
     """
     SELECT id, email
     FROM contacts
     WHERE email IS NOT NULL
       AND NOT (
         trim(email) LIKE '_%@_%._%'
         AND trim(email) NOT LIKE '%@%@%'
         AND trim(email) NOT LIKE '% %'
       )
     """, "In LIKE, _ is exactly one character and % is any number of them. Describe a valid email, then negate it.")
_add(T, "Keep One Row per Contact", "H", "Deduplication, ROW_NUMBER", "Amazon, Meta, Salesforce", "classics",
     """Contacts with the same email (after trimming and ignoring case) are the same person. Return id and full_name of the
     contacts to keep: the lowest id of each email, plus every contact without an email. Sort by id.""",
     """
     WITH numbered AS (
       SELECT id, full_name, email,
              ROW_NUMBER() OVER (PARTITION BY lower(trim(email)) ORDER BY id) AS copy
       FROM contacts
     )
     SELECT id, full_name
     FROM numbered
     WHERE copy = 1 OR email IS NULL
     ORDER BY id
     """, "Number the copies of each cleaned email and keep number 1. PARTITION BY puts all NULLs together.", ordered=True)

# ── Window Functions: Ranking ────────────────────────────────────────────────
T = "sql-ranking"
_add(T, "Rank Salaries Without Gaps", "E", "DENSE_RANK", "Amazon, Microsoft, Oracle", "company",
     """Return name, salary and the salary's rank, with 1 for the highest. Equal salaries share a rank, and the next lower
     salary gets the next number, without gaps. Sort by rank, then name.""",
     """
     SELECT name, salary, DENSE_RANK() OVER (ORDER BY salary DESC) AS salary_rank
     FROM employees
     ORDER BY salary_rank, name
     """, "RANK leaves gaps after a tie, DENSE_RANK does not, ROW_NUMBER ignores ties.", ordered=True)
_add(T, "First Order of Each Customer", "M", "ROW_NUMBER", "Amazon, Uber, Shopify", "shop",
     """Return customer_id, order id and order_date of each customer's first order. If several orders share the first date,
     take the lowest order id.""",
     """
     SELECT customer_id, id AS order_id, order_date
     FROM (
       SELECT orders.*, ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY order_date, id) AS n
       FROM orders
     ) AS numbered
     WHERE n = 1
     """, "A window function cannot be used in WHERE, so number the rows in a subquery.")
_add(T, "Top Three Salaries per Department", "H", "DENSE_RANK, PARTITION BY", "Amazon, Google, Meta, Microsoft", "company",
     """Return department name, employee name and salary for everyone whose salary is one of the three highest distinct
     salaries in their department.""",
     """
     WITH ranked AS (
       SELECT e.*, DENSE_RANK() OVER (PARTITION BY dept_id ORDER BY salary DESC) AS place
       FROM employees e
     )
     SELECT d.name AS department, r.name AS employee, r.salary
     FROM ranked r
     JOIN departments d ON d.id = r.dept_id
     WHERE r.place <= 3
     """, "Three distinct salaries, not three people: which ranking function counts distinct values?")
_add(T, "Best Seller in Each Category", "M", "RANK, Aggregation", "Amazon, Walmart, Etsy", "shop",
     """For each category with completed sales return category, product name and units sold (sum of quantity in completed
     orders) of the product that sold the most units. Return all products that tie.""",
     """
     WITH sold AS (
       SELECT p.category, p.name, SUM(oi.quantity) AS units,
              RANK() OVER (PARTITION BY p.category ORDER BY SUM(oi.quantity) DESC) AS place
       FROM order_items oi
       JOIN orders o ON o.id = oi.order_id AND o.status = 'completed'
       JOIN products p ON p.id = oi.product_id
       GROUP BY p.id, p.category, p.name
     )
     SELECT category, name, units
     FROM sold
     WHERE place = 1
     """, "Windows are computed after GROUP BY, so you can rank by SUM(quantity) directly.")
_add(T, "Salary Quartiles", "M", "NTILE", "Goldman Sachs, Amazon, Deloitte", "company",
     """Split all employees into four groups of nearly equal size by salary, highest first, breaking ties by id. Return name
     and group number (1 is the best paid quarter), sorted by group, then id.""",
     """
     SELECT name, quartile
     FROM (
       SELECT id, name, NTILE(4) OVER (ORDER BY salary DESC, id) AS quartile
       FROM employees
     ) AS split
     ORDER BY quartile, id
     """, "NTILE(4) deals the ordered rows into four buckets.", ordered=True)
_add(T, "Share of the Department Payroll", "M", "SUM OVER", "Oracle, Amazon, SAP", "company",
     """For each employee with a department return name, dept_id and the percentage of the department's total salary that
     goes to them, rounded to 2 decimals.""",
     """
     SELECT name, dept_id, ROUND(100.0 * salary / SUM(salary) OVER (PARTITION BY dept_id), 2) AS pct
     FROM employees
     WHERE dept_id IS NOT NULL
     """, "SUM(...) OVER (PARTITION BY ...) puts the group total beside every row without collapsing rows.")
_add(T, "Second Highest Salary per Department", "M", "DENSE_RANK, LEFT JOIN", "Amazon, Google, Adobe", "company",
     """For every department, including empty ones, return its name and its second highest distinct salary. Show NULL if the
     department has fewer than two distinct salaries.""",
     """
     WITH ranked AS (
       SELECT DISTINCT dept_id, salary, DENSE_RANK() OVER (PARTITION BY dept_id ORDER BY salary DESC) AS place
       FROM employees
     )
     SELECT d.name, r.salary AS second_salary
     FROM departments d
     LEFT JOIN ranked r ON r.dept_id = d.id AND r.place = 2
     """, "Start from departments and LEFT JOIN the rows ranked 2. Two people can share that rank, so remove duplicates.")
_add(T, "Median Salary", "H", "ROW_NUMBER, COUNT OVER", "Google, Amazon, Meta", "company",
     """Return the median salary of all employees as one value. With an even number of employees it is the average of the
     two middle salaries. Solve it without a built-in MEDIAN.""",
     """
     WITH ordered AS (
       SELECT salary, ROW_NUMBER() OVER (ORDER BY salary, id) AS n, COUNT(*) OVER () AS total
       FROM employees
     )
     SELECT AVG(salary) AS median_salary
     FROM ordered
     WHERE n IN ((total + 1) / 2, (total + 2) / 2)
     """, "For an odd count, (n+1)/2 and (n+2)/2 are the same row; for an even count they are the two middle rows.")
_add(T, "Top Customer of Every Month", "H", "RANK, CTE", "Amazon, Shopify, Stripe", "shop",
     """For each month (YYYY-MM) with completed orders return the month, the customer name and the amount spent by the
     customer who spent the most in completed orders that month. Return all customers who tie. Sort by month, then name.""",
     """
     WITH monthly AS (
       SELECT strftime('%Y-%m', o.order_date) AS month, o.customer_id, SUM(oi.quantity * oi.unit_price) AS spend
       FROM orders o
       JOIN order_items oi ON oi.order_id = o.id
       WHERE o.status = 'completed'
       GROUP BY month, o.customer_id
     ),
     ranked AS (
       SELECT monthly.*, RANK() OVER (PARTITION BY month ORDER BY spend DESC) AS place
       FROM monthly
     )
     SELECT r.month, c.name, r.spend
     FROM ranked r
     JOIN customers c ON c.id = r.customer_id
     WHERE r.place = 1
     ORDER BY r.month, c.name
     """, "Aggregate to one row per month and customer, rank inside the month, then keep rank 1.", ordered=True)

# ── Window Functions: Running & LAG ──────────────────────────────────────────
T = "sql-running"
_add(T, "Daily Price Change", "E", "LAG", "Bloomberg, Goldman Sachs, Robinhood", "finance",
     """For each ticker and trade_date return the closing price and the change from that ticker's previous trading day. The
     first day of a ticker has NULL. Sort by ticker, then trade_date.""",
     """
     SELECT ticker, trade_date, close,
            close - LAG(close) OVER (PARTITION BY ticker ORDER BY trade_date) AS change
     FROM stock_prices
     ORDER BY ticker, trade_date
     """, "LAG reads the previous row of the partition.", ordered=True)
_add(T, "Running Account Balance", "M", "SUM OVER, Running total", "PayPal, Stripe, JPMorgan", "finance",
     """Amounts are positive for money in and negative for money out, and every account starts at 0. For each transaction
     return account_id, transaction id and the balance after it. Process an account's transactions by txn_date, then id.
     Sort the result by account_id, txn_date and id.""",
     """
     SELECT account_id, id, SUM(amount) OVER (PARTITION BY account_id ORDER BY txn_date, id) AS balance
     FROM transactions
     ORDER BY account_id, txn_date, id
     """, "With ORDER BY, SUM() OVER adds up to the current row. Include id, or same-day rows are added together.",
     ordered=True)
_add(T, "Three-Day Moving Average", "M", "ROWS BETWEEN", "Bloomberg, Citadel, Amazon", "finance",
     """For each ticker and trade_date return the average close of that trading day and the two trading days before it,
     rounded to 2 decimals. The first two days of a ticker use the days available. Sort by ticker, then trade_date.""",
     """
     SELECT ticker, trade_date,
            ROUND(AVG(close) OVER (
              PARTITION BY ticker ORDER BY trade_date ROWS BETWEEN 2 PRECEDING AND CURRENT ROW
            ), 2) AS moving_avg
     FROM stock_prices
     ORDER BY ticker, trade_date
     """, "The frame is 2 PRECEDING to CURRENT ROW: three rows in total.", ordered=True)
_add(T, "Month-over-Month Revenue Growth", "M", "LAG, Growth rate", "Amazon, Meta, Stripe", "shop",
     """For each month (YYYY-MM) with completed orders return the month, its revenue (quantity times unit_price) and the
     percentage change from the previous month in the result, rounded to 2 decimals. The first month has NULL. Sort by
     month.""",
     """
     WITH monthly AS (
       SELECT strftime('%Y-%m', o.order_date) AS month, SUM(oi.quantity * oi.unit_price) AS revenue
       FROM orders o
       JOIN order_items oi ON oi.order_id = o.id
       WHERE o.status = 'completed'
       GROUP BY month
     )
     SELECT month, revenue,
            ROUND(100.0 * (revenue - LAG(revenue) OVER (ORDER BY month)) / LAG(revenue) OVER (ORDER BY month), 2) AS growth_pct
     FROM monthly
     ORDER BY month
     """, "Growth is (this - previous) / previous.", ordered=True)
_add(T, "Days Since the Previous Order", "M", "LAG, Date difference", "Amazon, Instacart, DoorDash", "shop",
     """For each order (any status) return the order id, customer_id and the number of days since the same customer's
     previous order, or NULL for their first. Orders on the same date are taken in id order.""",
     """
     SELECT id, customer_id,
            CAST(julianday(order_date)
                 - julianday(LAG(order_date) OVER (PARTITION BY customer_id ORDER BY order_date, id)) AS INTEGER) AS days
     FROM orders
     """, "LAG the date inside each customer, then subtract.")
_add(T, "Numbers Repeated Three Times in a Row", "M", "LAG, Consecutive rows", "Amazon, Google, Apple", "classics",
     """Read the logs table in id order. Ids increase but can have gaps. Return each number that appears in at least three
     rows in a row, once.""",
     """
     SELECT DISTINCT num
     FROM (
       SELECT num, LAG(num, 1) OVER (ORDER BY id) AS previous, LAG(num, 2) OVER (ORDER BY id) AS before_previous
       FROM logs
     ) AS l
     WHERE num = previous AND num = before_previous
     """, "Joining on id + 1 breaks at the gaps. LAG looks at rows, not ids.")
_add(T, "Record Closing Prices", "M", "MAX OVER, Frame", "Robinhood, Bloomberg, Two Sigma", "finance",
     """A record is a close strictly higher than every earlier close of the same ticker. A ticker's first day is a record
     too. Return ticker, trade_date and close of all records, sorted by ticker, then trade_date.""",
     """
     SELECT ticker, trade_date, close
     FROM (
       SELECT stock_prices.*,
              MAX(close) OVER (
                PARTITION BY ticker ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
              ) AS best_before
       FROM stock_prices
     ) AS p
     WHERE best_before IS NULL OR close > best_before
     ORDER BY ticker, trade_date
     """, "End the frame at 1 PRECEDING so that today is not compared with itself.", ordered=True)
_add(T, "Products Behind 80% of Revenue", "H", "Cumulative sum, Pareto", "Amazon, Walmart, McKinsey", "shop",
     """Order products by revenue from completed orders (quantity times unit_price), highest first, ties by product id. Walk
     down the list and keep products until those kept make up at least 80% of all completed revenue; the product that
     reaches 80% is included. Return product id, name and revenue in that order.""",
     """
     WITH revenue AS (
       SELECT p.id, p.name, SUM(oi.quantity * oi.unit_price) AS revenue
       FROM order_items oi
       JOIN orders o ON o.id = oi.order_id AND o.status = 'completed'
       JOIN products p ON p.id = oi.product_id
       GROUP BY p.id, p.name
     ),
     running AS (
       SELECT revenue.*,
              SUM(revenue) OVER (ORDER BY revenue DESC, id) AS so_far,
              SUM(revenue) OVER () AS total
       FROM revenue
     )
     SELECT id, name, revenue
     FROM running
     WHERE (so_far - revenue) * 100 < total * 80
     ORDER BY revenue DESC, id
     """, "Keep a product while the running total before it is still below 80%.", ordered=True)

# ── CTEs & Recursion ─────────────────────────────────────────────────────────
T = "sql-cte"
_add(T, "Generate a Number Series", "E", "Recursive CTE", "Google, Snowflake, Oracle", "classics",
     "Without reading any table, return the numbers 1 to 20 and their squares, sorted by the number.",
     """
     WITH RECURSIVE numbers(n) AS (
       SELECT 1
       UNION ALL
       SELECT n + 1 FROM numbers WHERE n < 20
     )
     SELECT n, n * n AS square
     FROM numbers
     ORDER BY n
     """, "Start with SELECT 1, add n + 1 in the second half, and stop with a WHERE.", ordered=True)
_add(T, "Big Spenders and Their Orders", "M", "CTE, Fan-out", "Amazon, Shopify, Stripe", "shop",
     """Return name, number of completed orders and amount spent (quantity times unit_price) for customers who spent at
     least 1500 in completed orders. An order with three items is still one order.""",
     """
     WITH order_totals AS (
       SELECT o.id, o.customer_id, SUM(oi.quantity * oi.unit_price) AS total
       FROM orders o
       JOIN order_items oi ON oi.order_id = o.id
       WHERE o.status = 'completed'
       GROUP BY o.id, o.customer_id
     )
     SELECT c.name, COUNT(*) AS orders, SUM(t.total) AS spend
     FROM order_totals t
     JOIN customers c ON c.id = t.customer_id
     GROUP BY c.id, c.name
     HAVING SUM(t.total) >= 1500
     """, "Joining items multiplies the order rows. Reduce to one row per order first.")
_add(T, "Levels of the Org Chart", "M", "Recursive CTE, Hierarchy", "Microsoft, Amazon, Workday", "company",
     """The CEO (employee 1) is level 1, direct reports are level 2, and so on. Return name and level for everyone in the
     CEO's reporting tree. An employee without a manager who is not the CEO is not in the tree. Sort by level, then name.""",
     """
     WITH RECURSIVE tree AS (
       SELECT id, name, 1 AS level FROM employees WHERE id = 1
       UNION ALL
       SELECT e.id, e.name, t.level + 1
       FROM employees e
       JOIN tree t ON e.manager_id = t.id
     )
     SELECT name, level
     FROM tree
     ORDER BY level, name
     """, "Begin with the CEO, then keep joining employees whose manager is already in the tree.", ordered=True)
_add(T, "Everyone Under a Manager", "M", "Recursive CTE", "Google, Amazon, SAP", "company",
     "Return the id and name of all direct and indirect reports of employee 2, not including employee 2.",
     """
     WITH RECURSIVE reports AS (
       SELECT id, name FROM employees WHERE manager_id = 2
       UNION ALL
       SELECT e.id, e.name
       FROM employees e
       JOIN reports r ON e.manager_id = r.id
     )
     SELECT id, name
     FROM reports
     """, "Start the recursion with the direct reports so that the manager is left out.")
_add(T, "Orders per Day, Including Quiet Days", "M", "Calendar, LEFT JOIN", "Amazon, Airbnb, Uber", "shop",
     """Return all 31 days of January 2025 (YYYY-MM-DD) with the number of orders placed on each, whatever the status. Days
     without orders show 0. Sort by day.""",
     """
     WITH RECURSIVE calendar(day) AS (
       SELECT '2025-01-01'
       UNION ALL
       SELECT date(day, '+1 day') FROM calendar WHERE day < '2025-01-31'
     )
     SELECT c.day, COUNT(o.id) AS orders
     FROM calendar c
     LEFT JOIN orders o ON o.order_date = c.day
     GROUP BY c.day
     ORDER BY c.day
     """, "Build the calendar first and LEFT JOIN the orders to it.", ordered=True)
_add(T, "Reporting Line as Text", "H", "Recursive CTE, Path", "Microsoft, Workday, Oracle", "company",
     """For everyone in the CEO's reporting tree (the CEO is employee 1) return id and the chain of names from the CEO down
     to that person, joined with ' > '. The CEO's own chain is just their name.""",
     """
     WITH RECURSIVE chain AS (
       SELECT id, name AS path FROM employees WHERE id = 1
       UNION ALL
       SELECT e.id, c.path || ' > ' || e.name
       FROM employees e
       JOIN chain c ON e.manager_id = c.id
     )
     SELECT id, path
     FROM chain
     """, "Carry the path along: each step adds ' > ' and the next name.")
_add(T, "Cost of Each Manager's Whole Team", "H", "Recursive CTE, Aggregation", "Amazon, Google, SAP", "company",
     """For every employee who manages someone, return their name, the number of direct and indirect reports and the total
     salary of those reports. The manager's own salary is not included.""",
     """
     WITH RECURSIVE below AS (
       SELECT manager_id AS boss_id, id, salary FROM employees WHERE manager_id IS NOT NULL
       UNION ALL
       SELECT b.boss_id, e.id, e.salary
       FROM below b
       JOIN employees e ON e.manager_id = b.id
     )
     SELECT m.name, COUNT(*) AS team_size, SUM(b.salary) AS team_cost
     FROM below b
     JOIN employees m ON m.id = b.boss_id
     GROUP BY m.id, m.name
     """, "Keep the boss's id fixed while the recursion walks down, then group by the boss.")
_add(T, "People You May Know", "H", "CTE, NOT IN", "Meta, LinkedIn, X", "app",
     """Suggest accounts to user 1: users followed by someone user 1 follows, but not user 1 and not anyone user 1 already
     follows. Return the suggested user_id and how many of user 1's followees follow them.""",
     """
     WITH mine AS (
       SELECT followee_id FROM follows WHERE follower_id = 1
     )
     SELECT f.followee_id AS user_id, COUNT(*) AS followed_by
     FROM follows f
     WHERE f.follower_id IN (SELECT followee_id FROM mine)
       AND f.followee_id <> 1
       AND f.followee_id NOT IN (SELECT followee_id FROM mine)
     GROUP BY f.followee_id
     """, "Name the set 'people user 1 follows' once, then use it twice.")

# ── Product Analytics ────────────────────────────────────────────────────────
T = "sql-analytics"
_add(T, "Daily Active Users", "E", "DAU, GROUP BY", "Meta, Snap, Netflix", "app",
     """Return each login_date in January 2025 with the number of users who logged in, sorted by date. Leave out days without
     logins.""",
     """
     SELECT login_date, COUNT(DISTINCT user_id) AS active_users
     FROM logins
     WHERE login_date >= '2025-01-01' AND login_date < '2025-02-01'
     GROUP BY login_date
     ORDER BY login_date
     """, "Filter the month, then count users per day.", ordered=True)
_add(T, "Day-1 Retention", "M", "Retention, LEFT JOIN", "Meta, Duolingo, Snap", "app",
     """Return one number: the percentage of all users who logged in on the day right after their signup_date, rounded to 2
     decimals.""",
     """
     SELECT ROUND(100.0 * COUNT(l.user_id) / COUNT(*), 2) AS day1_retention_pct
     FROM users u
     LEFT JOIN logins l ON l.user_id = u.id AND l.login_date = date(u.signup_date, '+1 day')
     """, "LEFT JOIN the login of the next day: COUNT(l.user_id) counts the matches, COUNT(*) counts everyone.")
_add(T, "Purchase Funnel Totals", "M", "Funnel, COUNT DISTINCT", "Amazon, Airbnb, Booking", "app",
     """Return one row with three numbers: how many different users have a 'view' event, an 'add_to_cart' event and a
     'purchase' event. The order of a user's events does not matter here.""",
     """
     SELECT COUNT(DISTINCT CASE WHEN event_type = 'view' THEN user_id END) AS viewed,
            COUNT(DISTINCT CASE WHEN event_type = 'add_to_cart' THEN user_id END) AS added,
            COUNT(DISTINCT CASE WHEN event_type = 'purchase' THEN user_id END) AS purchased
     FROM events
     """, "CASE without ELSE gives NULL, and COUNT ignores NULL.")
_add(T, "Repeat Purchase Rate", "M", "Rate, HAVING", "Amazon, Instacart, Shopify", "shop",
     """Among customers with at least one completed order, return the percentage who have two or more completed orders,
     rounded to 2 decimals.""",
     """
     WITH buyers AS (
       SELECT customer_id, COUNT(*) AS orders
       FROM orders
       WHERE status = 'completed'
       GROUP BY customer_id
     )
     SELECT ROUND(100.0 * SUM(CASE WHEN orders >= 2 THEN 1 ELSE 0 END) / COUNT(*), 2) AS repeat_pct
     FROM buyers
     """, "Count orders per customer first. The rate is over customers, not orders.")
_add(T, "Ordered Funnel: View, Cart, Purchase", "H", "Funnel, Sequence", "Meta, Airbnb, Amazon", "app",
     """Return the ids of users who completed the funnel in order: a 'view', then a later 'add_to_cart', then a later
     'purchase' ('later' means a greater event_time). Other events may come in between.""",
     """
     SELECT DISTINCT v.user_id
     FROM events v
     JOIN events c ON c.user_id = v.user_id AND c.event_type = 'add_to_cart' AND c.event_time > v.event_time
     JOIN events p ON p.user_id = c.user_id AND p.event_type = 'purchase' AND p.event_time > c.event_time
     WHERE v.event_type = 'view'
     """, "Join events to itself twice, each time asking for a later event of the next type.")
_add(T, "Longest Login Streak", "H", "Gaps and islands", "Duolingo, Meta, LinkedIn", "app",
     """A streak is a run of consecutive calendar days with a login. Return each user_id with logins and the length in days
     of their longest streak.""",
     """
     WITH islands AS (
       SELECT user_id,
              julianday(login_date) - ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY login_date) AS island
       FROM logins
     ),
     streaks AS (
       SELECT user_id, island, COUNT(*) AS days
       FROM islands
       GROUP BY user_id, island
     )
     SELECT user_id, MAX(days) AS longest_streak
     FROM streaks
     GROUP BY user_id
     """, "Date minus row number stays the same while the days are consecutive, so it can serve as a group key.")
_add(T, "Count Sessions With a 30-Minute Gap", "H", "Sessionization, LAG", "Google, Meta, Amplitude", "app",
     """A user's new session starts with their first event and whenever more than 30 minutes have passed since their previous
     event. Exactly 30 minutes is still the same session. Return user_id and the number of sessions for each user with
     events.""",
     """
     WITH gaps AS (
       SELECT user_id,
              strftime('%s', event_time)
                - strftime('%s', LAG(event_time) OVER (PARTITION BY user_id ORDER BY event_time, id)) AS seconds
       FROM events
     )
     SELECT user_id, SUM(CASE WHEN seconds IS NULL OR seconds > 30 * 60 THEN 1 ELSE 0 END) AS sessions
     FROM gaps
     GROUP BY user_id
     """, "Flag the events that start a session, then add up the flags. Compare in whole seconds, not fractions of a day.")
_add(T, "Monthly Cohort Retention", "H", "Cohorts, Dates", "Meta, Netflix, Spotify", "app",
     """A user's cohort is their signup month (YYYY-MM). For each cohort and each number of calendar months since signup (0
     is the signup month itself), return the cohort, the month number and how many of its users logged in during that month.
     Leave out combinations without logins. Sort by cohort, then month number.""",
     """
     WITH activity AS (
       SELECT DISTINCT
              u.id,
              strftime('%Y-%m', u.signup_date) AS cohort,
              (strftime('%Y', l.login_date) - strftime('%Y', u.signup_date)) * 12
                + strftime('%m', l.login_date) - strftime('%m', u.signup_date) AS month_number
       FROM users u
       JOIN logins l ON l.user_id = u.id
     )
     SELECT cohort, month_number, COUNT(*) AS active_users
     FROM activity
     GROUP BY cohort, month_number
     ORDER BY cohort, month_number
     """, "Months apart = 12 * year difference + month difference. Count each user once per month.", ordered=True)
_add(T, "Rolling Seven-Day Active Users", "H", "Rolling window, Self join", "Meta, Snap, Netflix", "app",
     """For each date that has logins, return the date and the number of different users who logged in during the seven
     calendar days ending on that date. Sort by date.""",
     """
     WITH days AS (
       SELECT DISTINCT login_date FROM logins
     )
     SELECT d.login_date, COUNT(DISTINCT l.user_id) AS weekly_active_users
     FROM days d
     JOIN logins l ON l.login_date BETWEEN date(d.login_date, '-6 days') AND d.login_date
     GROUP BY d.login_date
     ORDER BY d.login_date
     """, "COUNT(DISTINCT ...) is not allowed as a window function. Join each date to the seven days before it instead.",
     ordered=True)

BY_ID: dict[str, Question] = {q.id: q for q in QUESTIONS}
