from dsl import P, grid, nums


def square_ops(r):
    ops = []
    for _ in range(r.randint(2, 14)):
        ops.append([r.choice(["add", "add", "count"]), [r.randint(0, 3), r.randint(0, 3)]])
    return [ops]


P("rotate-image", 3, "arrays matrix", "rotate(matrix: list[list[int]]) -> None",
  gist="you get a square table of numbers and need to turn it by ninety degrees to the right, without a second table",
  text="You are given a square table of whole numbers with n rows and n columns. Turn it by 90 degrees clockwise. Change the given table in place and do not build a second one. The function returns nothing; the test reads the changed table.",
  limits=["n is between 1 and 200", "Constant extra memory"],
  ret="Nothing. The table itself must change.",
  facts=[("Is the table always square?", "Yes."), ("May I create a new table?", "Please change the given one in place.")],
  hints=["Take a small table. Where does the first row go?", "Can you reach the turn with two simpler moves, such as mirrors?"],
  trap=("Does not swap each pair of cells twice.", "Which cells do you visit when you swap rows with columns?"),
  follow=[("How would you turn it to the left?", "Swap rows with columns and then turn the order of the rows around."),
          ("What if the table is not square?", "In place is hard then. Build a new table with rows and columns swapped.")],
  vis=[[[[1, 2, 3], [4, 5, 6], [7, 8, 9]]], [[[1]]], [[[1, 2], [3, 4]]]],
  edge=[[[[1, 2, 3, 4], [5, 6, 7, 8], [9, 10, 11, 12], [13, 14, 15, 16]]], [[[0, 0], [0, 1]]], [[[-1, 2], [2, -1]]]],
  rnd=lambda r: (lambda n: [grid(r, n, n, range(-9, 10))])(r.randint(1, 5)), big="[[[r.randint(0, 99) for _ in range(200)] for _ in range(200)]]",
  brute="""
def rotate(matrix):
    n = len(matrix)
    new = [[0] * n for _ in range(n)]
    for r in range(n):
        for c in range(n):
            new[c][n - 1 - r] = matrix[r][c]
    for r in range(n):
        for c in range(n):
            matrix[r][c] = new[r][c]
""",
  js="""
function rotate(matrix) {
  const n = matrix.length;
  for (let r = 0; r < n; r++) for (let c = r + 1; c < n; c++) [matrix[r][c], matrix[c][r]] = [matrix[c][r], matrix[r][c]];
  for (const row of matrix) row.reverse();
}
""",
  wrong=[("Swaps every pair twice, so only the mirror is left.", "range(r + 1, n)", "range(n)"),
         ("Turns to the left.", "    for row in m:\n        row.reverse()", "    m.reverse()"),
         ("Builds a new table but does not change the given one.", "def rotate(m):\n    m = [list(row) for row in zip(*m[::-1])]\n    return m")])

P("spiral-matrix", 3, "arrays matrix simulation", "spiral_order(matrix: list[list[int]]) -> list[int]",
  gist="you get a table of numbers and need to read it in a spiral, from the outside to the inside",
  text="You are given a table of whole numbers. Start at the top left corner, go right, then down, then left, then up, and keep turning inward. Return all numbers in the order in which you visit them. Visit every cell once.",
  limits=["1 to 200 rows and 1 to 200 columns"],
  ret="A list with every number once, in spiral order.",
  facts=[("Is the table always square?", "No, rows and columns can differ."), ("In which direction do I start?", "To the right, from the top left corner.")],
  hints=["Split the walk into four straight parts. What changes after each part?", "Keep track of the borders of the part that you have not visited yet."],
  trap=("Does not read a single last row or column twice.", "What happens when only one row is left in the middle?"),
  follow=[("How would you fill a table with the numbers 1 to n in a spiral?", "The same walk, but write a counter instead of reading."),
          ("Can you do it with a direction and turns instead of borders?", "Yes, turn when the next cell is outside or already visited; that needs a visited mark.")],
  vis=[[[[1, 2, 3], [4, 5, 6], [7, 8, 9]]], [[[1, 2], [3, 4], [5, 6]]], [[[1, 2, 3, 4]]]], edge=[[[[1], [2], [3]]], [[[7]]], [[[1, 2, 3], [4, 5, 6]]], [[[1, 2, 3, 4], [5, 6, 7, 8], [9, 10, 11, 12]]]],
  rnd=lambda r: [grid(r, r.randint(1, 5), r.randint(1, 5), range(100))], big="[[[(i * 7 + j) % 10 for j in range(100)] for i in range(90)]]",
  brute="""
def spiral_order(matrix):
    rows, cols = len(matrix), len(matrix[0])
    seen, out = set(), []
    r = c = 0
    dr, dc = 0, 1
    while len(out) < rows * cols:
        out.append(matrix[r][c])
        seen.add((r, c))
        if not (0 <= r + dr < rows and 0 <= c + dc < cols) or (r + dr, c + dc) in seen:
            dr, dc = dc, -dr
        r, c = r + dr, c + dc
    return out
""",
  wrong=[("Reads a single middle row twice.", "        if top <= bottom:\n", "        if True:\n"),
         ("Reads a single middle column twice.", "        if left <= right:\n", "        if True:\n"),
         ("Works only for square tables.", "    left, right = 0, len(m[0]) - 1", "    left, right = 0, len(m) - 1")])

P("set-matrix-zeroes", 3, "arrays matrix", "set_zeroes(matrix: list[list[int]]) -> None",
  gist="wherever a table has a zero, its whole row and column must become zero, and you should do it in place",
  text="You are given a table of whole numbers. For every cell that is 0 at the start, set its whole row and its whole column to 0. Change the table in place. The function returns nothing; the test reads the changed table.",
  limits=["1 to 200 rows and 1 to 200 columns", "Try to use only constant extra memory"],
  ret="Nothing. The table itself must change.",
  facts=[("Do new zeros spread further?", "No. Only the zeros that are there at the start count."), ("Is the table always square?", "No.")],
  hints=["What goes wrong if you write zeros while you are still looking for zeros?", "You need to remember which rows and columns to clear. Is there room for that inside the table?"],
  trap=("Does not let new zeros spread, and handles zeros in the first row and first column.", "What happens when there is a zero in the first row?"),
  follow=[("How much extra memory does your first version use?", "One mark per row and per column. Using the first row and column of the table brings it down to constant."),
          ("What if the table is huge and stored on disk?", "Read it once to collect the rows and columns, then write it once, row by row.")],
  vis=[[[[1, 1, 1], [1, 0, 1], [1, 1, 1]]], [[[0, 1, 2, 0], [3, 4, 5, 2], [1, 3, 1, 5]]], [[[1, 2], [3, 4]]]],
  edge=[[[[0]]], [[[1, 0]]], [[[1], [0]]], [[[1, 2, 3], [0, 4, 5], [6, 7, 8]]], [[[1, 0, 3], [4, 5, 6], [7, 8, 9]]]],
  rnd=lambda r: [grid(r, r.randint(1, 5), r.randint(1, 5), [0, 1, 2, 3, 4, 5, 6, 7])], big="[[[int(r.random() > .0003) * 5 for _ in range(200)] for _ in range(200)]]",
  brute="""
def set_zeroes(matrix):
    zeros = [(r, c) for r, row in enumerate(matrix) for c, x in enumerate(row) if x == 0]
    for r in range(len(matrix)):
        for c in range(len(matrix[0])):
            if any(r == y or c == x for y, x in zeros):
                matrix[r][c] = 0
""",
  wrong=[("Clears while it is still searching, so zeros spread.", "def set_zeroes(m):\n    for r in range(len(m)):\n        for c in range(len(m[0])):\n            if m[r][c] == 0:\n                m[r] = [0] * len(m[0])\n                for row in m:\n                    row[c] = 0"),
         ("Forgets the zeros of the first column.", "    if first_col:\n        for r in range(rows):\n            m[r][0] = 0\n", ""),
         ("Clears only the rows.", "def set_zeroes(m):\n    for r, row in enumerate(m):\n        if 0 in row:\n            m[r] = [0] * len(row)")])

P("happy-number", 2, "math hashing", "is_happy(n: int) -> bool",
  gist="you replace a number by the sum of its squared digits again and again, and need to know if you ever reach one",
  text="Start with a positive whole number. Replace it by the sum of the squares of its digits, and repeat. If you reach 1, the number is happy. Some numbers go round in a loop for ever and never reach 1. Return true if n is happy.",
  limits=["n is between 1 and 2,147,483,647"],
  ret="True or false.",
  facts=[("How do I know that it never reaches 1?", "Then the values start to repeat."), ("Is 1 itself happy?", "Yes.")],
  hints=["Write down the first steps for a number such as 2. What do you notice?", "How can you find out that you are in a loop?"],
  trap=("Stops when a value comes back, instead of running for ever.", "What does your code do with a number that never reaches one?"),
  follow=[("Can you do it with constant memory?", "Use a slow and a fast walker, like in a linked list with a cycle."),
          ("Can the values grow without end?", "No. For large numbers the sum has far fewer digits, so the values soon stay below 243.")],
  vis=[[19], [2], [1]], why=["19 to 82 to 68 to 100 to 1"], edge=[[7], [4], [100], [1111111], [2147483647]], rnd=lambda r: [r.randint(1, 5000)], big="[1999999999]",
  brute="""
def is_happy(n):
    for _ in range(1000):
        n = sum(int(d) * int(d) for d in str(n))
    return n == 1
""")

P("plus-one", 1, "arrays math", "plus_one(digits: list[int]) -> list[int]",
  gist="a large number is given as a list of digits, and you need to add one to it",
  text="A whole number is given as a list of its digits, with the most important digit first. Add 1 and return the digits of the result.",
  limits=["1 to 50,000 digits", "No leading zeros, except for the number 0 itself"],
  ret="A list of digits.",
  facts=[("Are there leading zeros?", "No, only the number zero starts with 0."), ("Can I convert the list into one integer?", "Better not. In many languages such a long number does not fit.")],
  hints=["How do you add one on paper?", "What happens to a nine, and what happens to any other digit?"],
  trap=("Handles a number made only of nines.", "What happens when every digit is a nine?"),
  follow=[("How would you add two such numbers?", "Go from the back with a carry, and treat missing digits as zero."),
          ("What is the average cost of adding one many times?", "Constant on average, because long carries are rare.")],
  vis=[[[1, 2, 9]], [[9, 9]], [[4, 3, 2, 1]]], edge=[[[0]], [[9]], [[1, 0, 9, 9]], [[8, 9, 8]]],
  rnd=lambda r: [(lambda a: a if a[0] else [1] + a)([r.choice([9, 9, r.randint(0, 9)]) for _ in range(r.randint(1, 6))])], big="[[1] + [9] * 9000]",
  brute="""
def plus_one(digits):
    n = 0
    for d in digits:
        n = n * 10 + d
    n, out = n + 1, []
    while n:
        out.insert(0, n % 10)
        n //= 10
    return out
""")

P("powx-n", 3, "math", "my_pow(x: float, n: int) -> float", mode="float", title="Fast Power",
  gist="you need to raise a number to a whole power, fast enough for a power of two billion",
  text="You are given a decimal number x and a whole number n. Return x to the power of n. Do not use a built-in power function. The solution must also be fast when n is about two billion.",
  limits=["n is between -2,147,483,648 and 2,147,483,647", "x is not 0 when n is negative", "The result fits in a normal decimal number"],
  ret="One decimal number. Tiny rounding differences are fine.",
  facts=[("What does a negative power mean?", "One divided by x to the positive power."), ("What is x to the power of zero?", "One.")],
  hints=["If you already know x to the power of five, how do you get x to the power of ten?", "How often can you halve n until you reach zero?"],
  third="Square the base and halve the power. If the power is odd, take one factor out first. This needs only about as many steps as the power has binary digits.",
  trap=("Handles negative powers, zero and odd powers.", "What happens when the power is negative?"),
  follow=[("How would you compute a huge power modulo a number?", "The same method, but take the remainder after every multiplication."),
          ("What problem has the smallest 32 bit number in languages like Java?", "Its positive value does not fit, so use a larger type first.")],
  vis=[[2.0, 10], [2.0, -2], [5.0, 0]], edge=[[1.0, 2147483647], [-1.0, -2147483648], [-2.0, 3], [0.5, 4], [0.0, 5]],
  rnd=lambda r: [r.choice([-2.5, -1.5, 0.5, 1.1, 2.0, 3.0]), r.randint(-12, 12)], big="[1.000000001, 2000000000]",
  brute="""
def my_pow(x, n):
    if x in (1, -1):
        return x if n % 2 else 1.0
    out = 1.0
    for _ in range(abs(n)):
        out *= x
    return out if n >= 0 else 1 / out
""")

P("multiply-strings", 3, "strings math simulation", "multiply(a: str, b: str) -> str",
  gist="two large numbers are given as text, and you need their product as text, without converting them to numbers",
  text="You are given two whole numbers as strings of digits. Return their product as a string. Do not convert the whole strings to numbers and do not use a library for large numbers.",
  limits=["Each string has 1 to 300 digits", "No leading zeros, except for the number 0 itself"],
  ret="The product as a string without leading zeros.",
  facts=[("Can the numbers be negative?", "No."), ("Can I convert a single digit to a number?", "Yes, single digits are fine.")],
  hints=["How do you multiply two numbers on paper?", "At which place of the result does the product of two single digits land?"],
  trap=("Returns a single zero, and no leading zeros.", "What does your code return when one of the numbers is zero?"),
  follow=[("How would you make it faster for very long numbers?", "Work with groups of digits, or use the Karatsuba method."),
          ("How long can the result be?", "At most as long as both numbers together.")],
  vis=[["12", "34"], ["99", "99"], ["0", "52"]], edge=[["0", "0"], ["1", "1"], ["9", "9"], ["1000", "1000"], ["123456789", "987654321"]],
  rnd=lambda r: [str(r.randrange(10 ** r.randint(1, 6))), str(r.randrange(10 ** r.randint(1, 6)))],
  big="['9' * 300, '8' * 300]",
  brute="""
def multiply(a, b):
    total = 0
    for i, x in enumerate(reversed(a)):
        for j, y in enumerate(reversed(b)):
            total += int(x) * int(y) * 10 ** (i + j)
    return str(total)
""")

P("detect-squares", 4, "hashing design math", cls="DetectSquares(); add(point: list[int]); count(point: list[int]) -> int",
  gist="points arrive one by one, and for a new point you need to count how many squares it forms with the old ones",
  text="Build a class DetectSquares. add stores a point; the same point can be added many times and each copy counts. count gets a point and returns how many ways there are to choose three stored points that form a square with it. The sides must be parallel to the axes and the square must have an area above zero. The tests run a list of operations and collect the results of count in order.",
  limits=["Up to 5,000 operations", "Coordinates are between 0 and 1,000"],
  ret="count returns a number. add returns nothing.",
  facts=[("Can the same point be added twice?", "Yes, and each copy counts as its own point."), ("Can the square be tilted?", "No, its sides are parallel to the axes."), ("Does count store the point?", "No, it only asks a question.")],
  hints=["You know one corner. Which second corner fixes the whole square?", "Once you have two opposite corners, what do you need to know about the other two?"],
  trap=("Multiplies the copies of a point and skips squares without area.", "What changes when the same point was added twice?"),
  follow=[("How would you speed up count when there are very many points?", "Group the points by column and only visit points with the same x, then check both sides."),
          ("How would you support removing a point?", "Lower its count by one and drop it at zero."),
          ("What if rectangles count too?", "Then any point with another x and another y is a possible opposite corner, so drop the check for equal sides.")],
  vis=[[[["add", [3, 10]], ["add", [11, 2]], ["add", [3, 2]], ["count", [11, 10]]]], [[["add", [3, 10]], ["add", [11, 2]], ["add", [3, 2]], ["add", [11, 2]], ["count", [11, 10]], ["count", [14, 8]]]], [[["count", [1, 1]]]]],
  edge=[[[["add", [1, 1]], ["add", [1, 1]], ["count", [1, 1]]]], [[["add", [0, 0]], ["add", [0, 2]], ["add", [2, 0]], ["count", [2, 2]], ["count", [1, 1]]]],
        [[["add", [1, 0]], ["add", [0, 1]], ["add", [2, 1]], ["count", [1, 2]]]], [[["add", [0, 0]], ["add", [0, 1]], ["add", [1, 0]], ["add", [0, 0]], ["add", [0, 1]], ["count", [1, 1]]]],
        [[["add", [0, 0]], ["add", [3, 0]], ["add", [0, 2]], ["count", [3, 2]]]]],
  rnd=square_ops, big="[[['add', [r.randint(0, 40), r.randint(0, 40)]] for _ in range(2500)] + [['count', [r.randint(0, 40), r.randint(0, 40)]] for _ in range(300)]]",
  brute="""
class DetectSquares:
    def __init__(self):
        self.points = []

    def add(self, point):
        self.points.append(tuple(point))

    def count(self, point):
        x, y = point
        total = 0
        for a in self.points:
            if a[0] != x or a[1] == y:
                continue
            for b in self.points:
                if b[1] != y or abs(b[0] - x) != abs(a[1] - y):
                    continue
                for c in self.points:
                    total += c == (b[0], a[1])
        return total
""")
