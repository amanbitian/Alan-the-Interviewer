import { rowsToQuestions, type PracticeTopic, type Row } from '../types';

const rows: Row[] = [
  ['Reverse Linked List', 'E', 'Iterative,Recursive', 'Amazon,Microsoft,Facebook,Apple', 'Reverse a singly linked list and return the new head.', 'Keep prev, cur, next.'],
  ['Merge Two Sorted Lists', 'E', 'Dummy head', 'Amazon,Microsoft,Facebook,Google', 'Merge two sorted linked lists into one sorted list.'],
  ['Linked List Cycle', 'E', 'Fast & slow', 'Amazon,Microsoft,Facebook', 'Decide whether a list has a cycle using O(1) memory.'],
  ['Linked List Cycle II', 'M', 'Fast & slow', 'Amazon,Microsoft,Google', 'Return the node where the cycle begins, or null.', 'After they meet, restart one pointer from the head.'],
  ['Middle of the Linked List', 'E', 'Fast & slow', 'Amazon,Microsoft', 'Return the middle node (the second one if there are two).'],
  ['Remove Nth Node From End of List', 'M', 'Two pointers', 'Facebook,Amazon,Microsoft', 'Remove the nth node from the end in one pass.', 'Advance one pointer n steps ahead first.'],
  ['Palindrome Linked List', 'E', 'Reverse half', 'Amazon,Facebook,Microsoft', 'Decide whether a linked list is a palindrome in O(n) time and O(1) space.'],
  ['Intersection of Two Linked Lists', 'E', 'Two pointers', 'Amazon,Microsoft,Bloomberg', 'Find the node where two singly linked lists intersect.', 'Switch to the other head when you hit the end.'],
  ['Add Two Numbers', 'M', 'Carry,Dummy head', 'Amazon,Microsoft,Facebook,Google', 'Digits are stored in reverse order in two lists. Return their sum as a list.'],
  ['Remove Duplicates from Sorted List', 'E', 'Pointer skip', 'Amazon,Microsoft', 'Delete nodes so each value appears once in a sorted list.'],
  ['Remove Duplicates from Sorted List II', 'M', 'Dummy head', 'Amazon,Microsoft,Facebook', 'Delete every value that appears more than once, leaving only distinct values.'],
  ['Remove Linked List Elements', 'E', 'Dummy head', 'Amazon,Microsoft', 'Remove all nodes with a given value.'],
  ['Swap Nodes in Pairs', 'M', 'Pointer rewiring', 'Amazon,Microsoft,Bloomberg', 'Swap every two adjacent nodes by changing links, not values.'],
  ['Reverse Nodes in k-Group', 'H', 'Pointer rewiring', 'Amazon,Microsoft,Google,Facebook', 'Reverse the nodes in groups of k; leave a final group smaller than k as it is.'],
  ['Reverse Linked List II', 'M', 'Pointer rewiring', 'Facebook,Amazon,Microsoft', 'Reverse only the nodes from position left to right.'],
  ['Rotate List', 'M', 'Length,Cycle trick', 'Amazon,Microsoft,Google', 'Rotate the list to the right by k places.', 'Close it into a ring, then cut at n - k % n.'],
  ['Partition List', 'M', 'Two lists', 'Amazon,Microsoft,Facebook', 'Rearrange so nodes smaller than x come before the rest, keeping relative order.'],
  ['Odd Even Linked List', 'M', 'Two lists', 'Amazon,Microsoft', 'Group all nodes at odd positions followed by those at even positions, in place.'],
  ['Sort List', 'M', 'Merge sort', 'Amazon,Microsoft,Facebook', 'Sort a linked list in O(n log n) time.'],
  ['Merge k Sorted Lists', 'H', 'Heap,Divide & conquer', 'Amazon,Google,Facebook,Microsoft', 'Merge k sorted linked lists into one.'],
  ['Copy List with Random Pointer', 'M', 'Hash map,Interleave', 'Amazon,Microsoft,Facebook,Google', 'Each node has next and a random pointer. Return a deep copy of the list.', 'Interleave copies after the originals to avoid a map.'],
  ['Reorder List', 'M', 'Split,Reverse,Merge', 'Amazon,Microsoft,Facebook', 'Reorder L0 -> L1 -> ... -> Ln to L0 -> Ln -> L1 -> Ln-1 -> ... in place.'],
  ['Flatten a Multilevel Doubly Linked List', 'M', 'DFS,Stack', 'Amazon,Microsoft,Facebook', 'Nodes may have a child list. Flatten it so child lists are inserted after their parent.'],
  ['Delete Node in a Linked List', 'E', 'Trick', 'Amazon,Microsoft,Apple', 'You are given only the node to delete (not the head, not the tail). Remove it from the list.'],
  ['Design a Browser History / Doubly Linked List', 'M', 'Design', 'Amazon,Microsoft,Google', 'Support visit(url), back(steps) and forward(steps) for a browser using a doubly linked list.'],
];

const topic: PracticeTopic = {
  id: 'linked-list',
  label: 'Linked List',
  blurb: 'Pointer rewiring, cycles, merging and reversing.',
  color: '#2f9e44',
  cheatsheet: {
    summary:
      'A linked list gives O(1) insertion and deletion once you hold the node, but O(n) access. Nearly every problem is careful pointer rewiring plus three tools: a dummy head, fast/slow pointers and reversal.',
    recognise: [
      '"Reverse", "reorder", "rotate", "merge", "remove nth".',
      '"Cycle", "middle", "intersection": fast and slow pointers.',
      'In place with O(1) extra space.',
      'Head might change: use a dummy node.',
    ],
    patterns: [
      {
        name: 'Dummy head',
        idea: 'Create a node before the head so inserting or deleting the first node is not a special case.',
        code: 'dummy = ListNode(0, head)\ncur = dummy\nwhile cur.next:\n    if cur.next.val == x: cur.next = cur.next.next\n    else: cur = cur.next\nreturn dummy.next',
      },
      {
        name: 'Reverse in place',
        idea: 'Three pointers; save next before you overwrite it.',
        code: 'prev, cur = None, head\nwhile cur:\n    nxt = cur.next\n    cur.next = prev\n    prev, cur = cur, nxt\nreturn prev',
      },
      {
        name: 'Fast & slow',
        idea: 'Cycle detection, middle node, and (with a head restart) the cycle start.',
        code: 'slow = fast = head\nwhile fast and fast.next:\n    slow = slow.next\n    fast = fast.next.next',
      },
      {
        name: 'Gap pointers (nth from end)',
        idea: 'Move one pointer n steps ahead, then move both until the lead reaches the end.',
      },
      {
        name: 'Split - transform - merge',
        idea: 'Reorder List and Palindrome: find middle, reverse the second half, then interleave or compare.',
      },
      {
        name: 'Merge with a heap',
        idea: 'For k lists, keep the current head of each in a min-heap. O(N log k).',
      },
    ],
    methods: [
      ['class ListNode: val, next', 'The standard node'],
      ['dummy = ListNode(0)', 'Sentinel before the head'],
      ['heapq.heappush(h, (node.val, i, node))', 'Index i breaks ties so nodes are never compared'],
      ['while cur and cur.next', 'Safe loop guard for pairs'],
      ['id(node) / set of nodes', 'Cycle detection with memory'],
      ['JS: class ListNode { constructor(val, next) {} }', 'Same node in JavaScript'],
    ],
    complexity: [
      ['Access by index', 'O(n)'],
      ['Insert / delete after a known node', 'O(1)'],
      ['Search', 'O(n)'],
      ['Reverse / middle / cycle', 'O(n) time, O(1) space'],
      ['Merge sort on a list', 'O(n log n) time, O(log n) stack'],
    ],
    pitfalls: [
      'Losing the rest of the list by overwriting next before saving it.',
      'Null dereference: check cur and cur.next before cur.next.next.',
      'Forgetting to set the new tail\'s next to null, creating an accidental cycle.',
      'Returning head instead of dummy.next after the head was removed.',
      'Even versus odd length when finding the middle.',
      'Comparing nodes in a heap when values tie (needs a tie-break).',
    ],
    roadmap: [
      'Warm up: Reverse List, Merge Two Sorted Lists, Middle, Remove Elements, Delete Node.',
      'Fast & slow: Cycle I and II, Palindrome, Intersection, Remove Nth From End.',
      'Rewiring: Swap in Pairs, Reverse II, Rotate, Partition, Odd Even.',
      'Combining tools: Reorder List, Add Two Numbers, Sort List.',
      'Hard: Reverse in k-Group, Merge k Lists, Copy List with Random Pointer.',
    ],
  },
  questions: rowsToQuestions('linked-list', rows),
};

export default topic;
