import { rowsToQuestions, type PracticeTopic, type Row } from '../types';

const rows: Row[] = [
  ['Climbing Stairs', 'E', '1D DP,Fibonacci', 'Amazon,Google,Microsoft,Apple', 'You can climb 1 or 2 steps at a time. In how many distinct ways can you reach step n?'],
  ['House Robber', 'M', '1D DP', 'Amazon,Google,Microsoft,Facebook', 'Adjacent houses cannot both be robbed. Maximise the total you take.', 'dp[i] = max(dp[i-1], dp[i-2] + nums[i]).'],
  ['House Robber II (Circular)', 'M', '1D DP', 'Amazon,Google,Microsoft', 'Houses are in a circle so the first and last are adjacent. Maximise the total.'],
  ['Min Cost Climbing Stairs', 'E', '1D DP', 'Amazon,Google', 'Each step has a cost; you may start at step 0 or 1 and climb 1 or 2 steps. Return the minimum cost to reach the top.'],
  ['Coin Change', 'M', 'Unbounded knapsack', 'Amazon,Google,Microsoft,Facebook', 'Return the fewest coins needed to make an amount, or -1.'],
  ['Coin Change II', 'M', 'Unbounded knapsack,Counting', 'Amazon,Google,Facebook', 'Return the number of combinations that make up an amount.', 'Loop coins outside, amounts inside, to avoid counting orders.'],
  ['Longest Increasing Subsequence', 'M', '1D DP,Binary search', 'Amazon,Google,Microsoft,Facebook', 'Return the length of the longest strictly increasing subsequence.', 'O(n^2) DP first; then patience sorting in O(n log n).'],
  ['Maximum Product Subarray', 'M', '1D DP', 'Amazon,LinkedIn,Google', 'Find the contiguous subarray with the largest product.'],
  ['Word Break', 'M', '1D DP,Strings', 'Amazon,Google,Facebook,Microsoft', 'Decide whether a string can be split into words from a dictionary.'],
  ['Decode Ways', 'M', '1D DP,Strings', 'Facebook,Amazon,Google,Microsoft', 'Count the ways to decode a digit string where A = 1 ... Z = 26.'],
  ['Unique Paths', 'M', '2D DP,Grid', 'Amazon,Google,Microsoft', 'A robot moves only right or down on an m x n grid. Count the paths from the top-left to the bottom-right.'],
  ['Unique Paths II (Obstacles)', 'M', '2D DP,Grid', 'Amazon,Google', 'Same grid with blocked cells.'],
  ['Minimum Path Sum', 'M', '2D DP,Grid', 'Amazon,Google,Microsoft', 'Find the path from top-left to bottom-right with the smallest sum, moving right or down.'],
  ['Maximal Square', 'M', '2D DP,Grid', 'Amazon,Google,Apple', 'Find the area of the largest square of 1s in a binary matrix.', 'dp[i][j] = 1 + min(top, left, top-left).'],
  ['Triangle', 'M', '2D DP', 'Amazon,Google,Microsoft', 'Find the minimum path sum from top to bottom of a triangle, moving to adjacent numbers on the row below.'],
  ['Longest Common Subsequence', 'M', '2D DP,Strings', 'Google,Amazon,Microsoft', 'Return the length of the longest common subsequence of two strings.'],
  ['Edit Distance', 'H', '2D DP,Strings', 'Google,Amazon,Microsoft,Facebook', 'Minimum insert, delete and replace operations to convert one word into another.'],
  ['Longest Palindromic Subsequence', 'M', '2D DP,Strings', 'Amazon,Google,Microsoft', 'Return the length of the longest palindromic subsequence of a string.'],
  ['Palindromic Substrings', 'M', 'Expand / DP', 'Facebook,Amazon,Google', 'Count the palindromic substrings in a string.'],
  ['Partition Equal Subset Sum', 'M', '0/1 knapsack', 'Amazon,Facebook,Google', 'Decide whether an array can be split into two subsets with equal sums.'],
  ['Target Sum', 'M', '0/1 knapsack', 'Facebook,Amazon,Google', 'Assign + or - to each number so the total equals a target. Count the ways.'],
  ['0/1 Knapsack', 'M', '0/1 knapsack', 'Amazon,Microsoft,Adobe', 'Given items with weight and value, maximise total value within a weight capacity; each item once.'],
  ['Best Time to Buy and Sell Stock with Cooldown', 'M', 'State machine DP', 'Amazon,Google,Facebook', 'Buy/sell as often as you like, but you must wait one day after selling. Maximise profit.'],
  ['Burst Balloons', 'H', 'Interval DP', 'Google,Amazon,Facebook', 'Bursting balloon i earns nums[i-1] * nums[i] * nums[i+1]. Maximise the total coins.', 'Choose the LAST balloon to burst in each range.'],
  ['Regular Expression Matching', 'H', '2D DP,Strings', 'Google,Facebook,Amazon,Microsoft', 'Implement matching with . (any char) and * (zero or more of the previous element).'],
  ['Interleaving String', 'M', '2D DP,Strings', 'Google,Amazon,Microsoft', 'Decide whether s3 can be formed by interleaving s1 and s2, keeping the letter order of each.', 'State: how many letters of s1 and s2 are used.'],
  ['Longest Increasing Path in a Matrix', 'H', 'DFS,Memoisation', 'Google,Facebook,Amazon', 'From any cell you can move up, down, left or right to a larger value. Return the length of the longest such path.', 'Cache the longest path that starts at each cell.'],
  ['Distinct Subsequences', 'H', '2D DP,Strings', 'Google,Amazon,Bloomberg', 'Count how many different ways t can be formed by deleting letters from s without changing the order of the rest.', 'When the letters match, add the ways that use it and the ways that skip it.'],
];

const topic: PracticeTopic = {
  id: 'dp',
  label: 'Dynamic Programming',
  blurb: 'Overlapping subproblems, memoisation and tabulation.',
  color: '#a61e4d',
  cheatsheet: {
    summary:
      'Dynamic programming is recursion that remembers answers. If a problem breaks into smaller versions of itself that repeat, store each result once. Always define the state in words first, then the transition, then the base cases, then the order of filling.',
    recognise: [
      '"Number of ways to ...", "minimum / maximum cost to ...", "is it possible to ...".',
      'A choice at each step (take or skip, which move) whose future depends only on a small state.',
      'Plain recursion repeats the same arguments.',
      'Strings or sequences compared by prefixes; grids with moves right/down.',
    ],
    patterns: [
      {
        name: '1. Define state',
        idea: 'dp[i] = best answer for the first i elements (or ending at i). Write it as a sentence before any code.',
      },
      {
        name: 'Top-down memoisation',
        idea: 'Write the recursion, add a cache. Easiest to get right first.',
        code: 'from functools import lru_cache\n@lru_cache(None)\ndef f(i):\n    if i < 2: return i\n    return f(i - 1) + f(i - 2)',
      },
      {
        name: 'Bottom-up table',
        idea: 'Fill from the base cases upward; often the last row or two is all you need, so space reduces.',
        code: 'dp = [inf] * (amount + 1); dp[0] = 0\nfor a in range(1, amount + 1):\n    for c in coins:\n        if c <= a: dp[a] = min(dp[a], dp[a - c] + 1)',
      },
      {
        name: 'Knapsack family',
        idea: '0/1: iterate capacity downward so each item is used once. Unbounded: iterate upward. Counting combinations: items outer loop; counting permutations: amount outer loop.',
      },
      {
        name: 'Two-string grid',
        idea: 'dp[i][j] for prefixes of two strings. If chars match take the diagonal, else the best of left/top (LCS) or plus one (edit distance).',
      },
      {
        name: 'Interval DP',
        idea: 'dp[l][r] for the best on a range; try every split point k between l and r.',
      },
      {
        name: 'State machine',
        idea: 'Keep one value per state (holding, sold, cooldown) and update them together each day.',
      },
    ],
    methods: [
      ['functools.lru_cache(maxsize=None)', 'Instant memoisation (watch recursion depth)'],
      ['[[0] * n for _ in range(m)]', 'Make a 2D table (never [[0]*n]*m)'],
      ['float("inf")', 'Unreachable states in min problems'],
      ['range(n, -1, -1)', 'Downward loops for 0/1 knapsack'],
      ['bisect.bisect_left(tails, x)', 'LIS in O(n log n)'],
      ['dp = dp_prev[:]', 'Rolling arrays to reduce space'],
    ],
    complexity: [
      ['Number of states x work per state', 'Total time'],
      ['1D DP with O(1) transition', 'O(n)'],
      ['2D grid / two strings', 'O(n m) time, reducible to O(min(n, m)) space'],
      ['Knapsack', 'O(items x capacity)'],
      ['Interval DP', 'O(n^3)'],
      ['LIS with binary search', 'O(n log n)'],
    ],
    pitfalls: [
      'Unclear state definition. If you cannot say it in one sentence the transition will be wrong.',
      'Wrong base cases (empty prefix) and off-by-one between 0-based strings and 1-based tables.',
      'Wrong loop direction in 0/1 knapsack (reuses an item).',
      'Counting permutations instead of combinations in Coin Change II.',
      'Initialising min problems with 0 or max problems with 0 when negatives are possible.',
      'Recursion depth with memoisation for large n: convert to bottom-up.',
    ],
    roadmap: [
      '1D: Climbing Stairs, Min Cost Climbing Stairs, House Robber I and II, Decode Ways.',
      'Choices and subsequences: Coin Change, Word Break, Longest Increasing Subsequence, Max Product Subarray.',
      'Grids: Unique Paths I and II, Minimum Path Sum, Triangle, Maximal Square.',
      'Two strings: LCS, Longest Palindromic Subsequence, Edit Distance.',
      'Knapsack: Partition Equal Subset Sum, Target Sum, 0/1 Knapsack, Coin Change II.',
      'State machines and intervals: Stock with Cooldown, Burst Balloons, Regular Expression Matching.',
    ],
  },
  questions: rowsToQuestions('dp', rows),
};

export default topic;
