from dsl import P, nums, word


def split_text(r):
    words = sorted({word(r, 1, 3, "ab") for _ in range(r.randint(1, 4))})
    text = "".join(r.choice(words) for _ in range(r.randint(1, 5)))
    if r.random() < .4:
        i = r.randrange(len(text))
        text = text[:i] + r.choice("abc") + text[i + 1:]
    return [text, words]


P("climbing-stairs", 1, "dynamic_programming math", "climb_stairs(n: int) -> int", title="Climbing Stairs",
  gist="you climb a staircase with one or two steps at a time and need to count the different ways to the top",
  text="A staircase has n steps. With each move you climb one step or two steps. Return the number of different ways to reach the top. Two ways are different when the order of the moves is different.",
  limits=["n is between 1 and 75"],
  ret="The number of ways.",
  facts=[("Does the order of the moves matter?", "Yes, one then two is different from two then one."), ("Can n be zero?", "No, it is at least 1.")],
  hints=["What could your very last move have been?", "If you know the answers for the two steps below, what is the answer here?"],
  third="The last move came from one step below or from two steps below. Add the number of ways to reach these two steps.",
  trap=("Gets the first two answers right: one way for one step, two ways for two steps.", "What are the answers for one step and for two steps?"),
  follow=[("What if you may also climb three steps at a time?", "Add the last three answers and not two."),
          ("What if some steps are broken?", "The number of ways to a broken step is 0. The rest stays the same.")],
  vis=[[5], [1], [2]], edge=[[3], [4], [6], [10], [20]], rnd=lambda r: [r.randint(1, 18)], big="[75]",
  brute="""
def climb_stairs(n):
    if n <= 1:
        return 1
    return climb_stairs(n - 1) + climb_stairs(n - 2)
""",
  js="""
function climbStairs(n) {
  let a = 1n, b = 1n;
  for (let i = 1; i < n; i++) [a, b] = [b, a + b];
  return Number(b);
}
""",
  wrong=[("Starts with the wrong first values.", "    a, b = 1, 1", "    a, b = 0, 1"),
         ("Counts the ways without looking at the order of the moves.", "def climb_stairs(n):\n    return n // 2 + 1")])

P("min-cost-climbing-stairs", 2, "dynamic_programming arrays", "min_cost_climbing_stairs(cost: list[int]) -> int", title="Climbing Stairs With a Toll",
  gist="every step of a staircase has a price, and you need the cheapest way to the top",
  text="Each step of a staircase has a price that you pay when you stand on it. After you pay, you climb one step or two steps. You may start on the first step or on the second step. The top is just behind the last step. Return the lowest total price to reach the top.",
  limits=["2 to 100,000 steps", "Each price is between 0 and 1,000"],
  ret="The lowest total price.",
  facts=[("Where is the top?", "One place behind the last step, so you may jump over the last step."), ("Do I pay for the step I start on?", "Yes."), ("Can a price be zero?", "Yes.")],
  hints=["From which steps can you reach the top directly?", "What is the cheapest way to stand on one certain step?"],
  trap=("Knows that the top is behind the last step, so the last step can be left out.", "Do you always have to stand on the last step?"),
  follow=[("How would you return the steps you used?", "Remember for each step where you came from, and walk back from the top."),
          ("What if you may climb up to k steps?", "Take the best of the last k values. A window with a deque keeps that fast.")],
  vis=[[[10, 15, 20]], [[1, 100, 1, 1, 1, 100, 1, 1, 100, 1]], [[5, 3]]], edge=[[[0, 0]], [[0, 0, 0, 5]], [[1, 2, 3]], [[7, 7, 7, 7]], [[100, 1, 100, 1, 100]]],
  rnd=lambda r: [nums(r, 2, 10, 0, 9)], big="[[r.randint(0, 1000) for _ in range(60000)]]",
  brute="""
def min_cost_climbing_stairs(cost):
    def pay(i):
        if i >= len(cost):
            return 0
        return cost[i] + min(pay(i + 1), pay(i + 2))
    return min(pay(0), pay(1))
""",
  wrong=[("Always steps on the last step.", "    return min(a, b)", "    return b"),
         ("Looks only one move ahead and takes the cheaper step.", "def min_cost_climbing_stairs(cost):\n    i, total = (0 if cost[0] <= cost[1] else 1), 0\n    while i < len(cost):\n        total += cost[i]\n        i += 1 if i + 1 < len(cost) and i + 2 < len(cost) and cost[i + 1] < cost[i + 2] else 2\n    return total")])

P("house-robber", 3, "dynamic_programming arrays", "rob(nums: list[int]) -> int", title="No Two Neighbours",
  gist="you get the value of every house in a row, may not take two neighbours, and need the largest total",
  text="A street has houses in a row, and each one holds some money. In this puzzle a thief can never take money from two houses next to each other, because the alarm would start. You are given the money of each house. Return the largest total the thief can take.",
  limits=["1 to 100,000 houses", "Each amount is between 0 and 10,000"],
  ret="The largest total.",
  facts=[("May I leave out more than one house in a row?", "Yes."), ("Can an amount be zero?", "Yes."), ("Is the last house next to the first one?", "No, the houses stand in a row.")],
  hints=["At each house you have two choices. Which ones?", "What do you need to know about the houses before this one?"],
  trap=("Shows why taking every second house is wrong.", "Can you give an example where every second house is not the best plan?"),
  follow=[("What if the houses stand in a circle?", "Solve it twice, once without the first house and once without the last one."),
          ("How would you return which houses to take?", "Keep the best value for each house and walk back from the end.")],
  vis=[[[2, 7, 9, 3, 1]], [[2, 1, 1, 2]], [[5]]], why=["2 + 9 + 1"], edge=[[[0, 0, 0]], [[1, 5]], [[5, 1]], [[1, 1, 1, 1, 1]], [[10, 1, 1, 10, 1, 1, 10]]],
  rnd=lambda r: [nums(r, 1, 10, 0, 20)], big="[[r.randint(0, 10000) for _ in range(60000)]]",
  brute="""
def rob(nums):
    if not nums:
        return 0
    return max(rob(nums[1:]), nums[0] + rob(nums[2:]))
""",
  js="""
function rob(nums) {
  let twoBack = 0, oneBack = 0;
  for (const money of nums) [twoBack, oneBack] = [oneBack, Math.max(oneBack, twoBack + money)];
  return oneBack;
}
""",
  wrong=[("Takes every second house.", "def rob(nums):\n    return max(sum(nums[::2]), sum(nums[1::2]))"),
         ("Always takes the richest house that is left.", "def rob(nums):\n    left, total = set(range(len(nums))), 0\n    while left:\n        i = max(left, key=lambda j: nums[j])\n        total += nums[i]\n        left -= {i - 1, i, i + 1}\n    return total")])

P("house-robber-ii", 3, "dynamic_programming arrays", "rob_circle(nums: list[int]) -> int", title="No Two Neighbours in a Circle",
  gist="houses stand in a circle, you may not take two neighbours, and you need the largest total",
  text="Houses stand in a circle, and each one holds some money. In this puzzle a thief can never take money from two houses next to each other. The first and the last house are neighbours too. You are given the money of each house. Return the largest total the thief can take.",
  limits=["1 to 100,000 houses", "Each amount is between 0 and 10,000"],
  ret="The largest total.",
  facts=[("Are the first and the last house neighbours?", "Yes, because the houses stand in a circle."), ("What if there is only one house?", "Then the thief can take it."), ("Can an amount be zero?", "Yes.")],
  hints=["What is the only difference to houses in a row?", "Can the first and the last house both be in the answer?"],
  trap=("Handles a single house on its own.", "What does your code return for one house?"),
  follow=[("Why is it enough to solve the row twice?", "At least one of the two houses at the ends is not taken, so one of the two rows contains the best answer."),
          ("What if two taken houses must have two free ones between them?", "Then you need three cases for the ends, or a state that remembers how the circle began.")],
  vis=[[[2, 3, 2]], [[1, 2, 3, 1]], [[5]]], edge=[[[2, 7, 9, 3, 1]], [[1, 2]], [[0, 0, 0]], [[9, 1, 1, 9]], [[1, 1, 1, 1, 1]]],
  rnd=lambda r: [nums(r, 1, 10, 0, 20)], big="[[r.randint(0, 10000) for _ in range(40000)]]",
  brute="""
def rob_circle(nums):
    n, best = len(nums), 0
    for mask in range(1 << n):
        taken = [i for i in range(n) if mask >> i & 1]
        if n == 1 or all((i + 1) % n not in taken for i in taken):
            best = max(best, sum(nums[i] for i in taken))
    return best
""",
  js="""
function robCircle(nums) {
  if (nums.length === 1) return nums[0];
  const row = (from, to) => {
    let twoBack = 0, oneBack = 0;
    for (let i = from; i < to; i++) [twoBack, oneBack] = [oneBack, Math.max(oneBack, twoBack + nums[i])];
    return oneBack;
  };
  return Math.max(row(0, nums.length - 1), row(1, nums.length));
}
""",
  wrong=[("Treats the circle as a row.", "    return max(rob(nums[:-1]), rob(nums[1:]))", "    return rob(nums)"),
         ("Returns nothing for a single house.", "    if len(nums) == 1:\n        return nums[0]\n", "")])

P("longest-palindromic-substring", 3, "dynamic_programming strings two_pointers", "longest_palindrome(s: str) -> str", title="Longest Mirror Text Inside a Text",
  gist="you get a text and need its longest part that reads the same in both directions",
  text="You are given a text. Return its longest part without gaps that reads the same forwards and backwards. If several parts have this length, return the one that starts first.",
  limits=["1 to 1,000 characters", "The text has only letters and digits"],
  ret="The longest part. With a tie, the one that starts first.",
  facts=[("What if two parts have the same length?", "Return the one that starts first."), ("Do capital letters matter?", "Yes, capital A and small a are different."), ("May the part have gaps?", "No, it is one piece of the text.")],
  hints=["Where is the middle of a text that reads the same in both directions?", "What if you start at a middle and grow to both sides?"],
  trap=("Also checks middles between two letters, for texts of even length.", "Where is the middle of the text A B B A?"),
  follow=[("How would you count all such parts?", "Use the same walk. Every successful step to both sides is one more."),
          ("Is there a faster way?", "Yes, Manacher's algorithm needs linear time. It is enough to know that it reuses results on the other side of a middle.")],
  vis=[["babad"], ["cbbd"], ["a"]], why=["aba has the same length, but it starts later"], edge=[["abba"], ["abc"], ["aaaa"], ["Aa"], ["xabcbay"], ["abacdfgdcaba"]],
  rnd=lambda r: [word(r, 1, 10, "aab" if r.random() < .3 else "abc")], big="['ab' * 200 + 'c' + 'ba' * 200]",
  brute="""
def longest_palindrome(s):
    for size in range(len(s), 0, -1):
        for i in range(len(s) - size + 1):
            part = s[i:i + size]
            if part == part[::-1]:
                return part
""",
  js="""
function longestPalindrome(s) {
  let best = "";
  for (let i = 0; i < s.length; i++) for (let [l, r] of [[i, i], [i, i + 1]]) {
    while (l >= 0 && r < s.length && s[l] === s[r]) { l--; r++; }
    if (r - l - 1 > best.length) best = s.slice(l + 1, r);
  }
  return best;
}
""",
  wrong=[("Forgets middles between two letters.", "((i, i), (i, i + 1))", "((i, i),)"),
         ("Returns one letter too many on the left.", "s[l + 1 : r]", "s[max(l, 0) : r]"),
         ("Returns the last one of the longest parts.", "r - l - 1 > len(best)", "r - l - 1 >= len(best)")])

P("palindromic-substrings", 3, "dynamic_programming strings two_pointers", "count_substrings(s: str) -> int", title="Count the Mirror Texts",
  gist="you get a text and need to count all of its parts that read the same in both directions",
  text="You are given a text. Count its parts without gaps that read the same forwards and backwards. Each single letter counts. Equal parts at different places count separately.",
  limits=["1 to 1,000 characters", "The text has only small letters"],
  ret="The number of parts.",
  facts=[("Does a single letter count?", "Yes."), ("Do equal parts at different places count twice?", "Yes, each place counts.")],
  hints=["How many middles can such a part have?", "What does it mean when you can grow one more step from a middle?"],
  trap=("Counts parts of even length too.", "How many of these parts does the text A A have?"),
  follow=[("How would you count only different parts?", "Put the parts into a set. For long texts a special tree of palindromes saves memory."),
          ("Can you answer many questions about whether a part from i to j reads the same both ways?", "Fill a table once, from short parts to long ones. Then each answer is a lookup.")],
  vis=[["aaa"], ["abc"], ["abba"]], why=["three single letters, two pairs and the whole text"], edge=[["a"], ["aa"], ["ab"], ["racecar"], ["aabaa"], ["zzzzzz"]],
  rnd=lambda r: [word(r, 1, 10, "ab" if r.random() < .5 else "abc")], big="['a' * 700]",
  brute="""
def count_substrings(s):
    parts = [s[i:j] for i in range(len(s)) for j in range(i + 1, len(s) + 1)]
    return sum(part == part[::-1] for part in parts)
""",
  js="""
function countSubstrings(s) {
  let count = 0;
  for (let i = 0; i < s.length; i++) for (let [l, r] of [[i, i], [i, i + 1]])
    while (l >= 0 && r < s.length && s[l] === s[r]) { count++; l--; r++; }
  return count;
}
""",
  wrong=[("Forgets parts of even length.", "((i, i), (i, i + 1))", "((i, i),)"),
         ("Counts equal parts only once.", "def count_substrings(s):\n    parts = {s[i:j] for i in range(len(s)) for j in range(i + 1, len(s) + 1)}\n    return sum(part == part[::-1] for part in parts)")])

P("decode-ways", 3, "dynamic_programming strings", "num_decodings(s: str) -> int", title="Count the Readings of a Code",
  gist="letters were written as numbers without spaces, and you need to count how many texts the digits can mean",
  text='A text was turned into digits: A became 1, B became 2, and so on up to Z, which became 26. The numbers were written without spaces. You are given the digits as a text. Return how many different letter texts they can mean, or 0 if there is none. No number starts with a zero, so "06" does not mean F.',
  limits=["1 to 5,000 digits", "The answer is always smaller than 1,000,000,000"],
  ret="The number of possible texts.",
  facts=[("Is a zero on its own a letter?", "No. A zero only works as part of 10 or 20."), ("Can a number start with zero?", "No, 06 is not a letter."), ("What if there is no valid text?", "Return 0.")],
  hints=["How many digits can the last letter have?", "What do you need to know about the digits before the last letter?"],
  third="The last letter came from one digit or from two digits. Add the readings of what is left in both cases, if the letter is valid.",
  trap=("Treats zeros correctly: 10 and 20 work, and 30 or 06 do not.", "What does your code return for the digits three zero?"),
  follow=[("Some digits are not readable and can be anything from 1 to 9. What changes?", "Count for each step how many digits or pairs fit, and multiply by the readings before it."),
          ("How would you list all texts?", "Use backtracking. The number of texts can be very large, so it only works for short input.")],
  vis=[["226"], ["06"], ["10"]], why=["BBF, VF and BZ"], edge=[["12"], ["30"], ["27"], ["0"], ["2101"], ["100"], ["1111111"], ["26"]],
  rnd=lambda r: [word(r, 1, 9, "0112267")], big="['1299' * 29 + '9' * 3000]",
  brute="""
def num_decodings(s):
    if not s:
        return 1
    letters = {str(i) for i in range(1, 27)}
    return sum(num_decodings(s[size:]) for size in (1, 2) if len(s) >= size and s[:size] in letters)
""",
  js="""
function numDecodings(s) {
  let two = 0n, one = 1n;
  for (let i = 0; i < s.length; i++) {
    let ways = 0n;
    if (s[i] !== "0") ways += one;
    const pair = i > 0 ? s.slice(i - 1, i + 1) : "";
    if (pair >= "10" && pair <= "26") ways += two;
    [two, one] = [one, ways];
  }
  return Number(one);
}
""",
  wrong=[("Lets a zero be a letter.", "        if d != \"0\":\n            ways += one", "        ways += one"),
         ("Reads 06 as a letter.", "\"10\" <= s[i - 1 : i + 1] <= \"26\"", "int(s[i - 1 : i + 1]) <= 26"),
         ("Lets 27 to 29 be letters.", "<= \"26\"", "<= \"29\"")])

P("coin-change", 3, "dynamic_programming", "coin_change(coins: list[int], amount: int) -> int", title="Coin Change",
  gist="you get some kinds of coins and need the smallest number of coins that make an exact amount",
  text="You are given different coin values and an amount. You have as many coins of each value as you want. Return the smallest number of coins that add up to exactly the amount, or -1 if it cannot be done.",
  limits=["1 to 12 coin values, each between 1 and 10,000", "The amount is between 0 and 10,000"],
  ret="The number of coins, or -1.",
  facts=[("Can I use the same coin value more than once?", "Yes, as often as you want."), ("What if the amount is zero?", "Then you need 0 coins."), ("What if it cannot be done?", "Return -1."), ("Are the coin values sorted?", "Not always.")],
  hints=["Does it always work to take the largest coin first?", "If you knew the last coin, what smaller question would be left?"],
  trap=("Shows why taking the largest coin first can be wrong.", "Can you give coins and an amount where the largest coin first is not the best?"),
  follow=[("How would you count the number of ways to pay?", "Go through the coins in the outer loop and add the ways, so that each mix is counted once."),
          ("How would you return the coins themselves?", "Store the last coin for each amount and walk back.")],
  vis=[[[1, 2, 5], 11], [[2], 3], [[1], 0]], why=["5 + 5 + 1"], edge=[[[1, 3, 4], 6], [[5, 10], 7], [[7], 7], [[186, 419, 83, 408], 6249], [[3, 5], 4]],
  rnd=lambda r: [r.sample(range(1, 9), r.randint(1, 3)), r.randint(0, 16)], big="[[3, 7, 11, 29, 101, 307], 9998]",
  brute="""
def coin_change(coins, amount):
    if amount == 0:
        return 0
    # Amounts that can be paid with 1 coin, with 2 coins, and so on.
    paid = {0}
    for count in range(1, amount + 1):
        paid = {p + c for p in paid for c in coins if p + c <= amount}
        if amount in paid:
            return count
    return -1
""",
  js="""
function coinChange(coins, amount) {
  const dp = Array(amount + 1).fill(Infinity);
  dp[0] = 0;
  for (let a = 1; a <= amount; a++) for (const c of coins) if (c <= a) dp[a] = Math.min(dp[a], dp[a - c] + 1);
  return dp[amount] < Infinity ? dp[amount] : -1;
}
""",
  wrong=[("Always takes the largest coin first.", "def coin_change(coins, amount):\n    count = 0\n    for c in sorted(coins, reverse=True):\n        count += amount // c\n        amount %= c\n    return -1 if amount else count"),
         ("Uses each coin only once.", "def coin_change(coins, amount):\n    dp = [0] + [float(\"inf\")] * amount\n    for c in coins:\n        for a in range(amount, c - 1, -1):\n            dp[a] = min(dp[a], dp[a - c] + 1)\n    return dp[amount] if dp[amount] < float(\"inf\") else -1")])

P("maximum-product-subarray", 3, "dynamic_programming arrays", "max_product(nums: list[int]) -> int", title="Largest Product of a Stretch",
  gist="you get a list of numbers and need the largest product of neighbours that stand in one stretch",
  text="You are given a list of whole numbers. They can be negative or zero. Choose one stretch of the list without gaps, with at least one number. Return the largest product that such a stretch can have.",
  limits=["1 to 20,000 numbers", "Each number is between -10 and 10", "Every product of a stretch is between -1,000,000,000 and 1,000,000,000"],
  ret="The largest product.",
  facts=[("Can the numbers be negative or zero?", "Yes, both."), ("Can the stretch be empty?", "No, it has at least one number.")],
  hints=["What can a negative number do to a very small product?", "Which two values do you have to remember at each position?"],
  third="A negative number turns the smallest product into the largest one. So keep both the largest and the smallest product that end at each position.",
  trap=("Keeps the smallest product as well, and starts again after a zero.", "What happens to your values when you meet a zero?"),
  follow=[("What if there is always at least one zero between long parts?", "Each part between zeros can be solved alone, by leaving out numbers up to the first or from the last negative one."),
          ("How would you return the stretch itself?", "Store where each of the two products began, and save both ends when the best value changes.")],
  vis=[[[2, 3, -2, 4, -1]], [[-2, 0, -1]], [[-2]]], why=["the whole list"], edge=[[[2, 3, -2, 4]], [[0]], [[-1, -2, -3]], [[0, 2]], [[-2, 3, -4]], [[3, -1, 4]]],
  rnd=lambda r: [nums(r, 1, 9, -4, 4)], big="[[r.choice([1, 1, -1, 1, 2, -1]) if i % 40 else 0 for i in range(12000)]]",
  brute="""
def max_product(nums):
    best = nums[0]
    for i in range(len(nums)):
        product = 1
        for x in nums[i:]:
            product *= x
            best = max(best, product)
    return best
""",
  js="""
function maxProduct(nums) {
  let best = nums[0], high = nums[0], low = nums[0];
  for (const x of nums.slice(1)) {
    const options = [x, x * high, x * low];
    high = Math.max(...options);
    low = Math.min(...options);
    best = Math.max(best, high);
  }
  return best + 0;
}
""",
  wrong=[("Remembers only the largest product.", "options = (x, x * high, x * low)", "options = (x, x * high)"),
         ("Uses the new largest product to find the smallest one.", "        options = (x, x * high, x * low)\n        high, low = max(options), min(options)", "        high = max(x, x * high, x * low)\n        low = min(x, x * high, x * low)")])

P("word-break", 3, "dynamic_programming strings hashing", "word_break(s: str, words: list[str]) -> bool", title="Split a Text Into Known Words",
  gist="you get a text without spaces and a list of words, and need to tell if the text can be split into these words",
  text="You are given a text without spaces and a list of words. Return true if you can cut the text into pieces so that every piece is a word from the list. You may use a word more than once, and you do not have to use every word.",
  limits=["The text has 1 to 1,000 small letters", "1 to 500 different words with 1 to 20 letters each"],
  ret="true or false.",
  facts=[("Can I use a word more than once?", "Yes."), ("Must I use every word?", "No."), ("May letters be left over?", "No, the pieces must cover the whole text.")],
  hints=["Why is it not enough to always cut off the longest word?", "What if you already know which beginnings of the text can be split?"],
  third="A beginning of the text can be split if a word ends exactly there, and the part before that word can be split too.",
  trap=("Tries all words that fit, because the longest or the first one can lead into a dead end.", "What if two words fit at the same place?"),
  follow=[("How would you return one valid split?", "Store for each good position the word that ended there, and walk back."),
          ("The word list is very large. What would you improve?", "Put the words into a set or a trie, and only try lengths up to the longest word.")],
  vis=[["catdog", ["cat", "dog", "do"]], ["catsandog", ["cats", "dog", "sand", "and", "cat"]], ["aaaa", ["aa"]]],
  edge=[["a", ["a"]], ["a", ["b"]], ["aaaaa", ["aa", "aaaa"]], ["abcd", ["a", "abc", "b", "cd"]], ["goalspecial", ["go", "goal", "goals", "special"]], ["ab", ["a"]]],
  rnd=split_text, big="['a' * 900 + 'b', ['a' * i for i in range(1, 12)]]",
  brute="""
def word_break(s, words):
    if not s:
        return True
    return any(s.startswith(w) and word_break(s[len(w):], words) for w in words)
""",
  js="""
function wordBreak(s, words) {
  const dp = Array(s.length + 1).fill(false);
  dp[0] = true;
  for (let i = 1; i <= s.length; i++) dp[i] = words.some((w) => i >= w.length && dp[i - w.length] && s.startsWith(w, i - w.length));
  return dp[s.length];
}
""",
  wrong=[("Always cuts off the longest word that fits.", "def word_break(s, words):\n    while s:\n        fits = [w for w in words if s.startswith(w)]\n        if not fits:\n            return False\n        s = s[len(max(fits, key=len)):]\n    return True"),
         ("Always cuts off the shortest word that fits.", "def word_break(s, words):\n    while s:\n        fits = [w for w in words if s.startswith(w)]\n        if not fits:\n            return False\n        s = s[len(min(fits, key=len)):]\n    return True"),
         ("Does not check the part before the word.", "s[:i].endswith(w) and dp[i - len(w)]", "s[:i].endswith(w)")])

P("longest-increasing-subsequence", 4, "dynamic_programming binary_search arrays", "length_of_lis(nums: list[int]) -> int", title="Longest Rising Selection",
  gist="you may leave out numbers from a list, and need the longest selection in which every number is larger than the one before",
  text="You are given a list of whole numbers. You may leave out any numbers, but you must keep the order of the others. Return the length of the longest selection in which every number is larger than the one before it.",
  limits=["1 to 100,000 numbers", "Each number is between -1,000,000 and 1,000,000", "A solution with two nested loops is a good start, but it is too slow for the largest test"],
  ret="The length of the longest rising selection.",
  facts=[("Must the chosen numbers stand next to each other?", "No, you may leave out numbers between them."), ("Do equal numbers count as rising?", "No, each number must be strictly larger."), ("Do I return the numbers or the length?", "Only the length.")],
  hints=["If a selection ends at this number, what could the number before it be?", "Out of all selections with the same length, which one is the easiest to make longer?"],
  third="For each length, remember the smallest number that a selection of this length can end with. A new number either makes the longest one longer or improves one of these ends. Binary search finds the place.",
  trap=("Handles equal numbers correctly: they do not make a selection longer.", "What does your code return for the numbers seven and seven?"),
  follow=[("Is the list of smallest ends itself a valid selection?", "No, only its length is right."),
          ("How would you return the selection itself?", "Store for each number the one before it in its best selection, and walk back from the end.")],
  vis=[[[10, 9, 2, 5, 3, 7, 101, 18]], [[7, 7]], [[4]]], why=["2, 3, 7, 18 is one of them"], edge=[[[1, 2, 3, 4]], [[4, 3, 2, 1]], [[0, 1, 0, 3, 2, 3]], [[-5, -1, -3, 0]], [[4, 10, 4, 3, 8, 9]], [[1, 2, 3, 1]]],
  rnd=lambda r: [nums(r, 1, 10, -5, 9)], big="[[i + r.randint(-3000, 3000) for i in range(60000)]]",
  ref="""
from bisect import bisect_left


def length_of_lis(nums):
    tails = []  # tails[i] = the smallest last number of a rising selection with i + 1 numbers
    for x in nums:
        i = bisect_left(tails, x)
        if i == len(tails):
            tails.append(x)
        else:
            tails[i] = x
    return len(tails)
""",
  brute="""
def length_of_lis(nums):
    dp = [1] * len(nums)
    for i in range(len(nums)):
        for j in range(i):
            if nums[j] < nums[i]:
                dp[i] = max(dp[i], dp[j] + 1)
    return max(dp)
""",
  js="""
function lengthOfLis(nums) {
  const tails = [];
  for (const x of nums) {
    let lo = 0, hi = tails.length;
    while (lo < hi) { const mid = (lo + hi) >> 1; if (tails[mid] < x) lo = mid + 1; else hi = mid; }
    tails[lo] = x;
  }
  return tails.length;
}
""",
  wrong=[("Lets equal numbers count as rising.", "def length_of_lis(nums):\n    dp = [1] * len(nums)\n    for i in range(len(nums)):\n        for j in range(i):\n            if nums[j] <= nums[i]:\n                dp[i] = max(dp[i], dp[j] + 1)\n    return max(dp)"),
         ("Returns the best selection that ends at the last number.", "def length_of_lis(nums):\n    dp = [1] * len(nums)\n    for i in range(len(nums)):\n        for j in range(i):\n            if nums[j] < nums[i]:\n                dp[i] = max(dp[i], dp[j] + 1)\n    return dp[-1]"),
         ("Takes each number that is larger than the last taken one.", "def length_of_lis(nums):\n    last, count = nums[0], 1\n    for x in nums:\n        if x > last:\n            last, count = x, count + 1\n    return count")])

P("partition-equal-subset-sum", 3, "dynamic_programming arrays", "can_partition(nums: list[int]) -> bool", title="Two Groups With the Same Sum",
  gist="you get a list of numbers and need to tell if they can be split into two groups with the same sum",
  text="You are given a list of positive whole numbers. Return true if you can split them into two groups with the same sum. Every number must be in exactly one group.",
  limits=["1 to 200 numbers", "Each number is between 1 and 100"],
  ret="true or false.",
  facts=[("Must the groups have the same size?", "No, only the same sum."), ("Can numbers be negative or zero?", "No, all are at least 1."), ("Must every number be used?", "Yes.")],
  hints=["What must one group add up to?", "When can you say no without any search?"],
  third="Each group must add up to half of the total. So the question is only whether some of the numbers add up to this half.",
  trap=("Uses each number only once when it builds new sums.", "How do you make sure that a number is not used twice?"),
  follow=[("What if you need the split with the smallest difference?", "Find all sums you can reach and take the one that is nearest to half of the total."),
          ("What if you need three equal groups?", "One set of sums is not enough. Track the pair of sums of the first two groups, or use backtracking.")],
  vis=[[[1, 5, 11, 5]], [[1, 2, 3, 5]], [[2, 2]]], why=["11 and 1 + 5 + 5"], edge=[[[1]], [[3, 3, 3]], [[2, 2, 6]], [[1, 2, 5]], [[4, 4, 4, 4, 8]], [[3, 3, 3, 4, 5]], [[2, 4, 4]]],
  rnd=lambda r: [nums(r, 1, 9, 1, 12)], big="[[2 * r.randint(5, 50) for _ in range(199)] + [99, 97, 100, 4]]",
  brute="""
def can_partition(nums):
    def split(i, a, b):
        if i == len(nums):
            return a == b
        return split(i + 1, a + nums[i], b) or split(i + 1, a, b + nums[i])
    return split(0, 0, 0)
""",
  wrong=[("Uses a number more than once.", "def can_partition(nums):\n    total = sum(nums)\n    if total % 2:\n        return False\n    half = total // 2\n    dp = [True] + [False] * half\n    for x in nums:\n        for s in range(x, half + 1):\n            dp[s] = dp[s] or dp[s - x]\n    return dp[half]"),
         ("Only checks that the total is even.", "def can_partition(nums):\n    return sum(nums) % 2 == 0")])
