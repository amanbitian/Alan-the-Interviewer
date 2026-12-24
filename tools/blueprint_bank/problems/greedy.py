from dsl import P, nums, word

P("maximum-subarray", 3, "arrays greedy dynamic_programming", "max_sub_array(nums: list[int]) -> int",
  gist="you get a list with positive and negative numbers and need the part with the largest sum",
  text="You are given a list of whole numbers. Choose a part without gaps that has at least one number, so that the sum is as large as possible. Return that sum.",
  limits=["1 to 100,000 numbers", "Each number is between -10,000 and 10,000"],
  ret="One number: the largest sum.",
  facts=[("Can the part be empty?", "No, it has at least one number."), ("Can all numbers be negative?", "Yes. Then the answer is the largest single number.")],
  hints=["Suppose you know the best sum of a part that ends right before the current number. When does it help you?", "When is it better to throw away everything so far?"],
  trap=("Gives a negative answer when all numbers are negative.", "What does your code return when every number is negative?"),
  follow=[("How would you also return the start and the end of the part?", "Remember where the current part started, and store both ends when the best sum improves."),
          ("What if the list is a circle?", "The answer is the larger of the normal best sum and the total minus the smallest part, with care when all numbers are negative.")],
  vis=[[[-2, 1, -3, 4, -1, 2, 1, -5, 4]], [[5]], [[-3, -1, -2]]], why=["4 - 1 + 2 + 1"], edge=[[[1, 2, 3]], [[-1]], [[0, -5, 0]], [[8, -19, 5, -4, 20]], [[5, -9, 6]]],
  rnd=lambda r: [nums(r, 1, 9, -9, 9)], big="[[r.randint(-10**4, 10**4) for _ in range(25000)]]",
  brute="""
def max_sub_array(nums):
    best = nums[0]
    for i in range(len(nums)):
        total = 0
        for j in range(i, len(nums)):
            total += nums[j]
            best = max(best, total)
    return best
""",
  wrong=[("Starts at zero, so a list of negative numbers gives zero.", "    best = cur = nums[0]\n    for x in nums[1:]:", "    best = cur = 0\n    for x in nums:"),
         ("Adds only the positive numbers.", "def max_sub_array(nums):\n    return sum(x for x in nums if x > 0) or max(nums)"),
         ("Returns the sum of the last part, not the best one.", "    return best", "    return cur")])

P("jump-game", 3, "arrays greedy", "can_jump(nums: list[int]) -> bool",
  gist="each position in a list tells you how far you may jump, and you need to know whether you can reach the end",
  text="You are given a list of whole numbers. You stand at the first position. The number at a position is the longest jump you may make from there, to the right. Return true if you can reach the last position, and false otherwise.",
  limits=["1 to 100,000 positions", "Each number is between 0 and 100,000"],
  ret="True or false.",
  facts=[("May I jump less than the number says?", "Yes, the number is the longest jump."), ("What if there is only one position?", "Then you are already at the end, so the answer is true.")],
  hints=["Do you need to know every way to reach a position, or only whether you can reach it?", "What single number describes everything you can reach so far?"],
  trap=("Handles a zero that can be jumped over and a list with one position.", "Does a zero in the list always mean that you are stuck?"),
  follow=[("How would you return the smallest number of jumps?", "Think in ranges: all positions reachable with the same number of jumps form one range."),
          ("What if you could also jump to the left?", "Then it is a graph search with a visited mark.")],
  vis=[[[2, 3, 1, 1, 4]], [[3, 2, 1, 0, 4]], [[0]]], edge=[[[1, 0]], [[0, 1]], [[2, 0, 0]], [[1, 0, 1]], [[1, 1, 1, 1]], [[5, 0, 0, 0, 0, 0]]],
  rnd=lambda r: [nums(r, 1, 8, 0, 3)], big="[[2] * 3 + [max(0, 9000 - i % 9001) for i in range(30000)] + [0, 0]]",
  brute="""
def can_jump(nums):
    ok = [False] * len(nums)
    ok[-1] = True
    for i in range(len(nums) - 2, -1, -1):
        for j in range(i + 1, min(len(nums), i + nums[i] + 1)):
            if ok[j]:
                ok[i] = True
    return ok[0]
""",
  wrong=[("Says no as soon as there is a zero.", "def can_jump(nums):\n    return 0 not in nums[:-1]"),
         ("Always makes the longest jump.", "def can_jump(nums):\n    i = 0\n    while i < len(nums) - 1:\n        if nums[i] == 0:\n            return False\n        i += nums[i]\n    return True"),
         ("Asks for one step more than needed.", "if i + nums[i] >= goal:", "if i + nums[i] > goal:")])

P("jump-game-ii", 3, "arrays greedy", "jump(nums: list[int]) -> int",
  gist="each position in a list tells you how far you may jump, and you need the smallest number of jumps to the end",
  text="You are given a list of whole numbers. You stand at the first position. The number at a position is the longest jump you may make from there, to the right. The last position can always be reached. Return the smallest number of jumps you need.",
  limits=["1 to 50,000 positions", "The last position can always be reached"],
  ret="One number: how many jumps.",
  facts=[("Can it be impossible?", "No, the end can always be reached."), ("What if there is only one position?", "Then you need 0 jumps.")],
  hints=["Which positions can you reach with exactly one jump?", "From that whole group, how far can the next jump take you?"],
  trap=("Does not count an extra jump at the last position.", "What does your code return for a list with one position?"),
  follow=[("How would you return the path itself?", "For every range, store the position that reaches farthest, and walk back from the end."),
          ("What if some positions are forbidden?", "Skip them when you look for the farthest position, and stop when a range is empty.")],
  vis=[[[2, 3, 1, 1, 4]], [[0]], [[1, 1, 1]]], why=["from position 0 to 1 to 4"], edge=[[[1, 0]], [[5, 1, 1, 1, 1, 1]], [[2, 3, 0, 1, 4]], [[4, 1, 1, 3, 1, 1, 1]]],
  rnd=lambda r: next([a] for a in iter(lambda: nums(r, 1, 9, 0, 4), None) if all(max(i + x for i, x in enumerate(a[:k])) >= k for k in range(1, len(a)))),
  big="[[r.randint(2900, 3000) for _ in range(30000)]]",
  brute="""
def jump(nums):
    best = [0] + [float("inf")] * (len(nums) - 1)
    for i in range(len(nums)):
        for j in range(i + 1, min(len(nums), i + nums[i] + 1)):
            best[j] = min(best[j], best[i] + 1)
    return best[-1]
""")

P("gas-station", 3, "arrays greedy", "can_complete_circuit(gas: list[int], cost: list[int]) -> int",
  gist="fuel stations stand on a circular road, and you need the station from which you can drive one full circle",
  text="There are stations on a circular road. At station i you can fill gas[i] litres. The drive from station i to the next one uses cost[i] litres. You start with an empty tank at a station of your choice. Return the station from which you can drive the whole circle once, or -1 if there is none. If several stations work, return the one with the smallest number.",
  limits=["1 to 50,000 stations", "All values are between 0 and 10,000", "Stations are counted from 0"],
  ret="The number of the start station, or minus one.",
  facts=[("Is there a limit for the tank?", "No, the tank can hold everything."), ("What if several stations work?", "Return the smallest number."), ("May I drive in the other direction?", "No, always from a station to the next one.")],
  hints=["When is the trip impossible from every station?", "You started at A and ran empty before B. What does that tell you about the stations between them?"],
  trap=("Checks that the total fuel is enough for the total cost.", "How can you see quickly that no start can work?"),
  follow=[("Why does the last candidate always work when the total is enough?", "Every part you gave up has a loss, so the rest has a surplus that covers it."),
          ("What if the tank has a limited size?", "The simple rule breaks. You then have to simulate with the limit, or use a more careful search.")],
  vis=[[[1, 2, 3, 4, 5], [3, 4, 5, 1, 2]], [[2, 3, 4], [3, 4, 3]], [[5], [4]]], edge=[[[3], [4]], [[2, 2], [2, 2]], [[0, 5], [5, 0]], [[3, 1, 1], [1, 2, 2]], [[5, 1, 2, 3, 4], [4, 4, 1, 5, 1]]],
  rnd=lambda r: (lambda n: [[r.randint(0, 6) for _ in range(n)], [r.randint(0, 5) for _ in range(n)]])(r.randint(1, 7)),
  big="[[2] * 12000 + [0, 0, 10000], [1] * 12000 + [10000, 10000, 0]]",
  brute="""
def can_complete_circuit(gas, cost):
    n = len(gas)
    for start in range(n):
        tank = 0
        for k in range(n):
            i = (start + k) % n
            tank += gas[i] - cost[i]
            if tank < 0:
                break
        else:
            return start
    return -1
""")

P("hand-of-straights", 3, "arrays greedy hashing sorting", "is_n_straight_hand(hand: list[int], size: int) -> bool",
  gist="you get a hand of number cards and need to know if all of them can be split into runs of a given length",
  text="You are given a list of cards, each with a whole number, and a group size. Return true if you can put all cards into groups of exactly that size, where the numbers in each group follow each other, such as 4, 5, 6. Every card must be used once.",
  limits=["1 to 20,000 cards", "Card numbers are between 0 and 1,000,000,000", "The group size is at least 1 and at most the number of cards"],
  ret="True or false.",
  facts=[("Can card numbers repeat?", "Yes. Equal cards must go into different groups."), ("Do I have to use all cards?", "Yes, every card exactly once.")],
  hints=["Look at the smallest card. Which place can it have in its group?", "After you build that group, what is left to do?"],
  trap=("Checks first that the number of cards can be divided by the group size.", "Which simple check can you do before anything else?"),
  follow=[("What is the running time?", "Sorting the different values, plus one step per card in a group."),
          ("What if a group could also be made of equal cards, as in some card games?", "The greedy rule breaks, so you need to try both choices with memory.")],
  vis=[[[1, 2, 3, 6, 2, 3, 4, 7, 8], 3], [[1, 2, 3, 4, 5], 4], [[1, 2, 4], 3]], edge=[[[5], 1], [[1, 1, 2, 2], 2], [[1, 1, 1], 3], [[3, 2, 1, 2, 3, 4], 3], [[8, 10, 12], 1]],
  rnd=lambda r: (lambda k: [([x + i for x in [r.randint(0, 5) for _ in range(r.randint(1, 3))] for i in range(k)] if r.random() < .6 else nums(r, k, 9, 0, 6)), k])(r.randint(1, 3)),
  big="args = [[x + i for x in r.sample(range(10**6), 3000) for i in range(5)], 5]\nr.shuffle(args[0])",
  brute="""
def is_n_straight_hand(hand, size):
    rest = list(hand)
    while rest:
        low = min(rest)
        for x in range(low, low + size):
            if x not in rest:
                return False
            rest.remove(x)
    return True
""")

P("merge-triplets-to-form-target-triplet", 3, "arrays greedy", "merge_triplets(triplets: list[list[int]], target: list[int]) -> bool", title="Merge Triplets to Reach a Target",
  gist="you can merge groups of three numbers by keeping the larger value at each place, and need to know if you can reach a target",
  text="You are given a list of triplets, each with three whole numbers, and a target triplet. You can merge two triplets: the result holds the larger value at each of the three places. You may merge as often as you like. Return true if you can end up with exactly the target.",
  limits=["1 to 50,000 triplets", "Each value is between 1 and 1,000"],
  ret="True or false.",
  facts=[("Do I have to use every triplet?", "No, use as many as you like."), ("Is a single triplet enough?", "Yes, if it is equal to the target.")],
  hints=["Can a merge ever make a value smaller?", "Which triplets can you never use?"],
  trap=("Ignores every triplet that is above the target at any place.", "Which triplets would destroy your result?"),
  follow=[("How would you find the smallest number of triplets?", "At most three are needed. Check whether one usable triplet covers all places, then two, else three."),
          ("What if there are many targets for the same list?", "Prepare the data, for example by sorting per place, because one scan per target may be too slow.")],
  vis=[[[[2, 5, 3], [1, 8, 4], [1, 7, 5]], [2, 7, 5]], [[[3, 4, 5], [4, 5, 6]], [3, 2, 5]], [[[1, 1, 1]], [1, 1, 1]]],
  edge=[[[[1, 1, 1]], [2, 1, 1]], [[[2, 1, 9], [1, 2, 1], [1, 1, 2]], [2, 2, 2]], [[[2, 1, 1], [1, 2, 1], [1, 1, 2]], [2, 2, 2]], [[[5, 1, 1], [1, 5, 1]], [5, 5, 2]]],
  rnd=lambda r: [[[r.randint(1, 4) for _ in range(3)] for _ in range(r.randint(1, 6))], [r.randint(2, 4) for _ in range(3)]],
  big="[[[r.randint(1, 1000) for _ in range(3)] for _ in range(20000)] + [[500, 1, 1], [1, 500, 1], [1, 1, 500]], [500, 500, 500]]",
  brute="""
def merge_triplets(triplets, target):
    reach = {tuple(t) for t in triplets}
    while True:
        new = {tuple(map(max, a, b)) for a in reach for b in triplets} - reach
        if not new:
            return tuple(target) in reach
        reach |= new
""")

P("partition-labels", 3, "strings greedy intervals hashing", "partition_labels(s: str) -> list[int]",
  gist="you need to cut a string into as many parts as possible so that no letter appears in two parts",
  text="You are given a string. Cut it into as many parts as possible, in order, so that every letter appears in at most one part. Return the lengths of the parts.",
  limits=["1 to 100,000 lowercase English letters"],
  ret="A list with the length of each part, from left to right.",
  facts=[("Do the parts have to keep the order of the string?", "Yes, you only cut it."), ("Can there be just one part?", "Yes, for example when the first and last letter are equal.")],
  hints=["If a letter is in the first part, what else must be in that part?", "While you walk, how far must the current part go at least?"],
  trap=("Moves the end of a part further when a new letter needs it.", "What happens when a letter inside the part appears again much later?"),
  follow=[("How is this related to merging intervals?", "Each letter is an interval from its first to its last position. The parts are the merged intervals."),
          ("What if the text is a stream that you cannot read twice?", "You cannot know the last position of a letter, so no safe cut is possible without extra information.")],
  vis=[["ababcbacadefegdehijhklij"], ["abc"], ["aba"]], edge=[["a"], ["aaaa"], ["abcabd"], ["eccbbbbdec"], ["aabbcc"]],
  rnd=lambda r: [word(r, 1, 10, "abcdef")], big="[''.join(c * 6000 for c in 'abcdef') + 'ghg' * 3000]",
  brute="""
def partition_labels(s):
    out, start = [], 0
    for cut in range(1, len(s) + 1):
        if not set(s[start:cut]) & set(s[cut:]):
            out.append(cut - start)
            start = cut
    return out
""")

P("valid-parenthesis-string", 4, "strings greedy stack", "check_valid_string(s: str) -> bool", title="Brackets With Jokers",
  gist="you get round brackets and stars, where a star can be any bracket or nothing, and need to know if the text can be correct",
  text="You are given a string with opening round brackets, closing round brackets and stars. Each star may stand for an opening bracket, a closing bracket or nothing at all. Return true if the stars can be chosen so that all brackets match correctly.",
  limits=["1 to 50,000 characters", "Only round brackets and stars"],
  ret="True or false.",
  facts=[("Can a star be nothing?", "Yes. It can be an opening bracket, a closing bracket or nothing."), ("Must all stars mean the same?", "No, each star is chosen on its own.")],
  hints=["Without stars, what single number would you keep?", "With stars you do not know that number exactly. What do you know about it?"],
  trap=("Never lets the lowest possible count of open brackets fall below zero.", "What does it mean if the lowest possible count becomes negative?"),
  follow=[("Can you solve it with two stacks?", "Yes. Store positions of open brackets and stars, and match leftovers only with stars that come later."),
          ("How would you return one valid choice for the stars?", "Use the two stacks, note which star is used as which bracket, and treat the rest as nothing."),
          ("Can you check it with two simple passes?", "Yes. From left to right treat stars as opening brackets, from right to left as closing ones. Neither pass may go below zero.")],
  vis=[["(*)"], ["(*))"], [")("]], edge=[["*"], ["((*"], ["*("], ["(*)("], ["**))"], ["((**"]],
  rnd=lambda r: [word(r, 1, 8, "()*")], big="['(' * 700 + '*' * 1500 + ')' * 1200]",
  brute="""
def check_valid_string(s):
    counts = {0}
    for ch in s:
        steps = {"(": (1,), ")": (-1,), "*": (1, 0, -1)}[ch]
        counts = {c + d for c in counts for d in steps if c + d >= 0}
    return 0 in counts
""")
