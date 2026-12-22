import { rowsToQuestions, type PracticeTopic, type Row } from '../types';

const rows: Row[] = [
  ['Valid Parentheses', 'E', 'Stack', 'Amazon,Facebook,Microsoft,Google', 'Decide whether a string of ()[]{} brackets is balanced and properly nested.'],
  ['Min Stack', 'M', 'Design,Stack', 'Amazon,Google,Facebook,Microsoft', 'Design a stack with push, pop, top and getMin all in O(1).', 'Store (value, min so far).'],
  ['Implement Queue using Stacks', 'E', 'Design', 'Amazon,Microsoft,Bloomberg', 'Build a FIFO queue using only two stacks.'],
  ['Implement Stack using Queues', 'E', 'Design', 'Amazon,Microsoft', 'Build a LIFO stack using only queue operations.'],
  ['Daily Temperatures', 'M', 'Monotonic stack', 'Amazon,Facebook,Google', 'For each day return how many days until a warmer temperature (0 if none).', 'Keep a stack of indices with decreasing temperatures.'],
  ['Next Greater Element I', 'E', 'Monotonic stack', 'Amazon,Google,Facebook', 'For each element of nums1 (a subset of nums2) find the next greater element to its right in nums2.'],
  ['Next Greater Element II (Circular)', 'M', 'Monotonic stack', 'Amazon,Google', 'Same problem on a circular array.', 'Loop over the array twice.'],
  ['Evaluate Reverse Polish Notation', 'M', 'Stack', 'Amazon,LinkedIn,Google', 'Evaluate an arithmetic expression in postfix notation.'],
  ['Basic Calculator II', 'M', 'Stack,Parsing', 'Amazon,Facebook,Microsoft,Google', 'Evaluate an expression with + - * / and no parentheses, truncating integer division.'],
  ['Basic Calculator', 'H', 'Stack,Parsing', 'Amazon,Google,Facebook,Microsoft', 'Evaluate an expression containing digits, + , -, spaces and parentheses.'],
  ['Largest Rectangle in Histogram', 'H', 'Monotonic stack', 'Amazon,Google,Facebook,Microsoft', 'Return the area of the largest rectangle that fits inside a histogram of bar heights.', 'When a bar is popped, its width extends to both smaller neighbours.'],
  ['Maximal Rectangle', 'H', 'Histogram,Stack', 'Amazon,Google,Facebook', 'In a binary matrix find the largest rectangle containing only 1s.'],
  ['Trapping Rain Water (Stack)', 'H', 'Monotonic stack', 'Amazon,Google,Facebook', 'Compute trapped rain water using a stack of bar indices.'],
  ['Decode String', 'M', 'Stack', 'Google,Amazon,Facebook', 'Decode k[string] encodings such as 3[a2[c]] = accaccacc.'],
  ['Simplify Path', 'M', 'Stack,Parsing', 'Facebook,Amazon,Microsoft', 'Convert a Unix absolute path with ., .. and // into its canonical form.'],
  ['Remove All Adjacent Duplicates in String', 'E', 'Stack', 'Amazon,Google', 'Repeatedly delete two equal adjacent characters and return the final string.'],
  ['Remove K Digits', 'M', 'Monotonic stack,Greedy', 'Amazon,Google,Facebook', 'Remove k digits from a number string to make the smallest possible number.'],
  ['Asteroid Collision', 'M', 'Stack', 'Amazon,Facebook,Google', 'Asteroids move left (negative) or right (positive) at equal speed. Return what remains after all collisions.'],
  ['Online Stock Span', 'M', 'Monotonic stack', 'Amazon,Google,Microsoft', 'For each new price return how many consecutive days (including today) the price was at most today\'s.'],
  ['Sliding Window Maximum', 'H', 'Monotonic deque', 'Amazon,Google,Facebook', 'Return the maximum of each window of size k.'],
  ['Design Circular Queue', 'M', 'Design', 'Amazon,Microsoft', 'Design a fixed-size circular queue with enQueue, deQueue, Front, Rear, isEmpty and isFull.'],
  ['Number of Recent Calls', 'E', 'Queue', 'Amazon,Google', 'Count the requests in the last 3000 ms for each new ping.'],
  ['Rotting Oranges (Queue BFS)', 'M', 'Queue,BFS', 'Amazon,Microsoft,Google', 'Each minute rotten oranges spoil fresh neighbours. Return the minutes until none are fresh (or -1).'],
  ['Longest Valid Parentheses', 'H', 'Stack,DP', 'Amazon,Google,Facebook,Microsoft', 'Return the length of the longest well-formed parentheses substring.'],
  ['Sum of Subarray Minimums', 'M', 'Monotonic stack', 'Amazon,Google', 'Return the sum of the minimum of every contiguous subarray, modulo 1e9 + 7.', 'Count how many subarrays each element is the minimum of.'],
];

const topic: PracticeTopic = {
  id: 'stacks-queues',
  label: 'Stacks & Queues',
  blurb: 'Monotonic stacks, parsing, deques and design.',
  color: '#c2255c',
  cheatsheet: {
    summary:
      'A stack (LIFO) remembers the most recent unresolved thing: an open bracket, a pending number, a bar that is still waiting for a taller one. A queue (FIFO) processes in arrival order and drives BFS. A deque supports both ends.',
    recognise: [
      'Nested or matching structure: brackets, expressions, decoding, paths.',
      '"Next greater / smaller element", "span", "how many days until".',
      '"Undo", "most recent", "evaluate".',
      'Level-by-level processing or shortest steps in an unweighted structure: queue + BFS.',
    ],
    patterns: [
      {
        name: 'Matching stack',
        idea: 'Push openers, pop when you see the matching closer. Empty stack at the end means balanced.',
        code: 'pairs = {")": "(", "]": "[", "}": "{"}\nst = []\nfor c in s:\n    if c in pairs:\n        if not st or st.pop() != pairs[c]: return False\n    else: st.append(c)\nreturn not st',
      },
      {
        name: 'Monotonic stack (next greater)',
        idea: 'Keep indices whose values are in decreasing order. When a bigger value arrives, pop and resolve each popped index.',
        code: 'ans = [0] * n; st = []\nfor i, t in enumerate(temps):\n    while st and temps[st[-1]] < t:\n        j = st.pop(); ans[j] = i - j\n    st.append(i)',
      },
      {
        name: 'Two-stack tricks',
        idea: 'Queue from two stacks (move on demand), min stack (store the min with each entry).',
      },
      {
        name: 'Expression evaluation',
        idea: 'Track a last number and sign; for * and / combine with the stack top, for + and - push. Parentheses: push state, restart.',
      },
      {
        name: 'Monotonic deque',
        idea: 'Front is always the best candidate; drop from the back anything dominated by the new element and from the front anything outside the window.',
      },
      {
        name: 'BFS with a queue',
        idea: 'Process by levels (len(queue) at the start of each round); minutes or steps = number of rounds.',
      },
    ],
    methods: [
      ['stack = []; stack.append(x); stack.pop(); stack[-1]', 'Python list as a stack'],
      ['from collections import deque', 'O(1) append/popleft'],
      ['dq.append / dq.appendleft / dq.pop / dq.popleft', 'Both ends'],
      ['len(stack) == 0 / not stack', 'Empty check before pop or peek'],
      ['int(a / b)', 'Truncate toward zero (not //) for negatives'],
      ['JS: arr.push, arr.pop, arr.shift (O(n)!)', 'Use an index pointer instead of shift for queues'],
    ],
    complexity: [
      ['push / pop / peek', 'O(1)'],
      ['Monotonic stack pass', 'O(n) amortised'],
      ['deque ends', 'O(1)'],
      ['list.pop(0) in Python', 'O(n)'],
    ],
    pitfalls: [
      'Popping or peeking an empty stack.',
      'Using a list as a queue (pop(0) is O(n)).',
      'Storing values when you need indices in a monotonic stack.',
      'Integer division semantics for negatives in calculators.',
      'Forgetting to process what is left on the stack at the end (histogram trick: append a 0 bar).',
      'Not distinguishing strict and non-strict comparison, which changes duplicate handling.',
    ],
    roadmap: [
      'Basics: Valid Parentheses, Remove Adjacent Duplicates, Min Stack, Queue using Stacks.',
      'Monotonic stack: Daily Temperatures, Next Greater I and II, Online Stock Span.',
      'Parsing: Evaluate RPN, Simplify Path, Decode String, Basic Calculator II and I.',
      'Histogram family: Largest Rectangle, Maximal Rectangle, Trapping Rain Water.',
      'Deque: Sliding Window Maximum; Design Circular Queue.',
      'Finish with Longest Valid Parentheses and Sum of Subarray Minimums.',
    ],
  },
  questions: rowsToQuestions('stacks-queues', rows),
};

export default topic;
