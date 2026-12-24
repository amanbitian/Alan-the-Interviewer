from dsl import P, nums


def feed_ops(r):
    ops, n = [], 100
    for _ in range(r.randint(2, 16)):
        op = r.choice(["postTweet", "postTweet", "follow", "unfollow", "getNewsFeed", "getNewsFeed"])
        u = r.randint(1, 3)
        if op == "postTweet":
            n += 1
            ops.append([op, u, n])
        elif op == "getNewsFeed":
            ops.append([op, u])
        else:
            ops.append([op, u, r.choice([x for x in (1, 2, 3) if x != u])])
    return [ops]


P("kth-largest-element-in-a-stream", 2, "heap design", cls="KthLargest(k: int, nums: list[int]); add(val: int) -> int", title="K-th Largest in a Stream",
  gist="numbers keep arriving, and after each one you need the k-th largest number seen so far",
  text="Build a class KthLargest. It starts with a number k and a list of numbers. add takes one more number and returns the k-th largest of all numbers so far. Equal numbers count separately. The tests run a list of add operations and collect the results.",
  limits=["k is between 1 and 10,000", "The start list has at least k - 1 numbers, so add always has an answer", "Up to 20,000 calls of add"],
  ret="add returns the k-th largest number.",
  facts=[("Do equal numbers count separately?", "Yes. In 5, 5, 4 the second largest is 5."), ("Can the start list be empty?", "Yes, when k is 1.")],
  hints=["Do you have to keep all numbers for ever?", "Which of the numbers you keep do you want to reach quickly?"],
  trap=("Works when the start list has fewer than k numbers.", "What happens if you start with fewer numbers than k?"),
  follow=[("Why a min-heap and not a max-heap?", "You throw away the smallest of the top numbers, and that same number is the answer."),
          ("How would you support removing a number?", "Use a sorted structure, or mark removed numbers and clean them when they reach the top.")],
  vis=[[3, [4, 5, 8, 2], [["add", 3], ["add", 5], ["add", 10], ["add", 9], ["add", 4]]], [1, [], [["add", -3], ["add", -2]]], [2, [7], [["add", 1], ["add", 9]]]],
  edge=[[1, [5], [["add", 5]]], [2, [5, 5], [["add", 4], ["add", 6], ["add", 6]]], [3, [1, 1], [["add", 0], ["add", 2]]], [2, [0, -1], []]],
  rnd=lambda r: (lambda k: [k, nums(r, k - 1, 6, -9, 9), [["add", r.randint(-9, 9)] for _ in range(r.randint(1, 6))]])(r.randint(1, 4)),
  big="[3000, [r.randint(-10**6, 10**6) for _ in range(12000)], [['add', r.randint(-10**6, 10**6)] for _ in range(9000)]]",
  brute="""
class KthLargest:
    def __init__(self, k, nums):
        self.k, self.nums = k, list(nums)

    def add(self, val):
        self.nums.append(val)
        return sorted(self.nums, reverse=True)[self.k - 1]
""")

P("last-stone-weight", 2, "heap simulation", "last_stone_weight(stones: list[int]) -> int",
  gist="you always smash the two heaviest stones together, and need the weight of the last stone that is left",
  text="You are given the weights of some stones. In each round, take the two heaviest stones and smash them together. If they weigh the same, both are gone. If not, the lighter one is gone and the heavier one keeps only the difference. Return the weight of the last stone, or 0 if none is left.",
  limits=["1 to 20,000 stones", "Each weight is between 1 and 1,000,000"],
  ret="One number: the weight of the last stone, or 0.",
  facts=[("What if no stone is left?", "Return 0."), ("Can I choose which stones to smash?", "No, always the two heaviest.")],
  hints=["What do you need to find again and again?", "Which structure gives you the largest item quickly, even when items are added?"],
  trap=("Returns zero when no stone is left.", "What happens when the last two stones weigh the same?"),
  follow=[("What if you may choose the stones and want the smallest rest?", "That is a different problem: split the stones into two groups with sums as close as possible, with dynamic programming."),
          ("If the weights are small whole numbers, can you avoid the heap?", "Yes. Count the stones per weight and walk from the heaviest down.")],
  vis=[[[2, 7, 4, 1, 8, 1]], [[2, 2]], [[1]]], edge=[[[3, 3, 3]], [[10, 4]], [[5, 5, 5, 5]], [[9, 3, 2, 10]]], rnd=lambda r: [nums(r, 1, 8, 1, 15)],
  big="[[r.randint(1, 10**6) for _ in range(15000)]]",
  brute="""
def last_stone_weight(stones):
    stones = list(stones)
    while len(stones) > 1:
        a = max(stones)
        stones.remove(a)
        b = max(stones)
        stones.remove(b)
        if a != b:
            stones.append(a - b)
    return stones[0] if stones else 0
""")

P("k-closest-points-to-origin", 3, "heap math sorting", "k_closest(points: list[list[int]], k: int) -> list[list[int]]", mode="unordered",
  gist="you get a list of points and need the k points that are closest to the centre of the map",
  text="You are given a list of points [x, y] and a number k. Return the k points that are closest to the point (0, 0), in any order. Use the normal straight distance. The input is chosen so that there is no tie for the last place.",
  limits=["1 to 50,000 points", "Coordinates are between -10,000 and 10,000", "k is at least 1 and at most the number of points"],
  ret="A list of k points in any order.",
  facts=[("What about ties?", "There is never a tie that would make the answer unclear."), ("Does the order of the result matter?", "No.")],
  hints=["Do you need the exact distance to compare two points?", "Do you have to sort all points when k is small?"],
  trap=("Compares squared distances and avoids the square root.", "Do you really need the exact distance?"),
  follow=[("The points arrive as an endless stream. What do you do?", "Keep a heap with the k best points; the worst of them is on top."),
          ("Can you do better than sorting on average?", "Quickselect finds the k closest in linear time on average.")],
  vis=[[[[1, 3], [-2, 2]], 1], [[[3, 3], [5, -1], [-2, 4]], 2], [[[0, 0]], 1]], edge=[[[[1, 0], [0, 1]], 2], [[[0, 0], [9, 9], [-1, 0]], 1], [[[2, 2], [2, 2], [5, 5]], 2], [[[-3, -4], [1, 6], [0, 2]], 2]],
  rnd=lambda r: next([p, k] for _ in range(999) for p in [[[r.randint(-6, 6), r.randint(-6, 6)] for _ in range(r.randint(1, 7))]] for d in [sorted(x * x + y * y for x, y in p)]
                     for k in [r.randint(1, len(p))] if k == len(p) or d[k - 1] < d[k]),
  big="[[[i, 0] for i in r.sample(range(-20000, 0), 14000)], 5000]",
  brute="""
def k_closest(points, k):
    rest, out = list(points), []
    for _ in range(k):
        best = rest[0]
        for p in rest:
            if p[0] ** 2 + p[1] ** 2 < best[0] ** 2 + best[1] ** 2:
                best = p
        rest.remove(best)
        out.append(best)
    return out
""")

P("kth-largest-element-in-an-array", 3, "arrays heap sorting", "find_kth_largest(nums: list[int], k: int) -> int", title="K-th Largest Number in a List",
  gist="you get an unsorted list and need its k-th largest number without sorting everything",
  text="You are given a list of whole numbers and a number k. Return the k-th largest number. Equal numbers count separately, so in 5, 5, 4 the second largest is 5. Try to do better than sorting the whole list.",
  limits=["1 to 100,000 numbers", "k is at least 1 and at most the length of the list"],
  ret="One number.",
  facts=[("Do equal numbers count separately?", "Yes."), ("Can numbers be negative?", "Yes.")],
  hints=["You sort everything but use only one value. What work is wasted?", "How many numbers do you need to keep at any moment?"],
  trap=("Counts equal numbers separately.", "What is the second largest number in five, five, four?"),
  follow=[("How would you get linear time on average?", "Quickselect: choose a random pivot, split the list, and continue only in the part that holds the answer."),
          ("What is the worst case of that, and how do you avoid it?", "Quadratic with bad pivots. A random pivot makes it very unlikely; median of medians removes it.")],
  vis=[[[3, 2, 1, 5, 6, 4], 2], [[5, 5, 4], 2], [[1], 1]], edge=[[[1, 1, 1], 2], [[2, 1], 2], [[-1, -5, 0], 1], [[3, 2, 3, 1, 2, 4, 5, 5, 6], 4], [[7, 7, 8], 3]],
  rnd=lambda r: (lambda a: [a, r.randint(1, len(a))])(nums(r, 1, 9, -5, 9)), big="[[r.randint(-10**6, 10**6) for _ in range(20000)], 6000]",
  brute="""
def find_kth_largest(nums, k):
    nums = list(nums)
    for _ in range(k - 1):
        nums.remove(max(nums))
    return max(nums)
""")

P("task-scheduler", 3, "greedy heap hashing scheduling", "least_interval(tasks: list[str], n: int) -> int",
  gist="a machine must rest between two equal tasks, and you need the shortest time to finish all tasks",
  text="You are given a list of tasks, each named by a capital letter, and a number n. Each task takes one time unit. Between two tasks with the same letter there must be at least n other time units, in which the machine does other tasks or waits. You may choose the order. Return the smallest number of time units you need for all tasks.",
  limits=["1 to 50,000 tasks", "n is between 0 and 100"],
  ret="One number: the total time, with waiting time included.",
  facts=[("May I choose the order of the tasks?", "Yes, any order."), ("Does waiting time count?", "Yes, it is part of the total time.")],
  hints=["Which task causes the most trouble?", "Place the copies of that task first. What does the plan look like between them?"],
  trap=("Never returns less than the number of tasks, and counts letters that share the highest count.", "What happens when there are so many different tasks that no waiting is needed?"),
  follow=[("How would you return the order itself?", "Simulate with a max-heap of counts and a queue of tasks that are cooling down."),
          ("What if tasks take different times?", "The formula breaks. You need a simulation or a real scheduling method.")],
  vis=[[["A", "A", "A", "B", "B", "B"], 2], [["A", "A", "A", "B"], 2], [["A", "B", "C"], 5]], why=["A B wait A B wait A B"],
  edge=[[["A"], 3], [["A", "A", "A", "B", "B", "B"], 0], [["A", "A"], 3], [["A", "A", "B", "B", "C", "C", "D", "D"], 2], [["A", "A", "A", "B", "B", "B", "C", "C", "C", "D"], 2]],
  rnd=lambda r: [[r.choice("ABCD") for _ in range(r.randint(1, 9))], r.randint(0, 4)], big="[[r.choice('ABCDEFGHIJKLMNOPQRSTUVWXYZ') for _ in range(20000)] + ['A'] * 9000, 60]",
  brute="""
def least_interval(tasks, n):
    left = {t: tasks.count(t) for t in set(tasks)}
    ready = {t: 0 for t in left}
    time = 0
    while any(left.values()):
        free = [t for t in left if left[t] and ready[t] <= time]
        if free:
            t = max(free, key=lambda x: left[x])
            left[t] -= 1
            ready[t] = time + n + 1
        time += 1
    return time
""")

P("design-twitter", 4, "design heap hashing", title="Design a News Feed",
  cls="Twitter(); postTweet(user: int, tweet: int); follow(user: int, other: int); unfollow(user: int, other: int); getNewsFeed(user: int) -> list[int]",
  gist="you need to build a small social network in which each user sees the ten newest posts of the people they follow",
  text="Build a class Twitter. postTweet stores a post with its number. follow and unfollow change whom a user follows. getNewsFeed returns the numbers of the 10 newest posts by the user and by everyone the user follows, newest first. The tests run a list of operations and collect the results of getNewsFeed in order.",
  limits=["Up to 20,000 operations", "Every post has its own number", "Posts are made in the order of the operations"],
  ret="getNewsFeed returns a list with at most 10 post numbers, newest first. The other methods return nothing.",
  facts=[("Does a user see their own posts?", "Yes."), ("What if a user unfollows somebody they do not follow?", "Then nothing happens."), ("What if there are fewer than ten posts?", "Return the ones there are.")],
  hints=["How do you know which of two posts is newer?", "The posts of one user are already in order. How do you combine several ordered lists when you need only ten items?"],
  trap=("Shows the user's own posts and accepts an unfollow without a follow.", "What happens when somebody unfollows a person they never followed?"),
  follow=[("A user follows a hundred thousand people. What would you change?", "Prepare feeds when posts are written, and pull only the posts of very popular users when reading."),
          ("How would you delete a post?", "Mark it as deleted and skip it while you build the feed."),
          ("How would you load the next ten posts?", "Pass the time of the last post you have shown and continue with older posts only.")],
  vis=[[[["postTweet", 1, 5], ["getNewsFeed", 1], ["follow", 1, 2], ["postTweet", 2, 6], ["getNewsFeed", 1], ["unfollow", 1, 2], ["getNewsFeed", 1]]], [[["getNewsFeed", 7]]],
       [[["postTweet", 1, 9], ["postTweet", 1, 3], ["getNewsFeed", 1], ["getNewsFeed", 2]]]],
  edge=[[[["postTweet", 1, i] for i in range(12)] + [["getNewsFeed", 1]]], [[["unfollow", 1, 2], ["postTweet", 1, 4], ["getNewsFeed", 1]]],
        [[["follow", 1, 2], ["follow", 1, 2], ["postTweet", 2, 8], ["getNewsFeed", 1], ["unfollow", 1, 2], ["getNewsFeed", 1]]],
        [[["postTweet", 2, 20], ["postTweet", 1, 10], ["postTweet", 2, 21], ["follow", 1, 2], ["getNewsFeed", 1], ["getNewsFeed", 2]]]],
  rnd=feed_ops,
  big="[[['follow', 1, u] for u in range(2, 40)] + [['postTweet', r.randint(1, 40), i] for i in range(9000)] + [['getNewsFeed', 1] for _ in range(3000)]]",
  brute="""
class Twitter:
    def __init__(self):
        self.log, self.pairs = [], []

    def postTweet(self, user, tweet):
        self.log.append((user, tweet))

    def follow(self, user, other):
        if (user, other) not in self.pairs:
            self.pairs.append((user, other))

    def unfollow(self, user, other):
        self.pairs = [p for p in self.pairs if p != (user, other)]

    def getNewsFeed(self, user):
        mine = [t for u, t in self.log if u == user or (user, u) in self.pairs]
        return mine[::-1][:10]
""")

P("find-median-from-data-stream", 4, "heap design", cls="MedianFinder(); addNum(num: int); findMedian() -> float", title="Median of a Growing Stream", mode="exact",
  gist="numbers keep arriving, and at any moment you must be able to tell the median quickly",
  text="Build a class MedianFinder. addNum adds one number. findMedian returns the median of all numbers so far. With an even count, the median is the average of the two middle numbers. The tests run a list of operations and collect the results of findMedian in order.",
  limits=["Up to 50,000 operations", "findMedian is only called after at least one number was added", "Numbers are between -100,000 and 100,000"],
  ret="findMedian returns a number, which can end in point five. addNum returns nothing.",
  facts=[("What is the median of an even count of numbers?", "The average of the two middle numbers."), ("Can findMedian be called before any number?", "No."), ("Do the numbers arrive in order?", "No, any order is possible.")],
  hints=["Which numbers do you need to answer the question?", "Split the numbers into a lower and an upper half. What do you need quickly from each half?"],
  trap=("Keeps both halves the same size, or one number apart.", "How do you keep the two halves balanced after each new number?"),
  follow=[("All numbers are between zero and one hundred. Can you do better?", "Keep one counter per value and walk to the middle, so adding takes constant time."),
          ("How would you find the median of only the last thousand numbers?", "Use a sorted structure or two heaps with delayed removal, and drop the oldest number each time."),
          ("The stream is spread over many machines. What is possible?", "Exact is expensive, so use a summary such as a t-digest, which can be combined.")],
  vis=[[[["addNum", 5], ["addNum", 2], ["findMedian"], ["addNum", 9], ["findMedian"]]], [[["addNum", 1], ["findMedian"]]], [[["addNum", -1], ["addNum", -2], ["findMedian"]]]],
  edge=[[[["addNum", 4], ["addNum", 4], ["findMedian"], ["addNum", 4], ["findMedian"]]], [[["addNum", 1], ["addNum", 2], ["addNum", 3], ["findMedian"], ["addNum", 4], ["findMedian"]]],
        [[["addNum", 3], ["addNum", 2], ["addNum", 1], ["findMedian"], ["addNum", 0], ["findMedian"]]], [[["addNum", 0], ["addNum", 1000], ["findMedian"], ["addNum", -1000], ["findMedian"]]]],
  rnd=lambda r: [[op for i in range(r.randint(1, 8)) for op in ([["addNum", r.randint(-9, 9)]] + [["findMedian"]] * (r.random() < .6))]],
  big="[[op for i in range(6000) for op in (['addNum', r.randint(-10**5, 10**5)], ['findMedian'])]]",
  brute="""
class MedianFinder:
    def __init__(self):
        self.a = []

    def addNum(self, num):
        self.a.append(num)

    def findMedian(self):
        s = sorted(self.a)
        n = len(s)
        return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2
""",
  wrong=[("Uses only the last added numbers without sorting.", "class MedianFinder:\n    def __init__(self):\n        self.a = []\n    def addNum(self, num):\n        self.a.append(num)\n    def findMedian(self):\n        n = len(self.a)\n        return self.a[n // 2] if n % 2 else (self.a[n // 2 - 1] + self.a[n // 2]) / 2"),
         ("Takes only one middle number when the count is even.", "        return (-self.small[0] + self.large[0]) / 2", "        return -self.small[0]"),
         ("Adds to one half without moving the number through the other one.", "        heapq.heappush(self.small, -num)\n        heapq.heappush(self.large, -heapq.heappop(self.small))\n        if len(self.large) > len(self.small):\n            heapq.heappush(self.small, -heapq.heappop(self.large))",
          "        if len(self.small) <= len(self.large):\n            heapq.heappush(self.small, -num)\n        else:\n            heapq.heappush(self.large, num)")])
