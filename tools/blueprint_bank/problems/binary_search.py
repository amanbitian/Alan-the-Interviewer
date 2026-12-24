from dsl import P, nums, word


def rotated(r, low=1, high=9):
    a = sorted(r.sample(range(-10, 20), r.randint(low, high)))
    k = r.randrange(len(a))
    return a[k:] + a[:k]


def time_ops(r):
    ops, now = [], 0
    for _ in range(r.randint(1, 12)):
        if r.random() < .5:
            now += r.randint(1, 3)
            ops.append(["set", r.choice("ab"), word(r, 1, 2, "xyz"), now])
        else:
            ops.append(["get", r.choice("abc"), r.randint(0, now + 2)])
    return [ops]


P("binary-search", 1, "arrays binary_search", "search(nums: list[int], target: int) -> int",
  gist="you get a sorted list of numbers and need the position of one value, much faster than looking at every number",
  text="You are given a list of different whole numbers, sorted from small to large, and a target. Return the position of the target, or -1 if it is not in the list. Positions start at 0. Use logarithmic time.",
  limits=["1 to 100,000 different numbers, sorted from small to large", "Logarithmic time"],
  ret="The position of the target, or minus one.",
  facts=[("Can numbers repeat?", "No, all numbers are different."), ("What if the target is missing?", "Return minus one.")],
  hints=["You look at the middle number. What does it tell you about the rest?", "How much of the list can you throw away after each look?"],
  trap=("Handles a list with one number and a target outside the range.", "What does your loop do when only one number is left?"),
  follow=[("How would you find the position where a missing value belongs?", "When the loop ends, the left border is the insert position."),
          ("What if the list has repeated values and you need the first one?", "On a match, keep searching in the left half until the borders meet.")],
  vis=[[[-1, 0, 3, 5, 9, 12], 9], [[-1, 0, 3], 2], [[5], 5]], edge=[[[5], -5], [[1, 2], 2], [[1, 2], 1], [[1, 3, 5, 7], 8], [[1, 3, 5, 7], 7]],
  rnd=lambda r: (lambda a: [a, r.choice(a) if r.random() < .6 else r.randint(-11, 21)])(sorted(r.sample(range(-10, 20), r.randint(1, 9)))),
  big="[list(range(0, 60000, 3)), 59997]",
  brute="""
def search(nums, target):
    for i, x in enumerate(nums):
        if x == target:
            return i
    return -1
""")

P("search-a-2d-matrix", 3, "arrays matrix binary_search", "search_matrix(matrix: list[list[int]], target: int) -> bool",
  gist="you get a table of numbers that is sorted row by row, and need to say whether it contains a value",
  text="You are given a table of whole numbers. Every row is sorted from small to large, and the first number of each row is larger than the last number of the row before. Return true if the target is in the table. Use logarithmic time.",
  limits=["1 to 300 rows and 1 to 300 columns", "Logarithmic time"],
  ret="True or false.",
  facts=[("Do rows overlap in value?", "No. Each row starts above the end of the row before."), ("Can the table have only one cell?", "Yes.")],
  hints=["What do you get if you write all rows one after the other?", "How do you turn a position in that long list back into a row and a column?"],
  trap=("Turns a position into a row and a column with the number of columns.", "How do you find the row and column of a position in the long list?"),
  follow=[("What if rows and columns are sorted, but rows can overlap?", "Start at the top right corner. Go left when the value is too big and down when it is too small."),
          ("Is one search better than a search for the row and then one in the row?", "Both are logarithmic. One search is less code; two searches read fewer rows when rows are far apart in memory.")],
  vis=[[[[1, 3, 5], [10, 11, 16], [23, 30, 34]], 11], [[[1, 3, 5], [10, 11, 16]], 4], [[[1]], 1]],
  edge=[[[[1]], 0], [[[1, 2, 3, 4]], 4], [[[1], [3], [5]], 3], [[[1, 3], [5, 7]], 8], [[[2, 4, 6], [8, 9, 12]], 8]],
  rnd=lambda r: (lambda c, rows: (lambda a: [[a[i * c:i * c + c] for i in range(rows)], r.choice(a) if r.random() < .5 else r.randint(-11, 31)])(
      sorted(r.sample(range(-10, 30), c * rows))))(r.randint(1, 5), r.randint(1, 5)),
  big="[[[i * 200 + j * 2 // 2 for j in range(200)] for i in range(200)], 39999]",
  brute="""
def search_matrix(matrix, target):
    return any(x == target for row in matrix for x in row)
""")

P("koko-eating-bananas", 3, "arrays binary_search", "min_eating_speed(piles: list[int], h: int) -> int", title="Slowest Speed to Finish in Time",
  gist="somebody eats from piles of bananas at a fixed speed, and you need the slowest speed that still finishes in time",
  text="There are several piles of bananas. Each hour you pick one pile and eat up to k bananas from it. If the pile has fewer left, you eat those and wait for the next hour. Return the smallest whole number k that lets you finish all piles within h hours.",
  limits=["1 to 10,000 piles", "Each pile has 1 to 1,000,000,000 bananas", "h is at least the number of piles"],
  ret="One whole number: the smallest speed.",
  facts=[("Can I eat from two piles in one hour?", "No, only from one pile per hour."), ("Is there always an answer?", "Yes, because there is at least one hour for each pile.")],
  hints=["If one speed is fast enough, what do you know about every higher speed?", "How would you test one given speed?"],
  trap=("Rounds the hours for each pile up, and keeps a speed that works as a candidate.", "How many hours does a pile of seven take at a speed of three?"),
  follow=[("What if you may eat from several piles in one hour?", "Then only the total matters: divide the total by the hours and round up."),
          ("Where else can you use this kind of search?", "Whenever a yes or no test flips once, such as the smallest truck, the longest cable piece, or the number of servers needed.")],
  vis=[[[3, 6, 7, 11], 8], [[30, 11, 23, 4, 20], 5], [[30, 11, 23, 4, 20], 6]], edge=[[[1], 1], [[10], 3], [[1, 1, 1], 9], [[1000000000], 2], [[5, 5], 2]],
  rnd=lambda r: (lambda a: [a, len(a) + r.randint(0, 12)])(nums(r, 1, 6, 1, 25)), big="(lambda a: [a, 25000])([r.randint(1, 10**9) for _ in range(10000)])",
  brute="""
def min_eating_speed(piles, h):
    k = 1
    while sum(p // k + (p % k > 0) for p in piles) > h:
        k += 1
    return k
""".replace("k = 1\n", "k = max(1, sum(piles) // h)   # no slower speed can work\n", 1))

P("find-minimum-in-rotated-sorted-array", 3, "arrays binary_search", "find_min(nums: list[int]) -> int",
  gist="a sorted list was cut and the two parts were swapped, and you need the smallest number without looking at every element",
  text="A list of different whole numbers was sorted from small to large. Then it was rotated: some numbers from the front were moved to the end, in the same order. Return the smallest number. Use logarithmic time.",
  limits=["1 to 100,000 different numbers", "The list may also be not rotated at all", "Logarithmic time"],
  ret="The smallest number.",
  facts=[("Can numbers repeat?", "No, all numbers are different."), ("Is the list always rotated?", "No, it can also be in plain sorted order.")],
  hints=["The list is made of two sorted parts. Where is the smallest number?", "Compare the middle number with the one at the right end. What does each result tell you?"],
  trap=("Works when the list is not rotated at all.", "What does your code return for a list that is already sorted?"),
  follow=[("What changes when numbers can repeat?", "When middle and right are equal you can only drop the right one, so the worst case becomes linear."),
          ("How would you find by how many places the list was rotated?", "Return the position of the smallest number instead of its value.")],
  vis=[[[4, 5, 6, 7, 0, 1, 2]], [[1, 2, 3]], [[2, 1]]], edge=[[[7]], [[1, 2]], [[2, 3, 4, 5, 1]], [[5, 1, 2, 3, 4]], [[3, 4, -2, 0, 1]]],
  rnd=lambda r: [rotated(r)], big="[list(range(7000, 25000)) + list(range(-5, 7000))]",
  brute="""
def find_min(nums):
    low = nums[0]
    for x in nums:
        low = x if x < low else low
    return low
""",
  wrong=[("Compares the middle with the left end.", "def find_min(nums):\n    l, r = 0, len(nums) - 1\n    while l < r:\n        m = (l + r) // 2\n        if nums[m] >= nums[l]:\n            l = m + 1\n        else:\n            r = m\n    return nums[l]"),
         ("Skips the middle although it may be the answer.", "            r = m\n", "            r = m - 1\n"),
         ("Expects that the list is always rotated.", "def find_min(nums):\n    for a, b in zip(nums, nums[1:]):\n        if b < a:\n            return b\n    return nums[-1]")])

P("search-in-rotated-sorted-array", 3, "arrays binary_search", "search(nums: list[int], target: int) -> int",
  gist="a sorted list was cut and the two parts were swapped, and you need to find the position of a value quickly",
  text="A list of different whole numbers was sorted from small to large and then rotated: some numbers from the front were moved to the end, in the same order. You get this list and a target. Return the position of the target, or -1 if it is missing. Use logarithmic time.",
  limits=["1 to 100,000 different numbers", "The list may also be not rotated at all", "Logarithmic time"],
  ret="The position of the target, or minus one.",
  facts=[("Can numbers repeat?", "No, all numbers are different."), ("Is the list always rotated?", "No, it can also be in plain sorted order.")],
  hints=["Cut the list in the middle. What is always true for at least one of the two halves?", "In the sorted half you can check at once whether the target can be inside."],
  trap=("Handles lists with one or two numbers.", "What happens in your code when only two numbers are left?"),
  follow=[("What if numbers can repeat?", "When left, middle and right are equal, you can only shrink both ends by one, so the worst case becomes linear."),
          ("Can you solve it with two simple searches?", "Yes. First find the smallest number, then run a normal binary search in the right part.")],
  vis=[[[4, 5, 6, 7, 0, 1, 2], 0], [[4, 5, 6, 7, 0, 1, 2], 3], [[3, 1], 1]], edge=[[[1], 1], [[1], 0], [[1, 2, 3, 4], 4], [[3, 1], 3], [[5, 1, 3], 5], [[2, 3, 4, 5, 1], 1]],
  rnd=lambda r: (lambda a: [a, r.choice(a) if r.random() < .7 else r.randint(-11, 21)])(rotated(r)), big="[list(range(7000, 25000)) + list(range(-5, 7000)), 6998]",
  brute="""
def search(nums, target):
    for i, x in enumerate(nums):
        if x == target:
            return i
    return -1
""",
  wrong=[("Runs a normal binary search.", "def search(nums, target):\n    l, r = 0, len(nums) - 1\n    while l <= r:\n        m = (l + r) // 2\n        if nums[m] == target:\n            return m\n        if nums[m] < target:\n            l = m + 1\n        else:\n            r = m - 1\n    return -1"),
         ("Forgets that left and middle can be the same position.", "if nums[l] <= nums[m]:", "if nums[l] < nums[m]:"),
         ("Leaves out the left border of the sorted half.", "if nums[l] <= target < nums[m]:", "if nums[l] < target < nums[m]:")])

P("time-based-key-value-store", 3, "hashing binary_search design",
  cls="TimeMap(); set(key: str, value: str, timestamp: int); get(key: str, timestamp: int) -> str",
  gist="you need to build a store that remembers old values and can tell you what a key was at a given time",
  text="Build a class TimeMap. set stores a value for a key at a time. get returns the value that the key had at the given time: the one with the latest time that is not after it. If there is none, get returns an empty string. The tests run a list of operations and collect the results of get in order.",
  limits=["Up to 50,000 operations", "The times given to set always go up", "Keys and values are short strings"],
  ret="get returns a string. set returns nothing.",
  facts=[("What if the key does not exist?", "Return an empty string."), ("Can set be called with an older time?", "No, the times always go up."), ("What if the time matches exactly?", "Then that value counts.")],
  hints=["What do you need to store for each key?", "The times of one key are already in order. How can you use that when you read?"],
  trap=("Counts an exact time as a match and handles a time before the first value.", "What do you return for a time before the first value?"),
  follow=[("What if times could arrive out of order?", "Insert at the right place with binary search, or use a balanced tree per key."),
          ("How would you stop the store from growing for ever?", "Drop old versions after a time limit, but keep the newest one before the limit.")],
  vis=[[[["set", "a", "x", 1], ["set", "a", "y", 4], ["get", "a", 3], ["get", "a", 4]]], [[["get", "a", 5]]], [[["set", "k", "v", 5], ["get", "k", 4], ["get", "k", 9]]]],
  edge=[[[["set", "a", "x", 1], ["get", "b", 1]]], [[["set", "a", "x", 2], ["set", "b", "y", 3], ["get", "a", 3], ["get", "b", 2]]], [[["set", "a", "x", 1], ["get", "a", 0], ["get", "a", 1]]],
        [[["set", "a", "p", 1], ["set", "a", "q", 2], ["set", "a", "r", 3], ["get", "a", 2], ["get", "a", 100]]]],
  rnd=time_ops, big="[[['set', 'a', 'v' + str(i % 10), i + 1] for i in range(12000)] + [['get', 'a', r.randint(0, 6000)] for _ in range(3000)]]",
  brute="""
class TimeMap:
    def __init__(self):
        self.log = []

    def set(self, key, value, timestamp):
        self.log.append((key, value, timestamp))

    def get(self, key, timestamp):
        best = ""
        for k, v, t in self.log:
            if k == key and t <= timestamp:
                best = v
        return best
""")

P("median-of-two-sorted-arrays", 5, "arrays binary_search", "find_median(a: list[int], b: list[int]) -> float", mode="float",
  gist="you get two sorted lists and need the median of all numbers together, without merging the lists",
  text="You are given two lists of whole numbers, each sorted from small to large. Return the median of all numbers together. With an even count, the median is the average of the two middle numbers. Use logarithmic time.",
  limits=["Each list has 0 to 100,000 numbers, and together they have at least one", "Logarithmic time"],
  ret="One decimal number.",
  facts=[("Can one list be empty?", "Yes, but not both."), ("Can numbers repeat?", "Yes, also across the two lists.")],
  hints=["The median splits all numbers into two halves of equal size. What must be true about those halves?", "If you decide how many numbers the shorter list gives to the lower half, what follows for the other list?"],
  third="Choose how many numbers the shorter list gives to the lower half. The other list gives the rest. Then use binary search to find the choice where every number on the left is at most every number on the right.",
  trap=("Handles an empty list and a cut at the very start or end of a list.", "What happens when all numbers of one list are smaller than the other list?"),
  follow=[("Why do you search in the shorter list?", "It is faster, and the cut in the longer list can then never fall outside."),
          ("How would you find the k-th smallest number of both lists?", "The same cut, with k numbers in the lower half."),
          ("What if you have many sorted lists?", "Binary search on the value and count the smaller numbers in every list, or merge with a heap.")],
  vis=[[[1, 3], [2]], [[1, 2], [3, 4]], [[], [1]]], edge=[[[5], []], [[1, 1], [1, 1]], [[1, 2, 3], [10, 20, 30, 40]], [[10, 20], [1, 2, 3]], [[-5, 0], [0, 7]], [[2], [1, 3, 4, 5]]],
  rnd=lambda r: next([a, b] for a, b in iter(lambda: (sorted(nums(r, 0, 6, -9, 9)), sorted(nums(r, 0, 6, -9, 9))), None) if a or b),
  big="[list(range(0, 40000, 2)), list(range(-9, 40000, 3))]",
  brute="""
def find_median(a, b):
    m = sorted(a + b)
    n = len(m)
    return float(m[n // 2]) if n % 2 else (m[n // 2 - 1] + m[n // 2]) / 2
""")
