import { rowsToQuestions, type PracticeTopic, type Row } from '../types';

const rows: Row[] = [
  ['FizzBuzz', 'E', 'Loop,Modulo', 'Amazon,Microsoft,Apple', 'For 1..n output "Fizz" for multiples of 3, "Buzz" for 5, "FizzBuzz" for both, otherwise the number.'],
  ['Print a Right Triangle of Stars', 'E', 'Nested loops,Pattern', 'TCS,Infosys,Wipro', 'Given n, print a right-angled triangle with i stars on row i.'],
  ['Print a Pyramid', 'E', 'Nested loops,Pattern', 'TCS,Infosys,Cognizant', 'Given n, print a centred pyramid of stars with 1, 3, 5, ... stars per row.', 'Spaces = n - i, stars = 2i - 1.'],
  ['Print a Diamond', 'M', 'Nested loops,Pattern', 'Infosys,Wipro,Accenture', 'Given n, print a diamond: a pyramid of n rows followed by its mirror of n - 1 rows.'],
  ['Floyd\'s Triangle', 'E', 'Nested loops,Pattern', 'TCS,Capgemini', 'Print consecutive numbers in a triangle: row 1 has 1, row 2 has 2 3, row 3 has 4 5 6, and so on.'],
  ['Pascal\'s Triangle Rows', 'M', 'Nested loops,DP', 'Amazon,Google', 'Print the first n rows of Pascal\'s triangle, each row built from the previous one.'],
  ['Number Spiral Matrix', 'M', 'Matrix,Simulation', 'Amazon,Microsoft', 'Fill an n x n matrix with 1..n*n in a clockwise spiral and print it.'],
  ['Sum of Digits', 'E', 'While loop,Modulo', 'TCS,Infosys,Wipro', 'Return the sum of the digits of a non-negative integer.'],
  ['Reverse an Integer', 'E', 'While loop,Modulo', 'Amazon,Apple,Bloomberg', 'Reverse the digits of a 32-bit signed integer; return 0 on overflow.', 'Check overflow before multiplying by 10.'],
  ['Palindrome Number', 'E', 'While loop', 'Amazon,Microsoft', 'Decide whether an integer reads the same both ways without converting it to a string.', 'Reverse only half the number.'],
  ['Armstrong Numbers in a Range', 'E', 'Loop,Digits', 'TCS,Wipro,Cognizant', 'Print all Armstrong numbers (each digit raised to the digit count sums to the number) between a and b.'],
  ['Prime Numbers up to N', 'M', 'Sieve,Nested loops', 'Amazon,Microsoft,Adobe', 'Return all primes up to n efficiently.', 'Sieve of Eratosthenes: start crossing out at p * p.'],
  ['Fibonacci with a Loop', 'E', 'Loop,Iteration', 'Amazon,Microsoft,Google', 'Return the nth Fibonacci number using iteration and O(1) space.'],
  ['Factorial Trailing Zeroes', 'M', 'Loop,Math', 'Bloomberg,Amazon,Google', 'Count the trailing zeros of n! without computing it.', 'Count factors of 5: n/5 + n/25 + ...'],
  ['Collatz Steps', 'E', 'While loop,Simulation', 'Amazon,Google', 'Count the steps for n to reach 1 if even numbers halve and odd numbers become 3n + 1.'],
  ['Multiplication Table', 'E', 'Loop,Formatting', 'TCS,Infosys,Accenture', 'Print the multiplication table of n from 1 to 10, one aligned line each.'],
  ['Count Primes Below N', 'M', 'Sieve', 'Amazon,Microsoft,Facebook', 'Count the primes strictly below n.'],
  ['Happy Number', 'E', 'Loop,Cycle detection', 'Amazon,Google,Apple', 'Repeatedly replace a number with the sum of squares of its digits. Decide whether it reaches 1 or loops forever.', 'Detect a cycle with a set or two pointers.'],
  ['Spiral Order of a Rectangle', 'M', 'Matrix,Boundaries', 'Amazon,Google', 'Print an m x n matrix in spiral order, handling non-square shapes.'],
  ['Diagonal Traverse', 'M', 'Matrix,Simulation', 'Google,Amazon,Facebook', 'Return the elements of a matrix in zigzag diagonal order.', 'Elements on a diagonal share r + c.'],
  ['Josephus Problem', 'M', 'Simulation,Math', 'Amazon,Microsoft,Google', 'n people stand in a circle; every kth is removed until one remains. Return the survivor.', 'J(n) = (J(n - 1) + k) mod n.'],
  ['Calendar Printer', 'M', 'Nested loops,Dates', 'Microsoft,Amazon', 'Given a month, a year and the weekday of the 1st, print the month as a calendar grid.'],
  ['Number to Words (up to 999)', 'M', 'Loop,Mapping', 'Facebook,Amazon,Microsoft', 'Convert an integer from 0 to 999 into English words.'],
  ['Digital Root', 'E', 'While loop,Math', 'Amazon,Adobe', 'Repeatedly add the digits of a number until a single digit remains.', 'There is an O(1) formula using mod 9.'],
  ['Game of Life (One Step)', 'M', 'Matrix,Simulation', 'Google,Amazon,Dropbox', 'Apply one step of Conway\'s Game of Life to a grid using the standard four rules, in place if you can.', 'Encode old and new state together.'],
];

const topic: PracticeTopic = {
  id: 'loops',
  label: 'Loops & Patterns',
  blurb: 'Nested loops, number patterns and simulation.',
  color: '#f08c00',
  cheatsheet: {
    summary:
      'These questions test whether you can control loops precisely: bounds, step sizes, nested counters and when to stop. Most are solved by writing the pattern for the first three rows by hand and finding the formula for row i.',
    recognise: [
      '"Print the following pattern" or "for n rows".',
      'Digit work: sum, reverse, palindrome, Armstrong, digital root.',
      'Simulation: do exactly what the statement says, step by step.',
      'A fixed number of passes with an easy per-pass rule.',
    ],
    patterns: [
      {
        name: 'Row formula',
        idea: 'For row i (1-based) write down: leading spaces, symbols, trailing spaces. Then each row is three small loops or string multiplications.',
        code: 'for i in range(1, n + 1):\n    print(" " * (n - i) + "*" * (2 * i - 1))',
      },
      {
        name: 'Peel digits',
        idea: 'd = n % 10 gives the last digit; n //= 10 removes it. Loop until n is 0.',
        code: 'while n:\n    d = n % 10\n    total += d\n    n //= 10',
      },
      {
        name: 'Sieve',
        idea: 'Mark multiples of each prime starting at p * p. O(n log log n).',
        code: 'is_p = [True] * (n + 1)\nfor p in range(2, int(n ** 0.5) + 1):\n    if is_p[p]:\n        for m in range(p * p, n + 1, p):\n            is_p[m] = False',
      },
      {
        name: 'Boundary shrinking',
        idea: 'For spirals keep top / bottom / left / right and shrink after each side. Re-check the bounds before the second half of the loop to avoid duplicates on thin matrices.',
      },
      {
        name: 'Simulate with a state encoding',
        idea: 'When you must update in place, encode both old and new values in one cell (for example 2 = was alive, now dead).',
      },
    ],
    methods: [
      ['range(start, stop, step)', 'Stop is exclusive; step can be negative'],
      ['divmod(a, b)', 'Quotient and remainder at once'],
      ['"*" * k, " " * k', 'Repeat a string k times'],
      ['str.rjust(w) / ljust / center', 'Align output'],
      ['print(*items, sep=" ", end="")', 'Control spacing and newlines'],
      ['n % 10, n // 10', 'Last digit, drop last digit'],
      ['abs(x), pow(a, b, m)', 'Absolute value, modular power'],
      ['JS: Math.floor(n / 10), " ".repeat(k)', 'Integer division and repeat in JavaScript'],
    ],
    complexity: [
      ['Pattern with n rows', 'O(n^2) output size'],
      ['Digit loop', 'O(log10 n)'],
      ['Sieve of Eratosthenes', 'O(n log log n)'],
      ['Trial-division primality', 'O(sqrt n)'],
    ],
    pitfalls: [
      'Off-by-one in range(): range(1, n) excludes n.',
      'Integer vs float division. Use // in Python and Math.floor in JavaScript.',
      'Negative numbers: the sign survives % and // differently across languages.',
      'Trailing spaces in printed output that the checker may not accept.',
      'Overflow when reversing or multiplying digits in fixed-width languages.',
      'Mutating a list or grid while you are still reading from it.',
    ],
    roadmap: [
      'Start with FizzBuzz, triangle, pyramid, Floyd\'s triangle to get the row-formula habit.',
      'Digit loops: sum, reverse, palindrome, Armstrong, digital root.',
      'Primes and sieves, then Happy Number and Collatz (loops that might not stop).',
      'Matrix walks: spiral, diagonal traverse, Game of Life.',
      'Finish with Josephus and Number to Words.',
    ],
  },
  questions: rowsToQuestions('loops', rows),
};

export default topic;
