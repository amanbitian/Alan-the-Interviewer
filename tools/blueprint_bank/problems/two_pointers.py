from dsl import P, nums, word

P("valid-palindrome", 2, "strings two_pointers", "is_palindrome(s: str) -> bool",
  gist="you get a line of text and need to say whether it reads the same forwards and backwards, looking only at letters and digits",
  text="You are given a string. Ignore every character that is not a letter or a digit, and treat capital and small letters as equal. Return true if what is left reads the same forwards and backwards.",
  limits=["1 to 100,000 characters", "Only plain English characters, digits, spaces and punctuation"],
  ret="True or false.",
  facts=[("What if no letter or digit is left?", "Then the answer is true."), ("Do digits count?", "Yes, digits are compared like letters.")],
  hints=["Which two characters must be equal first?", "You can compare from both ends without building a new string."],
  trap=("Skips punctuation safely, also when the string has no letters at all.", "What does your code do with a string that has only punctuation?"),
  follow=[("What if you may delete one character to make it a palindrome?", "At the first mismatch, try skipping the left or the right character and check the rest once."),
          ("How would you handle text in other languages?", "Normalise the text first, compare whole characters and not bytes, and use proper case folding.")],
  vis=[["A man, a plan, a canal: Panama"], ["race a car"], ["No lemon, no melon!"]], edge=[[" "], [".,"], ["0P"], ["a."], ["ab"], ["1a2 2A1"]],
  rnd=lambda r: [(lambda s: s + "," + s[::-1].upper() if r.random() < .5 else s)(word(r, 1, 5, "aAb1 ,."))],
  big="(lambda s: [s + s[::-1].upper()])(''.join(r.choice('abcde ,.') for _ in range(50000)))",
  brute="""
def is_palindrome(s):
    clean = ""
    for ch in s:
        if ch.isalnum():
            clean = clean + ch.lower()
    for i in range(len(clean)):
        if clean[i] != clean[len(clean) - 1 - i]:
            return False
    return True
""",
  wrong=[("Compares capital and small letters as different.", "s[l].lower() != s[r].lower()", "s[l] != s[r]"),
         ("Does not ignore punctuation.", "def is_palindrome(s):\n    s = s.lower().replace(' ', '')\n    return s == s[::-1]"),
         ("Drops digits.", "def is_palindrome(s):\n    s = [c.lower() for c in s if c.isalpha()]\n    return s == s[::-1]")])

P("two-sum-ii", 2, "arrays two_pointers", "two_sum_sorted(numbers: list[int], target: int) -> list[int]", title="Two Sum on a Sorted Array",
  gist="you get a sorted list and a target, and need the two numbers that add up to the target, using almost no extra memory",
  text="You are given a list of whole numbers sorted from small to large, and a target. Exactly one pair of different positions adds up to the target. Return the two positions, the smaller one first. Here positions start at 1. Use only constant extra memory.",
  limits=["2 to 30,000 numbers, sorted from small to large", "Exactly one pair works", "Constant extra memory"],
  ret="A list with the two positions, counted from 1, the smaller one first.",
  facts=[("Do positions start at zero or one?", "At one."), ("Can numbers repeat?", "Yes, but exactly one pair of positions works.")],
  hints=["The list is sorted. What does that tell you when a sum is too big?", "Start with the smallest and the largest number."],
  trap=("Explains why moving a pointer never skips the answer.", "How can you be sure that you never move past the right pair?"),
  follow=[("Would binary search work too?", "Yes, search the partner for each number. That is n log n, slower than two pointers but still constant memory."),
          ("What if you need all pairs?", "Continue after a match, move both pointers, and skip equal values.")],
  vis=[[[2, 7, 11, 15], 9], [[1, 3, 4, 8], 7], [[-5, -1, 0, 6], 1]], edge=[[[-1, 0], -1], [[3, 3], 6], [[1, 2, 2, 9], 4], [[-9, -7, -2, 5], -16]],
  rnd=lambda r: next([a, a[i] + a[j]] for _ in range(999) for a in [sorted(nums(r, 2, 7, -9, 9))] for i, j in [sorted(r.sample(range(len(a)), 2))]
                     if sum(a[x] + a[y] == a[i] + a[j] for y in range(len(a)) for x in range(y)) == 1),
  big="(lambda a: [sorted(a) + [10**9 + 2, 10**9 + 5], 2 * 10**9 + 7])(r.sample(range(1, 10**9, 2), 25000))",
  brute="""
def two_sum_sorted(numbers, target):
    for i in range(len(numbers)):
        for j in range(i + 1, len(numbers)):
            if numbers[i] + numbers[j] == target:
                return [i + 1, j + 1]
""")

P("3sum", 3, "arrays two_pointers sorting", "three_sum(nums: list[int]) -> list[list[int]]", mode="unordered_nested", title="Three Sum",
  gist="you get a list of numbers and need every different group of three numbers that adds up to zero",
  text="You are given a list of whole numbers. Return all different groups of three numbers, taken from three different positions, that add up to zero. Two groups with the same three values count as one. The order does not matter.",
  limits=["0 to 1,500 numbers", "Each number is between -100,000 and 100,000"],
  ret="A list of groups with three numbers each, without repeated groups.",
  facts=[("Can the same group appear twice in the answer?", "No, each group of values appears once."), ("Can I use one element twice?", "No, but equal values at different positions are fine.")],
  hints=["If you fix one of the three numbers, what problem is left?", "Sorting first makes the rest of the search and the duplicates easier."],
  trap=("Avoids repeated groups without a slow check at the end.", "How do you make sure the same group is not reported twice?"),
  follow=[("How would you find the group whose sum is closest to a target?", "The same sorted scan, but remember the best distance so far."),
          ("How would you extend it to four numbers?", "Fix two numbers with two loops and use two pointers for the rest, so n to the power of 3.")],
  vis=[[[-1, 0, 1, 2, -1, -4]], [[0, 1, 1]], [[0, 0, 0, 0]]], edge=[[[]], [[1, 2]], [[-2, 0, 0, 2, 2]], [[3, -2, 1, 0]], [[-2, -2, 4, 1, 1, 1]]],
  rnd=lambda r: [nums(r, 0, 8, -4, 4)], big="[[r.randint(-10**5, 10**5) for _ in range(1000)]]",
  brute="""
def three_sum(nums):
    n, found = len(nums), []
    for i in range(n):
        for j in range(i + 1, n):
            for k in range(j + 1, n):
                t = sorted([nums[i], nums[j], nums[k]])
                if sum(t) == 0 and t not in found:
                    found.append(t)
    return found
""",
  wrong=[("Reports the same group again when the first number repeats.", "        if i > 0 and a == nums[i - 1]:\n            continue\n", ""),
         ("Does not skip equal second numbers.", "                while l < r and nums[l] == nums[l - 1]:\n                    l += 1\n", ""),
         ("Stops at zero too early, so three zeros are missed.", "if a > 0:", "if a >= 0:")])

P("container-with-most-water", 3, "arrays two_pointers greedy", "max_area(height: list[int]) -> int",
  gist="you get the heights of vertical lines and need the two lines that hold the most water between them",
  text="You are given a list of heights. Position i holds a vertical line with that height. Two lines and the ground form a tank. Its water is the distance between the lines times the shorter height. Return the largest amount of water that any two lines can hold.",
  limits=["2 to 100,000 lines", "Each height is between 0 and 10,000"],
  ret="One number: the largest area.",
  facts=[("Do the lines in between take up space?", "No, ignore them."), ("Can a height be zero?", "Yes. Such a line holds no water.")],
  hints=["Start with the widest tank. What do you lose when you make it narrower?", "Which of the two lines is worth replacing?"],
  trap=("Explains why the shorter line is the one to move.", "What would happen if you moved the taller line instead?"),
  follow=[("What if both lines have the same height?", "Move either one. Any better tank must replace both."),
          ("How is this different from the rain water problem?", "There every bar holds water above it and the bars in between matter. Here only two lines count.")],
  vis=[[[1, 8, 6, 2, 5, 4, 8, 3, 7]], [[1, 1]], [[4, 3, 2, 1, 4]]], why=["lines with height 8 and 7, distance 7"],
  edge=[[[0, 5]], [[1, 2, 1]], [[2, 9, 9, 2]], [[1, 2, 3, 4, 5, 6]], [[6, 5, 4, 3, 2, 1]]],
  rnd=lambda r: [nums(r, 2, 8, 0, 9)], big="[[r.randint(0, 10000) for _ in range(25000)]]",
  brute="""
def max_area(height):
    best = 0
    for i in range(len(height)):
        for j in range(i):
            best = max(best, (i - j) * min(height[i], height[j]))
    return best
""",
  wrong=[("Moves the taller line.", "if height[l] < height[r]:", "if height[l] > height[r]:"),
         ("Uses the taller line for the area.", "min(height[l], height[r])", "max(height[l], height[r])"),
         ("Checks only the two highest lines.", "def max_area(height):\n    i, j = sorted(range(len(height)), key=lambda k: height[k])[-2:]\n    return abs(i - j) * min(height[i], height[j])")])

P("trapping-rain-water", 4, "arrays two_pointers", "trap(height: list[int]) -> int",
  gist="you get the heights of bars next to each other and need to know how much rain water stays between them",
  text="You are given a list of bar heights. Every bar is 1 wide and the bars stand next to each other. After heavy rain, water stays above a bar if there is a higher bar somewhere on both sides. Return the total amount of water that stays.",
  limits=["1 to 100,000 bars", "Each height is between 0 and 100,000"],
  ret="One number: the total water.",
  facts=[("Can water stay at the outer edges?", "No, it flows away at both ends."), ("Can heights be zero?", "Yes.")],
  hints=["Look at one bar only. What decides how high the water above it can be?", "You need the highest bar on each side. How can you avoid searching for it again for every bar?"],
  third="The water above a bar reaches the lower one of two values: the highest bar on its left and the highest bar on its right. The side with the smaller maximum decides, so work on that side.",
  trap=("Never adds a negative amount and handles very short lists.", "What does your code do on a list that only goes up?"),
  follow=[("How much memory do you use, and can you use less?", "Two arrays of maximums cost linear memory. Two pointers bring it down to constant."),
          ("What if the bars form a two dimensional map?", "Start from the border with a min-heap and move inward, always from the lowest wall."),
          ("The heights arrive as a stream. What can you still say?", "Water is final only when a bar at least as high as the old maximum arrives, so keep what is still open on a stack.")],
  vis=[[[0, 1, 0, 2, 1, 0, 1, 3, 2, 1, 2, 1]], [[4, 2, 0, 3, 2, 5]], [[3, 0, 2]]],
  edge=[[[4]], [[1, 2, 3, 4]], [[4, 3, 2, 1]], [[5, 5]], [[5, 0, 5]], [[2, 0, 2, 0, 1]]],
  rnd=lambda r: [nums(r, 1, 9, 0, 6)], big="[[r.randint(0, 10000) for _ in range(25000)]]",
  brute="""
def trap(height):
    water = 0
    for i in range(len(height)):
        left = right = 0
        for x in height[:i + 1]:
            left = x if x > left else left
        for x in height[i:]:
            right = x if x > right else right
        water += min(left, right) - height[i]
    return water
""")
