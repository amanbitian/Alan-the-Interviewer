import { rowsToQuestions, type PracticeTopic, type Row } from '../types';

const rows: Row[] = [
  ['Two Sum', 'E', 'Hash map', 'Google,Amazon,Microsoft,Facebook', 'Given an array of integers and a target, return the indices of the two numbers that add up to the target. Exactly one answer exists.', 'Store each value you have seen; look up target - x.'],
  ['Maximum Subarray', 'M', 'Kadane,DP', 'Amazon,Microsoft,Apple', 'Find the contiguous subarray with the largest sum and return that sum.', 'At each index decide: extend the running sum or restart here.'],
  ['Best Time to Buy and Sell Stock', 'E', 'Greedy,One pass', 'Amazon,Facebook,Google,Bloomberg', 'Prices[i] is the stock price on day i. Pick one day to buy and a later day to sell for maximum profit (0 if none).', 'Track the lowest price so far.'],
  ['Product of Array Except Self', 'M', 'Prefix,Suffix', 'Amazon,Facebook,Apple,Microsoft', 'Return an array where out[i] is the product of every element except nums[i], without using division, in O(n).', 'Left-product pass, then right-product pass.'],
  ['Rotate Array', 'M', 'In-place,Reversal', 'Microsoft,Amazon,Adobe', 'Rotate an array to the right by k steps using O(1) extra space.', 'Reverse all, then reverse the first k and the rest.'],
  ['Move Zeroes', 'E', 'In-place,Two pointers', 'Facebook,Apple,Bloomberg', 'Move all zeroes to the end while keeping the relative order of non-zero elements, in place.'],
  ['Merge Sorted Array', 'E', 'Two pointers', 'Microsoft,Facebook,Amazon', 'Merge sorted nums2 into sorted nums1, which has enough trailing room, in place.', 'Fill from the back.'],
  ['Remove Duplicates from Sorted Array', 'E', 'In-place,Two pointers', 'Microsoft,Amazon,Facebook', 'Remove duplicates from a sorted array in place and return the new length.'],
  ['Majority Element', 'E', 'Boyer-Moore,Hash map', 'Google,Microsoft,Yahoo,Amazon', 'Return the element that appears more than n/2 times. It always exists.', 'Cancel out pairs of different values.'],
  ['Container With Most Water', 'M', 'Two pointers,Greedy', 'Amazon,Google,Facebook', 'Given heights of vertical lines, choose two that, with the x-axis, hold the most water.', 'Move the shorter side inward.'],
  ['3Sum', 'M', 'Sorting,Two pointers', 'Facebook,Amazon,Microsoft,Google', 'Return all unique triplets in the array that sum to zero.', 'Sort, fix one value, sweep the other two.'],
  ['Next Permutation', 'M', 'Permutation,In-place', 'Google,Microsoft,Amazon,Facebook', 'Rearrange the array into the next lexicographically greater permutation, in place; wrap to the smallest if none.', 'Find the rightmost ascent, swap, reverse the tail.'],
  ['Set Matrix Zeroes', 'M', 'Matrix,In-place', 'Amazon,Microsoft,Apple', 'If a matrix cell is 0, set its entire row and column to 0, in place.', 'Use the first row and column as markers.'],
  ['Spiral Matrix', 'M', 'Matrix,Simulation', 'Amazon,Microsoft,Google', 'Return all elements of an m x n matrix in clockwise spiral order.', 'Shrink four boundaries after each side.'],
  ['Rotate Image', 'M', 'Matrix,In-place', 'Amazon,Microsoft,Apple', 'Rotate an n x n matrix 90 degrees clockwise, in place.', 'Transpose, then reverse each row.'],
  ['First Missing Positive', 'H', 'Cyclic sort,In-place', 'Amazon,Microsoft,Google,Facebook', 'Find the smallest missing positive integer in unsorted data in O(n) time and O(1) space.', 'Place value v at index v - 1.'],
  ['Trapping Rain Water', 'H', 'Two pointers,Prefix max', 'Amazon,Google,Facebook,Apple', 'Given bar heights, compute how much rain water is trapped between them.', 'Water at i = min(maxLeft, maxRight) - height.'],
  ['Subarray Sum Equals K', 'M', 'Prefix sum,Hash map', 'Facebook,Amazon,Google', 'Count the contiguous subarrays whose sum equals k. Values can be negative.', 'Count how often prefix - k was seen before.'],
  ['Find All Duplicates in an Array', 'M', 'Index marking', 'Amazon,Microsoft,Google', 'The array has n values in 1..n; some appear twice. Return every value that appears twice, in O(n) with no extra space.', 'Negate nums[abs(v) - 1] as a seen flag.'],
  ['Sort Colors', 'M', 'Dutch flag,Two pointers', 'Microsoft,Amazon,Facebook', 'Sort an array of 0s, 1s and 2s in one pass without a sort function.', 'Three pointers: low, mid, high.'],
  ['Maximum Product Subarray', 'M', 'DP,Prefix', 'Amazon,LinkedIn,Google', 'Find the contiguous subarray with the largest product.', 'Keep both the running max and min; a negative flips them.'],
  ['Longest Consecutive Sequence', 'M', 'Hash set', 'Google,Amazon,Facebook', 'Find the length of the longest run of consecutive integers in an unsorted array in O(n).', 'Only start counting at numbers with no predecessor.'],
  ['Minimum Size Subarray Sum', 'M', 'Sliding window', 'Facebook,Amazon,Microsoft', 'Return the length of the shortest contiguous subarray whose sum is at least target (0 if none). All numbers are positive.'],
  ['Pascal\'s Triangle', 'E', 'Simulation,DP', 'Google,Amazon,Apple', 'Generate the first numRows rows of Pascal\'s triangle.'],
  ['Merge Intervals', 'M', 'Sorting,Intervals', 'Facebook,Google,Amazon,Microsoft', 'Merge all overlapping intervals and return the non-overlapping result.', 'Sort by start, extend the last interval while they overlap.'],
  ['Maximum Sum Circular Subarray', 'M', 'Kadane,Circular', 'Amazon,Microsoft', 'Find the maximum sum of a non-empty subarray in a circular array.', 'Answer = max(normal Kadane, total - min subarray).'],
];

const topic: PracticeTopic = {
  id: 'arrays',
  label: 'Arrays',
  blurb: 'Indexing, prefix sums, in-place tricks and matrix walks.',
  color: '#3b5bdb',
  cheatsheet: {
    summary:
      'An array gives O(1) access by index and contiguous memory. Most array questions reduce to a handful of moves: one pass with running state, prefix sums, two pointers, or marking values in place.',
    recognise: [
      '"Contiguous subarray", "in place", "without extra space" or "O(n) time".',
      'A running total, running min/max or a count of something "so far".',
      'Values bounded by the array length (1..n): think index marking or cyclic sort.',
      'A matrix: think boundaries, transpose, or using the first row/column as flags.',
    ],
    patterns: [
      {
        name: 'Running state (Kadane style)',
        idea: 'Carry a small summary of everything before index i and update it as you go.',
        code: 'best = cur = nums[0]\nfor x in nums[1:]:\n    cur = max(x, cur + x)\n    best = max(best, cur)',
      },
      {
        name: 'Prefix sums + hash map',
        idea: 'sum(i..j) = prefix[j+1] - prefix[i]. To count subarrays summing to k, count earlier prefixes equal to prefix - k.',
        code: 'seen = {0: 1}; pre = ans = 0\nfor x in nums:\n    pre += x\n    ans += seen.get(pre - k, 0)\n    seen[pre] = seen.get(pre, 0) + 1',
      },
      {
        name: 'Prefix / suffix arrays',
        idea: 'When the answer at i needs "everything left" and "everything right", build both passes separately (product except self, trapping water).',
      },
      {
        name: 'In-place by reversal',
        idea: 'Rotations and next-permutation are compositions of reversals. Reverse parts, then reverse the whole.',
      },
      {
        name: 'Index as a hash (values in 1..n)',
        idea: 'Use the sign of nums[v - 1] or swap v into slot v - 1 to record presence without extra memory.',
      },
      {
        name: 'Matrix boundaries',
        idea: 'Keep top, bottom, left, right; walk one side, shrink that boundary, repeat. For rotation: transpose then reverse rows.',
      },
    ],
    methods: [
      ['len(a), a[-1], a[i:j]', 'Length, last element, slice (slices copy)'],
      ['a.sort() / sorted(a, key=...)', 'In place / new list; stable, O(n log n)'],
      ['a.reverse() / a[::-1]', 'In place / reversed copy'],
      ['enumerate(a), zip(a, b)', 'Index + value, parallel iteration'],
      ['itertools.accumulate(a)', 'Prefix sums'],
      ['collections.Counter(a)', 'Frequency map'],
      ['max(a), min(a), sum(a)', 'Aggregates, O(n)'],
      ['a.append(x) / a.pop()', 'O(1) at the end; insert/pop(0) is O(n)'],
      ['JS: a.slice, a.splice, a.sort((x, y) => x - y)', 'Always pass a numeric comparator in JS'],
    ],
    complexity: [
      ['Access / assign by index', 'O(1)'],
      ['Append / pop at end', 'O(1) amortised'],
      ['Insert / delete in the middle', 'O(n)'],
      ['Search unsorted / sorted', 'O(n) / O(log n)'],
      ['Sort', 'O(n log n)'],
      ['Prefix-sum build, then range sum', 'O(n), then O(1)'],
    ],
    pitfalls: [
      'Off-by-one in slices and window ends. Decide inclusive or exclusive and stay consistent.',
      'Mutating the array while iterating it by index.',
      'Initialising a max with 0 when every value can be negative. Start from nums[0] or -infinity.',
      'Integer overflow in other languages when summing or multiplying (use long).',
      'Forgetting empty and single-element inputs.',
      'Copying a matrix with [[0]*n]*m, which shares rows.',
    ],
    roadmap: [
      'Warm up with Two Sum, Best Time to Buy and Sell Stock, Move Zeroes, Merge Sorted Array.',
      'Learn running state: Maximum Subarray, Maximum Product Subarray, Circular Subarray.',
      'Prefix/suffix and hash prefix: Product Except Self, Subarray Sum Equals K.',
      'In-place tricks: Rotate Array, Next Permutation, First Missing Positive.',
      'Matrix: Spiral, Rotate Image, Set Matrix Zeroes.',
      'Finish with Trapping Rain Water and Merge Intervals.',
    ],
  },
  questions: rowsToQuestions('arrays', rows),
};

export default topic;
