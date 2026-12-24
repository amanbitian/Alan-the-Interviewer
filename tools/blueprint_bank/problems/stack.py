from dsl import P, nums, word


def rpn(r, size):
    """A random valid expression in postfix form whose divisions never hit zero."""
    while True:
        def make(n):
            if n == 1:
                v = r.randint(-9, 9)
                return [str(v)], v
            k = r.randint(1, n - 1)
            (a, x), (b, y) = make(k), make(n - k)
            op = r.choice("+-*/")
            if op == "/" and y == 0:
                raise ZeroDivisionError
            v = {"+": x + y, "-": x - y, "*": x * y}[op] if op != "/" else int(x / y)
            return a + b + [op], v
        try:
            tokens, value = make(size)
        except ZeroDivisionError:
            continue
        if abs(value) < 10**6:
            return tokens


def min_stack_ops(r):
    ops, size = [], 0
    for _ in range(r.randint(1, 14)):
        op = r.choice(["push", "push", "pop", "top", "getMin"]) if size else "push"
        size += {"push": 1, "pop": -1}.get(op, 0)
        ops.append([op, r.randint(-5, 5)] if op == "push" else [op])
    return [ops]


P("valid-parentheses", 2, "strings stack", "is_valid(s: str) -> bool",
  gist="you get a string of brackets and need to say whether every bracket is closed correctly",
  text="You are given a string that contains only round, square and curly brackets. Return true if every opening bracket is closed by a bracket of the same kind and in the right order. Otherwise return false.",
  limits=["1 to 50,000 characters", "Only the six bracket characters"],
  ret="True or false.",
  facts=[("Can other characters appear?", "No, only the six brackets."), ("Do different kinds have to nest properly?", "Yes. A square bracket opened inside a round one must be closed first.")],
  hints=["When you see a closing bracket, which opening bracket must it match?", "The bracket you opened last must be closed first. Which structure works that way?"],
  trap=("Handles a closing bracket with nothing open, and brackets left open at the end.", "What happens if the text starts with a closing bracket?"),
  follow=[("How would you report the position of the first mistake?", "Store positions on the stack. Report the wrong closing bracket, or the oldest open one at the end."),
          ("If there were only round brackets, could you use less memory?", "Yes, one counter is enough. It must never go below zero and must end at zero.")],
  vis=[["{[()]}"], ["(]"], ["()[]{}"]], edge=[["("], ["]"], ["(("], ["([)]"], ["())"], ["{}}{"]],
  rnd=lambda r: [next(s for s in iter(lambda: word(r, 1, 6, "()[]{}") if r.random() < .5 else "".join(r.choice(["()", "[]", "{}", "([])", "{()}"]) for _ in range(r.randint(1, 3))), None))],
  big="['(' * 12000 + '[' * 12000 + ']' * 12000 + ')' * 12000]",
  brute="""
def is_valid(s):
    while True:
        for i in range(len(s) - 1):
            if s[i] + s[i + 1] in ("()", "[]", "{}"):
                s = s[:i] + s[i + 2:]
                break
        else:
            return s == ""
""",
  wrong=[("Counts brackets but ignores the order.", "def is_valid(s):\n    return all(s.count(a) == s.count(b) for a, b in ('()', '[]', '{}'))"),
         ("Forgets that brackets can stay open.", "    return not stack", "    return True"),
         ("Checks each kind alone.", "def is_valid(s):\n    for a, b in ('()', '[]', '{}'):\n        n = 0\n        for ch in s:\n            n += (ch == a) - (ch == b)\n            if n < 0:\n                return False\n        if n:\n            return False\n    return True")])

P("min-stack", 3, "stack design", cls="MinStack(); push(val: int); pop(); top() -> int; getMin() -> int",
  gist="you need to build a stack that can also tell you its smallest value at any moment, without searching",
  text="Build a class MinStack with push, pop, top and getMin. top returns the value on top and getMin returns the smallest value in the stack. Every operation must take constant time. The tests run a list of operations and collect the results of top and getMin in order.",
  limits=["Up to 50,000 operations", "pop, top and getMin are never called on an empty stack", "Every operation must take constant time"],
  ret="top and getMin return a number. push and pop return nothing.",
  facts=[("Can getMin be called on an empty stack?", "No, that never happens."), ("Does pop return the value?", "No, it only removes it.")],
  hints=["What goes wrong if you keep only one variable with the minimum?", "What would you like to know again after you remove a value?"],
  trap=("Gets the old minimum back after the smallest value is removed.", "What happens to the minimum when you remove the smallest value?"),
  follow=[("Can you use less memory when most pushed values are large?", "Keep a second stack only for new minimums, and push equal values too."),
          ("How would you add a method for the maximum?", "Store the maximum so far next to the minimum with each value.")],
  vis=[[[["push", 5], ["push", 3], ["push", 7], ["getMin"], ["pop"], ["pop"], ["getMin"]]], [[["push", 1], ["top"], ["getMin"]]], [[["push", 2], ["push", 2], ["pop"], ["getMin"], ["top"]]]],
  edge=[[[["push", -1], ["push", -1], ["pop"], ["getMin"]]], [[["push", 0]]], [[["push", 1], ["push", 2], ["push", 0], ["getMin"], ["pop"], ["getMin"], ["top"]]], [[["push", 3], ["pop"], ["push", 9], ["getMin"]]]],
  rnd=min_stack_ops, big="[[['push', r.randint(-10**6, 10**6)] for _ in range(20000)] + [[['getMin'], ['pop']][i % 2] for i in range(20000)]]",
  brute="""
class MinStack:
    def __init__(self):
        self.a = []

    def push(self, val):
        self.a.append(val)

    def pop(self):
        self.a.pop()

    def top(self):
        return self.a[-1]

    def getMin(self):
        low = self.a[0]
        for x in self.a:
            low = x if x < low else low
        return low
""",
  js="""
class MinStack {
  constructor() { this.a = []; }
  push(v) { this.a.push([v, this.a.length ? Math.min(v, this.a[this.a.length - 1][1]) : v]); }
  pop() { this.a.pop(); }
  top() { return this.a[this.a.length - 1][0]; }
  getMin() { return this.a[this.a.length - 1][1]; }
}
""")

P("evaluate-reverse-polish-notation", 3, "stack math", "eval_rpn(tokens: list[str]) -> int",
  gist="you get a calculation in which each operator comes after its two numbers, and need the result",
  text="You are given a calculation as a list of strings in postfix form: each operator comes after its two values. The operators are +, -, * and /. A division drops the part after the decimal point, so 7 / -2 gives -3. Return the result as a whole number.",
  limits=["1 to 10,000 tokens", "The calculation is always valid and never divides by zero", "Every value on the way fits in 32 bits"],
  ret="One whole number.",
  facts=[("How does division round?", "Towards zero. Minus seven divided by two gives minus three."), ("Can numbers be negative?", "Yes, a token such as minus seven is a number.")],
  hints=["Which two values does an operator work on?", "Go from left to right and keep the values that are still waiting."],
  trap=("Keeps the order of the two values and rounds a negative division towards zero.", "How do you treat a division with a negative result?"),
  follow=[("How would you turn a normal calculation with brackets into this form?", "The shunting-yard method, with a stack of operators and their priorities."),
          ("How would you add an operator that takes only one value?", "Store the number of inputs for each operator, and pop that many values.")],
  vis=[[["2", "1", "+", "3", "*"]], [["4", "13", "5", "/", "+"]], [["-7", "2", "/"]]], edge=[[["18"]], [["3", "-4", "-"]], [["2", "9", "-"]], [["7", "-2", "/"]], [["1", "8", "/"]]],
  rnd=lambda r: [rpn(r, r.randint(1, 6))], big="[['1'] + [t for i in range(4999) for t in (str(i % 7 + 1), '+-'[i % 2])]]",
  brute="""
def eval_rpn(tokens):
    tokens = list(tokens)
    while len(tokens) > 1:
        i = next(i for i, t in enumerate(tokens) if t in ("+", "-", "*", "/"))
        a, b, op = int(tokens[i - 2]), int(tokens[i - 1]), tokens[i]
        if op == "/":
            v = abs(a) // abs(b)
            v = v if (a < 0) == (b < 0) else -v
        else:
            v = a + b if op == "+" else a - b if op == "-" else a * b
        tokens[i - 2:i + 1] = [str(v)]
    return int(tokens[0])
""")

P("generate-parentheses", 3, "strings backtracking", "generate_parenthesis(n: int) -> list[str]", mode="unordered",
  gist="you get a number n and need every correct way to write n pairs of round brackets",
  text="You are given a number n. Return every string that uses exactly n opening and n closing round brackets and is correctly nested. The order of the strings does not matter.",
  limits=["n is between 1 and 10"],
  ret="A list of strings in any order, without repeats.",
  facts=[("Does the order of the answers matter?", "No."), ("Are only round brackets used?", "Yes.")],
  hints=["Build a string one character at a time. When may you add an opening bracket?", "When is a closing bracket allowed?"],
  trap=("Never builds a string that is already wrong, instead of filtering at the end.", "How do you avoid strings that can never become correct?"),
  follow=[("How many answers are there?", "The Catalan numbers: 1, 2, 5, 14, 42. They grow almost like 4 to the power of n."),
          ("How would you return them one at a time, without storing all?", "Use a generator that yields each finished string.")],
  vis=[[2], [1], [3]], edge=[[4], [5], [6], [7], [8]], rnd=lambda r: [r.randint(1, 7)], big="[10]",
  brute="""
def generate_parenthesis(n):
    out = []
    for bits in range(1 << (2 * n)):
        s = "".join(")" if bits >> i & 1 else "(" for i in range(2 * n))
        depth, ok = 0, True
        for ch in s:
            depth += 1 if ch == "(" else -1
            ok = ok and depth >= 0
        if ok and depth == 0:
            out.append(s)
    return out
""")

P("daily-temperatures", 3, "arrays stack", "daily_temperatures(temps: list[int]) -> list[int]",
  gist="you get the temperature of each day and need to know how many days you must wait for a warmer one",
  text="You are given the temperature of each day. For every day, return how many days you have to wait until a warmer day comes. If no warmer day follows, use 0.",
  limits=["1 to 100,000 days", "Each temperature is between -50 and 100"],
  ret="A list with one number per day.",
  facts=[("Does an equal temperature count as warmer?", "No, it must be strictly warmer."), ("What about the last day?", "It is always 0.")],
  hints=["When a warm day arrives, which earlier days get their answer?", "Keep the days that are still waiting. In which order are their temperatures?"],
  trap=("Stores days and not temperatures, and treats equal temperatures as not warmer.", "What happens with two days that have the same temperature?"),
  follow=[("Why is it linear with a loop inside the loop?", "Each day is added to the stack once and removed at most once."),
          ("What if you want the last warmer day before each day?", "Use the same stack from right to left, or read the top of the stack before you push.")],
  vis=[[[73, 74, 75, 71, 69, 72, 76, 73]], [[30, 20]], [[50, 50, 60]]], edge=[[[40]], [[1, 2, 3, 4]], [[4, 3, 2, 1]], [[20, 20, 20]], [[-5, -10, -1]]],
  rnd=lambda r: [nums(r, 1, 9, 10, 18)], big="[[100 - i // 400 for i in range(40000)]]",
  brute="""
def daily_temperatures(temps):
    out = []
    for i, t in enumerate(temps):
        wait = 0
        for j in range(i + 1, len(temps)):
            if temps[j] > t:
                wait = j - i
                break
        out.append(wait)
    return out
""")

P("car-fleet", 3, "arrays sorting stack", "car_fleet(target: int, position: list[int], speed: list[int]) -> int",
  gist="cars drive to the same place on a road where nobody can overtake, and you need to count how many groups arrive",
  text="Several cars drive on one lane to the same target. position holds where each car starts and speed how fast it drives. A car cannot overtake. When it catches the car ahead, both drive on together at the slower speed and form a fleet. A single car is a fleet too. If a car catches another exactly at the target, they count as one fleet. Return how many fleets arrive.",
  limits=["1 to 50,000 cars", "All start positions are different and lie before the target", "Every speed is at least 1"],
  ret="One number: how many fleets arrive.",
  facts=[("Do cars that meet exactly at the target count as one fleet?", "Yes."), ("Are the cars given in order?", "No, the start positions can be in any order.")],
  hints=["In which order should you look at the cars?", "Forget the others for a moment. When would each car arrive on an empty road?"],
  trap=("Treats two cars that arrive at the same moment as one fleet.", "What do you do when two cars would arrive at exactly the same time?"),
  follow=[("Can you avoid problems with decimal numbers?", "Compare the times as fractions by multiplying across."),
          ("How would you return the size of each fleet?", "Keep a counter for the current fleet and store it when a new fleet starts.")],
  vis=[[12, [10, 8, 0, 5, 3], [2, 4, 1, 1, 3]], [10, [3], [3]], [100, [0, 2, 4], [4, 2, 1]]],
  edge=[[10, [0, 4, 2], [2, 1, 3]], [10, [6, 8], [3, 2]], [20, [6, 2, 17], [3, 9, 2]], [10, [0, 5], [2, 1]], [8, [1, 2, 3], [1, 1, 1]]],
  rnd=lambda r: (lambda ps: [16, ps, [r.randint(1, 5) for _ in ps]])(r.sample(range(16), r.randint(1, 6))),
  big="(lambda ps: [10**6, ps, [r.randint(1, 100) for _ in ps]])(r.sample(range(10**6), 15000))",
  brute="""
from fractions import Fraction

def car_fleet(target, position, speed):
    # A car leads a fleet when no car ahead of it needs at least as long.
    time = [Fraction(target - p, s) for p, s in zip(position, speed)]
    return sum(all(position[j] < position[i] or time[j] < time[i] for j in range(len(time)) if j != i) for i in range(len(time)))
""")

P("largest-rectangle-in-histogram", 5, "arrays stack", "largest_rectangle_area(heights: list[int]) -> int",
  gist="you get the heights of bars standing side by side and need the largest rectangle that fits inside them",
  text="You are given a list of bar heights. Every bar is 1 wide and the bars stand next to each other. Return the area of the largest rectangle that lies completely inside the bars.",
  limits=["1 to 100,000 bars", "Each height is between 0 and 10,000"],
  ret="One number: the largest area.",
  facts=[("Can the rectangle use only part of a bar's height?", "Yes, it can be lower than the bar."), ("Can heights be zero?", "Yes. No rectangle can go across such a bar.")],
  hints=["Take one bar as the lowest bar of a rectangle. How far can it go to the left and to the right?", "When a lower bar arrives, which earlier bars can never grow again?"],
  trap=("Also measures the bars that are never followed by a lower one.", "What happens to the bars that are still waiting when the list ends?"),
  follow=[("How would you find the largest rectangle of ones in a grid?", "Treat each row as the ground, build bar heights per column, and run this for every row."),
          ("What is the running time, and why?", "Linear. Every bar goes onto the stack once and leaves it once.")],
  vis=[[[2, 1, 5, 6, 2, 3]], [[2, 4]], [[1, 1]]], why=["the bars 5 and 6 with height 5"], edge=[[[0]], [[7]], [[1, 2, 3, 4, 5]], [[5, 4, 3, 2, 1]], [[3, 0, 3]], [[2, 1, 2]]],
  rnd=lambda r: [nums(r, 1, 9, 0, 7)], big="[[i // 4 + r.randint(1, 3) for i in range(20000)]]",
  brute="""
def largest_rectangle_area(heights):
    best = 0
    for i in range(len(heights)):
        low = heights[i]
        for j in range(i, len(heights)):
            low = min(low, heights[j])
            best = max(best, low * (j - i + 1))
    return best
""")
