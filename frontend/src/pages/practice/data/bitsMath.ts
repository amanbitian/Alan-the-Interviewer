import { rowsToQuestions, type PracticeTopic, type Row } from '../types';

const rows: Row[] = [
  ['Single Number', 'E', 'XOR', 'Amazon,Google,Facebook,Apple', 'Every number appears twice except one. Find it in O(n) time and O(1) space.', 'XOR cancels equal pairs.'],
  ['Single Number II', 'M', 'Bit counting', 'Amazon,Google,Microsoft', 'Every number appears three times except one. Find the one that appears once.'],
  ['Single Number III', 'M', 'XOR,Lowest set bit', 'Amazon,Google,Facebook', 'Two numbers appear once, all others twice. Return the two.'],
  ['Number of 1 Bits', 'E', 'Bit tricks', 'Amazon,Microsoft,Apple', 'Count the set bits in an unsigned integer.', 'n & (n - 1) clears the lowest set bit.'],
  ['Counting Bits', 'E', 'DP on bits', 'Amazon,Google', 'Return an array with the number of 1 bits for every number from 0 to n.'],
  ['Power of Two', 'E', 'Bit tricks', 'Amazon,Google,Microsoft', 'Decide whether n is a power of two.'],
  ['Reverse Bits', 'E', 'Bit manipulation', 'Amazon,Apple,Microsoft', 'Reverse the bits of a 32-bit unsigned integer.'],
  ['Missing Number', 'E', 'XOR,Sum', 'Amazon,Microsoft,Google,Apple', 'An array holds n distinct numbers from 0..n. Find the missing one.'],
  ['Sum of Two Integers (No + or -)', 'M', 'Bit add', 'Amazon,Facebook,Google', 'Add two integers without using + or -.', 'Sum = a XOR b, carry = (a AND b) << 1.'],
  ['Subsets via Bitmask', 'M', 'Bitmask', 'Amazon,Google,Facebook', 'Generate every subset of an array using the numbers 0 .. 2^n - 1 as masks.'],
  ['Hamming Distance', 'E', 'XOR', 'Facebook,Amazon', 'Count the bit positions at which two integers differ.'],
  ['Total Hamming Distance', 'M', 'Bit counting', 'Facebook,Amazon,Google', 'Return the sum of Hamming distances between all pairs in an array.', 'Count ones and zeros per bit position.'],
  ['Bitwise AND of Numbers Range', 'M', 'Common prefix', 'Amazon,Google', 'Return the bitwise AND of all integers in [left, right].'],
  ['Pow(x, n)', 'M', 'Fast exponentiation', 'Facebook,Amazon,Google,Microsoft', 'Implement x raised to the power n, including negative n, in O(log n).'],
  ['Sqrt(x)', 'E', 'Binary search,Newton', 'Amazon,Facebook,Apple', 'Compute the integer square root without a built-in function.'],
  ['Count Primes', 'M', 'Sieve', 'Amazon,Microsoft,Facebook', 'Count the primes strictly less than n.'],
  ['GCD and LCM', 'E', 'Euclid', 'Amazon,Microsoft,Adobe', 'Compute the gcd and lcm of two numbers without a library function.', 'gcd(a, b) = gcd(b, a mod b).'],
  ['Factorial Trailing Zeroes', 'M', 'Counting factors', 'Bloomberg,Amazon,Google', 'Return the number of trailing zeros in n!.'],
  ['Excel Sheet Column Number', 'E', 'Base conversion', 'Amazon,Microsoft,Facebook', 'Convert a column title such as "AB" into its number.'],
  ['Excel Sheet Column Title', 'E', 'Base conversion', 'Amazon,Microsoft,Facebook', 'Convert a number into its column title (1 = A, 27 = AA).', 'Subtract 1 each step because it is 1-indexed.'],
  ['Happy Number', 'E', 'Cycle detection', 'Amazon,Google,Apple', 'Repeatedly replace n by the sum of squares of its digits. Does it reach 1?'],
  ['Reverse Integer', 'M', 'Overflow', 'Amazon,Apple,Bloomberg', 'Reverse the digits of a signed 32-bit integer; return 0 on overflow.'],
  ['Palindrome Number', 'E', 'Digits', 'Amazon,Microsoft', 'Decide whether an integer is a palindrome without converting to a string.'],
  ['Divide Two Integers', 'M', 'Bit shifts', 'Facebook,Amazon,Microsoft', 'Divide two integers without *, / or %, truncating toward zero.'],
  ['Max XOR of Two Numbers in an Array', 'M', 'Trie,Prefix set', 'Google,Amazon,Facebook', 'Find the maximum XOR of any two numbers in the array.'],
  ['Plus One', 'E', 'Digits,Carry', 'Google,Amazon,Facebook', 'A number is stored as a list of digits, most significant first. Add one and return the digits.', 'Only a trailing 9 carries over.'],
  ['Detect Squares', 'M', 'Geometry,Hash map,Design', 'Google,Amazon', 'Support add(point), where duplicates count separately, and count(point), which returns how many axis-aligned squares can be formed using the query point and three added points.', 'Choose the diagonal corner; the other two corners are then fixed.'],
];

const topic: PracticeTopic = {
  id: 'bits-math',
  label: 'Bits & Math',
  blurb: 'Bit tricks, number theory and arithmetic edge cases.',
  color: '#495057',
  cheatsheet: {
    summary:
      'Bit manipulation treats integers as arrays of 32 or 64 booleans. Math questions test number properties and careful edge-case handling. A handful of identities cover most interview questions.',
    recognise: [
      '"Without extra space" with pairs or triples of equal values: XOR.',
      '"Power of two", "set bits", "subsets of a small set": bits and masks.',
      '"Without using * / % +": shifts and bit arithmetic.',
      'Primes, gcd, divisibility, digits, base conversion, overflow.',
    ],
    patterns: [
      {
        name: 'XOR identities',
        idea: 'a ^ a = 0, a ^ 0 = a, XOR is commutative. XOR a whole array to cancel pairs.',
        code: 'x = 0\nfor v in nums: x ^= v',
      },
      {
        name: 'Lowest set bit',
        idea: 'n & -n isolates it; n & (n - 1) clears it. Power of two means n > 0 and n & (n - 1) == 0.',
        code: 'count = 0\nwhile n:\n    n &= n - 1\n    count += 1',
      },
      {
        name: 'Bitmask over subsets',
        idea: 'For n <= ~20 every subset is a number from 0 to 2^n - 1; bit i says whether element i is in.',
        code: 'for mask in range(1 << n):\n    subset = [a[i] for i in range(n) if mask >> i & 1]',
      },
      {
        name: 'Fast exponentiation',
        idea: 'Square the base and halve the exponent: O(log n). Use modular arithmetic when results are huge.',
        code: 'def pw(x, n):\n    r = 1\n    while n:\n        if n & 1: r *= x\n        x *= x; n >>= 1\n    return r',
      },
      {
        name: 'Euclid and sieve',
        idea: 'gcd(a, b) = gcd(b, a % b). Sieve of Eratosthenes gives all primes below n in O(n log log n).',
      },
      {
        name: 'Digit and base conversion',
        idea: 'Peel digits with % base and // base. For 1-indexed bases (Excel columns) subtract 1 before each step.',
      },
    ],
    methods: [
      ['x & y, x | y, x ^ y, ~x', 'AND, OR, XOR, NOT'],
      ['x << k, x >> k', 'Multiply / divide by 2^k'],
      ['(x >> i) & 1', 'Read bit i'],
      ['x | (1 << i), x & ~(1 << i), x ^ (1 << i)', 'Set, clear, toggle bit i'],
      ['bin(x).count("1"), x.bit_count()', 'Population count (Python 3.10+)'],
      ['math.gcd, math.isqrt, pow(a, b, m)', 'Library math helpers'],
      ['JS: use >>> 0 for unsigned 32-bit; BigInt for large', 'JavaScript bit pitfalls'],
    ],
    complexity: [
      ['Single bit operation', 'O(1)'],
      ['Count set bits (Kernighan)', 'O(number of set bits)'],
      ['Fast exponentiation', 'O(log n)'],
      ['gcd', 'O(log min(a, b))'],
      ['Primality by trial division', 'O(sqrt n)'],
    ],
    pitfalls: [
      'Python integers are unbounded: mask with & 0xFFFFFFFF when simulating 32-bit behaviour.',
      'Signed right shift keeps the sign bit; unsigned does not.',
      'Operator precedence: x & 1 == 0 parses as x & (1 == 0). Use parentheses.',
      'Integer overflow when multiplying or reversing in Java, C++ and JavaScript.',
      'Negative numbers with % and // behave differently between languages.',
      'Off-by-one for 1-indexed bases (Excel columns).',
    ],
    roadmap: [
      'XOR: Single Number I, II, III, Missing Number.',
      'Counting bits: Number of 1 Bits, Counting Bits, Power of Two, Hamming Distance.',
      'Bit arithmetic: Reverse Bits, Sum of Two Integers, Divide Two Integers.',
      'Masks: Subsets via Bitmask, Bitwise AND of Range, Max XOR.',
      'Math: Pow(x, n), Sqrt, GCD, Count Primes, Factorial Trailing Zeroes.',
      'Conversions and digits: Excel Sheet Column, Reverse Integer, Palindrome Number.',
    ],
  },
  questions: rowsToQuestions('bits-math', rows),
};

export default topic;
