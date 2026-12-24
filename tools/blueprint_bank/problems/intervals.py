from dsl import P


def spans(r, low, high, top=14):
    out = []
    for _ in range(r.randint(low, high)):
        a = r.randint(0, top)
        out.append([a, a + r.randint(1, 5)])
    return out


def apart(r):
    out, at = [], 0
    for _ in range(r.randint(0, 5)):
        a = at + r.randint(1, 3)
        at = a + r.randint(0, 3)
        out.append([a, at])
    return out


P("insert-interval", 3, "arrays intervals", "insert(intervals: list[list[int]], extra: list[int]) -> list[list[int]]",
  gist="you get a sorted list of time ranges that do not overlap, and need to add one more and merge where needed",
  text="You are given a list of intervals [start, end]. They are sorted by start and do not touch or overlap. Add one new interval. If it overlaps or touches others, merge them into one. Return the new list, still sorted and without overlaps. Aim for linear time.",
  limits=["0 to 50,000 intervals", "The start of an interval is never after its end"],
  ret="A sorted list of intervals.",
  facts=[("Do touching intervals count as overlapping?", "Yes. 1 to 2 and 2 to 5 become 1 to 5."), ("Can the list be empty?", "Yes. Then return only the new interval.")],
  hints=["Which intervals stay exactly as they are?", "Split the list into three groups, compared with the new interval. Which groups?"],
  trap=("Handles an empty list and a new interval at the very start or end.", "What happens when the new interval comes before all the others?"),
  follow=[("Can binary search help?", "It finds the first overlap fast, but building the new list still takes linear time."),
          ("You must add thousands of intervals one by one. What would you change?", "Collect and merge them in one go, or use a balanced tree of intervals.")],
  vis=[[[[1, 3], [6, 9]], [2, 5]], [[[1, 2], [3, 5], [6, 7], [8, 10], [12, 16]], [4, 8]], [[], [5, 7]]],
  edge=[[[[3, 5]], [1, 2]], [[[3, 5]], [6, 8]], [[[1, 5]], [2, 3]], [[[1, 2], [4, 5]], [2, 4]], [[[2, 3], [5, 6]], [0, 9]]],
  rnd=lambda r: [apart(r), (lambda a: [a, a + r.randint(0, 6)])(r.randint(0, 18))], big="[[[4 * i, 4 * i + 2] for i in range(15000)], [20001, 40001]]",
  brute="""
def insert(intervals, extra):
    todo, out = intervals + [extra], []
    while todo:
        cur = todo.pop()
        for other in todo:
            if cur[0] <= other[1] and other[0] <= cur[1]:
                todo.remove(other)
                todo.append([min(cur[0], other[0]), max(cur[1], other[1])])
                break
        else:
            out.append(cur)
    return sorted(out)
""",
  wrong=[("Does not merge intervals that only touch.", "intervals[i][0] <= new[1]", "intervals[i][0] < new[1]"),
         ("Takes the end of the last overlap, even when the new one ends later.", "max(new[1], intervals[i][1])", "intervals[i][1]"),
         ("Drops the intervals after the new one.", "    return out + intervals[i:]", "    return out")])

P("merge-intervals", 3, "arrays intervals sorting", "merge(intervals: list[list[int]]) -> list[list[int]]", title="Merge Intervals",
  gist="you get a list of time ranges in any order and need to join the ones that overlap",
  text="You are given a list of intervals [start, end] in any order. Join all intervals that overlap or touch, and return the result sorted by start, without overlaps.",
  limits=["1 to 50,000 intervals", "The start of an interval is never after its end"],
  ret="A list of intervals sorted by start.",
  facts=[("Do touching intervals count as overlapping?", "Yes. 1 to 4 and 4 to 5 become 1 to 5."), ("Is the input sorted?", "No, the intervals come in any order.")],
  hints=["Which order would make the overlaps easy to see?", "After sorting, with which earlier interval can the next one overlap?"],
  trap=("Keeps the larger end when one interval lies inside another.", "What happens when one interval lies completely inside another one?"),
  follow=[("The intervals arrive one at a time. How would you keep the merged list?", "Keep it sorted and use binary search to find the overlaps for each new one."),
          ("How would you find the free times between them?", "Merge first. The gaps between neighbours are the free times.")],
  vis=[[[[1, 3], [2, 6], [8, 10]]], [[[1, 4], [4, 5]]], [[[5, 6], [1, 2]]]], edge=[[[[1, 4]]], [[[1, 4], [2, 3]]], [[[1, 10], [2, 3], [4, 5]]], [[[1, 4], [0, 4]]], [[[1, 4], [0, 0]]], [[[2, 3], [2, 3]]]],
  rnd=lambda r: [spans(r, 1, 6)], big="[[[a, a + r.randint(0, 40)] for a in (r.randint(0, 10**6) for _ in range(12000))]]",
  brute="""
def merge(intervals):
    points = sorted({p for i in intervals for p in i})
    out = []
    for a in points:
        for b in reversed(points):
            # [a, b] is a joined block when every step inside is covered and nothing sticks out.
            if b >= a and any(i[0] == a for i in intervals) and all(i[1] < a or i[0] > b or (a <= i[0] and i[1] <= b) for i in intervals):
                steps = [p for p in points if a <= p <= b]
                if all(any(i[0] <= x and y <= i[1] for i in intervals) for x, y in zip(steps, steps[1:])):
                    out.append([a, b])
                    break
    return out
""",
  wrong=[("Forgets to sort.", "    intervals.sort()\n", ""),
         ("Takes the end of the later interval, even when it is smaller.", "max(out[-1][1], end)", "end"),
         ("Does not join intervals that only touch.", "if start <= out[-1][1]:", "if start < out[-1][1]:")])

P("non-overlapping-intervals", 3, "arrays intervals greedy sorting", "erase_overlap_intervals(intervals: list[list[int]]) -> int",
  gist="you get a list of time ranges and need to remove as few as possible so that none of the others overlap",
  text="You are given a list of intervals [start, end]. Return the smallest number of intervals you have to remove so that the rest do not overlap. Intervals that only touch do not overlap.",
  limits=["1 to 50,000 intervals", "The start of an interval is always before its end"],
  ret="One number: how many intervals to remove.",
  facts=[("Do touching intervals overlap?", "No. 1 to 2 and 2 to 3 are fine together."), ("Is the input sorted?", "No.")],
  hints=["Turn it around: what do you want to keep as many as possible of?", "If you may keep one of several overlapping intervals, which one leaves the most room?"],
  trap=("Prefers the interval that ends first, not the one that starts first.", "What happens with one very long interval that starts first?"),
  follow=[("What if each interval has a value and you want to keep the most value?", "Sort by end and use dynamic programming with binary search for the last interval that fits."),
          ("How would you return the intervals you remove?", "Collect them in the branch where you count a removal.")],
  vis=[[[[1, 2], [2, 3], [3, 4], [1, 3]]], [[[1, 2], [1, 2], [1, 2]]], [[[1, 2], [2, 3]]]], edge=[[[[1, 9]]], [[[1, 100], [2, 3], [4, 5]]], [[[1, 5], [2, 3], [3, 4], [4, 6]]], [[[0, 2], [1, 3], [2, 4], [3, 5]]]],
  rnd=lambda r: [spans(r, 1, 7, 10)], big="[[[a, a + r.randint(1, 60)] for a in (r.randint(0, 10**5) for _ in range(6000))]]",
  brute="""
def erase_overlap_intervals(intervals):
    a = sorted(intervals)
    best = [1] * len(a)
    for i in range(len(a)):
        for j in range(i):
            if a[j][1] <= a[i][0]:
                best[i] = max(best[i], best[j] + 1)
    return len(a) - max(best)
""",
  wrong=[("Sorts by start and keeps the first one.", "intervals.sort(key=lambda x: x[1])", "intervals.sort()"),
         ("Treats touching intervals as overlapping.", "if start >= last_end:", "if start > last_end:")])

P("meeting-rooms", 1, "arrays intervals sorting", "can_attend_meetings(meetings: list[list[int]]) -> bool", title="Attend All Meetings",
  gist="you get a list of meetings and need to say whether one person can go to all of them",
  text="You are given a list of meetings [start, end]. Return true if one person can attend all of them, so no two meetings overlap. A meeting may start at the moment another one ends.",
  limits=["0 to 50,000 meetings", "The start of a meeting is always before its end"],
  ret="True or false.",
  facts=[("May a meeting start when another one ends?", "Yes, that is no overlap."), ("Can the list be empty?", "Yes, then the answer is true.")],
  hints=["Which order makes overlaps easy to see?", "After sorting, which meetings do you have to compare?"],
  trap=("Accepts back to back meetings and an empty list.", "What happens when one meeting ends exactly when the next one starts?"),
  follow=[("How would you find how many rooms are needed?", "Sort by start and keep the end times of the running meetings in a min-heap."),
          ("How would you list all pairs that overlap?", "Sort by start and compare each meeting with the following ones until one starts after it ends.")],
  vis=[[[[0, 30], [5, 10], [15, 20]]], [[[7, 10], [2, 4]]], [[[1, 5], [5, 8]]]], edge=[[[]], [[[3, 4]]], [[[1, 2], [1, 2]]], [[[1, 10], [3, 4]]], [[[6, 8], [1, 3], [2, 7]]]],
  rnd=lambda r: [spans(r, 0, 4, 25)], big="args = [[[3 * i, 3 * i + 3] for i in range(12000)]]\nr.shuffle(args[0])",
  brute="""
def can_attend_meetings(meetings):
    for i in range(len(meetings)):
        for j in range(i):
            a, b = meetings[i], meetings[j]
            if a[0] < b[1] and b[0] < a[1]:
                return False
    return True
""",
  wrong=[("Compares neighbours without sorting.", "    meetings.sort()\n", ""),
         ("Treats back to back meetings as an overlap.", "if b[0] < a[1]:", "if b[0] <= a[1]:")])

P("meeting-rooms-ii", 3, "arrays intervals sorting heap", "min_meeting_rooms(meetings: list[list[int]]) -> int", title="Meeting Rooms Needed",
  gist="you get a list of meetings and need the smallest number of rooms so that all of them can take place",
  text="You are given a list of meetings [start, end]. Return the smallest number of rooms you need so that every meeting has a room for its whole time. A room is free again at the moment a meeting ends.",
  limits=["0 to 50,000 meetings", "The start of a meeting is always before its end"],
  ret="One number: how many rooms.",
  facts=[("Can a room be used again at the moment a meeting ends?", "Yes."), ("Can the list be empty?", "Yes, then you need 0 rooms.")],
  hints=["At which moments can the number of used rooms go up?", "When a meeting starts, which room is the most likely to be free?"],
  trap=("Uses a room again at the exact moment when it becomes free.", "What happens when one meeting starts exactly when another one ends?"),
  follow=[("How would you say which meeting gets which room?", "Keep the room number next to the end time in the heap."),
          ("Can you solve it without a heap?", "Yes. Sort all starts and all ends, walk through both, and count up at a start and down at an end.")],
  vis=[[[[0, 30], [5, 10], [15, 20]]], [[[7, 10], [2, 4]]], [[[1, 5], [5, 8]]]], edge=[[[]], [[[3, 4]]], [[[1, 2], [1, 2], [1, 2]]], [[[1, 10], [2, 3], [3, 4], [4, 5]]], [[[0, 5], [1, 2], [6, 7], [6, 8], [6, 9]]]],
  rnd=lambda r: [spans(r, 0, 7, 10)], big="[[[a, a + r.randint(1, 5000)] for a in (r.randint(0, 10**7) for _ in range(12000))]]",
  brute="""
def min_meeting_rooms(meetings):
    best = 0
    for s, _ in meetings:
        running = 0
        for a, b in meetings:
            if a <= s < b:
                running += 1
        best = max(best, running)
    return best
""",
  wrong=[("Does not reuse a room at the moment it becomes free.", "ends[0] <= start", "ends[0] < start"),
         ("Counts overlaps only with the meeting before.", "def min_meeting_rooms(meetings):\n    meetings.sort()\n    if not meetings:\n        return 0\n    return 1 + max([0] + [int(b[0] < a[1]) for a, b in zip(meetings, meetings[1:])])"),
         ("Forgets to sort by start time.", "    meetings.sort()\n", "")])

P("minimum-interval-to-include-each-query", 5, "arrays intervals heap sorting", "min_interval(intervals: list[list[int]], queries: list[int]) -> list[int]", title="Smallest Interval for Each Question",
  gist="you get many ranges and many numbers, and for each number you need the size of the smallest range that contains it",
  text="You are given a list of intervals [left, right], where both ends belong to the interval. Its size is right minus left plus 1. You also get a list of numbers. For each number, return the size of the smallest interval that contains it, or -1 if there is none. Keep the order of the numbers.",
  limits=["1 to 50,000 intervals and 1 to 50,000 numbers", "All values are between 1 and 10,000,000"],
  ret="A list with one size per number, in the order in which the numbers were given.",
  facts=[("Are both ends inside the interval?", "Yes."), ("Can the same number be asked twice?", "Yes, answer it both times."), ("What if no interval contains the number?", "Use minus one.")],
  hints=["You may answer the questions in any order you like. Which order helps?", "As the number grows, intervals open and close. Which open interval do you want to see first?"],
  trap=("Returns the answers in the original order, although it works in sorted order.", "How do you give the answers back in the right order?"),
  follow=[("Why is it fine to leave closed intervals deeper in the heap?", "Only the top matters. A closed one is removed as soon as it reaches the top."),
          ("What if the questions arrive one at a time and must be answered at once?", "Prepare the answer for each piece between all interval ends, then use binary search."),
          ("Is there a way without a heap?", "Sort intervals by size and paint the sorted questions from small to large, using union-find to skip answered ones.")],
  vis=[[[[1, 4], [2, 4], [3, 6], [4, 4]], [2, 3, 4, 5]], [[[2, 3], [2, 5], [1, 8], [20, 25]], [2, 19, 5, 22]], [[[5, 5]], [5]]],
  edge=[[[[1, 2]], [3]], [[[1, 10], [4, 5]], [6, 4, 6]], [[[3, 3], [3, 3]], [2, 3, 4]], [[[1, 3], [5, 9]], [9, 1, 4]], [[[1, 100], [1, 2], [50, 60]], [3, 55, 100, 2]]],
  rnd=lambda r: [spans(r, 1, 6, 12), [r.randint(0, 18) for _ in range(r.randint(1, 6))]],
  big="[[[a, a + r.randint(0, 3000)] for a in (r.randint(1, 10**6) for _ in range(12000))], [r.randint(1, 10**6) for _ in range(12000)]]",
  brute="""
def min_interval(intervals, queries):
    return [min((r - l + 1 for l, r in intervals if l <= q <= r), default=-1) for q in queries]
""")
