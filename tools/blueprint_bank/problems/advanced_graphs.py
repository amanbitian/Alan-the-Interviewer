from dsl import P, word


def trip(r):
    """Tickets of a random walk from JFK, so that a full trip always exists."""
    ports = ["JFK", *r.sample(["ATL", "BER", "KUL", "SFO", "ZRH"], r.randint(1, 3))]
    route = ["JFK"]
    for _ in range(r.randint(1, 7)):
        route.append(r.choice([p for p in ports if p != route[-1]]))
    tickets = [list(t) for t in zip(route, route[1:])]
    r.shuffle(tickets)
    return [tickets]


def network(r):
    n = r.randint(1, 6)
    ways = {(a, b): r.randint(1, 9) for a in range(1, n + 1) for b in range(1, n + 1) if a != b and r.random() < .45}
    return [[[a, b, t] for (a, b), t in ways.items()], n, r.randint(1, n)]


def water(r):
    n = r.randint(1, 4)
    a = r.sample(range(n * n), n * n)
    return [[a[i * n:i * n + n] for i in range(n)]]


def alien(r):
    letters = r.sample("abcde", r.randint(1, 4))
    words = [word(r, 1, 4, "".join(letters)) for _ in range(r.randint(1, 7))]
    if r.random() < .65:
        words.sort(key=lambda w: [letters.index(c) for c in w])
    return [words]


def flights(r):
    n = r.randint(2, 6)
    src, dst = r.sample(range(n), 2)
    return [n, [[a, b, r.randint(1, 30)] for a in range(n) for b in range(n) if a != b and r.random() < .5], src, dst, r.randint(0, n - 1)]


P("reconstruct-itinerary", 5, "graphs dfs", "find_itinerary(tickets: list[list[str]]) -> list[str]", title="Rebuild a Trip From Its Tickets",
  gist="you get a pile of mixed flight tickets and need the one trip that uses all of them",
  text="You are given a list of flight tickets. Each ticket is a pair [from, to] of airport codes. The trip starts at JFK and uses every ticket exactly once. Return the airports in the order of the trip. If several trips are possible, return the one that comes first in alphabetical order when you compare them airport by airport. The tests always have at least one valid trip.",
  limits=["1 to 5,000 tickets", "Airport codes have three capital letters", "The same ticket can appear more than once"],
  ret="The list of airports, one more than the number of tickets.",
  facts=[("Can the same ticket appear twice?", "Yes, and then you must fly it twice."), ("What if several trips are possible?", "Return the first one in alphabetical order."), ("Does a valid trip always exist?", "Yes.")],
  hints=["What goes wrong if you always fly to the first airport in the alphabet?", "If you are stuck at an airport, where in the trip must that airport be?"],
  trap=("Handles dead ends: writes an airport down only when all its tickets are used.", "What happens when the first choice in the alphabet leads to a dead end?"),
  follow=[("How would you check that a full trip exists at all?", "Compare for each airport the tickets in and out. Only the start may have one more out and only the end one more in, and all tickets must be connected."),
          ("How would you avoid deep recursion?", "Keep your own stack of airports and take the top one off when it has no tickets left.")],
  vis=[[[["JFK", "KUL"], ["JFK", "NRT"], ["NRT", "JFK"]]], [[["MUC", "LHR"], ["JFK", "MUC"], ["SFO", "SJC"], ["LHR", "SFO"]]], [[["JFK", "ATL"], ["ATL", "JFK"], ["JFK", "SFO"]]]],
  why=["KUL comes first in the alphabet, but it is a dead end."],
  edge=[[[["JFK", "AAA"]]], [[["JFK", "ATL"], ["ATL", "JFK"], ["JFK", "ATL"], ["ATL", "JFK"]]], [[["JFK", "SFO"], ["JFK", "ATL"], ["SFO", "ATL"], ["ATL", "JFK"], ["ATL", "SFO"]]], [[["JFK", "AAA"], ["JFK", "BBB"], ["BBB", "CCC"], ["CCC", "JFK"]]]],
  rnd=trip, big="""
ports = ['JFK'] + [a + b + c for a in 'ABC' for b in 'DEFG' for c in 'HI']
route = ['JFK']
for _ in range(4000):
    route.append(r.choice([p for p in ports if p != route[-1]]))
tickets = [list(t) for t in zip(route, route[1:])]
r.shuffle(tickets)
args = [tickets]
""",
  brute="""
def find_itinerary(tickets):
    tickets = sorted(tickets)

    def go(route, left):
        if not left:
            return route
        for i, (a, b) in enumerate(left):
            if a == route[-1]:
                found = go(route + [b], left[:i] + left[i + 1:])
                if found:
                    return found

    return go(["JFK"], tickets)
""",
  wrong=[("Always flies to the first airport in the alphabet and stops at a dead end.", "def find_itinerary(tickets):\n    left, route = sorted(tickets), [\"JFK\"]\n    while True:\n        t = next((t for t in left if t[0] == route[-1]), None)\n        if not t:\n            return route\n        left.remove(t)\n        route.append(t[1])"),
         ("Forgets to turn the route around at the end.", "    return route[::-1]", "    return route")])

P("min-cost-to-connect-all-points", 4, "graphs heap greedy", "min_cost_connect_points(points: list[list[int]]) -> int", title="Cheapest Cable Network",
  gist="you get points on a map and need the least cable that connects all of them",
  text="You are given points on a map as [x, y]. A cable between two points runs only along the two directions of the map, so its length is the difference in x plus the difference in y. Return the smallest total length of cable that connects all points, directly or through other points.",
  limits=["1 to 1,000 points", "Coordinates are between -1,000,000 and 1,000,000"],
  ret="The smallest total length.",
  facts=[("Can two points be at the same place?", "Yes, connecting them costs nothing."), ("Must every pair have its own cable?", "No, they may be connected through other points."), ("What about a single point?", "It costs 0.")],
  hints=["How many cables do you need at least for all points?", "If some points are already connected, which point would you add next?"],
  third="Grow one connected group. In each step, add the outside point that is cheapest to reach from any point of the group.",
  trap=("Measures the distance to the whole group, not to the first point.", "What exactly does the saved distance of an outside point mean?"),
  follow=[("What changes when only some connections are allowed?", "Sort the allowed connections by length and add each one that joins two groups. Union-find tells you if it does."),
          ("One new point arrives. Do you start again?", "Only the old network's cables and the cables to the new point can be used in the best new network, so you can work with that small set.")],
  vis=[[[[0, 0], [2, 2], [3, 10], [5, 2], [7, 0]]], [[[0, 0]]], [[[0, 0], [1, 1], [1, 0]]]], edge=[[[[3, 3], [3, 3]]], [[[0, 0], [0, 5], [0, 9], [0, 2]]], [[[-5, -5], [5, 5]]], [[[0, 0], [10, 0], [0, 10], [10, 10], [5, 5]]]],
  rnd=lambda r: [[[r.randint(-6, 6), r.randint(-6, 6)] for _ in range(r.randint(1, 7))]], big="[[[r.randint(-10**6, 10**6), r.randint(-10**6, 10**6)] for _ in range(700)]]",
  brute="""
def min_cost_connect_points(points):
    # Take the shortest cable that joins two groups, again and again.
    groups, total = [{i} for i in range(len(points))], 0
    while len(groups) > 1:
        cost, a, b = min((abs(points[i][0] - points[j][0]) + abs(points[i][1] - points[j][1]), x, y)
                         for x in range(len(groups)) for y in range(x) for i in groups[x] for j in groups[y])
        total += cost
        groups[b] |= groups.pop(a)
    return total
""",
  wrong=[("Uses the distance to the first point, not to the group.", "min(dist[j], abs(x - a) + abs(y - b))", "min(dist[j], dist[i] + abs(x - a) + abs(y - b))"),
         ("Connects the points in the order of the list.", "def min_cost_connect_points(points):\n    return sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in zip(points, points[1:]))")])

P("network-delay-time", 3, "graphs heap", "network_delay_time(times: list[list[int]], n: int, k: int) -> int", title="When Does Everyone Get the Signal",
  gist="a signal starts at one computer in a network, and you need the time until all computers have it",
  text="A network has n computers with the numbers 1 to n. Each entry [a, b, t] is a one-way line: a signal from computer a reaches computer b after t milliseconds. Computer k sends a signal, and every computer passes it on at once. Return the time until all computers have the signal, or -1 if some computer never gets it.",
  limits=["1 to 2,000 computers", "0 to 20,000 lines, and at most one line from one computer to another", "Times are between 1 and 1,000"],
  ret="The time in milliseconds, or -1.",
  facts=[("Do the lines work both ways?", "No, only from the first computer to the second."), ("Can a time be zero or negative?", "No, it is at least 1."), ("What if a computer never gets the signal?", "Return -1.")],
  hints=["On which way does the signal reach a computer first?", "Which computer gets the signal next, if you know all signals on their way?"],
  third="The signal reaches each computer on its shortest way. Find all shortest times from the start, and take the largest one.",
  trap=("Skips a computer that is already done, and returns minus 1 when one is never reached.", "The same computer can wait in the heap several times. How do you handle that?"),
  follow=[("What if a line could have a negative time?", "Then this approach can be wrong. Bellman-Ford goes over all lines again and again and can handle it."),
          ("How would you show the way of the signal to one computer?", "Store for each computer from where it got its best time, and walk back.")],
  vis=[[[[2, 1, 1], [2, 3, 1], [3, 4, 1]], 4, 2], [[[1, 2, 1]], 2, 2], [[[1, 2, 5], [1, 3, 1], [3, 2, 1]], 3, 1]], edge=[[[], 1, 1], [[], 2, 1], [[[1, 2, 1], [2, 1, 3]], 2, 2], [[[1, 2, 1], [2, 3, 2], [1, 3, 9], [3, 4, 1], [1, 4, 3]], 4, 1], [[[1, 2, 9], [1, 3, 1], [3, 4, 1], [4, 2, 1], [2, 5, 1]], 5, 1]],
  rnd=network, big="[[[i, i + 1, 1] for i in range(1, 2000)] + [[a, b, 900 + (a * b) % 97] for a in range(1, 2001) for b in ((a * 7) % 2000 + 1, (a * 13 + 5) % 2000 + 1, (a * 31 + 2) % 2000 + 1) if b not in (a, a + 1)], 2000, 1]",
  brute="""
def network_delay_time(times, n, k):
    best = {k: 0}
    for _ in range(n):
        for a, b, t in times:
            if a in best:
                best[b] = min(best.get(b, best[a] + t), best[a] + t)
    return max(best.values()) if len(best) == n else -1
""",
  wrong=[("Counts lines and not time: a plain queue in place of a heap.", "heapq.heappop(heap)", "heap.pop(0)"),
         ("Uses the lines in both directions.", "        graph[a].append((b, t))", "        graph[a].append((b, t))\n        graph[b].append((a, t))")])

P("swim-in-rising-water", 5, "graphs heap binary_search matrix", "swim_in_water(grid: list[list[int]]) -> int", title="Swim Across While the Water Rises",
  gist="water rises over a landscape, and you need the first moment when you can swim from one corner to the opposite one",
  text="You are given the heights of a square landscape as a grid. At time t the water is t high everywhere. You can swim from a cell to the cell above, below, left or right when both cells are not higher than t. Swimming takes no time. You start in the top left corner. Return the earliest time when you can reach the bottom right corner.",
  limits=["The grid has 1 to 100 rows and as many columns", "All heights are different, from 0 up to the number of cells minus 1"],
  ret="The earliest time.",
  facts=[("Does swimming take time?", "No, you only wait for the water."), ("Can I swim diagonally?", "No, only up, down, left and right."), ("Can the start cell be higher than 0?", "Yes, then you wait there first.")],
  hints=["What decides how long one certain way takes?", "Out of all cells you could enter next, which one would you take first?"],
  third="The cost of a way is its highest cell, because you must wait for the water to reach it. Always go on from the way with the lowest cost.",
  trap=("Takes the maximum along the way and does not add the heights.", "What is the cost of a way with the heights 3, 9 and 5?"),
  follow=[("How would you solve it with binary search?", "Guess the time and test with a simple search if there is a way. If it works at one time, it works at every later time."),
          ("What if you need the answer for many pairs of cells?", "Add the cells in the order of their height with union-find. Two cells are connected from the moment their groups join.")],
  vis=[[[[0, 2], [1, 3]]], [[[0, 1, 2], [8, 7, 3], [6, 5, 4]]], [[[0]]]], edge=[[[[3, 2], [0, 1]]], [[[0, 3], [2, 1]]], [[[8, 1, 2], [7, 6, 3], [0, 5, 4]]], [[[0, 1, 2, 3, 4], [24, 23, 22, 21, 5], [12, 13, 14, 15, 16], [11, 17, 18, 19, 20], [10, 9, 8, 7, 6]]]],
  rnd=water, big="(lambda a: [[a[i * 90:i * 90 + 90] for i in range(90)]])(r.sample(range(8100), 8100))",
  brute="""
def swim_in_water(grid):
    n, t = len(grid), 0
    while True:
        seen = {(0, 0)} if grid[0][0] <= t else set()
        todo = list(seen)
        for r, c in todo:
            for y, x in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
                if 0 <= y < n and 0 <= x < n and (y, x) not in seen and grid[y][x] <= t:
                    seen.add((y, x))
                    todo.append((y, x))
        if (n - 1, n - 1) in seen:
            return t
        t += 1
""",
  wrong=[("Adds the heights.", "max(cost, grid[nr][nc])", "cost + grid[nr][nc]"),
         ("Walks only right and down.", "((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1))", "((r + 1, c), (r, c + 1))")])

P("alien-dictionary", 5, "graphs topological_sort strings", "alien_order(words: list[str]) -> str", title="Letter Order of an Unknown Language",
  gist="you get words sorted by an unknown alphabet and need to find the order of its letters",
  text="A language uses small letters, but in an unknown order. You are given a list of its words, sorted by that order like in a dictionary. Return a text with every letter that appears in the words exactly once, in an order that fits the list. If several orders fit, any of them is fine. If no order fits, return an empty text. The test checks your order and shows \"valid order\", \"no order\" for an empty text, or what is wrong.",
  limits=["1 to 1,000 words", "Words have 1 to 100 small letters"],
  ret="A text with each letter once, or an empty text.",
  facts=[("What if several orders fit?", "Return any of them."), ("Which word comes first, a word or its own beginning?", "The shorter one, as in a normal dictionary."), ("Which letters belong in the answer?", "Every letter that appears in a word, also if you know nothing about its place.")],
  hints=["What can you learn from two words that stand next to each other?", "You now have rules such as this letter before that one. What do they form together?"],
  trap=("Uses only the first difference of two words, and sees that a longer word may not stand before its own beginning.", "What does the list tell you when one word is the beginning of the other?"),
  follow=[("How would you tell if only one order is possible?", "At every step exactly one letter must be free."),
          ("How would you explain to a user why no order fits?", "Show the circle of rules, with the two words that each rule came from.")],
  vis=[[["wrt", "wrf", "er", "ett", "rftt"]], [["z", "x", "z"]], [["z"]]], edge=[[["abc", "ab"]], [["ab", "abc"]], [["ab", "ab"]], [["ac", "ab", "zc", "zb"]], [["ab", "adc", "b", "da"]]],
  rnd=alien, big="""
order = 'qwertyuiopasdfghjklzxcvbnm'
words = [''.join(r.choice(order) for _ in range(r.randint(20, 60))) for _ in range(1000)]
args = [sorted(words, key=lambda w: [order.index(c) for c in w])]
""",
  adapter=(["words"], """
def run_alien_order(words):
    order = alien_order(list(words))
    if not order:
        return "no order"
    if sorted(order) != sorted({ch for w in words for ch in w}):
        return "wrong: the order must hold every letter of the words exactly once"
    place = {ch: i for i, ch in enumerate(order)}
    for a, b in zip(words, words[1:]):
        if [place[ch] for ch in a] > [place[ch] for ch in b]:
            return f"wrong: with this order, {b} comes before {a}"
    return "valid order"
""", """
function runAlienOrder(words) {
  const order = alienOrder([...words]);
  if (!order) return "no order";
  const letters = new Set(words.join("")), place = new Map([...order].map((ch, i) => [ch, i]));
  if (order.length !== letters.size || place.size !== letters.size || [...letters].some((ch) => !place.has(ch)))
    return "wrong: the order must hold every letter of the words exactly once";
  for (let i = 1; i < words.length; i++) {
    const a = words[i - 1], b = words[i];
    let k = 0;
    while (k < a.length && k < b.length && a[k] === b[k]) k++;
    if (k < a.length && (k === b.length || place.get(a[k]) > place.get(b[k]))) return `wrong: with this order, ${b} comes before ${a}`;
  }
  return "valid order";
}
"""),
  brute="""
from itertools import permutations


def alien_order(words):
    for order in permutations(sorted({ch for w in words for ch in w})):
        keys = [[order.index(ch) for ch in w] for w in words]
        if keys == sorted(keys):
            return "".join(order)
    return ""
""",
  js="""
function alienOrder(words) {
  const after = new Map([...words.join("")].map((ch) => [ch, new Set()]));
  const need = new Map([...after.keys()].map((ch) => [ch, 0]));
  for (let i = 1; i < words.length; i++) {
    const a = words[i - 1], b = words[i];
    let k = 0;
    while (k < a.length && k < b.length && a[k] === b[k]) k++;
    if (k === b.length && a.length > b.length) return "";
    if (k < a.length && k < b.length && !after.get(a[k]).has(b[k])) { after.get(a[k]).add(b[k]); need.set(b[k], need.get(b[k]) + 1); }
  }
  const queue = [...need.keys()].filter((ch) => !need.get(ch));
  for (const ch of queue) for (const next of after.get(ch)) { need.set(next, need.get(next) - 1); if (!need.get(next)) queue.push(next); }
  return queue.length === need.size ? queue.join("") : "";
}
""",
  wrong=[("Does not see that a longer word may not stand before its own beginning.", "            if len(a) > len(b):\n                return \"\"", "            pass"),
         ("Returns a part of the order when the rules form a circle.", "    return \"\".join(order) if len(order) == len(need) else \"\"", "    return \"\".join(order)"),
         ("Uses every difference and not only the first one.", "                break\n", "")])

P("cheapest-flights-within-k-stops", 4, "graphs dynamic_programming", "find_cheapest_price(n: int, flights: list[list[int]], src: int, dst: int, k: int) -> int", title="Cheapest Trip With Few Stops",
  gist="you need the cheapest flight connection between two cities with only a limited number of stops",
  text="There are n cities with the numbers 0 to n - 1. Each entry [a, b, price] is a flight from city a to city b. Return the lowest total price from city src to city dst with at most k stops on the way, or -1 if there is no such trip. A direct flight has 0 stops.",
  limits=["2 to 200 cities", "0 to 5,000 flights, and at most one flight from one city to another", "Prices are between 1 and 10,000", "k is between 0 and the number of cities minus 1"],
  ret="The lowest price, or -1.",
  facts=[("Does a direct flight have a stop?", "No, it has 0 stops."), ("Do flights work both ways?", "No, only from the first city to the second."), ("Can the start and the goal be the same city?", "No.")],
  hints=["At most how many flights are allowed with k stops?", "What if you know the best price to every city with one flight less?"],
  trap=("Works from a copy of the old prices, so one round adds only one flight.", "How do you make sure that one round does not use two flights?"),
  follow=[("Why does the usual Dijkstra fail here?", "It keeps only the cheapest way to a city. That way can have too many stops and hide a valid one."),
          ("How would you also return the cities of the trip?", "Store for each round and city where the best price came from, and walk back.")],
  vis=[[3, [[0, 1, 100], [1, 2, 100], [0, 2, 500]], 0, 2, 1], [3, [[0, 1, 100], [1, 2, 100], [0, 2, 500]], 0, 2, 0], [2, [], 0, 1, 1]],
  edge=[[4, [[0, 1, 1], [1, 2, 1], [2, 3, 1], [0, 2, 5]], 0, 3, 1], [2, [[1, 0, 5]], 0, 1, 1], [4, [[0, 1, 1], [1, 2, 1], [2, 3, 1]], 0, 3, 1], [3, [[0, 1, 2], [1, 0, 2], [1, 2, 9]], 0, 2, 2], [5, [[0, 1, 5], [1, 2, 5], [0, 3, 2], [3, 1, 2], [1, 4, 1], [4, 2, 1]], 0, 2, 2]],
  rnd=flights, big="[100, [[a, b, r.randint(1, 10000)] for a in range(100) for b in range(100) if a != b and r.random() < 0.4], 0, 99, 25]",
  brute="""
def find_cheapest_price(n, flights, src, dst, k):
    def go(city, left):
        if city == dst:
            return 0
        if left == 0:
            return float("inf")
        return min((price + go(b, left - 1) for a, b, price in flights if a == city), default=float("inf"))

    best = go(src, k + 1)
    return best if best < float("inf") else -1
""",
  wrong=[("Reads the new prices, so one round can use several flights.", "price[a] + cost", "new[a] + cost"),
         ("Allows one flight too few.", "for _ in range(k + 1):", "for _ in range(k):")])
