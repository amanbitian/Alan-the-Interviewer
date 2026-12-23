import { rowsToQuestions, type PracticeTopic, type Row } from '../types';

const rows: Row[] = [
  ['Number of Islands', 'M', 'DFS,BFS,Grid', 'Amazon,Facebook,Google,Microsoft', 'Count the groups of connected 1s (4-directional) in a grid of 0s and 1s.', 'Flood-fill each unvisited land cell once.'],
  ['Max Area of Island', 'M', 'DFS,Grid', 'Amazon,Facebook,Google', 'Return the size of the largest island in a binary grid.'],
  ['Flood Fill', 'E', 'DFS,Grid', 'Amazon,Google,Microsoft', 'Recolour a connected region of the same colour starting from a given pixel.'],
  ['Clone Graph', 'M', 'DFS,Hash map', 'Facebook,Amazon,Google,Microsoft', 'Return a deep copy of a connected undirected graph given one node.', 'Map original node to its copy while traversing.'],
  ['Rotting Oranges', 'M', 'Multi-source BFS', 'Amazon,Microsoft,Google', 'Each minute rotten oranges spoil fresh neighbours. Return the minutes until none are fresh, or -1.'],
  ['01 Matrix (Distance to Nearest Zero)', 'M', 'Multi-source BFS', 'Amazon,Google,Facebook', 'For every cell return the distance to the nearest 0.'],
  ['Pacific Atlantic Water Flow', 'M', 'DFS,Reverse search', 'Google,Amazon,Facebook', 'Water flows to lower or equal neighbouring cells. Find the cells that can reach both oceans.', 'Search inland from each ocean edge instead.'],
  ['Surrounded Regions', 'M', 'DFS,Border', 'Amazon,Google,Microsoft', 'Capture every region of O cells that is fully surrounded by X cells.'],
  ['Course Schedule', 'M', 'Topological sort', 'Amazon,Google,Facebook,Microsoft', 'Given course prerequisites, decide whether you can finish every course (no cycle).'],
  ['Course Schedule II', 'M', 'Topological sort', 'Amazon,Google,Facebook', 'Return a valid order in which to take all courses, or an empty list if impossible.', 'Kahn\'s algorithm with in-degrees.'],
  ['Alien Dictionary', 'H', 'Topological sort', 'Google,Facebook,Amazon,Airbnb', 'Given words sorted in an unknown alphabet, derive a valid letter order.'],
  ['Word Ladder', 'H', 'BFS', 'Amazon,Facebook,Google,Microsoft', 'Find the length of the shortest chain of one-letter changes from a begin word to an end word using a dictionary.'],
  ['Number of Connected Components', 'M', 'Union-Find,DFS', 'Amazon,Google,LinkedIn', 'Count the connected components of an undirected graph with n nodes.'],
  ['Redundant Connection', 'M', 'Union-Find', 'Amazon,Google', 'A tree had one extra edge added. Return the edge that closes the cycle.'],
  ['Graph Valid Tree', 'M', 'Union-Find,DFS', 'Google,Facebook,Amazon', 'Decide whether n nodes and the given edges form a valid tree.', 'Exactly n - 1 edges and fully connected.'],
  ['Is Graph Bipartite?', 'M', 'BFS colouring', 'Facebook,Amazon,Google', 'Decide whether the nodes can be split into two sets so every edge crosses between them.'],
  ['Find if Path Exists in Graph', 'E', 'BFS,DFS', 'Amazon,Google', 'Decide whether there is a path from a source to a destination in an undirected graph.'],
  ['Network Delay Time', 'M', 'Dijkstra', 'Amazon,Google,Microsoft', 'Given directed weighted edges, return the time for a signal from node k to reach all nodes, or -1.'],
  ['Cheapest Flights Within K Stops', 'M', 'Bellman-Ford,BFS', 'Amazon,Google,Airbnb', 'Find the cheapest price from src to dst with at most k stops.'],
  ['Path with Minimum Effort', 'M', 'Dijkstra,Grid', 'Google,Amazon', 'Find a path through a height grid that minimises the largest height difference between consecutive cells.'],
  ['Shortest Path in Binary Matrix', 'M', 'BFS,Grid', 'Amazon,Facebook,Google', 'Return the length of the shortest clear path from top-left to bottom-right using 8-directional moves.'],
  ['Minimum Height Trees', 'M', 'Topological peel', 'Google,Amazon,Facebook', 'Find the roots that give the minimum height among all rooted versions of a tree.', 'Peel leaves layer by layer.'],
  ['Evaluate Division', 'M', 'Weighted graph,DFS', 'Google,Amazon,Facebook', 'Given equations like a / b = 2.0, answer queries like a / c.'],
  ['Accounts Merge', 'M', 'Union-Find', 'Facebook,Amazon,Google', 'Merge accounts that share at least one email address.'],
  ['Number of Provinces', 'M', 'Union-Find,DFS', 'Amazon,Google,Microsoft', 'Given an adjacency matrix of cities, count the groups of directly or indirectly connected cities.'],
  ['Walls and Gates', 'M', 'Multi-source BFS', 'Facebook,Google,Amazon', 'A grid holds walls (-1), gates (0) and empty rooms (2147483647). Fill each empty room with the distance to its nearest gate, in place. Leave unreachable rooms unchanged.', 'Start one BFS from all the gates together.'],
  ['Reconstruct Itinerary', 'H', 'Eulerian path,DFS', 'Google,Amazon,Uber', 'Given airline tickets as [from, to] pairs, use every ticket exactly once in a trip starting at JFK. If several trips work, return the one that is smallest in alphabetical order.', 'Fly the smallest ticket first; record an airport only when it has no tickets left.'],
  ['Min Cost to Connect All Points', 'M', 'Minimum spanning tree,Prim', 'Amazon,Google,Microsoft', 'Connecting two points on a plane costs their Manhattan distance. Return the lowest total cost that connects all the points.', 'This is a minimum spanning tree: keep adding the nearest unconnected point.'],
  ['Swim in Rising Water', 'H', 'Dijkstra,Heap', 'Google,Amazon,Uber', 'In an n x n grid of heights, you can step on a cell at time t only if its height is at most t. Return the earliest time you can get from the top-left to the bottom-right cell.', 'Dijkstra, where the cost of a path is its highest cell.'],
];

const topic: PracticeTopic = {
  id: 'graphs',
  label: 'Graphs',
  blurb: 'BFS, DFS, topological sort, union-find and shortest paths.',
  color: '#1971c2',
  cheatsheet: {
    summary:
      'A graph is nodes plus edges. Most interview graphs are hidden: a grid, a word list, a course list. Pick the traversal that fits the question: BFS for fewest steps, DFS for exploring everything, topological sort for dependencies, union-find for connectivity, Dijkstra for weighted shortest paths.',
    recognise: [
      '"Connected", "islands", "regions": DFS/BFS or union-find.',
      '"Fewest steps / shortest in an unweighted graph": BFS.',
      '"Prerequisites", "order", "dependencies", "cycle": topological sort.',
      '"Cheapest", "minimum time" with weights: Dijkstra (non-negative) or Bellman-Ford.',
      '"Group together", "merge": union-find.',
    ],
    patterns: [
      {
        name: 'Grid DFS (flood fill)',
        idea: 'Visit each cell once, mark as visited (modify the grid or use a set), recurse into the four neighbours.',
        code: 'def dfs(r, c):\n    if not (0 <= r < R and 0 <= c < C) or g[r][c] != "1": return\n    g[r][c] = "0"\n    for dr, dc in ((1,0),(-1,0),(0,1),(0,-1)):\n        dfs(r + dr, c + dc)',
      },
      {
        name: 'BFS for shortest path',
        idea: 'Queue of (node, dist). Mark visited when you enqueue. Multi-source BFS starts with all sources in the queue.',
        code: 'q = deque([(s, 0)]); seen = {s}\nwhile q:\n    u, d = q.popleft()\n    if u == t: return d\n    for v in adj[u]:\n        if v not in seen:\n            seen.add(v); q.append((v, d + 1))',
      },
      {
        name: 'Topological sort (Kahn)',
        idea: 'Start with nodes of in-degree 0, remove them, lower neighbours\' in-degree. If not all nodes are output there is a cycle.',
      },
      {
        name: 'Union-Find with path compression',
        idea: 'find(x) returns the representative; union merges two sets. Near-constant time per operation.',
        code: 'def find(x):\n    while p[x] != x:\n        p[x] = p[p[x]]; x = p[x]\n    return x\ndef union(a, b):\n    ra, rb = find(a), find(b)\n    if ra == rb: return False\n    p[ra] = rb; return True',
      },
      {
        name: 'Dijkstra',
        idea: 'Min-heap of (distance, node). Skip stale entries. Only valid for non-negative weights.',
        code: 'dist = {src: 0}; h = [(0, src)]\nwhile h:\n    d, u = heapq.heappop(h)\n    if d > dist.get(u, inf): continue\n    for v, w in adj[u]:\n        nd = d + w\n        if nd < dist.get(v, inf):\n            dist[v] = nd; heapq.heappush(h, (nd, v))',
      },
      {
        name: 'Implicit graphs',
        idea: 'Words differing by one letter, board states, grid moves: generate neighbours on the fly instead of building the graph.',
      },
    ],
    methods: [
      ['adj = defaultdict(list)', 'Adjacency list'],
      ['collections.deque', 'BFS queue'],
      ['seen = set() or visited[][]', 'Never visit twice'],
      ['heapq.heappush / heappop', 'Dijkstra priority queue'],
      ['DIRS = [(1,0),(-1,0),(0,1),(0,-1)]', 'Grid moves'],
      ['sys.setrecursionlimit', 'Deep DFS in Python; or use an explicit stack'],
    ],
    complexity: [
      ['BFS / DFS', 'O(V + E)'],
      ['Grid traversal', 'O(rows * cols)'],
      ['Topological sort', 'O(V + E)'],
      ['Union-find', 'O(alpha(n)) per operation'],
      ['Dijkstra (binary heap)', 'O((V + E) log V)'],
      ['Bellman-Ford', 'O(V E)'],
    ],
    pitfalls: [
      'Marking visited on pop instead of on push in BFS (duplicates blow up the queue).',
      'Forgetting disconnected components: loop over all start nodes.',
      'Directed vs undirected: add both edge directions for undirected.',
      'Using BFS on weighted graphs, or Dijkstra with negative edges.',
      'Recursion depth limits on large grids.',
      'Modifying the input grid when the problem forbids it (use a visited set).',
    ],
    roadmap: [
      'Grid traversal: Flood Fill, Number of Islands, Max Area, Surrounded Regions.',
      'BFS: Rotting Oranges, 01 Matrix, Shortest Path in Binary Matrix, Word Ladder.',
      'Dependencies: Course Schedule I and II, Alien Dictionary, Minimum Height Trees.',
      'Union-Find: Connected Components, Redundant Connection, Accounts Merge.',
      'Colouring and validity: Bipartite, Graph Valid Tree.',
      'Weighted: Network Delay Time, Cheapest Flights, Path with Minimum Effort.',
    ],
  },
  questions: rowsToQuestions('graphs', rows),
};

export default topic;
