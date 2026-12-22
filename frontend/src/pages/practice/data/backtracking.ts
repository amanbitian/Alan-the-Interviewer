import { rowsToQuestions, type PracticeTopic, type Row } from '../types';

const rows: Row[] = [
  ['Subsets', 'M', 'Include / exclude', 'Amazon,Facebook,Google,Microsoft', 'Return all subsets (the power set) of an array of distinct integers.'],
  ['Subsets II (With Duplicates)', 'M', 'Skip duplicates', 'Amazon,Facebook,Microsoft', 'Return all unique subsets of an array that may contain duplicates.', 'Sort, then skip a value equal to the previous one at the same depth.'],
  ['Permutations', 'M', 'Used array', 'Amazon,Facebook,Google,Microsoft', 'Return all permutations of distinct numbers.'],
  ['Permutations II (With Duplicates)', 'M', 'Skip duplicates', 'Amazon,Facebook,LinkedIn', 'Return all unique permutations of numbers that may repeat.'],
  ['Combinations', 'M', 'Start index', 'Amazon,Facebook,Google', 'Return all combinations of k numbers chosen from 1..n.'],
  ['Combination Sum', 'M', 'Reuse allowed', 'Amazon,Facebook,Google,Microsoft', 'Return all unique combinations of candidates that sum to a target; each candidate may be reused.'],
  ['Combination Sum II', 'M', 'Skip duplicates', 'Amazon,Facebook,Google', 'Same, but each candidate is used at most once and candidates may repeat.'],
  ['Combination Sum III', 'M', 'Bounded depth', 'Amazon,Google', 'Choose exactly k distinct digits from 1..9 that sum to n.'],
  ['Letter Combinations of a Phone Number', 'M', 'Mapping', 'Amazon,Facebook,Google,Microsoft', 'Given digits 2-9, return all letter combinations a phone keypad could spell.'],
  ['Generate Parentheses', 'M', 'Counting open/close', 'Amazon,Google,Facebook,Microsoft', 'Generate all well-formed strings of n pairs of parentheses.', 'Add ( while open < n; add ) while close < open.'],
  ['Palindrome Partitioning', 'M', 'Partition,Pruning', 'Amazon,Google,Facebook', 'Split a string so every part is a palindrome. Return all ways.'],
  ['Restore IP Addresses', 'M', 'Partition,Pruning', 'Amazon,Google,Facebook', 'Return all valid IPv4 addresses that can be formed by inserting dots into a digit string.'],
  ['Word Search', 'M', 'Grid DFS', 'Amazon,Microsoft,Facebook,Google', 'Decide whether a word can be traced through adjacent cells of a letter grid without reusing a cell.'],
  ['Word Search II', 'H', 'Trie,Grid DFS', 'Amazon,Google,Microsoft', 'Find all words from a list that exist in a letter grid.'],
  ['N-Queens', 'H', 'Constraint sets', 'Amazon,Google,Microsoft,Facebook', 'Place n queens on an n x n board so none attack each other; return all boards.', 'Track used columns and both diagonals in sets.'],
  ['N-Queens II (Count)', 'H', 'Constraint sets', 'Amazon,Google', 'Return only the number of valid N-Queens solutions.'],
  ['Sudoku Solver', 'H', 'Constraint sets', 'Amazon,Google,Microsoft', 'Fill a partially completed 9 x 9 Sudoku board.'],
  ['Expression Add Operators', 'H', 'DFS,Math', 'Google,Facebook,Amazon', 'Insert +, - or * between the digits of a string so that the expression evaluates to a target.'],
  ['Beautiful Arrangement', 'M', 'Permutation,Pruning', 'Amazon,Google', 'Count the permutations of 1..n where each value is divisible by its position or the position by it.'],
  ['Partition to K Equal Sum Subsets', 'M', 'Bucket fill', 'Amazon,Google,Facebook', 'Decide whether an array can be divided into k subsets with equal sum.'],
  ['Matchsticks to Square', 'M', 'Bucket fill', 'Amazon,Google', 'Decide whether matchsticks of given lengths can form a square using every stick.'],
  ['Gray Code', 'M', 'Bit / backtracking', 'Amazon,Google', 'Return a sequence of 2^n numbers where successive numbers differ by exactly one bit.'],
  ['Path Sum II (All Paths)', 'M', 'Tree backtracking', 'Amazon,Microsoft,Facebook', 'Return every root-to-leaf path in a tree that sums to a target.'],
  ['Remove Invalid Parentheses', 'H', 'BFS / DFS', 'Facebook,Amazon,Google', 'Remove the minimum number of parentheses to make a string valid; return all results.'],
  ['The k-th Permutation Sequence', 'H', 'Factorial number system', 'Amazon,Google,Facebook', 'Return the kth permutation of 1..n without generating all of them.'],
];

const topic: PracticeTopic = {
  id: 'backtracking',
  label: 'Backtracking',
  blurb: 'Choose, explore, undo: subsets, permutations and boards.',
  color: '#862e9c',
  cheatsheet: {
    summary:
      'Backtracking builds a solution one choice at a time and undoes the choice when it leads nowhere. It is a depth-first walk over a decision tree. Pruning (stopping early when a branch cannot work) is what turns it from hopeless to practical.',
    recognise: [
      '"Return ALL ..." subsets, permutations, combinations, paths or arrangements.',
      '"Generate every valid ..." strings or boards.',
      'Small input (n <= 20 or so) with a constraint to satisfy.',
      'Constraint puzzles: Sudoku, N-Queens, word search.',
    ],
    patterns: [
      {
        name: 'The template: choose - explore - un-choose',
        idea: 'Add a choice to the path, recurse, then remove it. When the path is complete, record a copy.',
        code: 'def dfs(start, path):\n    if done(path):\n        out.append(path[:])   # copy!\n        return\n    for i in range(start, len(nums)):\n        path.append(nums[i])\n        dfs(i + 1, path)\n        path.pop()',
      },
      {
        name: 'Subsets / combinations',
        idea: 'Pass a start index so you never pick earlier elements again. That avoids duplicates in different order.',
      },
      {
        name: 'Permutations',
        idea: 'Every position may use any unused element: keep a used[] array (or swap in place).',
      },
      {
        name: 'Skipping duplicates',
        idea: 'Sort first. At a given depth, skip nums[i] if it equals nums[i - 1] (and for permutations, if nums[i - 1] was not used).',
        code: 'if i > start and nums[i] == nums[i - 1]:\n    continue',
      },
      {
        name: 'Constraint sets for boards',
        idea: 'Keep sets of used columns and diagonals (r - c, r + c) so each placement check is O(1).',
      },
      {
        name: 'Pruning',
        idea: 'Stop if the remaining sum is already too large, if the count of open brackets exceeds n, or if a row has no legal digit.',
      },
    ],
    methods: [
      ['path[:] or list(path)', 'Copy before saving the result'],
      ['path.append(x) / path.pop()', 'Choose and un-choose'],
      ['used = [False] * n', 'Permutation bookkeeping'],
      ['nums.sort()', 'Needed to skip duplicates'],
      ['itertools.permutations / combinations / product', 'Handy for checking your output'],
      ['set() of (r - c) and (r + c)', 'N-Queens diagonals'],
    ],
    complexity: [
      ['Subsets', 'O(n 2^n)'],
      ['Permutations', 'O(n n!)'],
      ['Combinations C(n, k)', 'O(k C(n, k))'],
      ['N-Queens', 'About O(n!) before pruning'],
      ['Recursion stack', 'O(depth)'],
    ],
    pitfalls: [
      'Saving the same list object (append(path)) instead of a copy.',
      'Forgetting to undo the choice, including undoing a visited mark in grid DFS.',
      'Generating duplicates: sort and skip equal siblings at the same depth.',
      'Wrong loop start (start vs 0), which produces reordered duplicates in combinations.',
      'No pruning, causing a time limit for moderate n.',
      'Mutating strings instead of using a list and joining at the end.',
    ],
    roadmap: [
      'Learn the template: Subsets, Combinations, Permutations.',
      'Handle duplicates: Subsets II, Permutations II, Combination Sum II.',
      'Targets: Combination Sum I, II and III.',
      'Strings: Letter Combinations, Generate Parentheses, Palindrome Partitioning, Restore IP Addresses.',
      'Grids: Word Search, then Word Search II with a trie.',
      'Constraint puzzles: N-Queens, Sudoku Solver, Expression Add Operators.',
    ],
  },
  questions: rowsToQuestions('backtracking', rows),
};

export default topic;
