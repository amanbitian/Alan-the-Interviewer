from dsl import P, grid, nums, word


def mixed(r):
    a, b = word(r, 0, 5, "ab"), word(r, 0, 5, "ab" if r.random() < .6 else "bc")
    i = j = 0
    out = []
    while i < len(a) or j < len(b):
        if j == len(b) or (i < len(a) and r.random() < .5):
            out.append(a[i])
            i += 1
        else:
            out.append(b[j])
            j += 1
    if out and r.random() < .5:
        k = r.randrange(len(out))
        out.insert(r.randrange(len(out)), out.pop(k))
        if r.random() < .2:
            out.pop()
    return [a, b, "".join(out)]


def pattern(r):
    parts = [r.choice("ab.") + r.choice(["", "", "*"]) for _ in range(r.randint(1, 5))]
    text = "".join((r.choice("ab") if p[0] == "." else p[0]) * (r.randint(0, 3) if p[1:] else 1) for p in parts)
    if r.random() < .5:
        text = word(r, 0, 5, "ab")
    return [text, "".join(parts)]


P("unique-paths", 2, "dynamic_programming matrix math", "unique_paths(m: int, n: int) -> int", title="Count the Ways Through a Grid",
  gist="a robot walks through a grid only to the right or down, and you need to count its different ways to the opposite corner",
  text="A robot stands in the top left corner of a grid with m rows and n columns. With each move it goes one cell to the right or one cell down. Return the number of different ways to the bottom right corner.",
  limits=["m and n are between 1 and 100", "The answer is always smaller than 1,000,000,000,000,000"],
  ret="The number of ways.",
  facts=[("Can the robot go up or left?", "No, only right and down."), ("What if the grid has a single cell?", "Then there is 1 way, because the robot is already there.")],
  hints=["From which cells can the robot enter the last cell?", "How many ways are there to a cell in the first row?"],
  third="You enter a cell from above or from the left. So the number of ways to a cell is the sum of these two cells.",
  trap=("Starts with one way for every cell in the first row and the first column.", "How many ways are there to the cells in the first row?"),
  follow=[("What if some cells are blocked?", "A blocked cell has 0 ways. The rest of the rule stays the same."),
          ("Is there a way without a table?", "Yes. The robot makes a fixed number of moves, and you only choose which of them go down. That is one binomial number.")],
  vis=[[3, 4], [1, 5], [2, 2]], edge=[[1, 1], [6, 1], [3, 7], [7, 3], [2, 9], [5, 5]], rnd=lambda r: [r.randint(1, 7), r.randint(1, 7)], big="[25, 26]",
  brute="""
def unique_paths(m, n):
    if m == 1 or n == 1:
        return 1
    return unique_paths(m - 1, n) + unique_paths(m, n - 1)
""",
  js="""
function uniquePaths(m, n) {
  const row = Array(n).fill(1);
  for (let r = 1; r < m; r++) for (let c = 1; c < n; c++) row[c] += row[c - 1];
  return row[n - 1];
}
""",
  wrong=[("Builds one row too many.", "for _ in range(m - 1):", "for _ in range(m):"),
         ("Multiplies the sides of the grid.", "def unique_paths(m, n):\n    return max(1, (m - 1) * (n - 1) + 1)")])

P("longest-common-subsequence", 3, "dynamic_programming strings", "longest_common_subsequence(a: str, b: str) -> int", title="Longest Shared Sequence of Letters",
  gist="you get two texts and need the longest sequence of letters that appears in both in the same order",
  text="You are given two texts. You may leave out letters from each of them, but you must keep the order of the others. Return the length of the longest text that you can get from both. Return 0 if they share no letter.",
  limits=["Each text has 1 to 1,000 small letters"],
  ret="The length of the longest shared sequence.",
  facts=[("Must the letters stand next to each other?", "No, only the order must be the same."), ("Do I return the text or its length?", "Only the length."), ("What if nothing is shared?", "Return 0.")],
  hints=["What can you say if the last letters of both texts are equal?", "If they are different, can both of them be in the answer?"],
  third="Compare the last letters. If they are equal, use them and shorten both texts. If not, drop the last letter of one text or of the other, and keep the better result.",
  trap=("Moves in both texts when letters match, so that no letter is used twice.", "Which smaller question do you use when the two letters are equal?"),
  follow=[("How would you return the shared sequence itself?", "Walk back through the table from the last cell. Take a letter when both match, else go to the larger neighbour."),
          ("Can you use less memory?", "Yes, only the last row is needed for the length.")],
  vis=[["abcde", "ace"], ["abc", "def"], ["abc", "abc"]], edge=[["a", "a"], ["a", "aaaa"], ["abcba", "abcbcba"], ["ab", "ba"], ["bsbininm", "jmjkbkjkv"], ["oxcpqrsvwf", "shmtulqrypy"]],
  rnd=lambda r: [word(r, 1, 7, "abc"), word(r, 1, 7, "abc")], big="[''.join(r.choice('abcdef') for _ in range(700)), ''.join(r.choice('abcdef') for _ in range(700))]",
  brute="""
def longest_common_subsequence(a, b):
    if not a or not b:
        return 0
    if a[0] == b[0]:
        return 1 + longest_common_subsequence(a[1:], b[1:])
    return max(longest_common_subsequence(a[1:], b), longest_common_subsequence(a, b[1:]))
""",
  js="""
function longestCommonSubsequence(a, b) {
  const dp = Array.from({ length: a.length + 1 }, () => Array(b.length + 1).fill(0));
  for (let i = 1; i <= a.length; i++) for (let j = 1; j <= b.length; j++)
    dp[i][j] = a[i - 1] === b[j - 1] ? dp[i - 1][j - 1] + 1 : Math.max(dp[i - 1][j], dp[i][j - 1]);
  return dp[a.length][b.length];
}
""",
  wrong=[("Uses one letter more than once.", "dp[i - 1][j - 1] + 1", "max(dp[i - 1][j], dp[i][j - 1]) + 1"),
         ("Counts shared letters without looking at the order.", "def longest_common_subsequence(a, b):\n    return sum(min(a.count(ch), b.count(ch)) for ch in set(a))"),
         ("Takes the first match for each letter from left to right.", "def longest_common_subsequence(a, b):\n    at = count = 0\n    for ch in a:\n        i = b.find(ch, at)\n        if i >= 0:\n            at, count = i + 1, count + 1\n    return count")])

P("best-time-to-buy-and-sell-stock-with-cooldown", 4, "dynamic_programming state_machine arrays", "max_profit(prices: list[int]) -> int", title="Trading With a Rest Day",
  gist="you get daily prices and need the best profit when you must rest for one day after every sale",
  text="You are given the price of one share for each day. You can hold at most one share. You may buy and sell as often as you want, but after a sale you must rest for one day before you buy again. Return the largest total profit, or 0 if no trade makes money.",
  limits=["1 to 100,000 days", "Prices are between 0 and 1,000"],
  ret="The largest total profit.",
  facts=[("Can I hold more than one share?", "No, one at most."), ("Must I trade at all?", "No, then the profit is 0."), ("How long is the rest?", "One day. After a sale on Monday you can buy again on Wednesday.")],
  hints=["In which different situations can you be at the end of a day?", "What can you do next in each of these situations?"],
  third="At the end of each day you hold a share, or you sold today, or you are free. Keep the best profit for each of these three states.",
  trap=("Updates all three states from the values of the day before.", "What goes wrong if you update the states one after the other?"),
  follow=[("What if the rest takes k days?", "Buying today uses the best free profit from k plus one days ago, so keep the last values."),
          ("What if each trade also costs a fee?", "Take the fee off when you sell. The states stay the same.")],
  vis=[[[1, 2, 3, 0, 2]], [[1]], [[5, 4, 3]]], why=["buy at 1, sell at 2, rest, buy at 0, sell at 2"], edge=[[[1, 2]], [[2, 2, 2]], [[1, 2, 4]], [[6, 1, 3, 2, 4, 7]], [[1, 4, 2, 7]]],
  rnd=lambda r: [nums(r, 1, 9, 0, 9)], big="[[r.randint(0, 1000) for _ in range(60000)]]",
  brute="""
def max_profit(prices):
    def go(day, held, rest):
        if day >= len(prices):
            return 0
        wait = go(day + 1, held, False)
        if held:
            return max(wait, prices[day] + go(day + 1, False, True))
        return wait if rest else max(wait, go(day + 1, True, False) - prices[day])
    return go(0, False, False)
""",
  wrong=[("Forgets the rest day.", "def max_profit(prices):\n    return sum(max(0, b - a) for a, b in zip(prices, prices[1:]))"),
         ("Makes only one trade.", "def max_profit(prices):\n    low, best = prices[0], 0\n    for p in prices:\n        low = min(low, p)\n        best = max(best, p - low)\n    return best"),
         ("Forgets a sale on the last day.", "    return max(sold, free)", "    return free")])

P("coin-change-ii", 3, "dynamic_programming", "change(amount: int, coins: list[int]) -> int", title="Count the Ways to Pay",
  gist="you get some kinds of coins and need to count the different ways to pay an exact amount",
  text="You are given an amount and different coin values. You have as many coins of each value as you want. Return the number of different ways to pay exactly the amount. Only the number of coins of each value matters, not their order.",
  limits=["1 to 300 coin values, each between 1 and 5,000", "The amount is between 0 and 5,000", "The answer is always smaller than 1,000,000,000,000"],
  ret="The number of ways.",
  facts=[("Does the order of the coins matter?", "No, 1 and 2 is the same way as 2 and 1."), ("What if the amount is zero?", "There is 1 way: no coin at all."), ("Can I use a coin value more than once?", "Yes, as often as you want.")],
  hints=["How could you make sure that the same mix is never counted twice?", "What if you allow only the first kind of coin, then the first two kinds, and so on?"],
  trap=("Puts the coins in the outer loop, so that the order does not count.", "What would you count if the two loops were the other way round?"),
  follow=[("What if the order does matter?", "Put the amounts in the outer loop and the coins in the inner loop."),
          ("What if you have only one coin of each value?", "Go through the amounts from high to low, so each coin is used at most once.")],
  vis=[[5, [1, 2, 5]], [3, [2]], [0, [7]]], why=["5, 2+2+1, 2+1+1+1 and 1+1+1+1+1"], edge=[[1, [1]], [4, [1, 2]], [10, [10]], [7, [5, 3]], [12, [3, 4, 6]]],
  rnd=lambda r: [r.randint(0, 14), r.sample(range(1, 9), r.randint(1, 4))], big="[5000, [1, 2, 5, 25, 120]]",
  brute="""
def change(amount, coins):
    if amount == 0:
        return 1
    if amount < 0 or not coins:
        return 0
    # Use the first coin once more, or never again.
    return change(amount - coins[0], coins) + change(amount, coins[1:])
""",
  wrong=[("Counts different orders as different ways.", "def change(amount, coins):\n    dp = [1] + [0] * amount\n    for a in range(1, amount + 1):\n        for c in coins:\n            if c <= a:\n                dp[a] += dp[a - c]\n    return dp[amount]"),
         ("Uses each coin at most once.", "for a in range(c, amount + 1):", "for a in range(amount, c - 1, -1):")])

P("target-sum", 3, "dynamic_programming hashing", "find_target_sum_ways(nums: list[int], target: int) -> int", title="Plus or Minus to a Target",
  gist="you put a plus or a minus before every number, and need to count how many ways lead to a target",
  text="You are given a list of numbers and a target. Put a plus or a minus before every number and add everything up. Return the number of different ways to choose the signs so that the result is the target.",
  limits=["1 to 45 numbers", "Each number is between 0 and 1,000", "The target is between -45,000 and 45,000"],
  ret="The number of ways.",
  facts=[("May I leave out a number?", "No, every number gets a sign."), ("Can a number be zero?", "Yes. Plus zero and minus zero are two different ways."), ("Can the target be negative?", "Yes.")],
  hints=["How many choices are there in total, and is that too many?", "Do different choices lead to the same total so far?"],
  third="Many choices lead to the same total. So keep for every total only the number of ways to reach it, and update it with each number.",
  trap=("Counts a zero twice, because both signs are different ways.", "How many ways are there for the single number zero and the target zero?"),
  follow=[("Can you turn it into a question about one group of numbers?", "Yes. The numbers with a plus must add up to half of the total plus the target, so count the groups with this sum."),
          ("What if you only need to know whether it is possible?", "Keep a set of totals and no counts.")],
  vis=[[[1, 1, 1], 1], [[1, 1, 1, 1, 1], 3], [[1], 2]], edge=[[[0], 0], [[0, 0, 1], 1], [[1], -1], [[2, 3, 5], 0], [[1000], 1000], [[7, 9, 3, 8, 0], 1]],
  rnd=lambda r: (lambda a: [a, sum(r.choice((x, -x)) for x in a) if r.random() < .8 else r.randint(-9, 9)])(nums(r, 1, 8, 0, 5)), big="(lambda a: [a, 40 + sum(a) % 2])([r.randint(0, 60) for _ in range(45)])",
  brute="""
from itertools import product


def find_target_sum_ways(nums, target):
    return sum(sum(s * x for s, x in zip(signs, nums)) == target for signs in product((1, -1), repeat=len(nums)))
""",
  wrong=[("Counts a zero only once.", "def find_target_sum_ways(nums, target):\n    ways = {0: 1}\n    for x in nums:\n        new = {}\n        for total, count in ways.items():\n            for t in {total + x, total - x}:\n                new[t] = new.get(t, 0) + count\n        ways = new\n    return ways.get(target, 0)"),
         ("Keeps the totals but loses the number of ways.", "        ways = new\n", "        ways = {t: 1 for t in new}\n")])

P("interleaving-string", 4, "dynamic_programming strings", "is_interleave(s1: str, s2: str, s3: str) -> bool", title="Is It a Mix of Two Texts",
  gist="you get three texts and need to tell if the third one is made by mixing the first two without changing their order",
  text="You are given three texts. Return true if the third one can be built by mixing all letters of the first two, so that the letters of each text keep their order.",
  limits=["The first and the second text have 0 to 500 small letters", "The third text has 0 to 1,000 small letters"],
  ret="true or false.",
  facts=[("Must all letters be used?", "Yes, every letter of both texts exactly once."), ("Must the texts take turns?", "No, you may take several letters in a row from the same text."), ("Can a text be empty?", "Yes.")],
  hints=["What if both texts offer the letter you need next?", "Which two numbers describe how far you are?"],
  third="If you took i letters from the first text and j letters from the second one, you have built exactly i plus j letters. So the pair of i and j is all you need to remember.",
  trap=("Tries both texts when both offer the same letter, and compares the lengths first.", "What do you do when both texts offer the next letter?"),
  follow=[("Can you use less memory?", "Yes, one row of the table is enough."),
          ("How would you do it for three source texts?", "Add a third index. The table grows to three dimensions.")],
  vis=[["ab", "cd", "acbd"], ["aabcc", "dbbca", "aadbbcbcac"], ["aabcc", "dbbca", "aadbbbaccc"]], edge=[["", "", ""], ["a", "", "a"], ["", "b", "a"], ["ab", "cd", "abc"], ["ab", "cd", "bacd"], ["aab", "aac", "aaacab"]],
  rnd=mixed, big="['a' * 300, 'a' * 299 + 'b', 'a' * 598 + 'ba']",
  brute="""
def is_interleave(s1, s2, s3):
    if not s3:
        return not s1 and not s2
    return bool((s1 and s1[0] == s3[0] and is_interleave(s1[1:], s2, s3[1:])) or (s2 and s2[0] == s3[0] and is_interleave(s1, s2[1:], s3[1:])))
""",
  wrong=[("Always takes from the first text when both offer the letter.", "def is_interleave(s1, s2, s3):\n    if len(s1) + len(s2) != len(s3):\n        return False\n    i = j = 0\n    for ch in s3:\n        if i < len(s1) and s1[i] == ch:\n            i += 1\n        elif j < len(s2) and s2[j] == ch:\n            j += 1\n        else:\n            return False\n    return True"),
         ("Compares only the letters and not their order.", "def is_interleave(s1, s2, s3):\n    return sorted(s1 + s2) == sorted(s3)")])

P("longest-increasing-path-in-a-matrix", 4, "dynamic_programming graphs dfs matrix", "longest_increasing_path(matrix: list[list[int]]) -> int", title="Longest Climb in a Grid",
  gist="you get a grid of heights and need the longest path on which every step goes up",
  text="You are given a grid of heights. A path goes from a cell to the cell above, below, left or right. On the path, every height must be larger than the one before. You may start and end anywhere. Return the number of cells of the longest path.",
  limits=["1 to 200 rows and 1 to 200 columns", "Heights are between 0 and 1,000,000"],
  ret="The number of cells on the longest path.",
  facts=[("Can I step between equal heights?", "No, each step must go up."), ("Can I move diagonally?", "No, only up, down, left and right."), ("Do I count cells or steps?", "Cells.")],
  hints=["If you start at one cell, what do you need to know about its higher neighbours?", "How often would you work out the same cell without saving anything?"],
  third="The longest path from a cell is one more than the best path of its higher neighbours. Save the answer of each cell, so it is worked out only once.",
  trap=("Knows that no list of visited cells is needed, because the heights always go up.", "Can a path ever come back to a cell it already used?"),
  follow=[("How would you do it without recursion?", "Go through the cells from the lowest to the highest, or peel off all cells without a lower neighbour round by round."),
          ("What if steps between equal heights were allowed?", "Then circles are possible. You would first join equal neighbours into groups, and the question becomes harder.")],
  vis=[[[[9, 9, 4], [6, 6, 8], [2, 1, 1]]], [[[3, 4, 5], [3, 2, 6], [2, 2, 1]]], [[[1]]]], why=["1, 2, 6, 9"], edge=[[[[7, 7], [7, 7]]], [[[1, 2, 3, 4]]], [[[4], [3], [2]]], [[[1, 2], [4, 3]]], [[[1, 2, 3], [6, 5, 4], [7, 8, 9]]]],
  rnd=lambda r: [grid(r, r.randint(1, 4), r.randint(1, 4), range(10))], big="[[[i + j for j in range(100)] for i in range(100)]]",
  brute="""
def longest_increasing_path(matrix):
    rows, cols = len(matrix), len(matrix[0])

    def path(r, c):
        near = [(y, x) for y, x in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)) if 0 <= y < rows and 0 <= x < cols]
        return 1 + max((path(y, x) for y, x in near if matrix[y][x] > matrix[r][c]), default=0)

    return max(path(r, c) for r in range(rows) for c in range(cols))
""",
  wrong=[("Walks only right and down.", "((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1))", "((r + 1, c), (r, c + 1))"),
         ("Counts steps and not cells.", "        best = 1\n", "        best = 0\n"),
         ("Starts only at the lowest cell.", "    return max(path(r, c) for r in range(rows) for c in range(cols))", "    return path(*min(((r, c) for r in range(rows) for c in range(cols)), key=lambda p: matrix[p[0]][p[1]]))")])

P("distinct-subsequences", 4, "dynamic_programming strings", "num_distinct(s: str, t: str) -> int", title="Count the Ways to Find a Word Inside a Text",
  gist="you need to count in how many ways you can delete letters from a text so that a given word is left",
  text="You are given a text s and a word t. Count the ways to delete letters from s, or none, so that exactly t is left. Two ways are different when they keep letters at different places.",
  limits=["Both have 1 to 1,000 small letters", "The answer is always smaller than 1,000,000,000,000,000"],
  ret="The number of ways.",
  facts=[("May I change the order of the letters?", "No, you can only delete letters."), ("When are two ways different?", "When they keep letters at different places, even if the letters are the same.")],
  hints=["Look at the last letter of the text. What are your two choices?", "When is the second choice allowed?"],
  third="You can always leave out the last letter of the text. If it matches the last letter of the word, you can also use it. Add both counts.",
  trap=("Goes through the word from right to left, so that one letter of the text is used only once.", "What goes wrong if you update the counts from left to right?"),
  follow=[("How would you stop early when the answer must be 0?", "Check first that the word appears in the text in the right order with one simple pass."),
          ("What if you only need to know whether there is at least one way?", "Two pointers and one pass are enough.")],
  vis=[["rabbbit", "rabbit"], ["babb", "bab"], ["a", "b"]], edge=[["babgbag", "bag"], ["a", "a"], ["a", "aa"], ["aaaa", "aa"], ["abc", "abc"], ["cba", "abc"]],
  rnd=lambda r: [word(r, 1, 9, "ab" if r.random() < .6 else "abc"), word(r, 1, 3, "ab")], big="['ab' * 60 + 'c' * 800, 'ababababc']",
  brute="""
def num_distinct(s, t):
    if not t:
        return 1
    return sum(num_distinct(s[i + 1:], t[1:]) for i in range(len(s)) if s[i] == t[0])
""",
  wrong=[("Uses one letter of the text more than once.", "range(len(t), 0, -1)", "range(1, len(t) + 1)"),
         ("Counts equal places only as found or not found.", "                dp[j] += dp[j - 1]", "                dp[j] = max(dp[j], dp[j - 1])")])

P("edit-distance", 4, "dynamic_programming strings", "min_distance(a: str, b: str) -> int", title="Edit Distance",
  gist="you get two words and need the smallest number of changes that turn the first into the second",
  text="You are given two words. In one step you can insert one letter, delete one letter, or replace one letter with another. Return the smallest number of steps that turn the first word into the second.",
  limits=["Each word has 0 to 500 small letters"],
  ret="The smallest number of steps.",
  facts=[("Which changes are allowed?", "Insert, delete and replace one letter. Each costs one step."), ("Can a word be empty?", "Yes, both can."), ("Is swapping two letters one step?", "No, it needs two steps.")],
  hints=["What do you do when the last letters are equal?", "If the last letters are different, which three choices do you have?"],
  third="Compare the last letters. If they are equal, they cost nothing. If not, pay one step and take the best of replace, delete and insert.",
  trap=("Fills the first row and column with the cost of an empty word.", "What does it cost to turn a word into an empty one?"),
  follow=[("How would you use this to suggest words for a typing mistake?", "Compare with words of similar length only, and stop when the cost is above a small limit."),
          ("Can you use less memory?", "Yes, only the row before is needed for the number of steps.")],
  vis=[["horse", "ros"], ["", "ab"], ["cat", "cat"]], why=["replace h with r, delete r, delete e"], edge=[["", ""], ["abc", ""], ["intention", "execution"], ["ab", "ba"], ["aaa", "aaaa"], ["kitten", "sitting"]],
  rnd=lambda r: [word(r, 0, 6, "abc"), word(r, 0, 6, "abc")], big="[''.join(r.choice('abcd') for _ in range(480)), ''.join(r.choice('abcd') for _ in range(480))]",
  brute="""
def min_distance(a, b):
    if not a or not b:
        return len(a) + len(b)
    if a[0] == b[0]:
        return min_distance(a[1:], b[1:])
    return 1 + min(min_distance(a[1:], b[1:]), min_distance(a[1:], b), min_distance(a, b[1:]))
""",
  wrong=[("Leaves the first column at zero.", "        dp[i][0] = i", "        dp[i][0] = 0"),
         ("Compares the letters place by place.", "def min_distance(a, b):\n    return sum(x != y for x, y in zip(a, b)) + abs(len(a) - len(b))"),
         ("Forgets that a letter can be replaced.", "1 + min(dp[i - 1][j - 1],", "1 + min(dp[i - 1][j - 1] + 1,")])

P("burst-balloons", 5, "dynamic_programming arrays", "max_coins(nums: list[int]) -> int", title="Pop the Balloons for Points",
  gist="you pop balloons in a row, each pop earns points that depend on its neighbours, and you need the best order",
  text="Balloons hang in a row, and each has a number. When you pop a balloon, you earn its number times the number of the balloon on its left times the number of the balloon on its right. If there is no balloon on a side, use 1 for that side. After a pop, the balloons on both sides become neighbours. Return the most points you can earn when you pop all balloons.",
  limits=["1 to 100 balloons", "Each number is between 0 and 100"],
  ret="The most points.",
  facts=[("What counts for a side without a balloon?", "Use 1."), ("Must I pop all balloons?", "Yes."), ("Can a balloon have the number zero?", "Yes.")],
  hints=["Why is it hard to split the row at the first balloon you pop?", "What if you choose the balloon that is popped last?"],
  third="Choose the balloon that is popped last in a range. Its neighbours are then the borders of the range, and the parts on both sides do not touch each other.",
  trap=("Keeps the borders of a range out of the range, because they are still there when the last balloon pops.", "Which balloons are still there when the last one of a range is popped?"),
  follow=[("How would you fill a table without recursion?", "Start with short ranges and go to longer ones, because each range needs only shorter ones."),
          ("How would you return the order of the pops?", "Store the last balloon of each range and read the order from the whole range down. The last one comes at the end.")],
  vis=[[[3, 1, 5, 8]], [[1, 5]], [[7]]], why=["pop 1, 5, 3 and then 8"], edge=[[[0]], [[2, 0, 3]], [[5, 5, 5]], [[9, 1, 1, 9]], [[1, 2, 3, 4, 5]]],
  rnd=lambda r: [nums(r, 1, 6, 0, 9)], big="[[r.randint(0, 100) for _ in range(85)]]",
  brute="""
def max_coins(nums):
    best = 0
    for i, x in enumerate(nums):
        left = nums[i - 1] if i else 1
        right = nums[i + 1] if i + 1 < len(nums) else 1
        best = max(best, left * x * right + max_coins(nums[:i] + nums[i + 1:]))
    return best
""",
  wrong=[("Always pops the smallest balloon first.", "def max_coins(nums):\n    a, total = [1] + nums + [1], 0\n    while len(a) > 2:\n        i = min(range(1, len(a) - 1), key=lambda j: a[j])\n        total += a[i - 1] * a[i] * a[i + 1]\n        a.pop(i)\n    return total"),
         ("Multiplies with the direct neighbours, not with the borders of the range.", "a[l] * a[k] * a[r]", "a[k - 1] * a[k] * a[k + 1]")])

P("regular-expression-matching", 5, "dynamic_programming strings", "is_match(s: str, p: str) -> bool", title="Match a Text With a Pattern",
  gist="you get a text and a pattern with dots and stars, and need to tell if the pattern fits the whole text",
  text='You are given a text and a pattern. In the pattern, a small letter stands for itself. A dot "." stands for any one letter. A star "*" belongs to the character before it, and means that this character can appear any number of times, also zero times. Return true if the pattern fits the whole text, not only a part of it.',
  limits=["The text has 0 to 200 small letters", "The pattern has 1 to 200 characters: small letters, dots and stars", "A star always has a letter or a dot before it"],
  ret="true or false.",
  facts=[("Must the pattern fit the whole text?", "Yes, from the first letter to the last."), ("Can a star mean zero times?", "Yes, then the character before it disappears."), ("Does a dot with a star have to repeat the same letter?", "No, it can stand for any letters.")],
  hints=["Which two choices do you have when a star follows a character?", "Which positions do you need to know to continue from here?"],
  third="Read the pattern from the left. If a star follows, either use the character zero times, or match one letter and stay at the same place in the pattern. Save the answer for each pair of positions.",
  trap=("Goes on when the text has ended, because the rest of the pattern can still fit an empty text.", "What if the text has ended but the pattern has not?"),
  follow=[("How would you add a plus that means one or more times?", "Treat it as the character once, followed by the same character with a star."),
          ("Why can this be slow in some real tools?", "Without saved answers, many stars can lead to an exponential number of tries.")],
  vis=[["aab", "c*a*b"], ["aa", "a"], ["ab", ".*"]], edge=[["", "a*"], ["", "."], ["mississippi", "mis*is*p*."], ["aaa", "ab*a*c*a"], ["a", "ab*"], ["abcd", "d*"], ["ab", ".*c"]],
  rnd=pattern, big="['a' * 180, 'a*' * 80 + 'b']",
  brute="""
def is_match(s, p):
    if not p:
        return not s
    fits = bool(s) and p[0] in (s[0], ".")
    if p[1:2] == "*":
        return is_match(s, p[2:]) or (fits and is_match(s[1:], p))
    return fits and is_match(s[1:], p[1:])
""",
  wrong=[("Lets a star mean one or more times.", "match(i, j + 2) or (fits and match(i + 1, j))", "fits and (match(i + 1, j) or match(i + 1, j + 2))"),
         ("Lets the pattern fit only the beginning of the text.", "            return i == len(s)", "            return True"),
         ("Stops when the text has ended.", "        if j == len(p):", "        if i == len(s):\n            return j == len(p)\n        if j == len(p):")])
