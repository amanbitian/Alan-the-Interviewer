import { rowsToQuestions, type PracticeTopic, type Row } from '../types';

const rows: Row[] = [
  ['Binary Search', 'E', 'Classic', 'Amazon,Microsoft,Google', 'Given a sorted array and a target, return the index of the target or -1.'],
  ['Search Insert Position', 'E', 'Lower bound', 'Amazon,Microsoft,Apple', 'Return the index where a target is found, or where it would be inserted to keep the array sorted.'],
  ['First and Last Position of Element', 'M', 'Lower / upper bound', 'Facebook,Amazon,Google,Microsoft', 'In a sorted array return the first and last index of a target, in O(log n).', 'Run the search twice, biasing left then right.'],
  ['Sqrt(x)', 'E', 'Search on answer', 'Amazon,Facebook,Apple', 'Return the integer square root of x (rounded down) without using a built-in.'],
  ['Search in Rotated Sorted Array', 'M', 'Rotated', 'Amazon,Microsoft,Facebook,Google', 'A sorted array was rotated at an unknown pivot (no duplicates). Find a target in O(log n).', 'One half is always sorted; decide which.'],
  ['Find Minimum in Rotated Sorted Array', 'M', 'Rotated', 'Amazon,Microsoft,Facebook', 'Return the minimum element of a rotated sorted array.', 'Compare mid with the right end.'],
  ['Search in Rotated Sorted Array II', 'M', 'Rotated,Duplicates', 'Amazon,Microsoft', 'Same as rotated search but values may repeat. Return whether the target exists.', 'When ends equal mid, shrink both by one.'],
  ['Find Peak Element', 'M', 'Binary search', 'Google,Amazon,Facebook', 'Find any index whose value is greater than both neighbours, in O(log n).', 'Follow the uphill side.'],
  ['Search a 2D Matrix', 'M', 'Matrix', 'Amazon,Microsoft,Bloomberg', 'Rows are sorted and each row starts above the last of the previous. Decide whether a target exists.', 'Treat it as one flattened sorted array.'],
  ['Search a 2D Matrix II', 'M', 'Matrix,Staircase', 'Amazon,Google,Apple', 'Rows and columns are each sorted ascending. Decide whether a target exists.', 'Start at the top-right corner and step left or down.'],
  ['Koko Eating Bananas', 'M', 'Search on answer', 'Amazon,Google,Facebook', 'Koko eats k bananas per hour from one pile at a time and must finish within h hours. Find the minimum k.', 'Binary search k; check feasibility in O(n).'],
  ['Capacity to Ship Packages Within D Days', 'M', 'Search on answer', 'Amazon,Google,Facebook', 'Packages must ship in order; each day carries at most a given weight. Find the least capacity that ships all within D days.'],
  ['Split Array Largest Sum', 'H', 'Search on answer', 'Google,Amazon,Facebook', 'Split an array into m contiguous parts to minimise the largest part sum.'],
  ['Minimum Number of Days to Make m Bouquets', 'M', 'Search on answer', 'Amazon,Google', 'Flower i blooms on day bloomDay[i]. A bouquet needs k adjacent bloomed flowers. Find the earliest day to make m bouquets.'],
  ['Median of Two Sorted Arrays', 'H', 'Partition search', 'Google,Amazon,Microsoft,Apple', 'Find the median of two sorted arrays in O(log(min(m, n))).'],
  ['Kth Smallest Element in a Sorted Matrix', 'M', 'Search on answer', 'Google,Amazon,Facebook', 'Rows and columns are sorted. Return the kth smallest element.'],
  ['Find K Closest Elements', 'M', 'Window search', 'Amazon,Facebook,Google', 'Given a sorted array, return the k values closest to x (ties prefer smaller values).'],
  ['Single Element in a Sorted Array', 'M', 'Pair parity', 'Amazon,Google,Facebook', 'Every value appears twice except one. Find it in O(log n).'],
  ['Find Smallest Letter Greater Than Target', 'E', 'Upper bound', 'Google,Amazon', 'Given sorted letters that wrap around, return the smallest letter strictly greater than the target.'],
  ['Valid Perfect Square', 'E', 'Search on answer', 'Amazon,LinkedIn', 'Decide whether a positive integer is a perfect square without using sqrt.'],
  ['Count of Smaller Numbers in Sorted Order', 'M', 'bisect', 'Amazon,Microsoft', 'For each query value, count how many elements of a sorted array are strictly smaller.'],
  ['Allocate Books / Painters Partition', 'H', 'Search on answer', 'Amazon,Google,Flipkart', 'Allocate contiguous books to m students so the maximum pages assigned to one student is as small as possible.'],
  ['Aggressive Cows', 'H', 'Search on answer', 'Google,Amazon,Flipkart', 'Place c cows into stalls at given positions to maximise the minimum distance between any two cows.'],
  ['Find in Mountain Array', 'H', 'Peak then two searches', 'Google,Amazon', 'In an array that increases then decreases find the minimum index of a target using few reads.'],
  ['Time-Based Lookup', 'M', 'Upper bound', 'Google,Amazon,Lyft', 'Given sorted (timestamp, value) pairs for a key, return the value at the latest timestamp not after a query.'],
];

const topic: PracticeTopic = {
  id: 'binary-search',
  label: 'Binary Search',
  blurb: 'Search on sorted data and on the answer itself.',
  color: '#1098ad',
  cheatsheet: {
    summary:
      'Binary search halves a search space each step. It works whenever you can ask a yes/no question whose answer flips exactly once as you move through the space: on a sorted array, a rotated array, or on the answer itself ("is capacity c enough?").',
    recognise: [
      'Sorted or partially sorted input plus "O(log n)".',
      '"Minimise the maximum" or "maximise the minimum".',
      '"Smallest x such that it is possible to ..." (monotone feasibility).',
      'Rotated arrays, peaks, matrices sorted by rows/columns.',
    ],
    patterns: [
      {
        name: 'Lower bound template (first index where condition is true)',
        idea: 'Keeps the invariant that the answer lies in [lo, hi]. Avoids infinite loops and off-by-one errors.',
        code: 'lo, hi = 0, n          # hi is one past the end\nwhile lo < hi:\n    mid = (lo + hi) // 2\n    if ok(mid):  hi = mid\n    else:        lo = mid + 1\nreturn lo              # first index where ok() is true',
      },
      {
        name: 'Search on the answer',
        idea: 'Choose a range of possible answers, write a feasibility check in O(n), binary search the smallest feasible value.',
        code: 'lo, hi = max(a), sum(a)\nwhile lo < hi:\n    mid = (lo + hi) // 2\n    if can_do(mid): hi = mid\n    else: lo = mid + 1',
      },
      {
        name: 'Rotated array',
        idea: 'At least one half [lo..mid] or [mid..hi] is sorted. Check whether the target lies inside the sorted half, otherwise go to the other.',
      },
      {
        name: 'Peak / compare with neighbour',
        idea: 'If a[mid] < a[mid + 1] a peak is to the right, otherwise to the left (or mid itself).',
      },
      {
        name: '2D as a flat array',
        idea: 'Index i maps to row i // cols, column i % cols. For row/column-sorted grids use the staircase walk instead.',
      },
    ],
    methods: [
      ['bisect.bisect_left(a, x)', 'First index with a[i] >= x'],
      ['bisect.bisect_right(a, x)', 'First index with a[i] > x'],
      ['mid = lo + (hi - lo) // 2', 'Overflow-safe midpoint in fixed-width languages'],
      ['math.isqrt(n)', 'Exact integer square root'],
      ['JS: Math.floor((lo + hi) / 2)', 'Midpoint in JavaScript'],
    ],
    complexity: [
      ['Binary search', 'O(log n)'],
      ['Search on answer with O(n) check', 'O(n log(range))'],
      ['Median of two sorted arrays', 'O(log min(m, n))'],
      ['Staircase search in a sorted matrix', 'O(m + n)'],
    ],
    pitfalls: [
      'Infinite loops from lo = mid when mid rounds down. Use one template and stick to it.',
      '(lo + hi) overflow in C++/Java.',
      'Checking feasibility incorrectly: the predicate must be monotone (false...false true...true).',
      'Forgetting duplicates in rotated arrays, which can degrade to O(n).',
      'Choosing wrong bounds for search-on-answer: lo must be feasible-or-below, hi must be feasible.',
      'Returning lo vs hi when the loop ends. Prove what each one means.',
    ],
    roadmap: [
      'Basics: Binary Search, Search Insert Position, First and Last Position, Sqrt(x).',
      'Rotated arrays: Find Minimum, Search in Rotated (I and II), Peak Element.',
      'Matrices: Search a 2D Matrix I and II.',
      'Search on the answer: Koko, Shipping Capacity, Bouquets, Split Array Largest Sum.',
      'Classics: Aggressive Cows, Painter\'s Partition, Kth in Sorted Matrix.',
      'Finish with Median of Two Sorted Arrays.',
    ],
  },
  questions: rowsToQuestions('binary-search', rows),
};

export default topic;
