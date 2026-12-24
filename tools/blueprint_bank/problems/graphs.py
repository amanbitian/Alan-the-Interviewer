from dsl import P, grid, word


def pairs(r, n, count, order=None):
    """Different pairs [a, b] with a != b. With `order`, b always comes earlier in it, so there is no cycle."""
    out = []
    for _ in range(count):
        a, b = r.sample(range(n), 2)
        if order and order.index(a) < order.index(b):
            a, b = b, a
        if [a, b] not in out and (order or [b, a] not in out):
            out.append([a, b])
    return out


def courses(r):
    n = r.randint(2, 7)
    order = r.sample(range(n), n) if r.random() < .6 else None
    out = []
    for _ in range(r.randint(0, 9)):
        a, b = r.sample(range(n), 2)
        if order and order.index(a) < order.index(b):
            a, b = b, a
        if [a, b] not in out:
            out.append([a, b])
    return [n, out]


def neighbours(r):
    """A connected graph as a list of neighbour lists; node 1 comes first."""
    n = r.randint(1, 7)
    near = [set() for _ in range(n)]
    for i in range(1, n):
        j = r.randrange(i)
        near[i].add(j)
        near[j].add(i)
    for a, b in pairs(r, n, r.randint(0, 4)) if n > 1 else []:
        near[a].add(b)
        near[b].add(a)
    return [[[x + 1 for x in sorted(s)] for s in near]]


def one_extra_edge(r):
    n = r.randint(3, 8)
    names = r.sample(range(1, n + 1), n)
    edges = [[names[i], names[r.randrange(i)]] for i in range(1, n)]
    while True:
        a, b = r.sample(names, 2)
        if [a, b] not in edges and [b, a] not in edges:
            break
    edges.append([a, b])
    r.shuffle(edges)
    return [edges]


def tree_or_not(r):
    n = r.randint(1, 7)
    edges = [[i, r.randrange(i)] for i in range(1, n)]
    if n > 3 and r.random() < .6:
        extra = [p for p in pairs(r, n, 5) if p not in edges and p[::-1] not in edges]
        if r.random() < .6 and extra:
            edges[r.randrange(len(edges))] = extra[0]
        elif r.random() < .5:
            edges.pop()
        else:
            edges += extra[:1]
    r.shuffle(edges)
    return [n, edges]


def ladder(r):
    words = list({word(r, 3, 3, "abc") for _ in range(r.randint(1, 14))})
    words.sort()
    begin = word(r, 3, 3, "abc")
    end = r.choice([w for w in words if w != begin] or ["ccd"])
    return [begin, end if r.random() < .9 else "aab" if begin != "aab" else "bbb", words]


INF = 2147483647
FOUR = "Cells touch when they share a side. Diagonal cells do not touch."

P("number-of-islands", 3, "graphs dfs bfs matrix", "num_islands(grid: list[list[str]]) -> int", title="Number of Islands",
  gist="you get a map of land and water and need to count the separate islands",
  text=f'You are given a map as a grid of text cells. "1" is land and "0" is water. An island is a group of land cells that touch each other. {FOUR} Water surrounds the whole map. Return the number of islands.',
  limits=["1 to 300 rows and 1 to 300 columns", 'Each cell is the text "1" or "0"'],
  ret="The number of islands.",
  facts=[("Do diagonal cells touch?", "No, only up, down, left and right."), ("May I change the grid?", "Yes, but say that you do it."), ("Are the cells numbers or text?", 'They are text, "1" and "0".')],
  hints=["When you stand on a land cell, how do you find everything that belongs to it?", "How do you avoid counting the same island twice?"],
  trap=("Marks each land cell when it is first seen, so that no cell is visited again and again.", "How do you make sure that no cell is counted twice?"),
  follow=[("The map is so big that recursion is too deep. What do you do?", "Use your own stack or a queue, so the depth no longer matters."),
          ("Land cells now appear one by one, and you need the count after each one. How?", "Use union-find: each new cell adds one island and each join with a neighbour removes one.")],
  vis=[[[["1", "1", "0"], ["0", "1", "0"], ["0", "0", "1"]]], [[["0", "0"]]], [[["1", "0", "1", "0", "1"]]]],
  edge=[[[["1"]]], [[["0"]]], [[["1", "0"], ["0", "1"]]], [[["1", "1", "1"], ["1", "0", "1"], ["1", "1", "1"]]], [[["1", "0", "1"], ["1", "0", "1"], ["1", "1", "1"]]]],
  rnd=lambda r: [grid(r, r.randint(1, 5), r.randint(1, 5), "01")], big="[[['1' if r.random() < 0.6 else '0' for _ in range(200)] for _ in range(200)]]",
  brute="""
def num_islands(grid):
    # Give each land cell its own number, then let touching cells take the smaller one until nothing changes.
    name = {(r, c): (r, c) for r, row in enumerate(grid) for c, v in enumerate(row) if v == "1"}
    changed = True
    while changed:
        changed = False
        for r, c in name:
            for near in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
                if near in name and name[near] < name[r, c]:
                    name[r, c] = name[near]
                    changed = True
    return len(set(name.values()))
""",
  js="""
function numIslands(grid) {
  let count = 0;
  for (let r = 0; r < grid.length; r++) for (let c = 0; c < grid[0].length; c++) {
    if (grid[r][c] !== "1") continue;
    count++;
    const todo = [[r, c]];
    grid[r][c] = "0";
    while (todo.length) {
      const [y, x] = todo.pop();
      for (const [ny, nx] of [[y + 1, x], [y - 1, x], [y, x + 1], [y, x - 1]])
        if (grid[ny] && grid[ny][nx] === "1") { grid[ny][nx] = "0"; todo.push([ny, nx]); }
    }
  }
  return count;
}
""",
  wrong=[("Never walks up, so an island that bends upwards is counted twice.", "        sink(r - 1, c)\n", ""),
         ("Also joins cells that touch only at a corner.", "        sink(r - 1, c)\n", "        sink(r - 1, c)\n        sink(r + 1, c + 1)\n        sink(r + 1, c - 1)\n"),
         ("Counts land cells and not islands.", "def num_islands(grid):\n    return sum(row.count(\"1\") for row in grid)")])

P("clone-graph", 3, "graphs dfs bfs hashing", 'clone_graph(node: Node) -> Node', title="Copy a Graph",
  gist="you get one node of a connected graph and need to make a full copy of the graph",
  text="You are given one node of a connected graph. Each node has a value and a list of its neighbours. Links go both ways. Make a full copy with new nodes and return the copy of the given node. The copy must not contain any old node. If the graph is empty, the node is null, and you return null. The test gives the graph as a list: entry number i holds the values of the neighbours of node i, counting from 1. The given node is node 1.",
  limits=["0 to 2,000 nodes", "All values are different", "No node is linked to itself"],
  ret="The copy of the given node.",
  facts=[("Are all values different?", "Yes, each value appears once."), ("Can the graph be empty?", "Yes, then return null."), ("Can the graph have circles?", "Yes, and your code must still end.")],
  hints=["What happens if you simply copy every neighbour again and again?", "How can you tell that a node was already copied, and get its copy?"],
  trap=("Stores the copy before it visits the neighbours, so a circle does not lead to an endless loop.", "What happens in your code when two nodes point at each other?"),
  follow=[("How would you do it without recursion?", "Use a queue. Copy a node when you first see it, and add links while you take nodes out."),
          ("What if the graph is not connected?", "One start node is not enough. You need the list of all nodes and start from each one that has no copy yet.")],
  vis=[[[[2, 4], [1, 3], [2, 4], [1, 3]]], [[[]]], [[[2], [1]]]], edge=[[[]], [[[2, 3], [1, 3], [1, 2]]], [[[2], [1, 3], [2]]], [[[2, 3, 4], [1], [1], [1]]]],
  rnd=neighbours, big="[[sorted({(i - 1) % 1500 + 1, (i + 1) % 1500 + 1, (i + 750) % 1500 + 1}) for i in range(1500)]]",
  adapter=(["adj"], """
class Node:
    def __init__(self, val, neighbors=None):
        self.val = val
        self.neighbors = neighbors or []


def run_clone_graph(adj):
    old = [Node(i + 1) for i in range(len(adj))]
    for node, near in zip(old, adj):
        node.neighbors = [old[v - 1] for v in near]
    copy = clone_graph(old[0] if old else None)
    if copy is None:
        return []
    found, queue = {copy.val: copy}, [copy]
    for node in queue:
        for n in node.neighbors:
            if n.val not in found:
                found[n.val] = n
                queue.append(n)
            elif found[n.val] is not n:
                raise ValueError(f"the copy has two nodes with the value {n.val}")
    if {id(n) for n in queue} & {id(n) for n in old}:
        raise ValueError("the copy still uses an old node")
    return [[n.val for n in found[v].neighbors] for v in sorted(found)]
""", """
class Node {
  constructor(val, neighbors = []) { this.val = val; this.neighbors = neighbors; }
}
function runCloneGraph(adj) {
  const old = adj.map((_, i) => new Node(i + 1));
  adj.forEach((near, i) => { old[i].neighbors = near.map((v) => old[v - 1]); });
  const copy = cloneGraph(old[0] || null);
  if (!copy) return [];
  const found = new Map([[copy.val, copy]]), queue = [copy], olds = new Set(old);
  for (const node of queue) for (const n of node.neighbors) {
    if (!found.has(n.val)) { found.set(n.val, n); queue.push(n); }
    else if (found.get(n.val) !== n) throw new Error(`the copy has two nodes with the value ${n.val}`);
  }
  if (queue.some((n) => olds.has(n))) throw new Error("the copy still uses an old node");
  return [...found.keys()].sort((a, b) => a - b).map((v) => found.get(v).neighbors.map((n) => n.val));
}
"""),
  ref="""
def clone_graph(node):
    copies = {}

    def clone(old):
        if old in copies:
            return copies[old]
        new = Node(old.val)
        copies[old] = new
        for n in old.neighbors:
            new.neighbors.append(clone(n))
        return new

    return clone(node) if node else None
""",
  brute="""
def clone_graph(node):
    if not node:
        return None
    # First collect all nodes, then make all copies, then all links.
    nodes = [node]
    for n in nodes:
        for m in n.neighbors:
            if not any(m is x for x in nodes):
                nodes.append(m)
    copies = [Node(n.val) for n in nodes]
    for n, c in zip(nodes, copies):
        c.neighbors = [next(c2 for x, c2 in zip(nodes, copies) if x is m) for m in n.neighbors]
    return copies[0]
""",
  js="""
function cloneGraph(node) {
  if (!node) return null;
  const copies = new Map([[node, new Node(node.val)]]), queue = [node];
  for (const old of queue) for (const n of old.neighbors) {
    if (!copies.has(n)) { copies.set(n, new Node(n.val)); queue.push(n); }
    copies.get(old).neighbors.push(copies.get(n));
  }
  return copies.get(node);
}
""",
  wrong=[("Returns the old graph.", "    return clone(node) if node else None", "    return node"),
         ("Copies only the first node. Its links still lead to old nodes.", "            new.neighbors.append(clone(n))", "            new.neighbors.append(n)"),
         ("Stores the copy too late, so a circle never ends.", "        copies[old] = new\n        for n in old.neighbors:\n            new.neighbors.append(clone(n))\n", "        for n in old.neighbors:\n            new.neighbors.append(clone(n))\n        copies[old] = new\n")])

P("max-area-of-island", 3, "graphs dfs bfs matrix", "max_area_of_island(grid: list[list[int]]) -> int", title="Largest Island",
  gist="you get a map of land and water and need the size of the largest island",
  text=f"You are given a map as a grid. 1 is land and 0 is water. An island is a group of land cells that touch each other. {FOUR} Return the number of cells of the largest island, or 0 if there is no land.",
  limits=["1 to 200 rows and 1 to 200 columns", "Each cell is 0 or 1"],
  ret="The size of the largest island, or 0.",
  facts=[("Do diagonal cells touch?", "No, only up, down, left and right."), ("What if there is no land?", "Return 0."), ("May I change the grid?", "Yes, but say that you do it.")],
  hints=["How would you count the cells of one island?", "What can the walk over an island give back to you?"],
  trap=("Marks a cell before it visits the neighbours.", "When exactly do you mark a cell as seen?"),
  follow=[("What if you may turn one water cell into land?", "Give each island a number and store its size. Then for each water cell add the sizes of the different islands around it."),
          ("How would you avoid deep recursion?", "Use your own stack or a queue.")],
  vis=[[[[1, 1, 0], [0, 1, 0], [1, 0, 0]]], [[[0, 0]]], [[[1, 0, 1, 1]]]], edge=[[[[1]]], [[[0]]], [[[1, 0], [0, 1]]], [[[1, 1, 1], [1, 0, 1], [1, 1, 1]]]],
  rnd=lambda r: [grid(r, r.randint(1, 5), r.randint(1, 5), [0, 1])], big="[[[int(r.random() < 0.62) for _ in range(180)] for _ in range(180)]]",
  brute="""
def max_area_of_island(grid):
    land = {(r, c) for r, row in enumerate(grid) for c, v in enumerate(row) if v}
    best = 0
    for start in land:
        group = {start}
        while True:
            more = {n for r, c in group for n in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)) if n in land} - group
            if not more:
                break
            group |= more
        best = max(best, len(group))
    return best
""",
  wrong=[("Never walks up.", " + area(r - 1, c)", ""), ("Counts all land and not the largest island.", "    return max(area", "    return sum(area")])

P("pacific-atlantic-water-flow", 4, "graphs dfs bfs matrix", "pacific_atlantic(heights: list[list[int]]) -> list[list[int]]", mode="unordered", title="Rain That Reaches Two Oceans",
  gist="you get the heights of an island and need all places from which rain can flow to both oceans",
  text="You are given the heights of an island as a grid. The west ocean touches the top edge and the left edge. The east ocean touches the bottom edge and the right edge. Rain flows from a cell to a cell next to it, up, down, left or right, if that cell is not higher. From a cell at an edge, it flows into the ocean there. Return all cells, as [row, column], from which rain can reach both oceans. Any order is fine.",
  limits=["1 to 200 rows and 1 to 200 columns", "Heights are between 0 and 100,000"],
  ret="A list of [row, column] pairs, in any order.",
  facts=[("Can rain flow between cells of the same height?", "Yes."), ("Does the order of the cells matter?", "No, any order is fine."), ("Does a corner touch both oceans?", "The top right and bottom left corners do.")],
  hints=["How often do you visit the same cell if you start from every cell?", "What if you walk from the ocean to the cells instead?"],
  third="Start at each ocean and walk uphill, to cells that are not lower. The cells that both walks reach are the answer.",
  trap=("Turns the comparison around for the walk uphill, and lets equal heights pass.", "Which heights may you step to when you start at the ocean?"),
  follow=[("How would you find the cells that reach neither ocean?", "All cells minus both sets. With these rules rain can stay only in a hollow."),
          ("What if the heights change often?", "Only the area around a change can be different, but in the worst case you walk again from the oceans.")],
  vis=[[[[1, 2, 3], [8, 9, 4], [7, 6, 5]]], [[[1]]], [[[1, 2], [2, 1]]]], edge=[[[[3, 3], [3, 3]]], [[[5, 1, 5]]], [[[9, 9, 9], [9, 1, 9], [9, 9, 9]]], [[[1, 2, 2, 3, 5], [3, 2, 3, 4, 4], [2, 4, 5, 3, 1], [6, 7, 1, 4, 5], [5, 1, 1, 2, 4]]], [[[4], [2], [4]]]],
  rnd=lambda r: [grid(r, r.randint(1, 5), r.randint(1, 5), range(5))], big="[[[r.randint(0, 6) + abs(60 - i) + abs(60 - j) for j in range(120)] for i in range(120)]]",
  brute="""
def pacific_atlantic(heights):
    rows, cols = len(heights), len(heights[0])
    out = []
    for r in range(rows):
        for c in range(cols):
            seen, todo = {(r, c)}, [(r, c)]
            for y, x in todo:
                for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                    if 0 <= ny < rows and 0 <= nx < cols and (ny, nx) not in seen and heights[ny][nx] <= heights[y][x]:
                        seen.add((ny, nx))
                        todo.append((ny, nx))
            if any(y == 0 or x == 0 for y, x in seen) and any(y == rows - 1 or x == cols - 1 for y, x in seen):
                out.append([r, c])
    return out
""",
  wrong=[("Does not let rain flow between equal heights.", "heights[nr][nc] >= heights[r][c]", "heights[nr][nc] > heights[r][c]"),
         ("Walks downhill from the ocean.", "heights[nr][nc] >= heights[r][c]", "heights[nr][nc] <= heights[r][c]"),
         ("Returns cells that reach at least one ocean.", "pacific & atlantic", "pacific | atlantic")])

P("surrounded-regions", 3, "graphs dfs bfs matrix", "solve(board: list[list[str]]) -> None", title="Capture Closed Regions",
  gist="you get a board with two kinds of cells and need to capture every region that does not reach the border",
  text=f'You are given a board of "X" and "O" cells. A region is a group of "O" cells that touch each other. {FOUR} Change every "O" to "X", except in regions that have a cell on the border of the board. Change the board in place. The function returns nothing.',
  limits=["1 to 200 rows and 1 to 200 columns", 'Each cell is "X" or "O"'],
  ret="Nothing. The board itself must change.",
  facts=[("Is a region at the border captured?", "No, one cell on the border keeps the whole region safe."), ("Do diagonal cells touch?", "No, only up, down, left and right.")],
  hints=["Is it easier to find the captured cells or the safe ones?", "Where must every safe region have at least one cell?"],
  third="Mark every region that touches the border first. Then turn all other open cells, and restore the marked ones.",
  trap=("Uses a third mark for safe cells and turns it back at the end.", "How do you tell a safe cell from a captured one while you work?"),
  follow=[("What if you may not use a third value in the board?", "Keep a separate set of the safe cells."),
          ("How would you avoid deep recursion?", "Put all border cells into one queue and spread from there.")],
  vis=[[[["X", "X", "X", "X"], ["X", "O", "O", "X"], ["X", "X", "O", "X"], ["X", "O", "X", "X"]]], [[["O"]]], [[["X", "X", "X"], ["X", "O", "X"], ["X", "X", "X"]]]],
  edge=[[[["O", "O", "O"], ["O", "O", "O"], ["O", "O", "O"]]], [[["X", "O", "X"], ["X", "O", "X"], ["X", "X", "X"]]], [[["O", "X", "O", "X"]]], [[["X", "X", "X", "X"], ["X", "O", "X", "X"], ["X", "X", "O", "X"], ["X", "X", "X", "O"]]]],
  rnd=lambda r: [grid(r, r.randint(1, 6), r.randint(1, 6), "XOO" if r.random() < .5 else "XXO")], big="[[['O' if r.random() < 0.58 else 'X' for _ in range(150)] for _ in range(150)]]",
  brute="""
def solve(board):
    rows, cols = len(board), len(board[0])
    old = [row[:] for row in board]
    for r in range(rows):
        for c in range(cols):
            if old[r][c] == "O":
                seen, todo = {(r, c)}, [(r, c)]
                for y, x in todo:
                    for n in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                        if 0 <= n[0] < rows and 0 <= n[1] < cols and n not in seen and old[n[0]][n[1]] == "O":
                            seen.add(n)
                            todo.append(n)
                if not any(y in (0, rows - 1) or x in (0, cols - 1) for y, x in seen):
                    board[r][c] = "X"
""",
  wrong=[("Looks only at the top and bottom border.", "        keep(r, 0)\n        keep(r, cols - 1)", "        pass"),
         ("Keeps only the border cells and not the cells connected to them.", "def solve(board):\n    for r in range(1, len(board) - 1):\n        for c in range(1, len(board[0]) - 1):\n            board[r][c] = \"X\"")])

P("rotting-oranges", 3, "graphs bfs queue matrix", "oranges_rotting(grid: list[list[int]]) -> int", title="Spreading Rot in a Box of Oranges",
  gist="rot spreads through a box of oranges minute by minute, and you need the time until all of them are rotten",
  text="You are given a box as a grid. 0 is an empty place, 1 is a fresh orange and 2 is a rotten one. Every minute, each fresh orange directly above, below, left or right of a rotten one becomes rotten too. Return the number of minutes until no fresh orange is left. Return -1 if some orange can never rot.",
  limits=["1 to 200 rows and 1 to 200 columns", "Each cell is 0, 1 or 2"],
  ret="The number of minutes, or -1.",
  facts=[("What if there is no fresh orange at the start?", "Return 0."), ("Can there be several rotten oranges at the start?", "Yes, and all of them spread at the same time."), ("What if there is no rotten orange but there are fresh ones?", "Return -1.")],
  hints=["In which order do the oranges rot?", "What if several rotten oranges start at the same time?"],
  trap=("Does not count one extra minute at the end, and returns zero when nothing is fresh.", "What do you return when there is no fresh orange at the start?"),
  follow=[("How would you return the last orange that rots?", "Remember the last cell that you turned."),
          ("What if each orange needs its own time to rot?", "Use Dijkstra with a heap ordered by time, not a plain queue.")],
  vis=[[[[2, 1, 1], [1, 1, 0], [0, 1, 1]]], [[[2, 1, 1], [0, 1, 1], [1, 0, 1]]], [[[0, 2]]]], edge=[[[[0]]], [[[1]]], [[[2, 1, 1, 1, 2]]], [[[2, 2], [2, 2]]], [[[2, 0, 1]]]],
  rnd=lambda r: [grid(r, r.randint(1, 5), r.randint(1, 5), [0, 1, 1, 1, 2])], big="[[[2 if i == j == 0 else int(j % 2 == 0 or i == (0 if j % 4 == 3 else 118)) for j in range(119)] for i in range(119)]]",
  brute="""
def oranges_rotting(grid):
    minutes = 0
    while any(1 in row for row in grid):
        new = [row[:] for row in grid]
        for r in range(len(grid)):
            for c in range(len(grid[0])):
                if grid[r][c] == 2:
                    for y, x in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
                        if 0 <= y < len(grid) and 0 <= x < len(grid[0]) and grid[y][x] == 1:
                            new[y][x] = 2
        if new == grid:
            return -1
        grid = new
        minutes += 1
    return minutes
""",
  wrong=[("Counts one minute too many, because it does not stop when nothing is fresh.", "while queue and fresh:", "while queue:"),
         ("Does not notice oranges that never rot.", "    return -1 if fresh else minutes", "    return minutes")])

P("walls-and-gates", 3, "graphs bfs queue matrix", "walls_and_gates(rooms: list[list[int]]) -> None", title="Distance to the Nearest Gate",
  gist="you get a building with rooms, walls and gates and need the distance from each room to the nearest gate",
  text="You are given a building as a grid. -1 is a wall, 0 is a gate and 2147483647 is an empty room. You can walk up, down, left and right, but not through walls. Write into each empty room its distance to the nearest gate. A room that cannot reach any gate keeps its value. Change the grid in place. The function returns nothing.",
  limits=["1 to 250 rows and 1 to 250 columns", "Each cell is minus 1, 0 or 2147483647"],
  ret="Nothing. The grid itself must change.",
  facts=[("What if a room cannot reach a gate?", "It keeps the large number."), ("Can I walk through a gate?", "Yes, but it never makes a way shorter.")],
  hints=["What is wasteful about a search from every room?", "Where could the search start instead?"],
  trap=("Starts from all gates at the same time and fills each room only once.", "Why is the first value you write into a room already the best one?"),
  follow=[("One new gate is opened. How do you update the grid?", "Search from the new gate and go on only where the new distance is smaller."),
          ("What if some rooms take longer to cross?", "Then a queue is not enough. Use Dijkstra from all gates.")],
  vis=[[[[INF, -1, 0], [INF, INF, INF]]], [[[INF]]], [[[0, INF, INF, 0]]]], edge=[[[[-1]]], [[[0]]], [[[INF, -1, 0, INF], [INF, INF, INF, -1], [INF, -1, INF, -1], [0, -1, INF, INF]]], [[[0, -1, INF]]], [[[0, INF], [INF, INF]]]],
  rnd=lambda r: [grid(r, r.randint(1, 5), r.randint(1, 5), [INF, INF, INF, -1, 0])], big="[[[(0 if r.random() < 0.02 else -1 if r.random() < 0.2 else 2147483647) if i < 20 else 2147483647 for _ in range(180)] for i in range(180)]]",
  brute="""
def walls_and_gates(rooms):
    changed = True
    while changed:
        changed = False
        for r in range(len(rooms)):
            for c in range(len(rooms[0])):
                if rooms[r][c] > 0:
                    near = [rooms[y][x] + 1 for y, x in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1))
                            if 0 <= y < len(rooms) and 0 <= x < len(rooms[0]) and rooms[y][x] >= 0]
                    if near and min(near) < rooms[r][c]:
                        rooms[r][c] = min(near)
                        changed = True
""",
  wrong=[("Searches in depth and keeps the first distance it finds.", "queue.popleft()", "queue.pop()"),
         ("Writes over walls.", "rooms[nr][nc] == INF", "rooms[nr][nc] != 0 and rooms[nr][nc] in (INF, -1)")])

P("course-schedule", 3, "graphs topological_sort cycle_detection", "can_finish(n: int, prerequisites: list[list[int]]) -> bool", title="Course Schedule",
  gist="some courses need other courses first, and you need to tell if a student can finish all of them",
  text="There are n courses with the numbers 0 to n - 1. Each pair [a, b] says that course b must be finished before course a can start. Return true if all courses can be finished, and false if not.",
  limits=["1 to 20,000 courses", "0 to 40,000 pairs", "No pair appears twice"],
  ret="true or false.",
  facts=[("In a pair, which course comes first?", "The second one. The pair [1, 0] means 0 before 1."), ("Can a course need itself?", "No."), ("Are there courses without any rule?", "Yes, you can take them at any time.")],
  hints=["When is it impossible to finish all courses?", "Which courses could you take right now?"],
  trap=("Reads the direction of a pair correctly and finds long circles, not only two courses that need each other.", "How does your code notice a circle of three courses?"),
  follow=[("How would you return a valid order?", "Write down each course when you take it."),
          ("How would you show the student which courses form the circle?", "Follow the open rules from any course that is left until one repeats.")],
  vis=[[4, [[1, 0], [2, 0], [3, 1], [3, 2]]], [2, [[1, 0], [0, 1]]], [1, []]], edge=[[3, [[0, 1], [1, 2], [2, 0]]], [5, []], [4, [[1, 0], [2, 3], [3, 2]]], [3, [[0, 1], [0, 2], [1, 2]]], [5, [[1, 0], [2, 1], [3, 2], [1, 3], [4, 0]]]],
  rnd=courses, big="[8000, [[i + 1, i] for i in range(7999)] + [[i + 2, i] for i in range(7990)]]",
  brute="""
def can_finish(n, prerequisites):
    done = set()
    while True:
        ready = [c for c in range(n) if c not in done and all(b in done for a, b in prerequisites if a == c)]
        if not ready:
            return len(done) == n
        done.update(ready)
""",
  js="""
function canFinish(n, prerequisites) {
  const unlocks = Array.from({ length: n }, () => []), need = Array(n).fill(0);
  for (const [a, b] of prerequisites) { unlocks[b].push(a); need[a]++; }
  const queue = [];
  for (let c = 0; c < n; c++) if (!need[c]) queue.push(c);
  for (const c of queue) for (const next of unlocks[c]) if (--need[next] === 0) queue.push(next);
  return queue.length === n;
}
""",
  wrong=[("Finds only circles of two courses.", "def can_finish(n, prerequisites):\n    pairs = {tuple(p) for p in prerequisites}\n    return not any((b, a) in pairs for a, b in pairs)"),
         ("Only checks that at least one course can be taken.", "    return taken == n", "    return taken > 0")])

P("course-schedule-ii", 3, "graphs topological_sort cycle_detection", "find_order(n: int, prerequisites: list[list[int]]) -> list[int]", title="An Order for All Courses",
  gist="some courses need other courses first, and you need an order in which a student can take all of them",
  text="There are n courses with the numbers 0 to n - 1. Each pair [a, b] says that course b must be finished before course a can start. Return an order in which all courses can be taken. If there are several, any of them is fine. If it is impossible, return an empty list. The test checks your order and shows \"valid order\", \"no order\" for an empty list, or what is wrong.",
  limits=["1 to 20,000 courses", "0 to 40,000 pairs", "No pair appears twice"],
  ret="A list with every course once, or an empty list.",
  facts=[("What if there are several orders?", "Return any of them."), ("In a pair, which course comes first?", "The second one. The pair [1, 0] means 0 before 1."), ("What if it is impossible?", "Return an empty list.")],
  hints=["Which courses can be the very first one?", "What changes for the other courses after you take one?"],
  third="Keep taking courses that have no open requirement, and write them down. If some courses are left at the end, there is a circle.",
  trap=("Returns an empty list when there is a circle, not a part of the order.", "What do you return when only some courses can be taken?"),
  follow=[("How many terms does the student need if courses can run at the same time?", "Take all free courses together. Each round is one term."),
          ("What if you want the smallest course number first?", "Use a min-heap in place of the queue.")],
  vis=[[4, [[1, 0], [2, 0], [3, 1], [3, 2]]], [2, [[1, 0], [0, 1]]], [1, []]], edge=[[3, [[0, 1], [1, 2]]], [3, [[0, 1], [1, 2], [2, 0]]], [4, [[1, 0], [2, 3], [3, 2]]], [5, []], [4, [[0, 3], [1, 3], [2, 1]]]],
  rnd=courses, big="[8000, [[i, i + 1] for i in range(7999)] + [[i, i + 2] for i in range(7990)]]",
  adapter=(["n", "prerequisites"], """
def run_find_order(n, prerequisites):
    order = find_order(n, [list(p) for p in prerequisites])
    if not order:
        return "no order"
    if sorted(order) != list(range(n)):
        return "wrong: the order must hold every course exactly once"
    place = {c: i for i, c in enumerate(order)}
    for a, b in prerequisites:
        if place[b] > place[a]:
            return f"wrong: course {a} comes before course {b}"
    return "valid order"
""", """
function runFindOrder(n, prerequisites) {
  const order = findOrder(n, prerequisites.map((p) => [...p]));
  if (!order || !order.length) return "no order";
  const place = new Map(order.map((c, i) => [c, i]));
  if (order.length !== n || place.size !== n || order.some((c) => !(c >= 0 && c < n))) return "wrong: the order must hold every course exactly once";
  for (const [a, b] of prerequisites) if (place.get(b) > place.get(a)) return `wrong: course ${a} comes before course ${b}`;
  return "valid order";
}
"""),
  brute="""
def find_order(n, prerequisites):
    order = []
    while len(order) < n:
        ready = [c for c in range(n) if c not in order and all(b in order for a, b in prerequisites if a == c)]
        if not ready:
            return []
        order.append(ready[0])
    return order
""",
  js="""
function findOrder(n, prerequisites) {
  const unlocks = Array.from({ length: n }, () => []), need = Array(n).fill(0);
  for (const [a, b] of prerequisites) { unlocks[b].push(a); need[a]++; }
  const queue = [];
  for (let c = 0; c < n; c++) if (!need[c]) queue.push(c);
  for (const c of queue) for (const next of unlocks[c]) if (--need[next] === 0) queue.push(next);
  return queue.length === n ? queue : [];
}
""",
  wrong=[("Returns a part of the order when there is a circle.", "    return order if len(order) == n else []", "    return order"),
         ("Reads the pairs the wrong way round.", "    return order if len(order) == n else []", "    return order[::-1] if len(order) == n else []")])

P("redundant-connection", 3, "graphs cycle_detection dfs", "find_redundant_connection(edges: list[list[int]]) -> list[int]", title="The Connection Too Many",
  gist="a network has exactly one connection too many, and you need to find the one to remove",
  text="A network of n nodes, numbered from 1, was a tree: all nodes were connected and there was no circle. Then someone added one more connection. You get all n connections as pairs. Return the pair to remove so that the network is a tree again. If several pairs would work, return the one that comes last in the list. Return the pair exactly as it is written in the list.",
  limits=["3 to 5,000 nodes, and the same number of connections", "No connection appears twice, and no node is connected to itself"],
  ret="The pair to remove, as it is written in the list.",
  facts=[("What if several connections would work?", "Return the one that comes last in the list."), ("Do connections have a direction?", "No, they work both ways."), ("Do nodes start at 0 or 1?", "At 1.")],
  hints=["What do you know if both ends of a new connection can already reach each other?", "Which structure answers quickly whether two nodes are in the same group?"],
  third="Add the connections one by one and keep track of the connected groups. The first one with both ends in the same group closes the circle.",
  trap=("Joins the leaders of two groups, not the two nodes themselves.", "What exactly do you change when two groups become one?"),
  follow=[("What if connections have a direction?", "Then a node can also get two parents, so you must check that case as well."),
          ("How do you make the group check even faster?", "Shorten the paths while you search, and hang the smaller group under the larger one.")],
  vis=[[[[1, 2], [1, 3], [2, 3]]], [[[1, 2], [2, 3], [3, 4], [1, 4], [1, 5]]], [[[3, 1], [1, 2], [2, 3]]]], edge=[[[[2, 3], [1, 2], [3, 1], [3, 4]]], [[[1, 2], [3, 4], [2, 3], [4, 1]]], [[[1, 5], [2, 5], [3, 4], [4, 5], [2, 3]]], [[[4, 2], [1, 2], [4, 1], [3, 1]]]],
  rnd=one_extra_edge, big="[[[i, i + 1] for i in range(1, 4000)] + [[4000, 1]]]",
  brute="""
def find_redundant_connection(edges):
    for i in range(len(edges) - 1, -1, -1):
        rest = edges[:i] + edges[i + 1:]
        seen = {1}
        for _ in edges:
            for a, b in rest:
                if a in seen or b in seen:
                    seen |= {a, b}
        if len(seen) == len(edges):
            return edges[i]
""",
  wrong=[("Joins the nodes and not the leaders of their groups.", "        parent[ra] = rb", "        parent[a] = b"),
         ("Returns the first connection between two nodes that both appeared before.", "def find_redundant_connection(edges):\n    seen = set()\n    for a, b in edges:\n        if a in seen and b in seen:\n            return [a, b]\n        seen |= {a, b}")])

P("number-of-connected-components-in-an-undirected-graph", 3, "graphs dfs bfs", "count_components(n: int, edges: list[list[int]]) -> int", title="Count the Connected Groups",
  gist="you get people and the links between them, and need to count the separate groups",
  text="There are n nodes with the numbers 0 to n - 1, and a list of links between them. Links work both ways. Two nodes are in the same group if you can walk from one to the other over links. Return the number of groups.",
  limits=["1 to 10,000 nodes", "0 to 20,000 links", "No link appears twice, and no node is linked to itself"],
  ret="The number of groups.",
  facts=[("Does a node without links count?", "Yes, it is a group of its own."), ("Do links have a direction?", "No, they work both ways.")],
  hints=["How many groups are there before you look at any link?", "What does one link do to the number of groups?"],
  third="Start with every node as its own group. Each link that joins two different groups makes the count one smaller.",
  trap=("Counts nodes without any link as groups.", "What happens to a node that appears in no link?"),
  follow=[("New links arrive all the time and you need the count after each one. Which approach fits?", "Union-find, because each link is handled on its own. A search would start again every time."),
          ("How would you return the size of the largest group?", "Keep a size for each leader and add the sizes when two groups join.")],
  vis=[[5, [[0, 1], [1, 2], [3, 4]]], [3, []], [3, [[0, 1], [1, 2], [0, 2]]]], edge=[[1, []], [4, [[2, 3]]], [4, [[0, 1], [2, 3], [1, 2]]], [6, [[0, 1], [2, 3], [4, 5], [1, 3]]], [5, [[4, 3], [3, 2], [2, 4]]]],
  rnd=lambda r: (lambda n: [n, pairs(r, n, r.randint(0, 8))])(r.randint(2, 9)), big="[6000, [[i, i + 2] for i in range(5000)]]",
  brute="""
def count_components(n, edges):
    group = list(range(n))
    for _ in range(n):
        for a, b in edges:
            group[a] = group[b] = min(group[a], group[b])
    return len(set(group))
""",
  js="""
function countComponents(n, edges) {
  const near = Array.from({ length: n }, () => []), seen = Array(n).fill(false);
  for (const [a, b] of edges) { near[a].push(b); near[b].push(a); }
  let groups = 0;
  for (let i = 0; i < n; i++) {
    if (seen[i]) continue;
    groups++;
    const todo = [i];
    seen[i] = true;
    while (todo.length) for (const x of near[todo.pop()]) if (!seen[x]) { seen[x] = true; todo.push(x); }
  }
  return groups;
}
""",
  wrong=[("Makes the count smaller for every link, also inside one group.", "        if ra != rb:\n            parent[ra] = rb\n            groups -= 1", "        parent[ra] = rb\n        groups -= 1"),
         ("Forgets nodes without links.", "    return groups", "    return groups - sum(all(x not in e for e in edges) for x in range(n))")])

P("graph-valid-tree", 3, "graphs cycle_detection dfs", "valid_tree(n: int, edges: list[list[int]]) -> bool", title="Is This Graph a Tree",
  gist="you get nodes and links and need to tell if together they form a tree",
  text="There are n nodes with the numbers 0 to n - 1, and a list of links between them. Links work both ways. Return true if the graph is a tree: every node can reach every other node, and there is no circle.",
  limits=["1 to 5,000 nodes", "0 to 10,000 links", "No link appears twice, and no node is linked to itself"],
  ret="true or false.",
  facts=[("Is a single node a tree?", "Yes, one node without links is a tree."), ("Is there a fixed root?", "No, any node can be the root."), ("Do links have a direction?", "No, they work both ways.")],
  hints=["How many links does a tree with n nodes have?", "Is the right number of links enough?"],
  third="A tree with n nodes has exactly n minus 1 links, and no link may close a circle. Check both.",
  trap=("Checks for a circle as well as the number of links.", "Can a graph have the right number of links and still not be a tree?"),
  follow=[("How would you find which links to remove to get a tree?", "Every link whose ends are already connected when you add it."),
          ("How would you do it with a depth first search?", "Walk from node 0, ignore the link you came from, and fail when you meet a seen node. At the end, all nodes must be seen.")],
  vis=[[5, [[0, 1], [0, 2], [0, 3], [1, 4]]], [4, [[0, 1], [1, 2], [2, 0]]], [1, []]], edge=[[2, []], [5, [[0, 1], [1, 2], [2, 3], [1, 3], [1, 4]]], [5, [[0, 1], [1, 2], [2, 0], [3, 4]]], [4, [[0, 1], [2, 3]]], [3, [[2, 1], [0, 2]]]],
  rnd=tree_or_not, big="[4000, [[i, i + 1] for i in range(3999)]]",
  brute="""
def valid_tree(n, edges):
    def groups(links):
        group = list(range(n))
        for _ in range(n):
            for a, b in links:
                group[a] = group[b] = min(group[a], group[b])
        return len(set(group))

    # A tree is one group, and it falls apart when any link is removed.
    return groups(edges) == 1 and all(groups(edges[:i] + edges[i + 1:]) > 1 for i in range(len(edges)))
""",
  js="""
function validTree(n, edges) {
  if (edges.length !== n - 1) return false;
  const near = Array.from({ length: n }, () => []), seen = new Set([0]), todo = [0];
  for (const [a, b] of edges) { near[a].push(b); near[b].push(a); }
  while (todo.length) for (const x of near[todo.pop()]) if (!seen.has(x)) { seen.add(x); todo.push(x); }
  return seen.size === n;
}
""",
  wrong=[("Only counts the links.", "def valid_tree(n, edges):\n    return len(edges) == n - 1"),
         ("Finds circles but does not see that the graph has separate parts.", "    if len(edges) != n - 1:\n        return False\n", "")])

P("word-ladder", 4, "graphs bfs strings hashing", "ladder_length(begin: str, end: str, words: list[str]) -> int", title="Word Ladder",
  gist="you change a word one letter at a time, always to a word from a list, and need the shortest chain to a goal word",
  text="You are given a start word, a goal word and a list of allowed words. In one step you change exactly one letter, and the new word must be in the list. Return the number of words in the shortest chain from the start word to the goal word, with both of them counted. Return 0 if there is no chain. The start word does not have to be in the list.",
  limits=["Words have 1 to 10 small letters, and all have the same length", "1 to 5,000 words in the list, all different", "The start word and the goal word are different"],
  ret="The number of words in the shortest chain, or 0.",
  facts=[("Do I count steps or words?", "Words, with the start and the goal included."), ("Must the goal word be in the list?", "Yes. If it is not there, the answer is 0."), ("Must the start word be in the list?", "No.")],
  hints=["If words are points, when are two of them connected?", "Which kind of search finds the shortest way first?"],
  trap=("Removes a word from the list as soon as it enters the queue, so it is never added twice.", "When exactly do you mark a word as used?"),
  follow=[("How could you make the search much smaller?", "Search from both ends and always grow the smaller side."),
          ("How would you return the chain itself?", "Store for each word the word before it, and walk back from the goal.")],
  vis=[["hit", "cog", ["hot", "dot", "dog", "lot", "log", "cog"]], ["hit", "cog", ["hot", "dot"]], ["a", "c", ["a", "b", "c"]]],
  edge=[["ab", "cd", ["ad", "cd"]], ["ab", "cd", ["ax", "cd"]], ["aaa", "bbb", ["aab", "abb", "bbb", "baa", "bba"]], ["lead", "gold", ["load", "goad", "gold", "head", "held", "geld"]]],
  rnd=ladder, big="""
words = sorted({''.join(r.choice('abcd') for _ in range(6)) for _ in range(3500)} - {'aaaaaa'})
args = ['aaaaaa', 'dddddd', sorted({*words, 'dddddd'})]
""",
  brute="""
def ladder_length(begin, end, words):
    # Grow the set of reachable words one step at a time, comparing every pair.
    reached, count = {begin}, 1
    while end not in reached:
        more = {w for w in words if w not in reached and any(sum(a != b for a, b in zip(w, x)) == 1 for x in reached)}
        if not more:
            return 0
        reached |= more
        count += 1
    return count
""",
  wrong=[("Counts steps and not words.", "queue, steps = deque([begin]), 1", "queue, steps = deque([begin]), 0"),
         ("Changes only the letters that differ from the goal, so it never takes a way around.", "def ladder_length(begin, end, words):\n    def go(word):\n        if word == end:\n            return 1\n        found = [go(new) for i in range(len(word)) if word[i] != end[i] for new in [word[:i] + end[i] + word[i + 1:]] if new in words]\n        found = [f for f in found if f]\n        return min(found) + 1 if found else 0\n    return go(begin)")])
