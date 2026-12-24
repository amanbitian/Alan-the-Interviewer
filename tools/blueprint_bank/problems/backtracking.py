from dsl import P, grid, nums, word

P("subsets", 2, "backtracking arrays", "subsets(nums: list[int]) -> list[list[int]]", mode="unordered_nested",
  gist="you get a few different numbers and need every possible selection of them, including the empty one",
  text="You are given a list of different whole numbers. Return all possible selections of these numbers, also the empty one and the full one. The order of the selections and the order inside a selection do not matter.",
  limits=["0 to 14 numbers", "All numbers are different"],
  ret="A list of lists, each selection once.",
  facts=[("Does the empty selection count?", "Yes."), ("Can numbers repeat?", "No, all numbers are different.")],
  hints=["For one single number, how many choices do you have?", "Go through the numbers in order and add only numbers that come after the last one."],
  trap=("Saves a copy of the current selection, not the list that keeps changing.", "What exactly do you store when you save a selection?"),
  follow=[("How many selections are there?", "Two to the power of n, because each number is in or out."),
          ("Can you do it without recursion?", "Yes. Count from zero to two to the power of n minus one and use the bits, or extend a list of selections number by number.")],
  vis=[[[1, 2, 3]], [[0]], [[5, 9]]], edge=[[[]], [[-1, 1]], [[1, 2, 3, 4]], [[7, 3, 5]]],
  rnd=lambda r: [r.sample(range(-9, 10), r.randint(0, 6))], big="[list(range(13))]",
  brute="""
def subsets(nums):
    return [[x for i, x in enumerate(nums) if bits >> i & 1] for bits in range(1 << len(nums))]
""")

P("combination-sum", 3, "backtracking arrays", "combination_sum(candidates: list[int], target: int) -> list[list[int]]", mode="unordered_nested",
  gist="you get a few numbers that you may use again and again, and need every combination that adds up to a target",
  text="You are given a list of different positive whole numbers and a target. Return every combination of these numbers that adds up to the target. You may use a number as often as you like. Two combinations are the same if they use the same numbers equally often. The order does not matter.",
  limits=["1 to 30 different numbers from 2 to 40", "The target is between 1 and 40"],
  ret="A list of combinations, each one once. An empty list if there is none.",
  facts=[("Can I use a number more than once?", "Yes, as often as you like."), ("Are 2, 3 and 3, 2 different?", "No, they are the same combination.")],
  hints=["After you choose a number, what problem is left?", "How can you make sure you never build the same combination in another order?"],
  trap=("Avoids the same combination in a different order.", "How do you avoid building the same combination twice?"),
  follow=[("What if each number may be used only once?", "Continue with the next position, and skip equal neighbours if the list has duplicates."),
          ("What if you need only the number of combinations?", "Use dynamic programming over the amounts, with the numbers in the outer loop.")],
  vis=[[[2, 3, 6, 7], 7], [[2], 1], [[2, 3, 5], 8]], edge=[[[7], 7], [[5, 9], 4], [[3, 2], 6], [[8, 7, 4, 3], 11]],
  rnd=lambda r: [r.sample(range(2, 12), r.randint(1, 5)), r.randint(1, 16)], big="[list(range(2, 32)), 34]",
  brute="""
def combination_sum(candidates, target):
    found = {0: {()}}
    for total in range(1, target + 1):
        found[total] = {tuple(sorted(old + (c,))) for c in candidates if c <= total for old in found[total - c]}
    return [list(x) for x in found[target]]
""",
  wrong=[("Uses every number only once.", "go(i, left - candidates[i])", "go(i + 1, left - candidates[i])"),
         ("Starts from the beginning every time, so orders repeat.", "        for i in range(start, len(candidates)):", "        for i in range(len(candidates)):"),
         ("Stops before a number that fits exactly.", "if candidates[i] > left:", "if candidates[i] >= left:")])

P("permutations", 3, "backtracking arrays", "permute(nums: list[int]) -> list[list[int]]", mode="unordered",
  gist="you get a few different numbers and need every order in which you can write them",
  text="You are given a list of different whole numbers. Return every possible order of these numbers. The orders may come in any sequence.",
  limits=["1 to 8 numbers", "All numbers are different"],
  ret="A list of lists, each with all the numbers.",
  facts=[("Can numbers repeat?", "No, all numbers are different."), ("May I use a library function?", "Please write the search yourself.")],
  hints=["Which numbers can stand at the first position?", "After you fill one position, what do you need to remember for the next one?"],
  trap=("Undoes each choice completely before the next one.", "What do you have to undo after each try?"),
  follow=[("What changes if numbers can repeat?", "Sort them and skip a value if an equal one before it is not used at this position."),
          ("How would you find only the next order after a given one?", "From the right, find the first smaller number, swap it with the next larger one, and turn the rest around.")],
  vis=[[[1, 2, 3]], [[1]], [[0, 1]]], edge=[[[-1, 0, 1]], [[5, 6, 7, 8]], [[3, 1, 2]], [[9, -9]], [[1, 2, 3, 4, 5]]],
  rnd=lambda r: [r.sample(range(-9, 10), r.randint(1, 5))], big="[list(range(7))]",
  brute="""
def permute(nums):
    out = [[]]
    for x in nums:
        out = [p[:i] + [x] + p[i:] for p in out for i in range(len(p) + 1)]
    return out
""")

P("subsets-ii", 3, "backtracking arrays sorting", "subsets_with_dup(nums: list[int]) -> list[list[int]]", mode="unordered_nested", title="Subsets With Repeated Numbers",
  gist="you get numbers that can repeat and need every different selection of them, each one only once",
  text="You are given a list of whole numbers that may contain equal values. Return all different selections, also the empty one. Two selections are the same if they hold the same values equally often. The order does not matter.",
  limits=["0 to 14 numbers", "Numbers can repeat"],
  ret="A list of lists without repeated selections.",
  facts=[("Can a selection hold the same value twice?", "Yes, if the list holds it twice."), ("Does the empty selection count?", "Yes.")],
  hints=["Where do equal selections come from?", "What becomes easier when equal numbers stand next to each other?"],
  trap=("Skips an equal number only at the same position of the selection.", "How can you still build a selection that holds the same value twice?"),
  follow=[("How many different selections are there?", "Multiply, for each value, its count plus one."),
          ("Can you solve it without a skip rule?", "Yes. Count each value, and choose for each value how many copies to take.")],
  vis=[[[1, 2, 2]], [[0]], [[4, 4]]], edge=[[[]], [[2, 1, 2]], [[3, 3, 3]], [[1, 1, 2, 2]]],
  rnd=lambda r: [nums(r, 0, 6, 0, 3)], big="[[i // 2 for i in range(16)]]",
  brute="""
def subsets_with_dup(nums):
    found = {tuple(sorted(x for i, x in enumerate(nums) if bits >> i & 1)) for bits in range(1 << len(nums))}
    return [list(x) for x in found]
""")

P("combination-sum-ii", 3, "backtracking arrays sorting", "combination_sum2(candidates: list[int], target: int) -> list[list[int]]", mode="unordered_nested", title="Combination Sum, Each Number Once",
  gist="you may use each number only once and need every different combination that adds up to a target",
  text="You are given a list of positive whole numbers, where values can repeat, and a target. Return every different combination that adds up to the target. Each position of the list may be used at most once. The result must not contain the same combination twice.",
  limits=["1 to 40 numbers from 1 to 50", "The target is between 1 and 30"],
  ret="A list of combinations, each one once. An empty list if there is none.",
  facts=[("Can the same value appear twice in a combination?", "Yes, if the list holds it twice."), ("Does the order matter?", "No.")],
  hints=["Which two things change if every number can be used only once?", "Sort first. When do two equal neighbours lead to the same result?"],
  trap=("Skips equal values at the same level, but can still use both of them.", "How do you handle two equal numbers in the list?"),
  follow=[("How would you speed it up when values repeat very often?", "Group equal values, and choose how many copies of each to use."),
          ("When can you stop early?", "The list is sorted, so stop when the next number is larger than what is left.")],
  vis=[[[10, 1, 2, 7, 6, 1, 5], 8], [[2, 5, 2, 1, 2], 5], [[3], 2]], edge=[[[1, 1], 2], [[1, 1, 1], 2], [[4], 4], [[5, 5, 5], 10]],
  rnd=lambda r: [nums(r, 1, 8, 1, 7), r.randint(1, 12)], big="[[1] * 14 + [2] * 10 + list(range(1, 17)), 24]",
  brute="""
def combination_sum2(candidates, target):
    found = set()
    for bits in range(1, 1 << len(candidates)):
        pick = tuple(sorted(x for i, x in enumerate(candidates) if bits >> i & 1))
        if sum(pick) == target:
            found.add(pick)
    return [list(x) for x in found]
""")

P("word-search", 3, "backtracking matrix dfs", "exist(board: list[list[str]], word: str) -> bool", title="Word Search",
  gist="you get a grid of letters and a word, and need to know whether you can trace the word from cell to cell",
  text="You are given a grid of letters and a word. Start at any cell and move up, down, left or right to spell the word letter by letter. You may not use the same cell twice in one word. Return true if the word can be found.",
  limits=["1 to 6 rows and 1 to 6 columns", "The word has 1 to 15 letters", "Capital and small letters are different"],
  ret="True or false.",
  facts=[("May I move diagonally?", "No, only up, down, left and right."), ("Can I use the same cell twice?", "No, not within one word.")],
  hints=["From which cells can the word start?", "When you stand on a cell that fits, what do you have to remember before you go on?"],
  trap=("Frees a cell again after the search from it is finished.", "What do you do with a cell after a path through it has failed?"),
  follow=[("How can you find out early that there is no answer?", "Compare the letter counts first, and start from the end of the word that is rarer in the grid."),
          ("What if you search for many words in the same grid?", "Put the words into a prefix tree and walk through the grid once.")],
  vis=[[[list("ABCE"), list("SFCS"), list("ADEE")], "ABCCED"], [[list("ABCE"), list("SFCS"), list("ADEE")], "ABCB"], [[["a"]], "a"]],
  edge=[[[["a"]], "b"], [[["a", "a"]], "aaa"], [[["a", "b"], ["c", "d"]], "abdc"], [[["a", "b"]], "ba"], [[["C", "A", "A"], ["A", "A", "A"], ["B", "C", "D"]], "AAB"]],
  rnd=lambda r: [grid(r, r.randint(1, 3), r.randint(1, 4), "ab"), word(r, 1, 6, "ab")], big="[[['A'] * 6 for _ in range(5)] + [['A'] * 5 + ['C']], 'AAAAAAAAB']",
  brute="""
def exist(board, word):
    rows, cols = len(board), len(board[0])
    paths = [[(r, c)] for r in range(rows) for c in range(cols) if board[r][c] == word[0]]
    for ch in word[1:]:
        paths = [p + [(r, c)] for p in paths for r in range(rows) for c in range(cols)
                 if board[r][c] == ch and (r, c) not in p and abs(r - p[-1][0]) + abs(c - p[-1][1]) == 1]
    return bool(paths)
""",
  wrong=[("Uses a cell more than once.", '        board[r][c] = "#"\n', ""),
         ("Does not free the cells after a failed path.", "        board[r][c] = word[i]\n", ""),
         ("Goes only right and down.", "(dfs(r + 1, c, i + 1) or dfs(r - 1, c, i + 1)\n                 or dfs(r, c + 1, i + 1) or dfs(r, c - 1, i + 1))", "(dfs(r + 1, c, i + 1) or dfs(r, c + 1, i + 1))")])

P("palindrome-partitioning", 3, "backtracking strings", "partition(s: str) -> list[list[str]]", mode="unordered",
  gist="you need every way to cut a string so that each part reads the same forwards and backwards",
  text="You are given a string. Cut it into parts so that every part reads the same forwards and backwards. Return all ways to do this. Each way is the list of its parts from left to right. The order of the ways does not matter.",
  limits=["1 to 15 lowercase English letters"],
  ret="A list of ways, where each way is a list of strings.",
  facts=[("Is a single letter fine as a part?", "Yes, it always reads the same both ways."), ("Must the parts keep their order?", "Yes, together they give the string again.")],
  hints=["What are the possible first parts?", "After you cut off a first part, what problem is left?"],
  trap=("Allows the last part to reach the end of the string.", "How does your search know that it has used the whole string?"),
  follow=[("How do you avoid checking the same part again and again?", "Prepare a table that says for each start and end whether the part is a palindrome."),
          ("What if you only need the smallest number of cuts?", "Use dynamic programming: the best cut count for each prefix.")],
  vis=[["aab"], ["a"], ["aba"]], edge=[["ab"], ["aaaa"], ["abba"], ["abcb"], ["racecar"]], rnd=lambda r: [word(r, 1, 8, "ab")], big="['a' * 13]",
  brute="""
def partition(s):
    out = []
    for bits in range(1 << (len(s) - 1)):
        parts, cur = [], s[0]
        for i in range(1, len(s)):
            if bits >> (i - 1) & 1:
                parts.append(cur)
                cur = ""
            cur += s[i]
        parts.append(cur)
        if all(p == p[::-1] for p in parts):
            out.append(parts)
    return out
""")

P("letter-combinations-of-a-phone-number", 3, "backtracking strings hashing", "letter_combinations(digits: str) -> list[str]", mode="unordered", title="Letters on a Phone Keypad",
  gist="on an old phone each digit stands for a few letters, and you need every text a row of digits can mean",
  text='You are given a string of digits from 2 to 9. On a phone keypad 2 is abc, 3 is def, 4 is ghi, 5 is jkl, 6 is mno, 7 is pqrs, 8 is tuv and 9 is wxyz. Return every text you get by choosing one letter for each digit, in order. For an empty string return an empty list.',
  limits=["0 to 8 digits, each from 2 to 9"],
  ret="A list of strings in any order.",
  facts=[("What about an empty input?", "Return an empty list."), ("Can the digits 0 and 1 appear?", "No.")],
  hints=["What are the choices for the first digit?", "How do you handle a row of digits when you do not know its length in advance?"],
  trap=("Returns an empty list for an empty input.", "What should you return when there are no digits?"),
  follow=[("How many texts are there?", "Three or four choices for each digit, multiplied."),
          ("How would you return only real words?", "Walk through a prefix tree of a dictionary at the same time, and stop when no word starts that way.")],
  vis=[["23"], [""], ["7"]], edge=[["2"], ["79"], ["22"], ["999"], ["2345"]], rnd=lambda r: [word(r, 0, 4, "23456789")], big="['2345678']",
  brute="""
def letter_combinations(digits):
    keys = ["", "", "abc", "def", "ghi", "jkl", "mno", "pqrs", "tuv", "wxyz"]
    out = [""] if digits else []
    for d in digits:
        out = [old + ch for old in out for ch in keys[int(d)]]
    return out
""")

P("n-queens", 5, "backtracking matrix", "solve_n_queens(n: int) -> list[list[str]]", mode="unordered", title="N Queens",
  gist="you need every way to place queens on a chess board so that no queen attacks another one",
  text="You are given a number n. Place n queens on an n by n chess board so that no two queens are in the same row, the same column or on the same diagonal. Return every solution. A solution is a list of n strings, one per row, with Q for a queen and a dot for an empty cell. The order of the solutions does not matter.",
  limits=["n is between 1 and 9"],
  ret="A list of boards. An empty list if there is no solution.",
  facts=[("Is there always a solution?", "No. For 2 and 3 there is none, so return an empty list."), ("Do mirrored boards count as different?", "Yes.")],
  hints=["How many queens can stand in one row?", "Place the queens row by row. What do you need to know to check a cell quickly?"],
  trap=("Checks a cell in constant time and removes exactly what it added.", "How do you check quickly whether two queens share a diagonal?"),
  follow=[("How would you only count the solutions?", "The same search without building boards. Bit masks for columns and diagonals make it much faster."),
          ("Can you use the symmetry of the board?", "Place the first queen only in the left half and count twice, with care for the middle column."),
          ("How would you find just one solution for n equal to one thousand?", "Backtracking is too slow. Use a known direct pattern, or start at random and repair conflicts.")],
  vis=[[4], [1], [2]], edge=[[3], [5], [6], [7], [8]], rnd=lambda r: [r.randint(1, 6)], big="[9]",
  brute="""
from itertools import permutations

def solve_n_queens(n):
    out = []
    for cols in permutations(range(n)):
        if all(abs(cols[a] - cols[b]) != b - a for a in range(n) for b in range(a + 1, n)):
            out.append(["".join("Q" if c == q else "." for c in range(n)) for q in cols])
    return out
""")
