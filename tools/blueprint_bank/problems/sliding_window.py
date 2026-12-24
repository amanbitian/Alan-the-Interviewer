from dsl import P, nums, word

P("best-time-to-buy-and-sell-stock", 2, "arrays sliding_window greedy", "max_profit(prices: list[int]) -> int",
  gist="you get the price of a share for each day and need the best profit from buying once and selling later",
  text="You are given the price of a share on each day. You may buy on one day and sell on a later day, once. Return the largest profit you can make. If no trade makes a profit, return 0.",
  limits=["1 to 100,000 days", "Each price is between 0 and 10,000"],
  ret="One number: the best profit, or 0.",
  facts=[("Do I have to trade?", "No. If every trade loses money, the answer is 0."), ("Can I trade more than once?", "No, one buy and one sell.")],
  hints=["Suppose you sell today. Which day would have been the best day to buy?", "What is the only thing you need to remember about the past?"],
  trap=("Makes sure that the buy comes before the sell.", "What happens when the lowest price comes after the highest one?"),
  follow=[("What if you may trade as often as you like?", "Add up every rise from one day to the next."),
          ("How would you also return the two days?", "Remember the day of the lowest price, and store both days whenever the best profit improves.")],
  vis=[[[7, 1, 5, 3, 6, 4]], [[7, 6, 4]], [[2, 4, 1]]], why=["buy at 1, sell at 6"], edge=[[[5]], [[1, 2]], [[2, 1]], [[3, 3, 3]], [[3, 8, 1, 5, 2]]],
  rnd=lambda r: [nums(r, 1, 8, 0, 12)], big="[[r.randint(0, 10000) for _ in range(25000)]]",
  brute="""
def max_profit(prices):
    best = 0
    for i in range(len(prices)):
        for j in range(i + 1, len(prices)):
            best = max(best, prices[j] - prices[i])
    return best
""",
  wrong=[("Takes the highest minus the lowest price and ignores the order.", "def max_profit(prices):\n    return max(prices) - min(prices)"),
         ("Adds up every rise, as if you could trade many times.", "def max_profit(prices):\n    return sum(max(0, b - a) for a, b in zip(prices, prices[1:]))")])

P("longest-substring-without-repeating-characters", 3, "strings sliding_window hashing", "length_of_longest_substring(s: str) -> int",
  gist="you get a string and need the length of the longest part in which no character repeats",
  text="You are given a string. Find the longest part of it, without gaps, in which every character is different. Return the length of that part.",
  limits=["0 to 100,000 characters", "Any printable characters"],
  ret="One number: the length.",
  facts=[("Can the string be empty?", "Yes, then the answer is 0."), ("Are capital and small letters different?", "Yes.")],
  hints=["If a part already has a repeated character, does making it longer help?", "Keep a window without repeats. What do you do when the next character is already inside?"],
  trap=("Never moves the left edge of the window backwards.", "What happens when a character repeats, but its earlier copy is already outside your window?"),
  follow=[("How would you return the text itself?", "Store the start whenever the best length improves, and cut the string once at the end."),
          ("What if each character may appear up to two times?", "Count the characters in the window and move the left edge while a count is above two.")],
  vis=[["abcabcbb"], ["bbbb"], ["pwwkew"]], why=["abc"], edge=[[""], ["a"], ["abba"], [" "], ["aAbB"], ["tmmzuxt"]],
  rnd=lambda r: [word(r, 0, 10, "abcd")], big="[''.join(chr(33 + i % 90) for i in range(50000)) + ''.join(r.choice('abc') for _ in range(5000))]",
  brute="""
def length_of_longest_substring(s):
    best = 0
    for i in range(len(s)):
        for j in range(i + 1, len(s) + 1):
            if len(set(s[i:j])) == j - i:
                best = max(best, j - i)
    return best
""",
  wrong=[("Jumps back to an old position outside the window.", "if ch in last and last[ch] >= l:", "if ch in last:"),
         ("Starts a new window at the repeated character.", "def length_of_longest_substring(s):\n    seen, best = '', 0\n    for ch in s:\n        seen = ch if ch in seen else seen + ch\n        best = max(best, len(seen))\n    return best"),
         ("Counts the different characters of the whole string.", "def length_of_longest_substring(s):\n    return len(set(s))")])

P("longest-repeating-character-replacement", 3, "strings sliding_window hashing", "character_replacement(s: str, k: int) -> int",
  gist="you may change up to k letters of a string, and want the longest part made of one single letter",
  text="You are given a string of capital letters and a number k. You may change at most k letters into any other letter. Return the length of the longest part without gaps that can then consist of one single letter.",
  limits=["1 to 100,000 capital letters", "k is between 0 and the length of the string"],
  ret="One number: the length.",
  facts=[("Do I have to use all k changes?", "No, at most k."), ("Can k be zero?", "Yes. Then you look for the longest run that is already there.")],
  hints=["Take any part of the string. Which letter would you keep, and which ones would you change?", "For a window, compare its length with how often its most common letter appears."],
  third="In a window, keep the most common letter and replace the rest. The window is fine as long as the number of other letters is at most k.",
  trap=("Explains when a window is too expensive and has to move.", "How do you know that a window needs too many changes?"),
  follow=[("Why does it still work if you never lower the highest count?", "Only a higher count can give a longer answer, so an old, too high count never creates a wrong best result."),
          ("What if you could only change letters into one given letter?", "Count the other letters in the window and keep that number at most k.")],
  vis=[["AABABBA", 1], ["ABAB", 2], ["ABCD", 0]], why=["change one letter to get four in a row"], edge=[["A", 0], ["AAAA", 2], ["ABBB", 2], ["ABCDE", 1], ["BAAAB", 2]],
  rnd=lambda r: (lambda s: [s, r.randint(0, min(3, len(s)))])(word(r, 1, 9, "ABC")), big="[''.join(r.choice('ABCD') for _ in range(20000)) + 'A' * 3000, 4000]",
  brute="""
def character_replacement(s, k):
    best = 0
    for i in range(len(s)):
        for j in range(i + 1, len(s) + 1):
            part = s[i:j]
            if len(part) - max(part.count(ch) for ch in set(part)) <= k:
                best = max(best, j - i)
    return best
""",
  wrong=[("Forgets to update the count when the left edge moves.", "            count[s[l]] -= 1\n", ""),
         ("Allows one change too few.", "- top > k:", "- top >= k:"),
         ("Keeps only the letter that is most common in the whole string.", "def character_replacement(s, k):\n    top = max(set(s), key=s.count)\n    l = best = bad = 0\n    for r, ch in enumerate(s):\n        bad += ch != top\n        while bad > k:\n            bad -= s[l] != top\n            l += 1\n        best = max(best, r - l + 1)\n    return best")])

P("permutation-in-string", 3, "strings sliding_window hashing", "check_inclusion(s1: str, s2: str) -> bool",
  gist="you get two strings and need to know whether some reordering of the first one appears inside the second one",
  text="You are given two strings, s1 and s2. Return true if some part of s2, without gaps, uses exactly the letters of s1 in any order. Otherwise return false.",
  limits=["Each string has 1 to 50,000 characters", "Only lowercase English letters"],
  ret="True or false.",
  facts=[("Can s1 be longer than s2?", "Yes. Then the answer is false."), ("Do repeated letters matter?", "Yes, each letter must appear the same number of times.")],
  hints=["How long must the matching part of s2 be?", "Two parts match when their letter counts match. How do the counts change when the window moves by one?"],
  trap=("Handles a first string that is longer than the second.", "What happens when the first string is longer than the second one?"),
  follow=[("How would you return every start position?", "Do not stop at the first match; collect the start of every matching window."),
          ("Can you avoid comparing all 26 counts at each step?", "Keep a number of letters whose count already matches, and update it when a letter enters or leaves.")],
  vis=[["ab", "eidbaooo"], ["ab", "eidboaoo"], ["aab", "cabab"]], edge=[["abc", "ab"], ["a", "a"], ["aa", "aba"], ["ab", "ba"], ["abc", "ccccbbbbaaaa"]],
  rnd=lambda r: [word(r, 1, 4), word(r, 1, 9)], big="['ab' * 5000 + 'c', ''.join(r.choice('ab') for _ in range(40000))]",
  brute="""
def check_inclusion(s1, s2):
    k = len(s1)
    return any(sorted(s2[i:i + k]) == sorted(s1) for i in range(len(s2) - k + 1))
""")

P("minimum-window-substring", 4, "strings sliding_window hashing", "min_window(s: str, t: str) -> str",
  gist="you get a long text and a set of needed letters, and need the shortest part of the text that contains them all",
  text="You are given two strings, s and t. Find the shortest part of s, without gaps, that contains every character of t, each at least as often as in t. If several parts are equally short, return the one that starts first. If there is none, return an empty string.",
  limits=["Each string has 1 to 100,000 characters", "Only English letters, capital and small letters are different"],
  ret="The shortest part as a string, or an empty string.",
  facts=[("What if t has the same letter twice?", "Then the part needs that letter twice."), ("What if there are several shortest parts?", "Return the one that starts first."), ("Does the order of the letters matter?", "No, only how often each one appears.")],
  hints=["If a part already contains everything, what would you try next?", "Use a window: grow it on one side, and shrink it on the other side while it is still good."],
  trap=("Counts repeated letters in the needed text.", "What happens when a letter is needed more than once?"),
  follow=[("How do you check quickly whether the window is complete?", "Keep one number of letters that are still missing, instead of comparing all counts."),
          ("What if the needed letters must also appear in the given order?", "That is a different problem. Use dynamic programming or a forward and backward scan.")],
  vis=[["ADOBECODEBANC", "ABC"], ["a", "aa"], ["abcab", "cb"]], edge=[["aa", "aa"], ["a", "a"], ["xyz", "q"], ["aaabbbc", "abbc"], ["bab", "ab"], ["aA", "A"]],
  rnd=lambda r: [word(r, 1, 10), word(r, 1, 4)], big="[''.join(r.choice('abcdefgh') for _ in range(20000)) + 'Z' + ''.join(r.choice('abcdefgh') for _ in range(20000)) + 'Y', 'ZY']",
  brute="""
def min_window(s, t):
    for size in range(len(t), len(s) + 1):
        for i in range(len(s) - size + 1):
            part = s[i:i + size]
            if all(part.count(ch) >= t.count(ch) for ch in set(t)):
                return part
    return ""
""",
  wrong=[("Ignores how often a letter is needed.", "    need = Counter(t)\n    missing = len(t)", "    need = Counter(set(t))\n    missing = len(set(t))"),
         ("Never shrinks the window from the left again after the first hit.", "        while missing == 0:", "        if missing == 0:"),
         ("Returns the last shortest part, not the first.", "len(window) < len(best)", "len(window) <= len(best)")])

P("sliding-window-maximum", 5, "arrays sliding_window deque monotonic_queue", "max_sliding_window(nums: list[int], k: int) -> list[int]", title="Sliding Window Maximum in Linear Time",
  gist="a window of fixed size moves over a list of numbers, and you need the largest number for each position",
  text="You are given a list of whole numbers and a window size k. The window starts at the left end and moves one step at a time to the right end. Return the largest number inside the window for each position. Aim for linear time.",
  limits=["1 to 100,000 numbers", "k is at least 1 and at most the length of the list"],
  ret="A list with one maximum per window position.",
  facts=[("How many results are there?", "The length of the list minus k plus one."), ("Can numbers repeat?", "Yes, and they can be negative.")],
  hints=["A new number enters the window and it is bigger than the ones before it. Can those still matter?", "Keep only candidates that can still become the maximum, in a structure that is open at both ends."],
  trap=("Removes a maximum that has left the window.", "How do you notice that the current maximum is no longer inside the window?"),
  follow=[("Can you solve it with a heap?", "Yes. Store value and position, and drop the top while it is outside. That costs n log n."),
          ("What if you need the median of each window?", "Two heaps with delayed removal, or a sorted structure, at log k per step."),
          ("The window is now based on time, not on a count. What changes?", "Drop entries from the front while their time is too old; the rest stays the same.")],
  vis=[[[1, 3, -1, -3, 5, 3, 6, 7], 3], [[1], 1], [[9, 8, 7, 6], 2]], edge=[[[4, 4, 4], 2], [[1, 2, 3], 3], [[3, 1, 2], 1], [[-5, -2, -9, -1], 2], [[7, 2, 4], 2]],
  rnd=lambda r: (lambda a: [a, r.randint(1, len(a))])(nums(r, 1, 9, -5, 5)), big="[[r.randint(-10**4, 10**4) for _ in range(40000)], 15000]",
  brute="""
def max_sliding_window(nums, k):
    out = []
    for i in range(len(nums) - k + 1):
        best = nums[i]
        for j in range(i, i + k):
            best = max(best, nums[j])
        out.append(best)
    return out
""")
