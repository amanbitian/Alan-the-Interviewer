import { rowsToQuestions, type PracticeTopic, type Row } from '../types';

const rows: Row[] = [
  ['Jump Game', 'M', 'Reachability', 'Amazon,Microsoft,Google,Facebook', 'Each value is the maximum jump length from that index. Decide whether you can reach the last index.', 'Track the furthest index reachable so far.'],
  ['Jump Game II', 'M', 'BFS layers', 'Amazon,Google,Microsoft', 'Return the minimum number of jumps to reach the last index.'],
  ['Gas Station', 'M', 'Running total', 'Amazon,Google,Microsoft,Bloomberg', 'On a circular route, find the starting station from which you can complete the loop, or -1.', 'If total gas < total cost it is impossible; otherwise restart after each negative prefix.'],
  ['Best Time to Buy and Sell Stock II', 'M', 'Local gains', 'Amazon,Facebook,Google,Bloomberg', 'You may buy and sell many times (one share at a time). Return the maximum profit.'],
  ['Assign Cookies', 'E', 'Sorting,Two pointers', 'Amazon,Google', 'Each child needs a minimum cookie size. Maximise the number of satisfied children.'],
  ['Candy', 'H', 'Two passes', 'Amazon,Google,Microsoft,Facebook', 'Children in a row have ratings; each gets at least one candy and more than a neighbour with a lower rating. Minimise total candy.', 'Left-to-right pass, then right-to-left pass.'],
  ['Non-overlapping Intervals', 'M', 'Interval scheduling', 'Facebook,Amazon,Google', 'Remove the fewest intervals so the rest do not overlap.'],
  ['Minimum Number of Arrows to Burst Balloons', 'M', 'Interval scheduling', 'Amazon,Google,Microsoft', 'Balloons are horizontal ranges. An arrow shot at x bursts every balloon covering x. Return the fewest arrows needed.'],
  ['Meeting Rooms (Attend All)', 'E', 'Sorting', 'Facebook,Amazon,Google', 'Decide whether a person can attend every meeting.'],
  ['Partition Labels', 'M', 'Last occurrence', 'Amazon,Google,Facebook', 'Split a string into as many parts as possible so each letter appears in only one part. Return the part sizes.'],
  ['Task Scheduler', 'M', 'Counting', 'Facebook,Amazon,Google,Microsoft', 'Return the minimum number of intervals to finish all tasks given a cooldown n between identical tasks.', 'The most frequent task decides the frame.'],
  ['Queue Reconstruction by Height', 'M', 'Sorting,Insert', 'Amazon,Google,Facebook', 'Each person is (height, number of taller-or-equal people in front). Reconstruct the queue.'],
  ['Lemonade Change', 'E', 'Simulation', 'Amazon,Google', 'Customers pay with 5, 10 or 20 dollars for a 5 dollar lemonade. Can you always give correct change?'],
  ['Maximum Units on a Truck', 'E', 'Sorting', 'Amazon,Google', 'Boxes have a count and units per box. Fill a truck holding at most N boxes for the maximum units.'],
  ['Minimum Add to Make Parentheses Valid', 'M', 'Counter', 'Amazon,Facebook', 'Return the minimum number of parentheses to insert so a string becomes valid.'],
  ['Valid Parenthesis String', 'M', 'Range of balance', 'Amazon,Facebook,Google', 'A string has (, ) and * (wildcard for (, ) or empty). Decide whether it can be valid.', 'Track the low and high possible open counts.'],
  ['Remove K Digits', 'M', 'Monotonic stack', 'Amazon,Google,Facebook', 'Remove k digits to make the smallest possible number.'],
  ['Largest Number', 'M', 'Custom sort', 'Amazon,Google,Microsoft', 'Arrange numbers to form the largest value.'],
  ['Reorganize String', 'M', 'Heap', 'Amazon,Google,Facebook', 'Rearrange so no two adjacent characters are the same.'],
  ['Minimum Cost to Connect Sticks', 'M', 'Heap', 'Amazon,Google', 'Join sticks two at a time at the cost of their sum; minimise total cost.'],
  ['Maximum Subarray (Greedy View)', 'M', 'Kadane', 'Amazon,Microsoft,Apple', 'Find the contiguous subarray with the largest sum.'],
  ['Wiggle Subsequence', 'M', 'Greedy,DP', 'Google,Amazon', 'Return the length of the longest subsequence whose differences alternate in sign.'],
  ['Hand of Straights', 'M', 'Counting,Sorting', 'Amazon,Google', 'Decide whether cards can be rearranged into groups of W consecutive values.'],
  ['Fractional Knapsack', 'M', 'Sort by ratio', 'Amazon,Microsoft,Adobe', 'Items have value and weight and can be split. Maximise value in a knapsack of given capacity.'],
  ['Job Sequencing with Deadlines', 'M', 'Sort by profit', 'Amazon,Microsoft,Flipkart', 'Each job takes one unit of time, has a deadline and a profit. Choose a schedule that maximises profit.'],
  ['Merge Triplets to Form Target Triplet', 'M', 'Filtering', 'Google,Amazon', 'Merging two triplets keeps the larger value at each position. Decide whether some merges of the given triplets produce the target triplet exactly.', 'Ignore every triplet that has a value above the target.'],
];

const topic: PracticeTopic = {
  id: 'greedy',
  label: 'Greedy',
  blurb: 'Locally best choices that add up to a global optimum.',
  color: '#087f5b',
  cheatsheet: {
    summary:
      'A greedy algorithm makes the best-looking choice now and never reconsiders. It is only correct when a local choice cannot hurt the global answer, so every greedy solution needs a short justification: why can we not do better by choosing differently?',
    recognise: [
      '"Minimum number of ..." or "maximum number of ..." with simple choices.',
      'Intervals, scheduling, assignment, coins with canonical values.',
      'Sorting by one key makes the choice obvious.',
      'Brute force or DP feels too heavy but examples suggest a pattern.',
    ],
    patterns: [
      {
        name: 'Sort, then sweep',
        idea: 'Choose the sort key that makes the first element safe to take. Intervals: sort by end time to keep the most.',
        code: 'intervals.sort(key=lambda x: x[1])\nend = -inf; keep = 0\nfor s, e in intervals:\n    if s >= end:\n        keep += 1; end = e',
      },
      {
        name: 'Furthest reach',
        idea: 'Track the furthest position reachable; fail if you fall behind it.',
        code: 'far = 0\nfor i, step in enumerate(nums):\n    if i > far: return False\n    far = max(far, i + step)\nreturn True',
      },
      {
        name: 'Two passes',
        idea: 'When each item depends on both neighbours (Candy), satisfy one direction, then the other, taking the max.',
      },
      {
        name: 'Greedy + heap',
        idea: 'Always take the best of the currently available options (Task Scheduler, Reorganize String, connect sticks).',
      },
      {
        name: 'Exchange argument',
        idea: 'To prove it: take any optimal solution that differs from the greedy one, swap one choice for the greedy choice, and show it is no worse.',
      },
      {
        name: 'Monotonic stack greedy',
        idea: 'Remove a digit when the next one is smaller (Remove K Digits): earlier digits matter most.',
      },
    ],
    methods: [
      ['sorted(items, key=lambda x: (x[1], x[0]))', 'Sort by the greedy key'],
      ['heapq', 'Best available item'],
      ['collections.Counter', 'Frequency-based greedy'],
      ['itertools.accumulate', 'Prefix gain / balance'],
      ['float("inf")', 'Sentinels for last end or best so far'],
    ],
    complexity: [
      ['Sort + one pass', 'O(n log n)'],
      ['Single pass', 'O(n)'],
      ['Greedy with heap', 'O(n log n)'],
    ],
    pitfalls: [
      'Assuming greedy works without checking. Try to find a counterexample first (coin change with odd denominations).',
      'Sorting by the wrong key (start vs end for scheduling).',
      'Not handling ties consistently.',
      'Forgetting that greedy gives one valid optimum, not all of them.',
      'Mixing up "maximum number of intervals kept" with "minimum number removed".',
    ],
    roadmap: [
      'Intuition builders: Assign Cookies, Lemonade Change, Best Time to Buy and Sell Stock II.',
      'Reach and routes: Jump Game I and II, Gas Station.',
      'Intervals: Non-overlapping Intervals, Burst Balloons, Partition Labels.',
      'Two-pass and counting: Candy, Hand of Straights, Queue Reconstruction.',
      'Greedy with data structures: Task Scheduler, Reorganize String, Remove K Digits.',
      'Classics: Fractional Knapsack, Job Sequencing.',
    ],
  },
  questions: rowsToQuestions('greedy', rows),
};

export default topic;
