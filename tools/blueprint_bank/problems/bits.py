from dsl import P

P("single-number", 2, "arrays math", "single_number(nums: list[int]) -> int",
  gist="in a list every number appears twice except one, and you need to find that one with almost no memory",
  text="You are given a list of whole numbers. Every value appears exactly two times, except one value that appears once. Return that value. Aim for linear time and constant extra memory.",
  limits=["1 to 100,001 numbers", "Exactly one value appears once", "Constant extra memory"],
  ret="The value that appears once.",
  facts=[("Can numbers be negative?", "Yes."), ("Can a value appear three times?", "No. Every other value appears exactly twice.")],
  hints=["With extra memory this is easy. How would you do it then?", "Is there an operation that makes two equal numbers cancel each other?"],
  trap=("Works with negative numbers and a list with one number.", "Does your idea also work with negative numbers?"),
  follow=[("What if every other value appears three times?", "Count each bit over all numbers and take the count modulo three."),
          ("What if two different values appear once?", "XOR everything, pick a bit where the two differ, and split the list into two groups by that bit.")],
  vis=[[[4, 1, 2, 1, 2]], [[7]], [[-3, 5, 5]]], edge=[[[0, 1, 1]], [[-1, -1, -2]], [[2, 2, 9]], [[1000000000, 3, 1000000000]]],
  rnd=lambda r: [(lambda s: r.sample(s[1:] * 2 + s[:1], 2 * len(s) - 1))(r.sample(range(-9, 10), r.randint(1, 5)))],
  big="args = [list(range(12000)) * 2 + [-7]]\nr.shuffle(args[0])",
  brute="""
def single_number(nums):
    return next(x for x in nums if nums.count(x) == 1)
""")

P("number-of-1-bits", 1, "math", "hamming_weight(n: int) -> int",
  gist="you get a number and need to count how many ones it has when it is written in binary",
  text="You are given a whole number n that is not negative. Return how many bits are 1 in its binary form.",
  limits=["n is between 0 and 4,294,967,295, so it fits in 32 bits"],
  ret="One number: the count of ones.",
  facts=[("Can the number be zero?", "Yes, then the answer is 0."), ("Can it be negative?", "No.")],
  hints=["How can you look at only the last bit of a number?", "Can you remove one single one from the number in each step?"],
  third="Subtracting one from a number changes its lowest one into a zero and turns all bits after it into ones. So combining the number with that value removes exactly the lowest one. Count how often you can do that.",
  trap=("Handles zero and the largest 32 bit number.", "Which numbers would you test first?"),
  follow=[("You must do this a billion times. How would you speed it up?", "Use a table for each byte, or the processor's own count instruction."),
          ("How would you check that a number is a power of two?", "It is above zero and has exactly one bit set.")],
  vis=[[11], [128], [7]], why=["11 is 1011 in binary"], edge=[[0], [1], [4294967295], [2147483648], [1431655765]],
  rnd=lambda r: [r.randrange(2 ** r.randint(1, 32))], big="[2**32 - 2]",
  brute="""
def hamming_weight(n):
    count = 0
    for i in range(32):
        count += (n // 2 ** i) % 2
    return count
""",
  js="""
function hammingWeight(n) {
  let count = 0;
  while (n > 0) { count += n % 2; n = Math.floor(n / 2); }
  return count;
}
""",
  wrong=[("Counts all binary digits, not only the ones.", "def hamming_weight(n):\n    return len(bin(n)) - 2"),
         ("Looks at only 31 bits.", "def hamming_weight(n):\n    return sum(n >> i & 1 for i in range(31))")])

P("counting-bits", 2, "math dynamic_programming", "count_bits(n: int) -> list[int]",
  gist="for every number from zero up to n, you need how many ones it has in binary, in one fast pass",
  text="You are given a whole number n. Return a list with n + 1 entries, where entry i is the count of ones in the binary form of i. Aim for linear time.",
  limits=["n is between 0 and 100,000"],
  ret="A list with n plus one numbers.",
  facts=[("Is zero included?", "Yes, the list starts with the count for 0."), ("May I use a built-in bit count?", "Yes, but be ready to show a solution that reuses earlier answers.")],
  hints=["Do you have to start from nothing for every number?", "Which smaller number has almost the same binary form?"],
  third="Remove the last bit of a number and you get half of it, rounded down. You have already solved that smaller number. Add one if the bit you removed was a one.",
  trap=("Returns n plus one values and handles zero.", "What should the result be when n is zero?"),
  follow=[("Can you find another rule that uses earlier answers?", "Clear the lowest one, or subtract the largest power of two, and add one."),
          ("What if you only need the total number of ones up to n?", "Count for each bit position how often it is set. That needs only as many steps as there are bits.")],
  vis=[[5], [2], [8]], edge=[[0], [1], [3], [16], [31]], rnd=lambda r: [r.randint(0, 200)], big="[60000]",
  brute="""
def count_bits(n):
    out = []
    for i in range(n + 1):
        ones, x = 0, i
        while x:
            ones += x % 2
            x //= 2
        out.append(ones)
    return out
""",
  wrong=[("Leaves out n itself.", "    return bits", "    return bits[:-1] if n else bits"),
         ("Adds the wrong bit because of missing brackets.", "bits[i >> 1] + (i & 1)", "bits[i >> 1] + i & 1")])

P("reverse-bits", 2, "math", "reverse_bits(n: int) -> int",
  gist="you get a 32 bit number and need the number whose bits are in the opposite order",
  text="You are given a whole number n that fits in 32 bits without a sign. Write it with exactly 32 binary digits, turn the order of the digits around, and return the new number.",
  limits=["n is between 0 and 4,294,967,295", "Always use exactly 32 digits"],
  ret="One whole number that is not negative.",
  facts=[("Do leading zeros count?", "Yes, the number always has 32 binary digits."), ("Can the result be negative?", "No, treat it as a number without a sign.")],
  hints=["Where does the last bit of the number go?", "Take bits from one end and add them to the other end of a result."],
  trap=("Moves the leading zeros too, so it always does 32 steps.", "What happens to the zeros in front of a small number?"),
  follow=[("This is called millions of times. How would you make it faster?", "Reverse each byte with a table of 256 entries, or swap halves, then quarters, and so on."),
          ("What has to change in a language with signed 32 bit numbers?", "Use an unsigned shift, and convert the result to unsigned at the end.")],
  vis=[[11], [1], [43261596]], edge=[[0], [4294967295], [2147483648], [2], [4294967293]], rnd=lambda r: [r.randrange(2 ** r.randint(1, 32))], big="[2863311530]",
  brute="""
def reverse_bits(n):
    return int(format(n, "032b")[::-1], 2)
""",
  js="""
function reverseBits(n) {
  let res = 0;
  for (let i = 0; i < 32; i++) { res = res * 2 + (n % 2); n = Math.floor(n / 2); }
  return res;
}
""",
  wrong=[("Stops when the number becomes zero and loses the leading zeros.", "    for _ in range(32):", "    while n:"),
         ("Moves only 31 bits.", "range(32)", "range(31)")])

P("missing-number", 1, "arrays math", "missing_number(nums: list[int]) -> int",
  gist="a list holds all numbers from zero to n except one, and you need to find the missing one",
  text="You are given a list of n different whole numbers between 0 and n. So exactly one number of this range is missing. Return it. Aim for linear time and constant extra memory.",
  limits=["1 to 50,000 numbers", "All numbers are different"],
  ret="The missing number.",
  facts=[("Is the list sorted?", "No, any order is possible."), ("Can the missing number be zero or n?", "Yes, both are possible.")],
  hints=["What would you know about the complete list?", "Compare something simple about the complete list with the same thing about your list."],
  trap=("Finds a missing zero and a missing last number.", "What happens when the largest number is the missing one?"),
  follow=[("In some languages the sum can overflow. What can you do?", "Use XOR over positions and values, or subtract while you add."),
          ("What if two numbers are missing?", "Use the sum and the sum of squares, or XOR and split into two groups by one bit.")],
  vis=[[[3, 0, 1]], [[0, 1]], [[1]]], edge=[[[0]], [[1, 2, 3]], [[0, 1, 2]], [[4, 2, 1, 0]]],
  rnd=lambda r: (lambda n: [(lambda a: r.sample(a, n))(list(range(n + 1)))])(r.randint(1, 9)), big="args = [[i for i in range(30001) if i != 29990]]\nr.shuffle(args[0])",
  brute="""
def missing_number(nums):
    for x in range(len(nums) + 1):
        if x not in nums:
            return x
""",
  wrong=[("Never reports the last number.", "def missing_number(nums):\n    return next((i for i in range(len(nums)) if i not in nums), 0)"),
         ("Takes the sum up to n minus one.", "n * (n + 1) // 2", "n * (n - 1) // 2")])

P("sum-of-two-integers", 3, "math", "get_sum(a: int, b: int) -> int", title="Add Without Plus",
  gist="you need to add two whole numbers without using plus or minus",
  text="You are given two whole numbers, a and b. Return their sum, but do not use the operators + and -. Treat the numbers as 32 bit numbers with a sign.",
  limits=["Each number is between -1,000,000,000 and 1,000,000,000", "The sum fits in 32 bits"],
  ret="One whole number: the sum.",
  facts=[("Can the numbers be negative?", "Yes."), ("May I use the built-in sum function?", "No. Please build the addition from bit operations.")],
  hints=["How do you add two binary numbers on paper?", "Split it into two parts: the digits without the carry, and the carry alone."],
  trap=("Handles negative numbers, which need a limit of 32 bits in Python.", "What happens in your loop when one number is negative?"),
  follow=[("How would you build subtraction from this?", "Flip all bits of the second number, add one, and add the result."),
          ("Why does the loop always end?", "The carry moves left in every round, so it leaves the 32 bits after at most 32 rounds.")],
  vis=[[5, 3], [-1, 1], [-5, -7]], edge=[[0, 0], [-12, 8], [1000000000, 1000000000], [-1000000000, -1000000000], [7, 0], [0, -9]],
  rnd=lambda r: [r.randint(-300, 300), r.randint(-300, 300)], big="[715827882, -357913941]",
  brute="""
def get_sum(a, b):
    carry, out = 0, 0
    for i in range(32):
        x, y = a >> i & 1, b >> i & 1
        out |= (x ^ y ^ carry) << i
        carry = (x & y) | (x & carry) | (y & carry)
    return out - 2 ** 32 if out >> 31 else out
""",
  js="""
function getSum(a, b) {
  while (b !== 0) { const carry = (a & b) << 1; a = a ^ b; b = carry; }
  return a;
}
""",
  wrong=[("Forgets the carry.", "def get_sum(a, b):\n    return a ^ b"),
         ("Uses only one round of carry.", "def get_sum(a, b):\n    return (a ^ b) ^ ((a & b) << 1)"),
         ("Returns a large positive number for a negative sum.", "    return a if a <= 0x7FFFFFFF else ~(a ^ mask)", "    return a")])

P("reverse-integer", 3, "math", "reverse(x: int) -> int",
  gist="you get a whole number and need the number with its digits in the opposite order, as long as it still fits in 32 bits",
  text="You are given a whole number x that fits in 32 bits with a sign. Return the number with its digits in the opposite order and the same sign. If the result does not fit in 32 bits with a sign, return 0.",
  limits=["x is between -2,147,483,648 and 2,147,483,647"],
  ret="One whole number, or 0 if the result is too large.",
  facts=[("What happens to zeros at the end?", "They disappear. 120 becomes 21."), ("What happens to the minus sign?", "It stays in front.")],
  hints=["How do you get the last digit of a number?", "Build the result one digit at a time. When must you check the limit?"],
  trap=("Checks the 32 bit limit and handles the sign.", "What do you do when the reversed number is too large?"),
  follow=[("What if you cannot store numbers above 32 bits at all?", "Before you multiply by ten, compare with the limit divided by ten."),
          ("How would you check if a number reads the same both ways?", "Reverse only the second half of the digits and compare it with the first half.")],
  vis=[[-123], [120], [1534236469]], why=["", "", "9646324351 does not fit in 32 bits"], edge=[[0], [5], [-2147483648], [1463847412], [-10], [1000000003]],
  rnd=lambda r: [r.choice([-1, 1]) * r.randrange(10 ** r.randint(1, 9))], big="[2147483641]",
  brute="""
def reverse(x):
    text = str(abs(x))
    out = 0
    for i, ch in enumerate(text):
        out += int(ch) * 10 ** i
    out = -out if x < 0 else out
    return out if -2 ** 31 <= out < 2 ** 31 else 0
""")
