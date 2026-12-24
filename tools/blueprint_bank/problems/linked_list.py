from dsl import P, nums


def cache_ops(r):
    return [r.randint(1, 3), [["get", r.randint(1, 4)] if r.random() < .5 else ["put", r.randint(1, 4), r.randint(0, 9)] for _ in range(r.randint(1, 14))]]


def with_random(r):
    n = r.randint(0, 6)
    return [[[r.randint(-3, 3), r.choice([None, *range(n)])] for _ in range(n)]]


def digits(r):
    n = r.randrange(10 ** r.randint(1, 6))
    return [int(d) for d in str(n)[::-1]]


def one_repeated(r):
    n = r.randint(1, 8)
    x = r.randint(1, n)
    a = r.sample([v for v in range(1, n + 1) if v != x], r.randint(0, n - 1))
    a += [x] * (n + 1 - len(a))
    r.shuffle(a)
    return [a]


LISTS = "The test gives a linked list as a plain list of its values."

P("reverse-linked-list", 1, "linked_list", "reverse_list(head: ListNode) -> ListNode", title="Reverse a Linked List",
  gist="you get a linked list and need to turn its direction around",
  text=f"You are given the first node of a linked list. Turn the list around, so that every node points to the one that was before it. Return the new first node. {LISTS}",
  limits=["0 to 5,000 nodes", "Try to use constant extra memory"],
  ret="The first node of the reversed list.",
  facts=[("Can the list be empty?", "Yes, then return null."), ("May I create new nodes?", "Try to use the nodes that are already there.")],
  hints=["What has to change at one single node?", "What do you lose when you change the next pointer of a node?"],
  trap=("Saves the rest of the list before it changes a pointer.", "What do you need to save before you change a pointer?"),
  follow=[("How would you do it with recursion, and what is the risk?", "Reverse the rest, then attach the node at the end. Each node costs stack space, so a long list can crash."),
          ("How would you reverse only a part of the list?", "Walk to the node before the part, reverse the part, and connect both ends again.")],
  vis=[[[1, 2, 3]], [[]], [[1, 2]]], edge=[[[7]], [[1, 1, 2]], [[5, 4, 3, 2, 1]], [[0, -1]]], rnd=lambda r: [nums(r, 0, 8, -9, 9)], big="[list(range(5000))]",
  brute="""
def reverse_list(head):
    if not head:
        return None
    values = []
    while head:
        values.append(head.val)
        head = head.next
    new = None
    for v in values:
        new = ListNode(v, new)
    return new
""",
  js="""
function reverseList(head) {
  let prev = null;
  while (head) { const next = head.next; head.next = prev; prev = head; head = next; }
  return prev;
}
""",
  wrong=[("Returns the old first node, which is now the last one.", "    return prev", "    return head"),
         ("Changes the pointer before it saves the rest.", "        nxt = cur.next\n        cur.next = prev", "        cur.next = prev\n        nxt = cur.next")])

P("merge-two-sorted-lists", 2, "linked_list two_pointers", "merge_two_lists(a: ListNode, b: ListNode) -> ListNode", title="Merge Two Sorted Linked Lists",
  gist="you get two sorted linked lists and need to join them into one sorted list",
  text=f"You are given the first nodes of two linked lists, each sorted from small to large. Join them into one sorted list and return its first node. Use the nodes that are already there. {LISTS}",
  limits=["Each list has 0 to 5,000 nodes"],
  ret="The first node of the joined list.",
  facts=[("Can a list be empty?", "Yes, one or both."), ("Can values repeat?", "Yes, keep all of them.")],
  hints=["Which node must be the first one of the result?", "How can you avoid special code for the first node?"],
  trap=("Attaches the rest of the longer list and handles empty lists.", "What do you do when one list ends before the other?"),
  follow=[("How would you merge many sorted lists?", "Use a min-heap with the front node of each list, or merge the lists in pairs."),
          ("What if the lists must not be changed?", "Create new nodes for the result, which costs linear memory.")],
  vis=[[[1, 2, 4], [1, 3]], [[], []], [[], [1]]], edge=[[[5], []], [[1, 1], [1]], [[4, 5, 6], [1, 2, 3]], [[-3, 0], [-2, 7, 9]]],
  rnd=lambda r: [sorted(nums(r, 0, 6, -5, 9)), sorted(nums(r, 0, 6, -5, 9))], big="[list(range(0, 10000, 2)), list(range(1, 10000, 2))]",
  brute="""
def merge_two_lists(a, b):
    values = []
    for node in (a, b):
        while node:
            values.append(node.val)
            node = node.next
    head = None
    for v in sorted(values, reverse=True):
        head = ListNode(v, head)
    return head
""",
  wrong=[("Drops the rest of the longer list.", "    tail.next = a or b", "    tail.next = None"),
         ("Returns the helper node.", "return dummy.next", "return dummy"),
         ("Puts one list behind the other.", "def merge_two_lists(a, b):\n    if not a:\n        return b\n    node = a\n    while node.next:\n        node = node.next\n    node.next = b\n    return a")])

P("reorder-list", 3, "linked_list two_pointers", "reorder_list(head: ListNode) -> None", title="Zip a Linked List From Both Ends",
  gist="you need to reorder a linked list so that it takes one node from the front, then one from the back, and so on",
  text=f"You are given the first node of a linked list. Change the order in place: first node, last node, second node, second last node, and so on. Change the pointers, not the values. The function returns nothing. {LISTS}",
  limits=["1 to 5,000 nodes", "Try to use constant extra memory"],
  ret="Nothing. The list itself must change.",
  facts=[("May I just copy the values?", "Please move the nodes by changing the pointers."), ("What happens to the middle node?", "With an odd count it becomes the last one.")],
  hints=["Why is it hard to take nodes from the back?", "What if the second half went in the other direction?"],
  trap=("Cuts the list in the middle so that no cycle remains.", "How do you make sure that the new list has an end?"),
  follow=[("How do you find the middle in one pass?", "Use a slow and a fast walker."),
          ("How would you undo this change?", "Split the nodes with odd and even positions into two lists, reverse the second one, and attach it.")],
  vis=[[[1, 2, 3, 4, 5]], [[1, 2, 3, 4]], [[1]]], edge=[[[1, 2]], [[1, 2, 3]], [[7, 7, 8, 8]], [[1, 2, 3, 4, 5, 6]]], rnd=lambda r: [nums(r, 1, 9, -9, 9)], big="[list(range(5000))]",
  brute="""
def reorder_list(head):
    nodes = []
    while head:
        nodes.append(head)
        head = head.next
    order = []
    while nodes:
        order.append(nodes.pop(0))
        if nodes:
            order.append(nodes.pop())
    for a, b in zip(order, order[1:]):
        a.next = b
    order[-1].next = None
""",
  js="""
function reorderList(head) {
  const nodes = [];
  for (let n = head; n; n = n.next) nodes.push(n);
  let i = 0, j = nodes.length - 1;
  while (i < j) { nodes[i++].next = nodes[j]; if (i < j) nodes[j--].next = nodes[i]; }
  nodes[i].next = null;
}
""",
  wrong=[("Does not cut the list in the middle.", "    slow.next = None\n", ""),
         ("Does not reverse the second half.", "    a, b = head, prev", "    a, b = head, None")])

P("remove-nth-node-from-end-of-list", 3, "linked_list two_pointers", "remove_nth_from_end(head: ListNode, n: int) -> ListNode", title="Remove the N-th Node From the End",
  gist="you get a linked list and need to remove the n-th node counted from the end, in one pass if possible",
  text=f"You are given the first node of a linked list and a number n. Remove the n-th node counted from the end, where 1 means the last node. Return the first node of the changed list. Try to do it in one pass. {LISTS}",
  limits=["1 to 5,000 nodes", "n is at least 1 and at most the number of nodes"],
  ret="The first node of the changed list, or null if the list is now empty.",
  facts=[("Is n always valid?", "Yes, it is never larger than the list."), ("Can I remove the first node?", "Yes, that can happen.")],
  hints=["How could two walkers help you find the place without counting first?", "What is special when the first node has to go?"],
  trap=("Handles the case where the first node is removed.", "What happens when the node to remove is the first one?"),
  follow=[("What would you do if n could be too large?", "Notice that the front walker reaches the end early, and then return the list unchanged or raise an error."),
          ("How would you remove the middle node?", "Use a slow and a fast walker and keep the node before the slow one.")],
  vis=[[[1, 2, 3, 4, 5], 2], [[1], 1], [[1, 2], 2]], edge=[[[1, 2], 1], [[1, 2, 3], 3], [[4, 4, 4], 2], [[1, 2, 3, 4], 4]],
  rnd=lambda r: (lambda a: [a, r.randint(1, len(a))])(nums(r, 1, 8, -9, 9)), big="[list(range(5000)), 2500]",
  brute="""
def remove_nth_from_end(head, n):
    nodes = []
    while head:
        nodes.append(head)
        head = head.next
    nodes.pop(len(nodes) - n)
    for a, b in zip(nodes, nodes[1:] + [None]):
        a.next = b
    return nodes[0] if nodes else None
""",
  wrong=[("Fails when the first node must go.", "def remove_nth_from_end(head, n):\n    slow = fast = head\n    for _ in range(n):\n        fast = fast.next\n    while fast.next:\n        slow, fast = slow.next, fast.next\n    slow.next = slow.next.next\n    return head"),
         ("Counts from the front.", "def remove_nth_from_end(head, n):\n    dummy = node = ListNode(0, head)\n    for _ in range(n - 1):\n        node = node.next\n    node.next = node.next.next\n    return dummy.next"),
         ("Removes the neighbour of the right node.", "    for _ in range(n):", "    for _ in range(n - 1):")])

P("copy-list-with-random-pointer", 3, "linked_list hashing", "copy_random_list(head: Node) -> Node", title="Copy a List With Random Links",
  gist="each node of a linked list also points to some random node, and you need a full copy of the list",
  text="You are given a linked list. Each node has val, next and random. random points to any node of the list or to nothing. Build a full copy with new nodes: the copy must have the same values and links, and must not point to any old node. Return the first node of the copy. The test gives each node as [value, position of its random node or null].",
  limits=["0 to 5,000 nodes", "Values can repeat"],
  ret="The first node of the copy.",
  facts=[("Can a node point to itself?", "Yes, random can point to the node itself."), ("Can values repeat?", "Yes, so a value does not identify a node."), ("Can the list be empty?", "Yes, then return null.")],
  hints=["Why is it not enough to copy node by node in one pass?", "How can you find the new node that belongs to an old one?"],
  trap=("Uses the node itself to find its copy, not the value.", "What goes wrong if two nodes have the same value?"),
  follow=[("Can you do it with constant extra memory?", "Put each copy right behind its old node, set the random links, and then separate the two lists."),
          ("How would you copy any graph?", "The same idea: a dict from old to new nodes, filled during a walk through the graph.")],
  vis=[[[["A", 2], ["B", None], ["C", 0]]], [[]], [[[1, 0]]]], edge=[[[[1, None]]], [[[5, 1], [5, 0]]], [[[1, 1], [1, 1], [1, 1]]], [[[1, 3], [2, 2], [3, None], [4, 0]]]],
  rnd=with_random, big="[[[i % 7, r.randrange(4000)] for i in range(4000)]]",
  adapter=(["nodes"], """
class Node:
    def __init__(self, val, next=None, random=None):
        self.val = val
        self.next = next
        self.random = random


def run_copy_random_list(nodes):
    old = [Node(v) for v, _ in nodes]
    for i, (_, j) in enumerate(nodes):
        old[i].next = old[i + 1] if i + 1 < len(old) else None
        old[i].random = old[j] if j is not None else None
    node, new = copy_random_list(old[0] if old else None), []
    while node and len(new) <= len(old):
        new.append(node)
        node = node.next
    if {id(n) for n in new} & {id(n) for n in old}:
        raise ValueError("the copy still uses an old node")
    where = {id(n): i for i, n in enumerate(new)}
    if any(n.random and id(n.random) not in where for n in new):
        raise ValueError("a random link of the copy leaves the copy")
    return [[n.val, where[id(n.random)] if n.random else None] for n in new]
""", """
class Node {
  constructor(val, next = null, random = null) { this.val = val; this.next = next; this.random = random; }
}
function runCopyRandomList(nodes) {
  const old = nodes.map(([v]) => new Node(v));
  nodes.forEach(([, j], i) => { old[i].next = old[i + 1] || null; old[i].random = j === null ? null : old[j]; });
  const copy = [];
  for (let n = copyRandomList(old[0] || null); n && copy.length <= old.length; n = n.next) copy.push(n);
  const olds = new Set(old), where = new Map(copy.map((n, i) => [n, i]));
  if (copy.some((n) => olds.has(n))) throw new Error("the copy still uses an old node");
  if (copy.some((n) => n.random && !where.has(n.random))) throw new Error("a random link of the copy leaves the copy");
  return copy.map((n) => [n.val, n.random ? where.get(n.random) : null]);
}
"""),
  brute="""
def copy_random_list(head):
    old = []
    while head:
        old.append(head)
        head = head.next
    new = [Node(n.val) for n in old]
    for i, n in enumerate(old):
        if i + 1 < len(new):
            new[i].next = new[i + 1]
        for j, other in enumerate(old):
            if other is n.random:
                new[i].random = new[j]
    return new[0] if new else None
""",
  js="""
function copyRandomList(head) {
  const copy = new Map([[null, null]]);
  for (let n = head; n; n = n.next) copy.set(n, new Node(n.val));
  for (let n = head; n; n = n.next) { copy.get(n).next = copy.get(n.next); copy.get(n).random = copy.get(n.random); }
  return copy.get(head);
}
""")

P("add-two-numbers", 3, "linked_list math", "add_two_numbers(a: ListNode, b: ListNode) -> ListNode", title="Add Two Numbers in Linked Lists",
  gist="two numbers are stored digit by digit in linked lists, last digit first, and you need their sum in the same form",
  text=f"You are given two linked lists. Each one stores a whole number, one digit per node, with the last digit first. Return the sum as a linked list in the same form. {LISTS}",
  limits=["Each list has 1 to 5,000 nodes", "Each node holds a digit from 0 to 9", "No useless zeros at the end, except for the number 0"],
  ret="The first node of the sum.",
  facts=[("Which digit comes first?", "The last digit of the number, the ones."), ("Can the lists have different lengths?", "Yes.")],
  hints=["How do you add two numbers on paper?", "What has to move from one digit to the next?"],
  trap=("Adds one more digit when a carry is left at the end.", "What happens with ninety-nine plus one?"),
  follow=[("What if the first digit comes first?", "Reverse both lists, or put the digits on two stacks and build the result from the back."),
          ("Why not turn the lists into integers first?", "It works in Python, but in many languages the numbers would be too large.")],
  vis=[[[2, 4, 3], [5, 6, 4]], [[9, 9], [1]], [[0], [0]]], why=["342 + 465 = 807", "99 + 1 = 100"], edge=[[[5], [5]], [[1], [9, 9, 9]], [[0], [7, 3]], [[9, 9, 9], [9, 9, 9]]],
  rnd=lambda r: [digits(r), digits(r)], big="[[9] * 4000, [1]]",
  brute="""
def add_two_numbers(a, b):
    def number(node):
        n, place = 0, 1
        while node:
            n, place, node = n + node.val * place, place * 10, node.next
        return n

    total = number(a) + number(b)
    out = tail = ListNode(total % 10)
    total //= 10
    while total:
        tail.next = ListNode(total % 10)
        tail, total = tail.next, total // 10
    return out
""")

P("linked-list-cycle", 2, "linked_list two_pointers cycle_detection", "has_cycle(head: ListNode) -> bool", title="Find a Loop in a Linked List",
  gist="you get a linked list and need to find out whether it runs in a circle",
  text="You are given the first node of a linked list. Return true if the list has a loop, which means that you can follow next for ever. Return false if the list ends. The test gives the values and a position: the last node points back to that position, and -1 means that there is no loop. Your function gets only the first node.",
  limits=["0 to 10,000 nodes", "Try to use constant extra memory"],
  ret="True or false.",
  facts=[("Can the list be empty?", "Yes, then the answer is false."), ("Can values repeat?", "Yes, so equal values do not mean a loop.")],
  hints=["How would you notice a loop if you could remember every node?", "Two runners start on a circular track at different speeds. What happens?"],
  trap=("Compares nodes and not values, and does not step past the end.", "Can two different nodes have the same value?"),
  follow=[("How would you find the node where the loop starts?", "After the two walkers meet, start one again at the head and move both one step at a time. They meet at the start of the loop."),
          ("How would you measure the length of the loop?", "Keep one walker still and count the steps of the other one until they meet again.")],
  vis=[[[3, 2, 0, 4], 1], [[1, 2], -1], [[1], 0]], edge=[[[], -1], [[1], -1], [[1, 1, 1], -1], [[1, 2], 0], [[1, 2, 3], 2]],
  rnd=lambda r: (lambda a: [a, r.randint(-1, len(a) - 1) if a else -1])(nums(r, 0, 8, 0, 3)), big="[[0] * 10000, 9990]",
  adapter=(["values", "pos"], """
def run_has_cycle(values, pos):
    nodes = [ListNode(v) for v in values]
    for a, b in zip(nodes, nodes[1:]):
        a.next = b
    if nodes and pos >= 0:
        nodes[-1].next = nodes[pos]
    return has_cycle(nodes[0] if nodes else None)
""", """
function runHasCycle(values, pos) {
  const nodes = values.map((v) => new ListNode(v));
  nodes.forEach((n, i) => { n.next = nodes[i + 1] || null; });
  if (nodes.length && pos >= 0) nodes[nodes.length - 1].next = nodes[pos];
  return hasCycle(nodes[0] || null);
}
"""),
  brute="""
def has_cycle(head):
    seen = []
    while head:
        if any(head is n for n in seen):
            return True
        seen.append(head)
        head = head.next
    return False
""",
  js="""
function hasCycle(head) {
  const seen = new Set();
  while (head) { if (seen.has(head)) return true; seen.add(head); head = head.next; }
  return false;
}
""",
  wrong=[("Compares values instead of nodes.", "        if slow is fast:", "        if slow.val == fast.val:"),
         ("Looks only for a link back to the first node.", "def has_cycle(head):\n    node, steps = head, 0\n    while node and steps < 20000:\n        node, steps = node.next, steps + 1\n        if node is head and head:\n            return True\n    return False")])

P("find-the-duplicate-number", 4, "arrays two_pointers binary_search cycle_detection", "find_duplicate(nums: list[int]) -> int", title="Find the Repeated Number Without Extra Memory",
  gist="a list holds one repeated number, and you must find it without changing the list and with almost no memory",
  text="You are given a list of n + 1 whole numbers, each between 1 and n. Exactly one value appears more than once; it may appear many times. Return that value. Do not change the list, and use only constant extra memory. Do better than quadratic time.",
  limits=["2 to 50,001 numbers", "Do not change the list", "Constant extra memory"],
  ret="The repeated value.",
  facts=[("Can the value appear more than two times?", "Yes, two or more times."), ("May I sort the list?", "No, the list must not change."), ("Can other values be missing?", "Yes.")],
  hints=["Every value is also a valid position in the list. What happens if you follow the values like links?", "Two different positions lead to the same place. What does that remind you of in a linked list?"],
  trap=("Explains why the entrance of the loop is the repeated value.", "Why is the meeting point not always the answer?"),
  follow=[("Is there another way without changing the list?", "Binary search on the value: count how many numbers are at most the middle. That costs n log n."),
          ("Why must there be a repeated value at all?", "There are n plus one numbers but only n possible values."),
          ("What if several different values were repeated?", "The loop finds only one of them. With changes allowed, mark visited positions by changing the sign.")],
  vis=[[[1, 3, 4, 2, 2]], [[3, 1, 3, 4, 2]], [[1, 1]]], edge=[[[2, 2, 2, 2]], [[1, 2, 2]], [[4, 3, 1, 4, 2]], [[2, 1, 1]], [[5, 5, 1, 2, 3, 4]]],
  rnd=one_repeated, big="args = [list(range(1, 30001)) + [17]]\nr.shuffle(args[0])",
  brute="""
def find_duplicate(nums):
    for i in range(len(nums)):
        for j in range(i):
            if nums[i] == nums[j]:
                return nums[i]
""")

P("lru-cache", 4, "design hashing linked_list", cls="LRUCache(capacity: int); get(key: int) -> int; put(key: int, value: int)", title="Least Recently Used Cache",
  gist="you need to build a small cache that throws away the entry that was not used for the longest time",
  text="Build a class LRUCache with a fixed capacity. get returns the value of a key, or -1 if it is missing. put stores or replaces a value. When the cache would hold more keys than its capacity, it removes the key that was not used for the longest time. Both get and put count as a use. Both must take constant time on average. The tests run a list of operations and collect the results of get in order.",
  limits=["The capacity is between 1 and 3,000", "Up to 50,000 operations"],
  ret="get returns the value or minus one. put returns nothing.",
  facts=[("Does put on an existing key count as a use?", "Yes, and it replaces the value."), ("Does get on a missing key change anything?", "No, it only returns minus one."), ("Can I use a ready ordered dict?", "Yes, but be ready to explain how it works inside.")],
  hints=["Which two things must be fast?", "Which structure finds a key quickly, and which one lets you move an item to the end quickly?"],
  third="Use two structures together. A dict finds the entry for a key at once. A linked list in both directions keeps the entries in order of use, so you can move one to the newest end or remove the oldest one without searching.",
  trap=("Updates the order also when an existing key is written again.", "What happens when you put a key that is already in the cache?"),
  follow=[("How would you make it safe for several threads?", "One lock around each call, or several smaller caches chosen by the hash of the key."),
          ("How would you add a lifetime for each entry?", "Store the end time and check it on get. Clean up old entries now and then."),
          ("How does it change when you want to remove the least often used entry?", "Keep a counter per key and a list of keys for each count, plus the smallest count.")],
  vis=[[2, [["put", 1, 1], ["put", 2, 2], ["get", 1], ["put", 3, 3], ["get", 2], ["get", 3]]], [1, [["put", 1, 1], ["put", 1, 5], ["get", 1]]], [2, [["get", 7]]]],
  edge=[[2, [["put", 1, 1], ["put", 2, 2], ["put", 1, 9], ["put", 3, 3], ["get", 1], ["get", 2]]], [1, [["put", 1, 1], ["put", 2, 2], ["get", 1], ["get", 2]]], [2, []],
        [3, [["put", 1, 1], ["put", 2, 2], ["put", 3, 3], ["get", 1], ["put", 4, 4], ["get", 2], ["get", 1], ["get", 3], ["get", 4]]]],
  rnd=cache_ops, big="[3000, [['put', i, i] for i in range(6000)] + [(['get', r.randint(2000, 6500)] if r.random() < .6 else ['put', r.randint(2000, 6500), i]) for i in range(14000)]]",
  brute="""
class LRUCache:
    def __init__(self, capacity):
        self.capacity, self.items = capacity, []

    def get(self, key):
        for i, (k, v) in enumerate(self.items):
            if k == key:
                self.items.append(self.items.pop(i))
                return v
        return -1

    def put(self, key, value):
        self.items = [x for x in self.items if x[0] != key] + [(key, value)]
        if len(self.items) > self.capacity:
            self.items.pop(0)
""",
  js="""
class LRUCache {
  constructor(capacity) { this.capacity = capacity; this.map = new Map(); }
  get(key) {
    if (!this.map.has(key)) return -1;
    const v = this.map.get(key);
    this.map.delete(key);
    this.map.set(key, v);
    return v;
  }
  put(key, value) {
    this.map.delete(key);
    this.map.set(key, value);
    if (this.map.size > this.capacity) this.map.delete(this.map.keys().next().value);
  }
}
""")

P("merge-k-sorted-lists", 4, "linked_list heap", "merge_k_lists(lists: list[ListNode]) -> ListNode", title="Merge Many Sorted Linked Lists",
  gist="you get many sorted linked lists and need to join them all into one sorted list",
  text=f"You are given k linked lists, each sorted from small to large. Join them into one sorted linked list and return its first node. {LISTS}",
  limits=["0 to 2,000 lists", "All lists together have at most 10,000 nodes", "Some lists can be empty"],
  ret="The first node of the joined list, or null if there are no nodes.",
  facts=[("Can some lists be empty?", "Yes, and there can also be no list at all."), ("Can values repeat?", "Yes, keep all of them."), ("Can I use a heap from the library?", "Yes.")],
  hints=["Which nodes can be the next smallest one?", "You need the smallest of the front nodes again and again. What helps you with that?"],
  trap=("Skips empty lists and does not compare nodes when two values are equal.", "What happens in your heap when two values are equal?"),
  follow=[("Can you do it without a heap?", "Merge the lists in pairs, then the results in pairs, and so on. The time is the same."),
          ("What if the lists are huge files on disk?", "The same method: keep one block of each file in memory and write the result as a stream."),
          ("Why is merging one list after another slower?", "The first lists are copied again in every step, so the time grows with k times all nodes.")],
  vis=[[[[1, 4], [1, 3], [2, 6]]], [[]], [[[]]]], edge=[[[[], [1]]], [[[5]]], [[[1, 1], [1, 1]]], [[[3], [2], [1]]], [[[-2, 0], [], [-3, 9, 10]]]],
  rnd=lambda r: [[sorted(nums(r, 0, 4, -5, 9)) for _ in range(r.randint(0, 5))]], big="[[sorted(r.randint(-10**5, 10**5) for _ in range(5)) for _ in range(2000)]]",
  brute="""
def merge_k_lists(lists):
    lists = [x for x in lists if x]
    dummy = tail = ListNode()
    while lists:
        k = 0
        for i in range(len(lists)):
            if lists[i].val < lists[k].val:
                k = i
        tail.next = lists[k]
        tail = tail.next
        lists[k] = lists[k].next
        if not lists[k]:
            lists.pop(k)
    return dummy.next
""",
  wrong=[("Compares nodes when two values are equal, which crashes.", "heap = [(node.val, i, node) for i, node in enumerate(lists) if node]", "heap = [(node.val, 0, node) for i, node in enumerate(lists) if node]"),
         ("Does not skip empty lists.", "enumerate(lists) if node]", "enumerate(lists)]"),
         ("Takes only the first node of each list.", "        if node.next:\n            heapq.heappush(heap, (node.next.val, i, node.next))\n", "")])

P("reverse-nodes-in-k-group", 5, "linked_list", "reverse_k_group(head: ListNode, k: int) -> ListNode", title="Reverse a Linked List in Groups",
  gist="you need to turn a linked list around in groups of fixed size, and leave a short rest as it is",
  text=f"You are given the first node of a linked list and a number k. Reverse the nodes in groups of k, group by group. If fewer than k nodes are left at the end, leave them as they are. Change the pointers, not the values. Return the new first node. {LISTS}",
  limits=["1 to 5,000 nodes", "k is at least 1 and at most the number of nodes", "Try to use constant extra memory"],
  ret="The first node of the changed list.",
  facts=[("What about a short group at the end?", "Leave it in its old order."), ("Can k be one?", "Yes, then nothing changes."), ("May I change the values?", "No, please move the nodes.")],
  hints=["What do you have to check before you reverse a group?", "Which nodes outside the group must be connected to it afterwards?"],
  trap=("Checks that a group is complete before it changes anything.", "How do you know whether a group has enough nodes?"),
  follow=[("What if a short last group should be reversed too?", "Drop the check and stop the reversal when the list ends."),
          ("How would you do it with recursion, and what does it cost?", "Reverse one group and attach the result for the rest. It uses stack space for every group."),
          ("What if the groups are counted from the end?", "Find the length first, skip the rest at the front, then continue as before.")],
  vis=[[[1, 2, 3, 4, 5], 2], [[1, 2, 3], 3], [[1, 2, 3, 4, 5], 3]], edge=[[[1], 1], [[1, 2, 3], 1], [[1, 2, 3, 4], 2], [[1, 2, 3, 4, 5, 6, 7], 4], [[5, 5, 6, 6], 4]],
  rnd=lambda r: (lambda a: [a, r.randint(1, len(a))])(nums(r, 1, 9, -9, 9)), big="[list(range(5000)), 7]",
  brute="""
def reverse_k_group(head, k):
    values = []
    while head:
        values.append(head.val)
        head = head.next
    for i in range(0, len(values) - k + 1, k):
        values[i:i + k] = values[i:i + k][::-1]
    for v in reversed(values):
        head = ListNode(v, head)
    return head
""")
