import { rowsToQuestions, type PracticeTopic, type Row } from '../types';

const rows: Row[] = [
  ['Two Sum II (Sorted Array)', 'E', 'Two pointers', 'Amazon,Facebook,Microsoft', 'In a sorted array find two numbers adding to target and return their 1-based positions, using O(1) space.', 'Sum too small: move left up. Too big: move right down.'],
  ['Valid Palindrome II', 'E', 'Two pointers', 'Facebook,Microsoft,Amazon', 'Decide whether a string can become a palindrome after deleting at most one character.'],
  ['Remove Element', 'E', 'In-place', 'Microsoft,Amazon,Apple', 'Remove all occurrences of a value in place and return the new length.'],
  ['Squares of a Sorted Array', 'E', 'Two pointers', 'Facebook,Amazon,Google', 'Return the squares of a sorted array (may contain negatives) in sorted order.', 'The largest square is at one of the two ends.'],
  ['Trapping Rain Water', 'H', 'Two pointers', 'Amazon,Google,Facebook,Apple', 'Compute how much rain water is trapped between bars of given heights.'],
  ['Container With Most Water', 'M', 'Two pointers,Greedy', 'Amazon,Google,Facebook', 'Pick two lines that, with the x-axis, form the container holding the most water.'],
  ['3Sum Closest', 'M', 'Sorting,Two pointers', 'Amazon,Facebook,Bloomberg', 'Return the sum of three numbers that is closest to a target.'],
  ['4Sum', 'M', 'Sorting,Two pointers', 'Amazon,Google,Facebook', 'Return all unique quadruplets that sum to a target.', 'Fix two, two-pointer the rest, skip duplicates.'],
  ['Sort Colors', 'M', 'Dutch flag', 'Microsoft,Amazon,Facebook', 'Sort 0s, 1s and 2s in a single pass in place.'],
  ['Partition Array by Pivot', 'M', 'Partition', 'Amazon,Microsoft', 'Rearrange so all values less than a pivot come first, then equal, then greater, keeping relative order inside each group.'],
  ['Linked List Cycle (Two Speed)', 'E', 'Fast & slow', 'Amazon,Microsoft,Facebook', 'Given the head of a linked list, decide whether it contains a cycle using O(1) memory.'],
  ['Find the Duplicate Number', 'M', 'Fast & slow', 'Amazon,Microsoft,Google', 'An array of n + 1 numbers in 1..n has one repeated value. Find it without modifying the array and with O(1) space.', 'Treat values as next pointers and find the cycle entrance.'],
  ['Longest Substring Without Repeating Characters', 'M', 'Sliding window', 'Amazon,Google,Facebook,Microsoft', 'Length of the longest substring with all distinct characters.'],
  ['Maximum Average Subarray I', 'E', 'Fixed window', 'Amazon,Google', 'Find the contiguous subarray of length k with the largest average.'],
  ['Minimum Size Subarray Sum', 'M', 'Variable window', 'Facebook,Amazon,Microsoft', 'Length of the shortest subarray of positive numbers with sum at least target.'],
  ['Longest Subarray of 1s After Deleting One Element', 'M', 'Variable window', 'Amazon,Google', 'In a binary array delete exactly one element and return the longest run of 1s you can obtain.'],
  ['Max Consecutive Ones III', 'M', 'Variable window', 'Facebook,Amazon,Microsoft', 'You may flip at most k zeros to ones. Return the longest run of ones.'],
  ['Fruit Into Baskets', 'M', 'Variable window,Hash map', 'Google,Amazon', 'Walk a row of trees picking one fruit from each; you have two baskets, each holding one type. Return the most fruit you can pick.', 'Longest subarray with at most two distinct values.'],
  ['Subarrays with Product Less Than K', 'M', 'Variable window', 'Amazon,Facebook,Google', 'Count the contiguous subarrays of positive integers whose product is less than k.', 'Each right end adds (r - l + 1) subarrays.'],
  ['Sliding Window Maximum', 'H', 'Monotonic deque', 'Amazon,Google,Facebook,Microsoft', 'Return the maximum of every window of size k as it slides across an array.', 'Keep a deque of indices with decreasing values.'],
  ['Minimum Window Substring', 'H', 'Variable window,Hash map', 'Facebook,Amazon,Google,LinkedIn', 'Smallest substring of s containing every character of t.'],
  ['Longest Repeating Character Replacement', 'M', 'Variable window', 'Amazon,Google,Facebook', 'Longest substring that can be made of one repeated letter with at most k replacements.'],
  ['Merge Sorted Array', 'E', 'Two pointers', 'Microsoft,Facebook,Amazon', 'Merge sorted nums2 into sorted nums1 in place, filling from the back.'],
  ['Backspace String Compare', 'E', 'Two pointers', 'Google,Facebook,Amazon', 'Two typed strings use # as backspace. Decide if the final texts are equal, in O(1) space.', 'Scan from the end, skipping backspaced characters.'],
  ['Boats to Save People', 'M', 'Sorting,Two pointers', 'Amazon,Google,Microsoft', 'Each boat carries at most two people with a combined weight limit. Return the minimum number of boats.'],
];

const topic: PracticeTopic = {
  id: 'two-pointers',
  label: 'Two Pointers & Window',
  blurb: 'Pairs, partitions and sliding windows over sequences.',
  color: '#7048e8',
  cheatsheet: {
    summary:
      'Replace an O(n^2) double loop with two indices that only move forward (or toward each other). Opposite-end pointers work on sorted data; same-direction pointers form a sliding window; fast/slow pointers find cycles and middles.',
    recognise: [
      'Sorted array plus "find a pair / triplet".',
      '"Longest / shortest / count of subarrays or substrings that ..." with a monotone condition (adding elements only makes it more or less valid).',
      'In-place rearrangement: partition, remove, dedupe.',
      'Cycle or "middle of a list".',
    ],
    patterns: [
      {
        name: 'Opposite ends',
        idea: 'Start at both ends; the sum or area tells you which pointer can be discarded safely.',
        code: 'l, r = 0, len(a) - 1\nwhile l < r:\n    s = a[l] + a[r]\n    if s == target: return [l, r]\n    if s < target: l += 1\n    else: r -= 1',
      },
      {
        name: 'Variable sliding window',
        idea: 'Grow the right edge; while the window is invalid shrink the left edge; record the best.',
        code: 'l = 0; total = 0; best = inf\nfor r, x in enumerate(a):\n    total += x\n    while total >= target:\n        best = min(best, r - l + 1)\n        total -= a[l]; l += 1',
      },
      {
        name: 'Fixed-size window',
        idea: 'Add the new element, drop the one leaving, compare.',
      },
      {
        name: 'Fast & slow',
        idea: 'Slow moves 1, fast moves 2. They meet if there is a cycle; when fast ends, slow is at the middle.',
      },
      {
        name: 'Read / write pointers',
        idea: 'One pointer reads every element, the other marks where the next kept element is written.',
      },
      {
        name: 'Monotonic deque',
        idea: 'Keep candidate indices in order of value so the window maximum is always at the front.',
      },
    ],
    methods: [
      ['sorted(a), a.sort()', 'Most pair/triplet problems start here'],
      ['collections.deque(); dq.popleft()', 'O(1) at both ends'],
      ['collections.Counter / dict', 'Window character counts'],
      ['len(window) - max(counts.values())', 'Replacement budget check'],
      ['while l < r', 'Standard opposite-end loop condition'],
      ['JS: arr.sort((a, b) => a - b)', 'Numeric sort in JavaScript'],
    ],
    complexity: [
      ['Opposite-end pointers after sort', 'O(n log n) sort + O(n)'],
      ['Sliding window (each index enters and leaves once)', 'O(n)'],
      ['k-Sum with two-pointer core', 'O(n^(k-1))'],
      ['Monotonic deque window max', 'O(n)'],
    ],
    pitfalls: [
      'Windows only work when shrinking restores validity. Negative numbers break "sum >= target" windows.',
      'Forgetting to skip duplicate values in 3Sum / 4Sum.',
      'Moving the wrong pointer. Argue why the discarded side can never be part of a better answer.',
      'Off-by-one in window length: r - l + 1.',
      'Updating the answer before the window is valid.',
    ],
    roadmap: [
      'Opposite ends: Two Sum II, Valid Palindrome II, Squares of a Sorted Array.',
      'Read/write pointers: Remove Element, Merge Sorted Array, Sort Colors.',
      'Pair and triple search: 3Sum Closest, 4Sum, Container With Most Water.',
      'Fixed then variable windows: Max Average, Min Size Subarray Sum, Max Consecutive Ones III.',
      'Windows with counts: Fruit Into Baskets, Character Replacement, Minimum Window Substring.',
      'Finish with Trapping Rain Water and Sliding Window Maximum.',
    ],
  },
  questions: rowsToQuestions('two-pointers', rows),
};

export default topic;
