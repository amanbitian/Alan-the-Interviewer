from dsl import P, nums, word

P("contains-duplicate", 1, "arrays hashing", "contains_duplicate(nums: list[int]) -> bool",
  gist="you get a list of numbers and need to say whether any number appears more than once",
  text="You are given a list of whole numbers. Return true if at least one value appears two or more times, and false if all values are different.",
  limits=["0 to 100,000 numbers", "Each number is between -1,000,000,000 and 1,000,000,000"],
  ret="True or false.",
  facts=[("Can the list be empty?", "Yes. An empty list has no duplicate, so the answer is false."), ("Is the list sorted?", "No, the numbers come in any order.")],
  hints=["What would you need to remember while you walk through the list?", "You need to know very quickly whether you have already seen a value."],
  trap=("Handles an empty list and a list with one number.", "Which small inputs would you test first?"),
  follow=[("What would you do if you could not use extra memory?", "Sort in place and compare neighbours. That costs n log n time and changes the input."),
          ("The numbers now arrive as an endless stream. What changes?", "The set keeps growing, so limit it with a time window, or use a Bloom filter and accept rare false alarms.")],
  vis=[[[1, 2, 3, 1]], [[4, 7, 9]], [[5, 5]]], edge=[[[]], [[8]], [[0, -1, 1, 0]], [[1, 1, 2, 2]]],
  rnd=lambda r: [nums(r, 0, 7, -6, 6)], big="[r.sample(range(-10**9, 10**9), 40000)]",
  brute="""
def contains_duplicate(nums):
    return any(nums[i] == nums[j] for i in range(len(nums)) for j in range(i))
""",
  wrong=[("Adds the number before it checks.", "        if x in seen:\n            return True\n        seen.add(x)", "        seen.add(x)\n        if x in seen:\n            return True"),
         ("Compares neighbours only, without sorting.", "def contains_duplicate(nums):\n    return any(a == b for a, b in zip(nums, nums[1:]))")])

P("valid-anagram", 1, "strings hashing", "is_anagram(s: str, t: str) -> bool",
  gist="you get two words and need to say whether one is a reordering of the letters of the other",
  text="You are given two strings, s and t. Return true if t uses exactly the same letters as s, each the same number of times. The order does not matter. Otherwise return false.",
  limits=["Each string has 1 to 50,000 characters", "Only lowercase English letters"],
  ret="True or false.",
  facts=[("Are capital letters possible?", "No, only lowercase English letters."), ("Can the two strings have different lengths?", "Yes. Then the answer is false.")],
  hints=["What has to be equal in two words made of the same letters?", "Think about how often each letter appears."],
  trap=("Handles words of different lengths and repeated letters.", "What happens when the two words do not have the same length?"),
  follow=[("What changes if the text can contain any Unicode character?", "Use a dict instead of 26 fixed counters, and agree on how accents are normalised first."),
          ("You must compare one word with a million others. How would you prepare?", "Store a key for each word, such as its sorted letters or its letter counts, and look the key up in a dict.")],
  vis=[["tea", "eat"], ["rat", "car"], ["aab", "abb"]], edge=[["a", "a"], ["ab", "a"], ["a", "ab"], ["aacc", "ccac"]],
  rnd=lambda r: (lambda s: [s, "".join(r.sample(s, len(s))) if r.random() < .5 else word(r, 1, 6)])(word(r, 1, 6)),
  big="(lambda s: [s, s[::-1]])(''.join(r.choice('abcdefghijklmnopqrstuvwxyz') for _ in range(50000)))",
  brute="""
def is_anagram(s, t):
    rest = list(t)
    for ch in s:
        if ch not in rest:
            return False
        rest.remove(ch)
    return not rest
""",
  wrong=[("Compares only which letters appear, not how often.", "def is_anagram(s, t):\n    return set(s) == set(t)"),
         ("Forgets the length check.", "    if len(s) != len(t):\n        return False\n", "")])

P("two-sum", 2, "arrays hashing", "two_sum(nums: list[int], target: int) -> list[int]",
  gist="you get a list of numbers and a target, and need to find the two numbers that add up to it",
  text="You are given a list of whole numbers and a target. Exactly one pair of different positions holds two numbers that add up to the target. Return the two positions, the smaller one first. Positions start at 0.",
  limits=["2 to 30,000 numbers", "Each number is between -1,000,000,000 and 1,000,000,000", "Exactly one pair works"],
  ret="A list with the two positions, the smaller one first.",
  facts=[("Can I use the same element twice?", "No, the two positions must be different. Two equal values at different positions are fine."), ("Is the list sorted?", "No, the numbers come in any order.")],
  hints=["When you look at one number, what exactly do you need the other one to be?", "Find a way to check at once whether you have already passed that partner."],
  trap=("Does not pair a number with itself, and handles two equal numbers.", "What happens when the partner has the same value as the number itself?"),
  follow=[("What if the list were already sorted?", "Two pointers from both ends give linear time with constant memory."),
          ("What if several pairs can work and you need all of them?", "Keep every position for each value and collect all matches; say how duplicates are reported."),
          ("The list no longer fits in memory. What would you do?", "Sort on disk and use two pointers, or split the numbers by hash so partners land in the same part.")],
  vis=[[[2, 7, 11, 15], 9], [[3, 2, 4], 6], [[3, 3], 6]], edge=[[[0, 4, 3, 0], 0], [[-1, -2, -3, -4, -5], -8], [[5, 1, 8, 5], 10], [[1, 2], 3]],
  why=["2 + 7 = 9"],
  rnd=lambda r: next([a, a[i] + a[j]] for _ in range(999) for a in [nums(r, 2, 7, -9, 9)] for i, j in [sorted(r.sample(range(len(a)), 2))]
                     if sum(a[x] + a[y] == a[i] + a[j] for y in range(len(a)) for x in range(y)) == 1),
  big="(lambda a: [a + [2 * 10**9 + 7, 1], 2 * 10**9 + 8])(r.sample(range(2, 10**9, 2), 25000))",
  brute="""
def two_sum(nums, target):
    for i in range(len(nums)):
        for j in range(i + 1, len(nums)):
            if nums[i] + nums[j] == target:
                return [i, j]
""",
  wrong=[("Stores the number before looking it up, so it can pair with itself.", "        need = target - x\n        if need", "        need = target - x\n        pos[x] = i\n        if need"),
         ("Returns the values, not the positions.", "return [pos[need], i]", "return [need, x]"),
         ("Uses two pointers on an unsorted list.", "def two_sum(nums, target):\n    l, r = 0, len(nums) - 1\n    while l < r:\n        s = nums[l] + nums[r]\n        if s == target:\n            return [l, r]\n        if s < target:\n            l += 1\n        else:\n            r -= 1")])

P("group-anagrams", 3, "strings hashing sorting", "group_anagrams(words: list[str]) -> list[list[str]]", mode="unordered_nested",
  gist="you get a list of words and need to put the words made of the same letters into groups",
  text="You are given a list of words. Put words that use exactly the same letters, each the same number of times, into one group. Return all groups. The order of the groups and the order inside a group do not matter.",
  limits=["1 to 10,000 words", "Each word has 0 to 100 lowercase English letters"],
  ret="A list of groups, where each group is a list of words. Any order is fine.",
  facts=[("Can the same word appear twice?", "Yes, and both copies go into the group."), ("Can a word be empty?", "Yes. Empty words form one group together.")],
  hints=["What do all the words of one group have in common?", "Find a label that comes out the same for every word in a group, and use it to look the group up."],
  trap=("Handles repeated words and the empty word.", "What happens when the same word is in the list twice?"),
  follow=[("The words are now very long. Can you avoid sorting their letters?", "Use the 26 letter counts as the key, so each word costs linear time."),
          ("How would you do this on many machines?", "Send each word to a machine by the hash of its key, then group on each machine.")],
  vis=[[["eat", "tea", "tan", "ate"]], [["ab", "ba", "ab"]], [["dog"]]], edge=[[[""]], [["", "a", ""]], [["aab", "abb", "bab"]], [["abc", "cab", "xyz", "zyx", "abc"]]],
  rnd=lambda r: [[word(r, 0, 3) for _ in range(r.randint(1, 8))]],
  big="[[''.join(r.choice('abcdefgh') for _ in range(6)) for _ in range(10000)]]",
  brute="""
def group_anagrams(words):
    groups = []
    for w in words:
        for g in groups:
            if sorted(g[0]) == sorted(w):
                g.append(w)
                break
        else:
            groups.append([w])
    return groups
""",
  wrong=[("Uses the set of letters as the key, so repeated letters are lost.", 'key = "".join(sorted(w))', "key = frozenset(w)"),
         ("Drops repeated words.", "    for w in words:", "    for w in set(words):")])

P("top-k-frequent-elements", 3, "hashing heap bucket_sort", "top_k_frequent(nums: list[int], k: int) -> list[int]", mode="unordered", title="The K Most Common Numbers",
  gist="you get a list of numbers and need the k numbers that appear most often",
  text="You are given a list of whole numbers and a number k. Return the k different values that appear most often, in any order. The input is chosen so that the answer is always clear: there is no tie for the last place.",
  limits=["1 to 100,000 numbers", "k is at least 1 and at most the number of different values"],
  ret="A list of k values in any order.",
  facts=[("What about ties?", "There is never a tie that would make the answer unclear."), ("Can numbers be negative?", "Yes.")],
  hints=["Split the work into two parts. What is the first thing you need to know about each number?", "After counting, you do not need everything sorted. How large can a count get?"],
  trap=("Handles a number that fills the whole list, so its count equals the length of the list.", "What happens if every number in the list is the same?"),
  follow=[("Can you solve it with a heap, and when is that better?", "A min-heap of size k gives n log k time and small memory. It is better when k is small or the data is a stream."),
          ("The numbers are a live stream and an approximate answer is enough. What would you use?", "A count-min sketch or the Misra-Gries method together with a small heap.")],
  vis=[[[1, 1, 1, 2, 2, 3], 2], [[7], 1], [[4, 4, 4, 9, 9, -1], 1]], edge=[[[5, 5, 5, 5], 1], [[1, 2, 3], 3], [[-1, -1, 2, 2, 2, 0], 2], [[3, 3, 1, 1, 1, 2, 2, 2, 2], 3]],
  rnd=lambda r: next([a, k] for _ in range(999) for a in [nums(r, 1, 10, -3, 3)] for c in [sorted((a.count(x) for x in set(a)), reverse=True)]
                     for k in [r.randint(1, len(c))] if k == len(c) or c[k - 1] > c[k]),
  big="args = [[v for v in range(12000) for _ in range(1 + (v < 5) * (v + 2))], 5]\nr.shuffle(args[0])",
  brute="""
def top_k_frequent(nums, k):
    out = []
    for _ in range(k):
        out.append(max((x for x in nums if x not in out), key=nums.count))
    return out
""",
  wrong=[("Returns the largest numbers instead of the most frequent ones.", "def top_k_frequent(nums, k):\n    return sorted(set(nums))[-k:]"),
         ("Makes one bucket too few, so a list of equal numbers crashes.", "range(len(nums) + 1)]", "range(len(nums))]"),
         ("Reads the buckets from the smallest count.", "range(len(nums), 0, -1)", "range(1, len(nums) + 1)")])

P("product-of-array-except-self", 3, "arrays prefix_sums", "product_except_self(nums: list[int]) -> list[int]",
  gist="for every position in a list you need the product of all the other numbers, without dividing",
  text="You are given a list of whole numbers. Return a new list where each position holds the product of all the other numbers in the input. Do not use division, and aim for linear time.",
  limits=["2 to 20,000 numbers", "Each number is between -30 and 30", "Every product that you need fits in 32 bits"],
  ret="A list of the same length, where each value is the product of all other numbers.",
  facts=[("Can there be zeros?", "Yes, even more than one."), ("Why can I not divide?", "It is a rule of this problem. Division also breaks when there is a zero.")],
  hints=["For one position, split the other numbers into two parts. Which two?", "Can you reuse the product you built for the position before?"],
  trap=("Handles one zero and two zeros in the list.", "What should the answer look like when there are zeros in the list?"),
  follow=[("How much extra memory do you use besides the answer?", "Constant memory, if the left products go straight into the answer and the right product is one variable."),
          ("If division were allowed, how would you treat zeros?", "Count the zeros. With one zero only its position is not zero; with two or more, everything is zero.")],
  vis=[[[1, 2, 3, 4]], [[0, 2, 3]], [[5, -2]]], edge=[[[0, 0]], [[4, 0, 2, 0]], [[-1, -1, -1]], [[1, 1, 1, 1]]],
  rnd=lambda r: [nums(r, 2, 6, -4, 4)], big="(lambda a: [a])([r.choice([1, 1, -1]) for _ in range(20000)])",
  brute="""
def product_except_self(nums):
    out = []
    for i in range(len(nums)):
        p = 1
        for j in range(len(nums)):
            if j != i:
                p *= nums[j]
        out.append(p)
    return out
""",
  wrong=[("Divides the total product, which breaks on zero.", "def product_except_self(nums):\n    total = 1\n    for x in nums:\n        total *= x\n    return [total // x if x else 0 for x in nums]"),
         ("Includes the number itself in the left product.", "        out[i] = left\n        left *= nums[i]", "        left *= nums[i]\n        out[i] = left")])

P("valid-sudoku", 3, "arrays matrix hashing", "is_valid_sudoku(board: list[str]) -> bool",
  gist="you get a partly filled sudoku board and need to check that no rule is broken so far",
  text="You are given a 9 by 9 sudoku board as 9 strings of 9 characters. A dot is an empty cell. Return true if no digit from 1 to 9 appears twice in any row, any column or any of the nine 3 by 3 boxes. The board does not have to be solvable.",
  limits=["The board is always 9 by 9", "Each character is a dot or a digit from 1 to 9"],
  ret="True or false.",
  facts=[("Do I have to solve the board?", "No. Only check the digits that are already there."), ("Is an empty board valid?", "Yes.")],
  hints=["In how many groups does one single cell have to be unique?", "While you visit each cell once, remember the digits of its row, its column and its box."],
  trap=("Finds the right box from the row and the column.", "How do you know which box a cell belongs to?"),
  follow=[("How would you check a 16 by 16 board?", "The same idea with box size 4 and more symbols. Take the box size from the board."),
          ("The player changes one cell at a time. How do you keep the check fast?", "Keep the sets, or counts, between moves and update only the three groups of the changed cell.")],
  vis=[[["53..7....", "6..195...", ".98....6.", "8...6...3", "4..8.3..1", "7...2...6", ".6....28.", "...419..5", "....8..79"]],
       [["5.......5"] + ["........."] * 8], [["5........", ".5......."] + ["........."] * 7]],
  edge=[[["........."] * 9], [["1........"] + ["........."] * 7 + ["1........"]], [["........."] * 6 + ["......7..", ".........", "........7"]], [["12.......", "21......."] + ["........."] * 7], [["..12.....", "........."] + ["........."] * 7]],
  rnd=lambda r: [(lambda b: ["".join(row) for row in b])([[r.choice("123456789") if r.random() < .11 else "." for _ in range(9)] for _ in range(9)])],
  big="[[''.join(str((3 * (y % 3) + y // 3 + x) % 9 + 1) for x in range(9)) for y in range(9)]]",
  brute="""
def is_valid_sudoku(board):
    cells = [(r, c) for r in range(9) for c in range(9) if board[r][c] != "."]
    for r, c in cells:
        for y, x in cells:
            if (r, c) != (y, x) and board[r][c] == board[y][x]:
                if r == y or c == x or (r // 3 == y // 3 and c // 3 == x // 3):
                    return False
    return True
""")

P("encode-and-decode-strings", 3, "strings design", "encode(strs: list[str]) -> str; decode(s: str) -> list[str]",
  gist="you need to pack a list of texts into one single string and then get the exact list back",
  text="Write two functions. encode turns a list of strings into one string. decode gets that string and returns the original list. The strings may contain any character, also the ones you use to separate them. The test calls decode(encode(strs)) and compares the result with strs.",
  limits=["0 to 5,000 strings", "Each string has 0 to 200 characters of any kind"],
  ret="encode returns one string. decode returns the original list.",
  facts=[("Which characters can appear?", "Any character, including digits, spaces and the separator you choose."), ("Can a string be empty?", "Yes, and the whole list can be empty too.")],
  hints=["What goes wrong if you join the strings with a comma?", "How could the reader know in advance where a string ends?"],
  trap=("Handles empty strings, an empty list, and texts that contain the separator.", "What happens if a text contains the same characters that you use as a mark?"),
  follow=[("The data now goes over a network and one byte can be damaged. What would you add?", "A checksum for the message, and maybe a length for the whole message."),
          ("Why not just use JSON?", "That works and is often the right choice in practice. Explain that it escapes special characters, which is the other classic solution.")],
  vis=[[["hi", "a#b"]], [[""]], [["12", "3"]]], edge=[[[]], [["", "#", "12#x"]], [["", ""]], [["1#a", "2,b", "3|c", "4\\d"]], [["abcdefghijklmnop"]]],
  adapter=(["strs"], """
def run_encode(strs):
    packed = encode(strs)
    if not isinstance(packed, str):
        raise TypeError("encode must return one string")
    return decode(packed)
""", """
function runEncode(strs) {
  const packed = encode(strs);
  if (typeof packed !== "string") throw new TypeError("encode must return one string");
  return decode(packed);
}
"""),
  rnd=lambda r: [[word(r, 0, 12, "ab#1,|\\") for _ in range(r.randint(0, 5))]],
  big="[[''.join(r.choice('ab#12,') for _ in range(40)) for _ in range(5000)]]",
  brute="""
def encode(strs):
    # Escape the escape character and the end mark, one character at a time.
    out = ""
    for s in strs:
        for ch in s:
            out += "\\\\" + ch if ch in "\\\\;" else ch
        out += ";"
    return out

def decode(s):
    out, cur, i = [], "", 0
    while i < len(s):
        if s[i] == "\\\\":
            cur += s[i + 1]
            i += 1
        elif s[i] == ";":
            out.append(cur)
            cur = ""
        else:
            cur += s[i]
        i += 1
    return out
""",
  js="""
function encode(strs) { return strs.map((s) => s.length + "#" + s).join(""); }
function decode(s) {
  const out = [];
  let i = 0;
  while (i < s.length) {
    const j = s.indexOf("#", i), size = Number(s.slice(i, j));
    out.push(s.slice(j + 1, j + 1 + size));
    i = j + 1 + size;
  }
  return out;
}
""",
  wrong=[("Joins with a separator that can also be in the text.", "def encode(strs):\n    return '#'.join(strs)\n\ndef decode(s):\n    return s.split('#')"),
         ("Reads only one digit of the length.", '        j = s.index("#", i)', "        j = i + 1")])

P("longest-consecutive-sequence", 3, "arrays hashing", "longest_consecutive(nums: list[int]) -> int",
  gist="you get an unsorted list of numbers and need the length of the longest run of numbers that follow each other",
  text="You are given an unsorted list of whole numbers. Find the longest run of values x, x + 1, x + 2 and so on that are all in the list. The positions do not matter. Return the length of that run. Aim for linear time.",
  limits=["0 to 50,000 numbers", "Each number is between -1,000,000,000 and 1,000,000,000"],
  ret="One number: the length of the longest run. Return 0 for an empty list.",
  facts=[("Do the numbers have to be next to each other in the list?", "No, only their values must follow each other."), ("Do duplicates count?", "No, a value counts once.")],
  hints=["If you could look up any number at once, how would you grow a run?", "From which numbers is it worth starting to count?"],
  trap=("Handles duplicates and an empty list.", "What changes when the same number appears several times?"),
  follow=[("Why is this linear even though there is a loop inside a loop?", "The inner loop starts only at the beginning of a run, so each number is counted at most once."),
          ("Numbers now arrive one at a time. How would you keep the answer up to date?", "Store the run length at both ends of each run and join neighbours when a number arrives, or use union-find.")],
  vis=[[[100, 4, 200, 1, 3, 2]], [[1, 1, 2]], [[10, 30, 20]]], edge=[[[]], [[7]], [[0, -1, 1, -2]], [[5, 5, 5]], [[9, 1, 4, 7, 3, -1, 0, 5, 8, -1, 6]]],
  why=["the run 1, 2, 3, 4"],
  rnd=lambda r: [nums(r, 0, 10, -6, 8)], big="args = [list(range(-20000, 20000))]\nr.shuffle(args[0])",
  brute="""
def longest_consecutive(nums):
    best = 0
    for x in nums:
        n = 1
        while x + n in nums:
            n += 1
        best = max(best, n)
    return best
""",
  wrong=[("Counts duplicates after sorting.", "def longest_consecutive(nums):\n    nums.sort()\n    best = cur = 1 if nums else 0\n    for a, b in zip(nums, nums[1:]):\n        cur = cur + 1 if b - a <= 1 else 1\n        best = max(best, cur)\n    return best"),
         ("Returns 1 for an empty list.", "best = 0", "best = 1")])
