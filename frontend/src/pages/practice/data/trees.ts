import { rowsToQuestions, type PracticeTopic, type Row } from '../types';

const rows: Row[] = [
  ['Maximum Depth of Binary Tree', 'E', 'DFS', 'Amazon,Microsoft,Google', 'Return the number of nodes along the longest path from the root to a leaf.'],
  ['Same Tree', 'E', 'DFS', 'Amazon,Microsoft,Bloomberg', 'Decide whether two binary trees are identical in structure and values.'],
  ['Invert Binary Tree', 'E', 'DFS', 'Google,Amazon,Apple', 'Swap the left and right child at every node and return the root.'],
  ['Symmetric Tree', 'E', 'DFS,BFS', 'Amazon,Microsoft,LinkedIn', 'Decide whether a tree is a mirror of itself.'],
  ['Binary Tree Level Order Traversal', 'M', 'BFS', 'Amazon,Facebook,Microsoft,Google', 'Return node values level by level from left to right.'],
  ['Binary Tree Zigzag Level Order', 'M', 'BFS', 'Amazon,Microsoft,Facebook', 'Level order, but alternate direction on each level.'],
  ['Binary Tree Right Side View', 'M', 'BFS,DFS', 'Facebook,Amazon,Google', 'Return the values you would see standing on the right side of the tree.'],
  ['Binary Tree Inorder Traversal (Iterative)', 'M', 'Stack', 'Amazon,Microsoft,Google', 'Return the inorder traversal without recursion.', 'Go left as far as possible, pop, go right.'],
  ['Validate Binary Search Tree', 'M', 'BST,Bounds', 'Amazon,Microsoft,Facebook,Google', 'Decide whether a binary tree is a valid BST.', 'Pass (low, high) bounds down; do not just compare with children.'],
  ['Kth Smallest Element in a BST', 'M', 'BST,Inorder', 'Amazon,Facebook,Google', 'Return the kth smallest value in a BST.'],
  ['Lowest Common Ancestor of a Binary Tree', 'M', 'DFS', 'Facebook,Amazon,Microsoft,Google', 'Find the lowest node that has both p and q as descendants (a node counts as its own descendant).'],
  ['Lowest Common Ancestor of a BST', 'E', 'BST', 'Amazon,Microsoft,Facebook', 'Same on a BST; use the ordering to avoid searching both sides.'],
  ['Path Sum II', 'M', 'DFS,Backtracking', 'Amazon,Microsoft,Facebook', 'Return all root-to-leaf paths whose values add up to a target.'],
  ['Binary Tree Maximum Path Sum', 'H', 'DFS,DP on trees', 'Amazon,Facebook,Google,Microsoft', 'Find the maximum sum of any path in the tree; a path may start and end at any node.', 'Return the best downward path, update the global best with both sides.'],
  ['Diameter of Binary Tree', 'E', 'DFS', 'Facebook,Amazon,Google', 'Return the length of the longest path between any two nodes.'],
  ['Balanced Binary Tree', 'E', 'DFS', 'Amazon,Microsoft,Bloomberg', 'Decide whether the heights of the two subtrees of every node differ by at most one.'],
  ['Construct Binary Tree from Preorder and Inorder', 'M', 'Recursion,Hash map', 'Amazon,Microsoft,Facebook,Google', 'Rebuild the tree from its preorder and inorder traversals.'],
  ['Serialize and Deserialize Binary Tree', 'H', 'BFS / DFS,Design', 'Facebook,Amazon,Google,Microsoft', 'Convert a tree to a string and back without losing structure.'],
  ['Flatten Binary Tree to Linked List', 'M', 'DFS,In place', 'Amazon,Facebook,Microsoft', 'Flatten the tree in place into a right-leaning list in preorder.'],
  ['Convert Sorted Array to Balanced BST', 'E', 'Divide & conquer', 'Amazon,Microsoft,Apple', 'Build a height-balanced BST from a sorted array.'],
  ['Populating Next Right Pointers', 'M', 'BFS,Pointers', 'Amazon,Facebook,Microsoft', 'Set each node\'s next to the node on its right at the same level.'],
  ['Subtree of Another Tree', 'E', 'DFS', 'Amazon,Facebook,Google', 'Decide whether one tree appears as a complete subtree of another.'],
  ['Delete Node in a BST', 'M', 'BST', 'Amazon,Microsoft,Google', 'Delete a key from a BST, keeping it a valid BST.', 'Replace a two-child node with its inorder successor.'],
  ['Count Complete Tree Nodes', 'M', 'Binary search,Tree', 'Amazon,Google,Microsoft', 'Count the nodes of a complete binary tree in less than O(n).'],
  ['Vertical Order Traversal', 'H', 'BFS,Hash map', 'Amazon,Facebook,Google,Microsoft', 'Return nodes grouped by column from left to right, top to bottom within a column.'],
  ['Count Good Nodes in Binary Tree', 'M', 'DFS,Path max', 'Microsoft,Amazon,Facebook', 'A node is good if no node on the path from the root to it has a larger value. Count the good nodes.', 'Carry the largest value seen so far down the path.'],
  ['Implement Trie (Prefix Tree)', 'M', 'Trie,Design', 'Google,Amazon,Microsoft,Facebook', 'Build a class with insert(word), search(word) for whole words, and startsWith(prefix).', 'Each node holds a dict of children and an end-of-word flag.'],
  ['Design Add and Search Words Data Structure', 'M', 'Trie,DFS', 'Facebook,Amazon,Google', 'Support addWord(word) and search(word), where a dot in the search word matches any single letter.', 'Use a trie; on a dot, try every child.'],
];

const topic: PracticeTopic = {
  id: 'trees',
  label: 'Trees',
  blurb: 'Traversals, BST rules, paths and construction.',
  color: '#5f3dc4',
  cheatsheet: {
    summary:
      'A tree problem is usually a recursion: answer for a node = combine(answer for left, answer for right). Level questions use BFS. BST questions use the ordering property (inorder is sorted).',
    recognise: [
      '"Depth", "height", "path", "ancestor", "subtree": recursion (DFS).',
      '"Level", "right side view", "zigzag": BFS with a queue.',
      '"BST": use ordering; inorder gives sorted values.',
      '"Construct from traversals": root from preorder, split by inorder.',
    ],
    patterns: [
      {
        name: 'Recursive DFS',
        idea: 'Base case on None; combine results from children. Decide what to return up and what to track globally.',
        code: 'def depth(n):\n    if not n: return 0\n    return 1 + max(depth(n.left), depth(n.right))',
      },
      {
        name: 'BFS by levels',
        idea: 'Take len(queue) nodes per round so each round is one level.',
        code: 'q = deque([root]); out = []\nwhile q:\n    level = []\n    for _ in range(len(q)):\n        n = q.popleft(); level.append(n.val)\n        if n.left: q.append(n.left)\n        if n.right: q.append(n.right)\n    out.append(level)',
      },
      {
        name: 'Return one thing, update another',
        idea: 'For diameter and max path sum, the value returned to the parent is a one-sided path; the best two-sided path updates a global.',
      },
      {
        name: 'BST bounds',
        idea: 'Each node must lie in (low, high); left child narrows high, right child raises low.',
      },
      {
        name: 'Iterative inorder',
        idea: 'Stack: push left spine, pop and visit, move to right child.',
      },
      {
        name: 'Construct from traversals',
        idea: 'Preorder[0] is the root. Its index in inorder tells the size of the left subtree. Use a hash map for O(1) lookup.',
      },
    ],
    methods: [
      ['class TreeNode: val, left, right', 'Standard node'],
      ['collections.deque', 'BFS queue'],
      ['sys.setrecursionlimit(10**6)', 'Deep (skewed) trees in Python'],
      ['float("-inf"), float("inf")', 'BST bounds and max-path initial value'],
      ['Inorder = left, node, right', 'Sorted order for a BST'],
      ['Preorder = node, left, right; Postorder = left, right, node', 'Traversal orders'],
    ],
    complexity: [
      ['Traversal (any order)', 'O(n) time'],
      ['Space for DFS', 'O(h): log n balanced, n skewed'],
      ['BST search / insert / delete', 'O(h)'],
      ['BFS space', 'O(widest level)'],
    ],
    pitfalls: [
      'Validating a BST by comparing only with children. Use bounds.',
      'Forgetting the empty tree (root is None).',
      'Mixing up height (edges) and depth (nodes) conventions.',
      'Path sums with negative values: do not prune early.',
      'Recursion depth on skewed trees. Mention an iterative version.',
      'Mutating shared path lists in DFS without copying when saving results.',
    ],
    roadmap: [
      'Recursion basics: Max Depth, Same Tree, Invert, Symmetric, Balanced, Diameter.',
      'BFS: Level Order, Zigzag, Right Side View, Next Right Pointers.',
      'BST: Validate, Kth Smallest, LCA of BST, Delete Node, Sorted Array to BST.',
      'Paths and ancestors: Path Sum II, LCA of a Binary Tree, Max Path Sum.',
      'Construction: Preorder + Inorder, Flatten, Serialize and Deserialize.',
      'Finish with Vertical Order Traversal and Count Complete Tree Nodes.',
    ],
  },
  questions: rowsToQuestions('trees', rows),
};

export default topic;
