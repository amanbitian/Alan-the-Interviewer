import { rowsToQuestions, type PracticeTopic, type Row } from '../types';

const rows: Row[] = [
  ['Kth Largest Element in an Array', 'M', 'Min-heap of size k', 'Amazon,Facebook,Google,Microsoft', 'Return the kth largest element of an unsorted array.', 'Keep a min-heap of the k largest seen.'],
  ['Kth Largest Element in a Stream', 'E', 'Min-heap', 'Amazon,Facebook', 'Design a class that returns the kth largest value after each new number is added.'],
  ['Top K Frequent Elements', 'M', 'Heap,Counting', 'Amazon,Facebook,Google', 'Return the k most frequent values.'],
  ['Top K Frequent Words', 'M', 'Heap,Custom order', 'Amazon,Facebook,Google', 'Return the k most frequent words, ties broken alphabetically.'],
  ['K Closest Points to Origin', 'M', 'Max-heap of size k', 'Amazon,Facebook,Google', 'Return the k points closest to (0, 0).', 'Compare squared distances; no sqrt needed.'],
  ['Find Median from Data Stream', 'H', 'Two heaps', 'Amazon,Google,Facebook,Microsoft', 'Support addNum(x) and findMedian() on a growing stream.', 'Max-heap for the lower half, min-heap for the upper half.'],
  ['Merge k Sorted Lists', 'H', 'Heap', 'Amazon,Google,Facebook,Microsoft', 'Merge k sorted linked lists into one sorted list.'],
  ['Merge k Sorted Arrays', 'M', 'Heap', 'Amazon,Microsoft,Google', 'Merge k sorted arrays into one sorted array.'],
  ['Smallest Range Covering Elements from K Lists', 'H', 'Heap,Window', 'Google,Amazon,Facebook', 'Find the smallest range that includes at least one number from each of k sorted lists.'],
  ['Kth Smallest Element in a Sorted Matrix', 'M', 'Heap', 'Google,Amazon,Facebook', 'Rows and columns are sorted. Return the kth smallest element.'],
  ['Find K Pairs with Smallest Sums', 'M', 'Heap', 'Amazon,Google,Facebook', 'Given two sorted arrays, return the k pairs (one from each) with the smallest sums.'],
  ['Last Stone Weight', 'E', 'Max-heap', 'Amazon,Google', 'Repeatedly smash the two heaviest stones; return the weight of the last stone left, or 0.'],
  ['Reorganize String', 'M', 'Max-heap,Greedy', 'Amazon,Google,Facebook', 'Rearrange a string so no two adjacent characters are equal, or return "" if impossible.'],
  ['Task Scheduler', 'M', 'Heap,Greedy', 'Facebook,Amazon,Google,Microsoft', 'Tasks need a cooldown of n slots between two of the same kind. Return the minimum time to run them all.'],
  ['Meeting Rooms II', 'M', 'Min-heap of end times', 'Facebook,Google,Amazon,Microsoft', 'Return the minimum number of rooms required for a list of meetings.'],
  ['Sort Characters by Frequency', 'M', 'Heap,Counting', 'Amazon,Google', 'Arrange a string so characters with higher frequency come first.'],
  ['Ugly Number II', 'M', 'Heap,DP', 'Amazon,Google,Microsoft', 'Return the nth number whose only prime factors are 2, 3 and 5.'],
  ['Super Ugly Number', 'M', 'Heap,DP', 'Google,Amazon', 'Same, but with an arbitrary list of allowed primes.'],
  ['Furthest Building You Can Reach', 'M', 'Heap,Greedy', 'Amazon,Google', 'Move across buildings of given heights using limited bricks and ladders. Return the furthest index reachable.'],
  ['Minimum Cost to Connect Sticks', 'M', 'Min-heap,Greedy', 'Amazon,Google', 'Joining two sticks costs the sum of their lengths. Join them all with the least total cost.'],
  ['IPO', 'H', 'Two heaps,Greedy', 'Amazon,Google,Facebook', 'With initial capital w, pick at most k projects, each needing a minimum capital, to maximise final capital.'],
  ['Sliding Window Median', 'H', 'Two heaps,Lazy deletion', 'Google,Amazon', 'Return the median of every window of size k.'],
  ['Maximum Performance of a Team', 'H', 'Heap,Sorting', 'Google,Amazon', 'Choose at most k engineers to maximise (sum of speeds) x (minimum efficiency).'],
  ['Design a Twitter Feed', 'M', 'Heap,Design', 'Amazon,Twitter,Google', 'Support postTweet, follow, unfollow and getNewsFeed returning the 10 most recent tweets from you and the people you follow.'],
  ['Heap Sort', 'M', 'Heapify', 'Amazon,Microsoft,Adobe', 'Sort an array using a binary heap: build in O(n), then extract repeatedly.'],
  ['Minimum Interval to Include Each Query', 'H', 'Min-heap,Intervals,Offline queries', 'Google,Amazon', 'For each query point, return the size (right - left + 1) of the smallest interval that contains it, or -1 if there is none.', 'Answer the queries in sorted order with a heap of intervals keyed by size.'],
];

const topic: PracticeTopic = {
  id: 'heaps',
  label: 'Heaps',
  blurb: 'Top-K, streaming medians and merging sorted streams.',
  color: '#e67700',
  cheatsheet: {
    summary:
      'A heap (priority queue) gives the smallest (or largest) item in O(1) and removes or adds items in O(log n). Reach for it when you need "the best so far" repeatedly while the data changes.',
    recognise: [
      '"Top k", "kth largest / smallest / most frequent".',
      '"Median of a stream" or "running" statistics.',
      '"Merge k sorted ...".',
      '"Always pick the smallest/largest available" (greedy with a changing set).',
      '"Schedule", "rooms", "cooldown".',
    ],
    patterns: [
      {
        name: 'Size-k heap',
        idea: 'For the k largest keep a MIN-heap of size k; the root is the kth largest. For the k smallest keep a MAX-heap of size k (negate in Python).',
        code: 'h = []\nfor x in nums:\n    heapq.heappush(h, x)\n    if len(h) > k: heapq.heappop(h)\nreturn h[0]',
      },
      {
        name: 'Two heaps for a median',
        idea: 'Max-heap holds the smaller half, min-heap the larger half. Balance sizes so they differ by at most one; the median is the top(s).',
        code: 'lo, hi = [], []   # lo is a max-heap via negatives\ndef add(x):\n    heapq.heappush(lo, -x)\n    heapq.heappush(hi, -heapq.heappop(lo))\n    if len(hi) > len(lo):\n        heapq.heappush(lo, -heapq.heappop(hi))',
      },
      {
        name: 'k-way merge',
        idea: 'Push the head of each list as (value, list index, position). Pop the smallest, push its successor.',
      },
      {
        name: 'Greedy with a heap',
        idea: 'Sort the tasks by one key, and use the heap to pick the best of those currently available by another key (IPO, Task Scheduler).',
      },
      {
        name: 'Lazy deletion',
        idea: 'When you cannot remove an arbitrary item, mark it deleted and discard it when it reaches the top.',
      },
    ],
    methods: [
      ['heapq.heappush(h, x), heapq.heappop(h), h[0]', 'Min-heap operations'],
      ['heapq.heapify(list)', 'Build a heap in O(n)'],
      ['heapq.nlargest(k, it) / nsmallest(k, it)', 'Convenience top-k'],
      ['heapq.heappushpop / heapreplace', 'Push then pop (or the reverse) in one step'],
      ['-x', 'Python has only a min-heap; negate for a max-heap'],
      ['(priority, counter, item)', 'Tie-break so items are never compared'],
      ['Java: PriorityQueue<>(Comparator); JS: no built-in', 'Write a small heap class in JavaScript'],
    ],
    complexity: [
      ['peek', 'O(1)'],
      ['push / pop', 'O(log n)'],
      ['heapify', 'O(n)'],
      ['Top-k from n items', 'O(n log k)'],
      ['k-way merge of N total items', 'O(N log k)'],
    ],
    pitfalls: [
      'Wrong heap type: top-k largest needs a MIN-heap of size k.',
      'Forgetting to negate back when reading from a Python max-heap.',
      'Comparing non-comparable payloads on ties (nodes, dicts). Add a counter.',
      'Not rebalancing the two heaps after every insert in the median problem.',
      'Searching for an arbitrary element in a heap (O(n)). Use lazy deletion.',
      'Sorting everything (O(n log n)) when a size-k heap would do.',
    ],
    roadmap: [
      'Top-k: Kth Largest, K Closest Points, Top K Frequent Elements and Words.',
      'Simulation: Last Stone Weight, Minimum Cost to Connect Sticks.',
      'Merging: Merge k Lists, Merge k Arrays, K Pairs with Smallest Sums, Kth in Sorted Matrix.',
      'Scheduling: Meeting Rooms II, Task Scheduler, Reorganize String.',
      'Two heaps: Find Median from Data Stream, Sliding Window Median, IPO.',
      'Design: Twitter Feed; implement Heap Sort.',
    ],
  },
  questions: rowsToQuestions('heaps', rows),
};

export default topic;
