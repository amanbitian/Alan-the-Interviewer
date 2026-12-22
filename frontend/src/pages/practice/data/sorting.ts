import { rowsToQuestions, type PracticeTopic, type Row } from '../types';

const rows: Row[] = [
  ['Merge Intervals', 'M', 'Intervals,Sort by start', 'Facebook,Google,Amazon,Microsoft', 'Merge all overlapping intervals and return the disjoint result.'],
  ['Insert Interval', 'M', 'Intervals', 'Google,Facebook,Amazon', 'Insert a new interval into a sorted list of disjoint intervals and merge if needed.'],
  ['Non-overlapping Intervals', 'M', 'Intervals,Greedy', 'Facebook,Amazon,Google', 'Return the minimum number of intervals to remove so the rest do not overlap.', 'Sort by end time and keep the earliest-ending.'],
  ['Meeting Rooms', 'E', 'Intervals', 'Facebook,Google,Amazon', 'Decide whether a person can attend all meetings given their start and end times.'],
  ['Meeting Rooms II', 'M', 'Intervals,Heap', 'Facebook,Google,Amazon,Microsoft', 'Return the minimum number of rooms needed for a set of meetings.', 'Sort starts and ends separately and sweep.'],
  ['Largest Number', 'M', 'Custom comparator', 'Amazon,Google,Microsoft', 'Arrange non-negative integers to form the largest possible number, returned as a string.', 'Compare a + b with b + a as strings.'],
  ['Sort Colors', 'M', 'Counting,Dutch flag', 'Microsoft,Amazon,Facebook', 'Sort an array of 0s, 1s, 2s in one pass without a library sort.'],
  ['Kth Largest Element in an Array', 'M', 'Quickselect,Heap', 'Amazon,Facebook,Google,Microsoft', 'Return the kth largest element without fully sorting.', 'Quickselect averages O(n).'],
  ['Merge k Sorted Lists', 'H', 'Merge,Heap', 'Amazon,Google,Facebook,Microsoft', 'Merge k sorted linked lists into one sorted list.'],
  ['Sort an Array (Implement Merge Sort)', 'M', 'Merge sort', 'Amazon,Microsoft,Adobe', 'Sort an integer array in O(n log n) without using a built-in sort. Implement merge sort.'],
  ['Implement Quick Sort', 'M', 'Quick sort,Partition', 'Amazon,Microsoft,Adobe', 'Sort an array with quick sort. Explain pivot choice and the worst case.'],
  ['Sort List', 'M', 'Merge sort,Linked list', 'Amazon,Microsoft,Facebook', 'Sort a linked list in O(n log n) time and O(1) extra space.'],
  ['Count Inversions', 'H', 'Merge sort', 'Amazon,Microsoft,Flipkart', 'Count pairs (i, j) with i < j and a[i] > a[j].', 'Count during the merge step.'],
  ['Top K Frequent Words', 'M', 'Sorting,Heap', 'Amazon,Facebook,Google', 'Return the k most frequent words, ordered by frequency then alphabetically.'],
  ['Sort Array by Parity', 'E', 'Partition', 'Amazon,Facebook', 'Move all even numbers before odd numbers.'],
  ['Relative Sort Array', 'E', 'Custom order', 'Amazon,Google', 'Sort arr1 so elements follow the order of arr2, with leftovers ascending at the end.'],
  ['Sort Characters by Frequency', 'M', 'Counting', 'Amazon,Google,Facebook', 'Sort a string by descending character frequency.'],
  ['Maximum Gap', 'H', 'Bucket sort', 'Amazon,Google,Microsoft', 'Return the largest difference between neighbouring values in sorted order, in O(n).', 'Pigeonhole: the gap is at least (max - min) / (n - 1).'],
  ['H-Index', 'M', 'Sorting,Counting', 'Facebook,Google,Amazon', 'Given citation counts, find the largest h such that h papers have at least h citations.'],
  ['Reorder Data in Log Files', 'M', 'Custom comparator', 'Amazon,Bloomberg', 'Sort logs so letter-logs come before digit-logs, and letter-logs are ordered by content then identifier.'],
  ['Car Fleet', 'M', 'Sort by position', 'Google,Amazon,Tesla', 'Cars at given positions and speeds head to a target and cannot pass each other. Count the fleets that arrive.'],
  ['Pancake Sorting', 'M', 'Reversal', 'Amazon,Microsoft', 'Sort an array using only prefix reversals and return the flips.'],
  ['Wiggle Sort II', 'M', 'Partition', 'Google,Amazon', 'Reorder an array so that nums[0] < nums[1] > nums[2] < nums[3] ...'],
  ['The Skyline Problem', 'H', 'Sweep line,Heap', 'Google,Amazon,Microsoft', 'Given rectangular buildings as (left, right, height), output the key points of the skyline.'],
  ['Minimum Absolute Difference', 'E', 'Sorting', 'Amazon,Google', 'Return all pairs of elements with the smallest absolute difference.'],
];

const topic: PracticeTopic = {
  id: 'sorting',
  label: 'Sorting',
  blurb: 'Custom comparators, intervals and order statistics.',
  color: '#e8590c',
  cheatsheet: {
    summary:
      'Sorting turns hard structure into easy structure. Many questions become simple after a sort: intervals, pairs, duplicates, greedy choices. Know the main algorithms, their guarantees, and how to supply a custom order.',
    recognise: [
      '"Overlapping", "merge", "schedule" or "rooms": sort intervals.',
      '"Order such that ..." or "arrange to form": a custom comparator.',
      '"kth largest" or "top k": quickselect or a heap.',
      'Values in a small range: counting sort, buckets, Dutch flag.',
    ],
    patterns: [
      {
        name: 'Sort intervals by start, then sweep',
        idea: 'After sorting by start only the last merged interval can overlap the next one.',
        code: 'intervals.sort(key=lambda x: x[0])\nout = []\nfor s, e in intervals:\n    if out and s <= out[-1][1]:\n        out[-1][1] = max(out[-1][1], e)\n    else:\n        out.append([s, e])',
      },
      {
        name: 'Sort by end for greedy scheduling',
        idea: 'Choosing the interval that ends earliest leaves the most room. Used for non-overlapping intervals and activity selection.',
      },
      {
        name: 'Custom comparator',
        idea: 'Define "a goes before b" so the order is transitive. For largest number: a + b > b + a.',
        code: 'from functools import cmp_to_key\nnums.sort(key=cmp_to_key(lambda a, b: -1 if a + b > b + a else 1))',
      },
      {
        name: 'Merge step',
        idea: 'Merging two sorted halves is the heart of merge sort, k-way merge, count inversions and sort-linked-list.',
      },
      {
        name: 'Quickselect / partition',
        idea: 'Partition around a pivot; recurse into only the side holding rank k. Average O(n).',
      },
      {
        name: 'Counting / bucket sort',
        idea: 'When keys are small integers or uniformly spread, avoid comparison sorting and reach O(n).',
      },
    ],
    methods: [
      ['a.sort(key=f, reverse=True)', 'In place, stable'],
      ['sorted(it, key=lambda x: (-x.score, x.name))', 'Multi-key; negate for descending'],
      ['functools.cmp_to_key', 'Comparator style ordering'],
      ['heapq.nlargest(k, a) / nsmallest', 'Top k without a full sort'],
      ['bisect.insort(a, x)', 'Keep a list sorted'],
      ['JS: arr.sort((a, b) => a - b)', 'Default JS sort is lexicographic!'],
    ],
    complexity: [
      ['Merge sort', 'O(n log n) always, O(n) space, stable'],
      ['Quick sort', 'O(n log n) average, O(n^2) worst, in place'],
      ['Heap sort', 'O(n log n), in place, not stable'],
      ['Counting sort', 'O(n + k)'],
      ['Quickselect', 'O(n) average'],
      ['Comparison sort lower bound', 'Omega(n log n)'],
    ],
    pitfalls: [
      'JavaScript sort() without a comparator sorts numbers as strings.',
      'Comparators that are not consistent (a < b and b < a) crash or loop.',
      'Sorting by start but merging with <= vs <: decide whether touching intervals overlap.',
      'Forgetting that sort() mutates the list in Python.',
      'Using sort when a linear approach exists and the statement demands O(n).',
      'Assuming sort stability in languages where it is not guaranteed.',
    ],
    roadmap: [
      'Intervals: Merge Intervals, Insert Interval, Meeting Rooms I and II, Non-overlapping Intervals.',
      'Custom order: Largest Number, Relative Sort, Reorder Log Files.',
      'Write the algorithms: Merge Sort, Quick Sort, Sort List.',
      'Order statistics: Kth Largest, Top K Frequent Words, H-Index.',
      'Linear sorts: Sort Colors, Maximum Gap.',
      'Finish with Count Inversions, Merge k Sorted Lists and The Skyline Problem.',
    ],
  },
  questions: rowsToQuestions('sorting', rows),
};

export default topic;
