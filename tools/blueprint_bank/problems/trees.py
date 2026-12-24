from dsl import P, bst_values, tree_values


def tree(r, low=0, high=9, a=-9, b=9):
    return tree_values(r, r.randint(low, high), lambda q: q.randint(a, b))


def bst(r, low=1, high=9):
    return bst_values(r.sample(range(-20, 21), r.randint(low, high)))


def near(r):
    a = tree(r, 0, 6, 0, 2)
    b = list(a)
    if b and r.random() < .5:
        b[r.randrange(len(b))] = 7
        return [a, b if b[0] is not None else a] if None not in b else [a, tree(r, 0, 6, 0, 2)]
    return [a, b if r.random() < .6 else tree(r, 0, 6, 0, 2)]


def sub(r):
    root = tree(r, 1, 9, 0, 1)
    return [root, tree(r, 1, 3, 0, 1)]


def pre_in(r):
    values = r.sample(range(-20, 21), r.randint(1, 8))

    def walk(part):
        if not part:
            return [], []
        k = r.randrange(len(part))
        (p1, i1), (p2, i2) = walk(part[:k]), walk(part[k + 1:])
        return [part[k]] + p1 + p2, i1 + [part[k]] + i2
    return list(walk(values))


LEVEL = "The test gives the tree level by level, with null for a missing child."
SEARCH_TREE = "[(2 * i + 1) * 2 ** (13 - d) for d in range(14) for i in range(2 ** d)]"

P("invert-binary-tree", 1, "trees dfs", "invert_tree(root: TreeNode) -> TreeNode",
  gist="you get a binary tree and need its mirror image",
  text=f"You are given the root of a binary tree. Swap the left and the right child of every node, so that you get the mirror image. Return the root. {LEVEL}",
  limits=["0 to 20,000 nodes", "The depth is at most 1,000"],
  ret="The root of the mirrored tree.",
  facts=[("Can the tree be empty?", "Yes, then return null."), ("Do I have to create a new tree?", "No, you may change the given one.")],
  hints=["What has to happen at one single node?", "What do you do with the two subtrees?"],
  trap=("Handles an empty tree and does not lose one side during the swap.", "What happens if you overwrite one child before you have saved it?"),
  follow=[("Can you do it without recursion?", "Yes, with a queue or stack: take a node, swap its children, and add them."),
          ("How would you check that a tree is its own mirror?", "Compare the left and right side at the same time, going outside with outside and inside with inside.")],
  vis=[[[4, 2, 7, 1, 3]], [[]], [[1, 2]]], edge=[[[5]], [[1, None, 2]], [[1, 2, 3, None, 4]], [[4, 2, 7, 1, 3, 6, 9]]],
  rnd=lambda r: [tree(r)], big="[list(range(1, 2**14))]",
  brute="""
def run_invert_tree(root):
    # Works on the level lists: turn every level around, with all gaps filled in.
    if not root:
        return []
    kids, level, out = iter(root[1:]), [root[0]], []
    full = [level]
    while any(v is not None for v in level):
        level = [next(kids, None) if v is not None else None for v in level for _ in range(2)]
        full.append(level)
    for up, row in zip([[0]] + full, full):
        gone = [v is None for v in up[::-1] for _ in range(2)] if row is not full[0] else [False]
        out += [v for v, g in zip(row[::-1], gone) if not g]
    while out[-1] is None:
        out.pop()
    return out
""",
  js="""
function invertTree(root) {
  if (!root) return null;
  [root.left, root.right] = [invertTree(root.right), invertTree(root.left)];
  return root;
}
""",
  wrong=[("Uses the left child after it was already replaced.", "    left = invert_tree(node.left)\n    right = invert_tree(node.right)\n    node.left, node.right = right, left", "    node.left = invert_tree(node.right)\n    node.right = invert_tree(node.left)"),
         ("Swaps only the children of the root.", "def invert_tree(node):\n    if node:\n        node.left, node.right = node.right, node.left\n    return node")])

P("maximum-depth-of-binary-tree", 1, "trees dfs bfs", "max_depth(root: TreeNode) -> int",
  gist="you get a binary tree and need to know how many levels it has",
  text=f"You are given the root of a binary tree. Return its depth: the number of nodes on the longest way from the root down to a leaf. {LEVEL}",
  limits=["0 to 20,000 nodes", "The depth is at most 1,000"],
  ret="One number.",
  facts=[("What is the depth of an empty tree?", "0."), ("Do I count nodes or edges?", "Nodes. A single node has depth 1.")],
  hints=["If you knew the depth of both sides, what would the depth of the whole tree be?", "What is the smallest tree, and what is its depth?"],
  trap=("Counts nodes, not edges, and handles an empty tree.", "What is the depth of a tree with just one node?"),
  follow=[("The tree is very deep and recursion crashes. What do you do?", "Go level by level with a queue, or use your own stack with the depth of each node."),
          ("How would you find the smallest depth to a leaf?", "Go level by level and stop at the first leaf. Watch out for nodes with only one child.")],
  vis=[[[3, 9, 20, None, None, 15, 7]], [[]], [[1]]], edge=[[[1, 2]], [[1, None, 2]], [[1, 2, None, 3, None, 4]], [[1, 2, 3, 4, 5, 6, 7]]],
  rnd=lambda r: [tree(r)], big="[list(range(1, 2**14))]",
  brute="""
def max_depth(root):
    depth, row = 0, [root] if root else []
    while row:
        depth += 1
        row = [kid for node in row for kid in (node.left, node.right) if kid]
    return depth
""",
  js="""
function maxDepth(root) { return root ? 1 + Math.max(maxDepth(root.left), maxDepth(root.right)) : 0; }
""",
  wrong=[("Counts edges instead of nodes.", "def max_depth(node):\n    if not node or (not node.left and not node.right):\n        return 0\n    return 1 + max(max_depth(node.left), max_depth(node.right))"),
         ("Follows only the left side.", "def max_depth(node):\n    n = 0\n    while node:\n        n, node = n + 1, node.left or node.right\n    return n")])

P("diameter-of-binary-tree", 2, "trees dfs", "diameter(root: TreeNode) -> int",
  gist="you get a binary tree and need the longest way between any two of its nodes",
  text=f"You are given the root of a binary tree. Find the longest way between any two nodes and return how many edges it has. The way does not have to go through the root. {LEVEL}",
  limits=["1 to 20,000 nodes", "The depth is at most 1,000"],
  ret="One number: how many edges.",
  facts=[("Do I count edges or nodes?", "Edges."), ("Must the way go through the root?", "No.")],
  hints=["Take one node as the highest point of the way. How long can the way be?", "What do you already compute at each node when you look for the depth?"],
  trap=("Looks at every node as the highest point, not only at the root.", "Can the longest way miss the root?"),
  follow=[("How would you return the nodes on that way?", "Remember the node with the best sum, then walk down the deeper child on both sides."),
          ("What if every edge has a length?", "Use the largest distance down instead of the height, and add the edge lengths.")],
  vis=[[[1, 2, 3, 4, 5]], [[1]], [[1, 2]]], why=["from 4 to 2 to 1 to 3"], edge=[[[1, None, 2, None, 3]], [[1, 2, None, 3, 4, 5, None, None, 6]], [[1, 2, 3]], [[1, 2, 3, 4, None, None, 5]]],
  rnd=lambda r: [tree(r, 1, 11)], big="[[1] + [v for i in range(2, 900) for v in (i, None)]]",
  brute="""
def diameter(root):
    def height(node):
        return 1 + max(height(node.left), height(node.right)) if node else 0

    if not root:
        return 0
    return max(height(root.left) + height(root.right), diameter(root.left), diameter(root.right))
""")

P("balanced-binary-tree", 2, "trees dfs", "is_balanced(root: TreeNode) -> bool",
  gist="you get a binary tree and need to say whether it is balanced at every node",
  text=f"You are given the root of a binary tree. A tree is balanced if, at every node, the depths of the left and the right side differ by at most 1. Return true if the tree is balanced. {LEVEL}",
  limits=["0 to 20,000 nodes", "The depth is at most 1,000"],
  ret="True or false.",
  facts=[("Is an empty tree balanced?", "Yes."), ("Is it enough to check the root?", "No, every node must be balanced.")],
  hints=["What do you need to know about both sides of a node?", "Can one walk give you the depth and the answer at the same time?"],
  trap=("Checks every node, not only the root.", "Can a tree look fine at the root and still not be balanced?"),
  follow=[("How do you stop early?", "Return a special value such as minus one as soon as one part is not balanced."),
          ("How would you make a search tree balanced?", "Read the values in sorted order and build a new tree from the middle.")],
  vis=[[[3, 9, 20, None, None, 15, 7]], [[1, 2, 2, 3, None, None, None, 4]], [[]]], edge=[[[1]], [[1, 2, 3, 4, None, None, 5, 6, None, None, 7]], [[1, None, 2]], [[1, None, 2, None, 3]], [[1, 2, 3, 4]]],
  rnd=lambda r: [tree(r, 0, 8)], big="[[1] + [v for i in range(2, 900) for v in (i, None)]]",
  brute="""
def is_balanced(root):
    def height(node):
        return 1 + max(height(node.left), height(node.right)) if node else 0

    if not root:
        return True
    return abs(height(root.left) - height(root.right)) <= 1 and is_balanced(root.left) and is_balanced(root.right)
""")

P("same-tree", 1, "trees dfs", "is_same_tree(p: TreeNode, q: TreeNode) -> bool",
  gist="you get two binary trees and need to say whether they are exactly equal",
  text=f"You are given the roots of two binary trees. Return true if both trees have the same shape and the same values at the same places. {LEVEL}",
  limits=["Each tree has 0 to 20,000 nodes", "The depth is at most 1,000"],
  ret="True or false.",
  facts=[("Can both trees be empty?", "Yes, then they are equal."), ("Does the shape matter?", "Yes, a left child is not the same as a right child.")],
  hints=["What must be true for the two roots?", "What must be true for the parts below them?"],
  trap=("Checks for a missing node before it reads a value.", "What happens when only one of the two nodes is missing?"),
  follow=[("How would you compare the trees without recursion?", "Put pairs of nodes on a stack or a queue and compare each pair."),
          ("How would you compare one tree with millions of others?", "Compute a hash for each tree from its values and shape, and compare the hashes first.")],
  vis=[[[1, 2, 3], [1, 2, 3]], [[1, 2], [1, None, 2]], [[], []]], edge=[[[1], []], [[], [1]], [[1, 2, 1], [1, 1, 2]], [[1], [2]], [[1, 2, None, 3], [1, 2, None, None, 3]]],
  rnd=near, big="[list(range(1, 2**13)), list(range(1, 2**13))]",
  brute="""
def is_same_tree(p, q):
    def text(node):
        return f"({node.val}{text(node.left)}{text(node.right)})" if node else "-"

    return text(p) == text(q)
""",
  wrong=[("Compares only the values, not the shape.", "def is_same_tree(p, q):\n    def walk(n):\n        return [n.val] + walk(n.left) + walk(n.right) if n else []\n    return walk(p) == walk(q)"),
         ("Says yes when only one side is missing.", "    if not p or not q or p.val != q.val:\n        return False", "    if not p or not q:\n        return True\n    if p.val != q.val:\n        return False")])

P("subtree-of-another-tree", 2, "trees dfs", "is_subtree(root: TreeNode, sub: TreeNode) -> bool",
  gist="you get a large tree and a small one, and need to know if the small one appears somewhere inside the large one",
  text=f"You are given the roots of two binary trees. Return true if the large tree has a node where everything from that node down is equal to the small tree, in shape and in values. {LEVEL}",
  limits=["The large tree has 1 to 5,000 nodes and the small one 1 to 1,000", "The depth is at most 1,000"],
  ret="True or false.",
  facts=[("Must the match go down to the leaves?", "Yes. Extra nodes below the match make it false."), ("Are equal trees a match?", "Yes.")],
  hints=["How would you check that two trees are equal?", "At which nodes of the large tree could the small tree start?"],
  trap=("Requires the match to go all the way down to the leaves.", "What if the large tree has extra nodes below the matching part?"),
  follow=[("How can you make it faster?", "Turn both trees into text with marks for missing children and search the text, or compare hashes of subtrees."),
          ("What can go wrong with the text idea?", "The value 12 contains the value 2, so you need a separator before every value.")],
  vis=[[[3, 4, 5, 1, 2], [4, 1, 2]], [[3, 4, 5, 1, 2, None, None, None, None, 0], [4, 1, 2]], [[1], [1]]], edge=[[[1, 2], [1]], [[12], [2]], [[1, 1], [1]], [[1, None, 2, 3], [2, 3]], [[1, 2, 3], [1, 2]]],
  rnd=sub, big="[[1] * (2**12 - 1), [1] * 510 + [2]]",
  brute="""
def is_subtree(root, sub):
    def text(node):
        return f"({node.val}{text(node.left)}{text(node.right)})" if node else "-"

    want, todo = text(sub), [root]
    while todo:
        node = todo.pop()
        if node:
            if text(node) == want:
                return True
            todo += [node.left, node.right]
    return False
""",
  wrong=[("Accepts extra nodes below the match.", "    if not a or not b:\n        return a is b", "    if not b:\n        return True\n    if not a:\n        return False"),
         ("Continues the comparison deeper in the tree instead of starting again.", "def is_subtree(root, sub):\n    if not root or not sub:\n        return root is sub\n    if root.val == sub.val:\n        return is_subtree(root.left, sub.left) and is_subtree(root.right, sub.right)\n    return is_subtree(root.left, sub) or is_subtree(root.right, sub)")])

P("lowest-common-ancestor-of-a-binary-search-tree", 2, "trees bst", "lowest_common_ancestor(root: TreeNode, p: TreeNode, q: TreeNode) -> TreeNode", title="Lowest Common Ancestor in a Search Tree",
  gist="you get a binary search tree and two of its nodes, and need the lowest node that is above both of them",
  text=f"You are given the root of a binary search tree with different values, and two of its nodes, p and q. Return the lowest node that has both p and q below it. A node counts as being below itself. {LEVEL} The test gives p and q as values and compares the value of the node you return.",
  limits=["2 to 20,000 nodes with different values", "The depth is at most 1,000", "Both nodes are in the tree"],
  ret="The common node.",
  facts=[("Can one of the two nodes be the answer?", "Yes, when the other one is below it."), ("Are both nodes always in the tree?", "Yes.")],
  hints=["It is a search tree. What does the value of a node tell you about where p and q are?", "At which node do the ways to p and q split?"],
  trap=("Handles the case where one node is above the other.", "What is the answer when one of the nodes is above the other one?"),
  follow=[("What if it is a normal binary tree?", "Search both sides. If p and q turn up on different sides, the current node is the answer."),
          ("You get millions of such questions on one tree. What would you prepare?", "Store for each node its ancestors at distance one, two, four and so on, so each question takes logarithmic time.")],
  vis=[[[6, 2, 8, 0, 4, 7, 9], 2, 8], [[6, 2, 8, 0, 4, 7, 9, None, None, 3, 5], 2, 4], [[2, 1], 2, 1]], edge=[[[2, 1, 3], 3, 1], [[5, 3, 8, 1, 4], 1, 4], [[1, None, 2, None, 3], 3, 2], [[6, 2, 8, 0, 4, 7, 9], 9, 7]],
  rnd=lambda r: (lambda t: [t, *r.sample([v for v in t if v is not None], 2)])(bst(r, 2, 10)), big=f"[{SEARCH_TREE}, 1, 3]",
  adapter=(["root", "p", "q"], """
def _find(node, value):
    while node and node.val != value:
        node = node.left if value < node.val else node.right
    return node


def run_lowest_common_ancestor(root, p, q):
    top = _tree_in(root)
    node = lowest_common_ancestor(top, _find(top, p), _find(top, q))
    return node.val if node else None
""", """
function _find(node, value) {
  while (node && node.val !== value) node = value < node.val ? node.left : node.right;
  return node;
}
function runLowestCommonAncestor(root, p, q) {
  const top = _treeIn(root);
  const node = lowestCommonAncestor(top, _find(top, p), _find(top, q));
  return node ? node.val : null;
}
"""),
  brute="""
def lowest_common_ancestor(root, p, q):
    def path(node, goal):
        if not node:
            return None
        if node is goal:
            return [node]
        rest = path(node.left, goal) or path(node.right, goal)
        return [node] + rest if rest else None

    last = None
    for a, b in zip(path(root, p), path(root, q)):
        if a is b:
            last = a
    return last
""",
  js="""
function lowestCommonAncestor(root, p, q) {
  while (root) {
    if (p.val < root.val && q.val < root.val) root = root.left;
    else if (p.val > root.val && q.val > root.val) root = root.right;
    else return root;
  }
  return null;
}
""",
  wrong=[("Always returns the root.", "def lowest_common_ancestor(root, p, q):\n    return root"),
         ("Returns the parent when one node is above the other.", "def lowest_common_ancestor(root, p, q):\n    node, up = root, root\n    while node:\n        if node is p or node is q:\n            return up\n        if p.val < node.val and q.val < node.val:\n            up, node = node, node.left\n        elif p.val > node.val and q.val > node.val:\n            up, node = node, node.right\n        else:\n            return node")])

P("binary-tree-level-order-traversal", 3, "trees bfs queue", "level_order(root: TreeNode) -> list[list[int]]", title="Tree Values Level by Level",
  gist="you get a binary tree and need its values level by level, from top to bottom",
  text=f"You are given the root of a binary tree. Return its values as a list of levels, from top to bottom. Each level holds its values from left to right. {LEVEL}",
  limits=["0 to 20,000 nodes", "The depth is at most 1,000"],
  ret="A list with one list per level.",
  facts=[("What about an empty tree?", "Return an empty list."), ("In which order are the values in a level?", "From left to right.")],
  hints=["In which order must you visit the nodes?", "How do you know where one level ends and the next one begins?"],
  trap=("Separates the levels correctly and handles an empty tree.", "How do you know when a level is complete?"),
  follow=[("How would you change the direction on every second level?", "Turn every second level around, or fill it from the other end."),
          ("Can you do it with recursion?", "Yes. Pass the depth down and add each value to the list of that depth.")],
  vis=[[[3, 9, 20, None, None, 15, 7]], [[]], [[1]]], edge=[[[1, 2]], [[1, None, 2, 3]], [[1, 2, 3, 4, None, None, 5]], [[0, -1, 1, None, None, -2]]],
  rnd=lambda r: [tree(r)], big="[list(range(2**13 - 1))]",
  brute="""
def level_order(root):
    out = []

    def walk(node, depth):
        if node:
            if depth == len(out):
                out.append([])
            out[depth].append(node.val)
            walk(node.left, depth + 1)
            walk(node.right, depth + 1)

    walk(root, 0)
    return out
""",
  wrong=[("Returns one flat list.", "        out.append(level)", "        out.extend(level)"),
         ("Reads each level from right to left.", "            if node.left:\n                queue.append(node.left)\n            if node.right:\n                queue.append(node.right)", "            if node.right:\n                queue.append(node.right)\n            if node.left:\n                queue.append(node.left)"),
         ("Returns one empty level for an empty tree.", "    out = []\n", "    out = []\n    if not root:\n        return [[]]\n")])

P("binary-tree-right-side-view", 3, "trees bfs", "right_side_view(root: TreeNode) -> list[int]",
  gist="you look at a binary tree from the right side and need the values you can see",
  text=f"You are given the root of a binary tree. Imagine that you stand on its right side. On each level you see only the last node. Return the values you see, from top to bottom. {LEVEL}",
  limits=["0 to 20,000 nodes", "The depth is at most 1,000"],
  ret="A list with one value per level.",
  facts=[("Can I see a node on the left side?", "Yes, if nothing on its level is to the right of it."), ("What about an empty tree?", "Return an empty list.")],
  hints=["How many nodes do you see on each level?", "Is it enough to follow the right children?"],
  trap=("Sees a node on the left side when the right side is shorter.", "What do you see when the left side is deeper than the right side?"),
  follow=[("How would you do it with a depth first walk?", "Visit the right child first, and keep the first value you meet on each new depth."),
          ("How would you return both the left and the right view?", "Keep the first and the last value of each level.")],
  vis=[[[1, 2, 3, None, 5, None, 4]], [[1, 2]], [[]]], edge=[[[1]], [[1, 2, 3, 4]], [[1, None, 3]], [[1, 2, 3, None, 5]], [[1, 2, 3, 4, None, None, None, 5]]],
  rnd=lambda r: [tree(r)], big="[list(range(2**14 - 1))]",
  brute="""
def right_side_view(root):
    out = []

    def walk(node, depth):
        if node:
            if depth == len(out):
                out.append(node.val)
            walk(node.right, depth + 1)
            walk(node.left, depth + 1)

    walk(root, 0)
    return out
""")

P("count-good-nodes-in-binary-tree", 3, "trees dfs", "good_nodes(root: TreeNode) -> int", title="Count the Good Nodes",
  gist="a tree node is good if nothing above it is larger, and you need to count the good nodes",
  text=f"You are given the root of a binary tree. A node is good if no node on the way from the root to it has a larger value. The root is always good. Return how many good nodes there are. {LEVEL}",
  limits=["1 to 20,000 nodes", "The depth is at most 1,000"],
  ret="One number.",
  facts=[("Is a node good if an equal value is above it?", "Yes, only a larger value makes it not good."), ("Is the root good?", "Yes, always.")],
  hints=["What do you need to know about the nodes above?", "Can you carry that one piece of information down the tree?"],
  trap=("Counts equal values as good.", "What about a node with the same value as the largest one above it?"),
  follow=[("What if a node is good when nothing below it is larger?", "Then information goes up: return the largest value of each subtree."),
          ("How would you do it without recursion?", "Use a stack with pairs of a node and the largest value above it.")],
  vis=[[[3, 1, 4, 3, None, 1, 5]], [[1]], [[2, 2, 2]]], edge=[[[5, 4, 3]], [[1, 2, 3, 4]], [[-5, -6, -4]], [[3, 3, None, 4, 2]]],
  rnd=lambda r: [tree(r, 1, 10, 0, 5)], big="[[r.randint(0, 1000) for _ in range(2**13 - 1)]]",
  brute="""
def good_nodes(root):
    def walk(node, above):
        if not node:
            return 0
        return int(all(x <= node.val for x in above)) + walk(node.left, above + [node.val]) + walk(node.right, above + [node.val])

    return walk(root, [])
""")

P("validate-binary-search-tree", 3, "trees bst dfs", "is_valid_bst(root: TreeNode) -> bool",
  gist="you get a binary tree and need to check that it is a correct search tree",
  text=f"You are given the root of a binary tree. It is a search tree if, for every node, all values on its left side are smaller and all values on its right side are larger. Equal values are not allowed. Return true if the tree is a search tree. {LEVEL}",
  limits=["1 to 20,000 nodes", "The depth is at most 1,000"],
  ret="True or false.",
  facts=[("Are equal values allowed?", "No, values must be strictly smaller or larger."), ("Is it enough to compare a node with its children?", "No, all values below a node count.")],
  hints=["Is it enough to compare every node with its two children?", "Which range of values is allowed for a node deep in the tree?"],
  trap=("Compares with all nodes above, not only with the parent.", "Can every parent and child look right and the tree still be wrong?"),
  follow=[("Is there another way to check it?", "Walk through the tree in order and check that each value is larger than the one before."),
          ("Two nodes were swapped by mistake. How would you find them?", "In the in-order walk, look for the places where a value is smaller than the one before.")],
  vis=[[[2, 1, 3]], [[5, 1, 7, None, None, 4, 8]], [[2, 2]]], edge=[[[1]], [[5, 4, 6, None, None, 3, 7]], [[1, None, 1]], [[10, 5, 15, 1, 12]], [[-1, None, 0]]],
  rnd=lambda r: [bst(r) if r.random() < .5 else tree(r, 1, 4)], big=f"[{SEARCH_TREE}]",
  brute="""
def is_valid_bst(root):
    def values(node):
        return [node.val] + values(node.left) + values(node.right) if node else []

    if not root:
        return True
    return (all(v < root.val for v in values(root.left)) and all(v > root.val for v in values(root.right))
            and is_valid_bst(root.left) and is_valid_bst(root.right))
""",
  wrong=[("Compares each node only with its children.", "def is_valid_bst(root):\n    if not root:\n        return True\n    if root.left and root.left.val >= root.val or root.right and root.right.val <= root.val:\n        return False\n    return is_valid_bst(root.left) and is_valid_bst(root.right)"),
         ("Allows equal values.", "low < node.val < high", "low <= node.val <= high")])

P("kth-smallest-element-in-a-bst", 3, "trees bst dfs", "kth_smallest(root: TreeNode, k: int) -> int", title="K-th Smallest Value in a Search Tree",
  gist="you get a binary search tree and need its k-th smallest value",
  text=f"You are given the root of a binary search tree with different values, and a number k. Return the k-th smallest value, where k starts at 1. {LEVEL}",
  limits=["1 to 20,000 nodes with different values", "The depth is at most 1,000", "k is at least 1 and at most the number of nodes"],
  ret="One value.",
  facts=[("Does k start at 0 or 1?", "At 1, so k equal to 1 means the smallest value."), ("Can values repeat?", "No.")],
  hints=["In which order can you visit a search tree so that the values come out sorted?", "Do you have to visit the whole tree?"],
  trap=("Stops as soon as the answer is found.", "How many nodes do you visit when k is one?"),
  follow=[("The tree changes often and you get many questions. What would you store?", "The size of each subtree. Then you can walk straight down to the answer."),
          ("How would you find the k-th largest value?", "Visit the right side first.")],
  vis=[[[5, 3, 6, 2, 4, None, None, 1], 3], [[1, None, 2], 2], [[1], 1]], edge=[[[2, 1, 3], 1], [[2, 1, 3], 3], [[3, 1, 4, None, 2], 2], [[5, 3, 8, None, 4, 7], 4]],
  rnd=lambda r: (lambda t: [t, r.randint(1, sum(v is not None for v in t))])(bst(r)), big=f"[{SEARCH_TREE}, 9000]",
  brute="""
def kth_smallest(root, k):
    values, todo = [], [root]
    while todo:
        node = todo.pop()
        if node:
            values.append(node.val)
            todo += [node.left, node.right]
    return sorted(values)[k - 1]
""",
  wrong=[("Counts from zero.", "        if k == 0:", "        if k == -1:"),
         ("Counts nodes from top to bottom instead of in sorted order.", "def kth_smallest(root, k):\n    out = []\n    def walk(n):\n        if n:\n            out.append(n.val)\n            walk(n.left)\n            walk(n.right)\n    walk(root)\n    return out[k - 1]")])

P("construct-binary-tree-from-preorder-and-inorder-traversal", 3, "trees dfs hashing", "build_tree(preorder: list[int], inorder: list[int]) -> TreeNode", title="Rebuild a Tree From Two Walks",
  gist="you get two lists of the same tree, written in two different orders, and need to rebuild the tree",
  text="A binary tree with different values was written down twice. In preorder each node comes before its left side and then its right side. In inorder each node comes between its left side and its right side. You get both lists. Rebuild the tree and return its root.",
  limits=["1 to 5,000 nodes with different values", "The depth is at most 1,000"],
  ret="The root of the tree.",
  facts=[("Can values repeat?", "No, all values are different."), ("Do the two lists always fit together?", "Yes, they come from the same tree.")],
  hints=["Which value in the lists must be the root?", "Once you know the root, what does the other list tell you?"],
  trap=("Finds the root position quickly instead of searching the list each time.", "How do you find the position of the root in the second list?"),
  follow=[("Which other pair of walks is enough?", "Postorder together with inorder. Preorder with postorder is not always enough."),
          ("Why do the values have to be different?", "With equal values you cannot know which position in inorder belongs to the root.")],
  vis=[[[3, 9, 20, 15, 7], [9, 3, 15, 20, 7]], [[1, 2], [2, 1]], [[1], [1]]], edge=[[[1, 2], [1, 2]], [[1, 2, 3], [3, 2, 1]], [[1, 2, 3], [2, 1, 3]], [[4, 2, 1, 3, 5], [1, 2, 3, 4, 5]]],
  rnd=pre_in, big="[list(range(900)), list(range(899, -1, -1))]",
  brute="""
def build_tree(preorder, inorder):
    if not preorder:
        return None
    m = inorder.index(preorder[0])
    return TreeNode(preorder[0], build_tree(preorder[1:m + 1], inorder[:m]), build_tree(preorder[m + 1:], inorder[m + 1:]))
""",
  wrong=[("Builds the right side before the left one.", "        node.left = build(l, m - 1)\n        node.right = build(m + 1, r)", "        node.right = build(m + 1, r)\n        node.left = build(l, m - 1)"),
         ("Swaps the two sides.", "        node.left = build(l, m - 1)\n        node.right = build(m + 1, r)", "        a = build(l, m - 1)\n        node.left, node.right = build(m + 1, r), a")])

P("binary-tree-maximum-path-sum", 4, "trees dfs dynamic_programming", "max_path_sum(root: TreeNode) -> int", title="Best Path Sum in a Tree",
  gist="you get a tree with positive and negative numbers and need the path with the largest sum",
  text=f"You are given the root of a binary tree. A path goes from node to connected node and never visits a node twice. It can start and end anywhere and has at least one node. Return the largest sum of values on any path. {LEVEL}",
  limits=["1 to 20,000 nodes", "The depth is at most 1,000", "Values are between -1,000 and 1,000"],
  ret="One number: the largest sum.",
  facts=[("Must the path go through the root?", "No, it can be anywhere in the tree."), ("Can the path be empty?", "No, it has at least one node."), ("Can all values be negative?", "Yes.")],
  hints=["Take one node as the highest point of the path. What is the best path through it?", "What can a node offer to its parent? Is it the same as the best path through the node?"],
  trap=("Gives only one side to the parent, and works when all values are negative.", "Why can a node not offer both of its sides to its parent?"),
  follow=[("How would you return the path itself?", "Keep the chosen child at each node and the best highest node, then walk down from it on both sides."),
          ("What if the path must run between two leaves?", "Update the best value only at nodes with two children, and never drop a negative side."),
          ("How would you handle a very deep tree?", "Visit the nodes in postorder with your own stack.")],
  vis=[[[-10, 9, 20, None, None, 15, 7]], [[-3]], [[1, 2, 3]]], why=["15 + 20 + 7"], edge=[[[2, -1]], [[-2, -1]], [[5, 4, 8, 11, None, 13, 4, 7, 2, None, None, None, 1]], [[1, -2, 3]], [[-1, -2, -3]], [[9, 6, -3, None, None, -6, 2, None, None, 2, None, -6, -6, -6]]],
  rnd=lambda r: [tree(r, 1, 10)], big="[[v for i in range(900) for v in ([r.randint(-50, 100)] if i == 0 else [r.randint(-50, 100), None])]]",
  brute="""
def max_path_sum(root):
    # Start a walk at every node and go to every neighbour.
    near = {}

    def link(node):
        near.setdefault(node, [])
        for kid in (node.left, node.right):
            if kid:
                near[node].append(kid)
                near.setdefault(kid, []).append(node)
                link(kid)

    link(root)
    best = root.val
    for start in near:
        todo = [(start, None, start.val)]
        while todo:
            node, old, total = todo.pop()
            best = max(best, total)
            todo += [(n, node, total + n.val) for n in near[node] if n is not old]
    return best
""",
  wrong=[("Starts with zero, so negative trees are wrong.", 'best = float("-inf")', "best = 0"),
         ("Offers both sides to the parent.", "return node.val + max(left, right)", "return node.val + left + right"),
         ("Keeps negative sides.", "        left = max(gain(node.left), 0)\n        right = max(gain(node.right), 0)", "        left = gain(node.left)\n        right = gain(node.right)")])

P("serialize-and-deserialize-binary-tree", 4, "trees design dfs strings", "serialize(root: TreeNode) -> str; deserialize(data: str) -> TreeNode", title="Save and Load a Binary Tree",
  gist="you need to turn a binary tree into one text and then rebuild exactly the same tree from it",
  text=f"Write two functions. serialize turns a binary tree into one string. deserialize gets that string and rebuilds the same tree, with the same shape and the same values. The format is your choice. {LEVEL} It calls deserialize(serialize(root)) and compares the trees.",
  limits=["0 to 10,000 nodes", "The depth is at most 500", "Values are whole numbers between -1,000 and 1,000 and can repeat"],
  ret="serialize returns one string. deserialize returns the root of the tree.",
  facts=[("Can I choose the format?", "Yes, any format is fine as long as you can read it back."), ("Can values repeat or be negative?", "Yes, both."), ("Can the tree be empty?", "Yes.")],
  hints=["Is a list of the values enough to know the shape of the tree?", "What could you write down for a child that is missing?"],
  trap=("Keeps the shape with marks for missing children, and separates the values.", "How does the reader know that a child is missing?"),
  follow=[("How would you make the text smaller?", "Write the shape as bits and the values as binary numbers, then compress."),
          ("What changes for a tree in which nodes have any number of children?", "Write the number of children after each value."),
          ("Can it be shorter for a search tree?", "Yes. Preorder values alone are enough, because the order fixes the shape.")],
  vis=[[[1, 2, 3, None, None, 4]], [[]], [[-1, None, -1]]], edge=[[[7]], [[1, 2, None, 3]], [[5, 5, 5, 5]], [[10, 1, 0, None, 11]], [[1, None, 2, None, 3]]],
  rnd=lambda r: [tree(r, 0, 9, -12, 12)], big="[[r.randint(-1000, 1000) for _ in range(2**13 - 1)]]",
  adapter=(["root"], """
def run_serialize(root):
    text = serialize(_tree_in(root))
    if not isinstance(text, str):
        raise TypeError("serialize must return one string")
    return _tree_out(deserialize(text))
""", """
function runSerialize(root) {
  const text = serialize(_treeIn(root));
  if (typeof text !== "string") throw new TypeError("serialize must return one string");
  return _treeOut(deserialize(text));
}
"""),
  brute="""
import json

def serialize(root):
    def pack(node):
        return [node.val, pack(node.left), pack(node.right)] if node else None

    return json.dumps(pack(root))

def deserialize(data):
    def unpack(item):
        return TreeNode(item[0], unpack(item[1]), unpack(item[2])) if item else None

    return unpack(json.loads(data))
""",
  js="""
function serialize(root) { return root ? root.val + "," + serialize(root.left) + "," + serialize(root.right) : "#"; }
function deserialize(data) {
  const parts = data.split(",");
  let i = 0;
  const read = () => {
    const t = parts[i++];
    return t === "#" ? null : new TreeNode(Number(t), read(), read());
  };
  return read();
}
""",
  wrong=[("Leaves out the marks for missing children.", 'def serialize(root):\n    def walk(n):\n        return [str(n.val)] + walk(n.left) + walk(n.right) if n else []\n    return ",".join(walk(root))\n\ndef deserialize(data):\n    values = [int(x) for x in data.split(",") if x]\n    root = TreeNode(values[0]) if values else None\n    node = root\n    for v in values[1:]:\n        node.left = TreeNode(v)\n        node = node.left\n    return root'),
         ("Uses no separator, so only values with one digit work.", 'def serialize(root):\n    return str(root.val) + serialize(root.left) + serialize(root.right) if root else "#"\n\ndef deserialize(data):\n    it = iter(data)\n    def read():\n        t = next(it)\n        return None if t == "#" else TreeNode(int(t), read(), read())\n    return read()')])
