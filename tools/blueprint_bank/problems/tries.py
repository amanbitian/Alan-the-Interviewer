from dsl import P, grid, word


def trie_ops(r):
    return [[[r.choice(["insert", "insert", "search", "startsWith"]), word(r, 1, 4, "ab")] for _ in range(r.randint(1, 12))]]


def dict_ops(r):
    return [[(lambda add: ["addWord", word(r, 1, 3, "ab")] if add else ["search", word(r, 1, 3, "ab.")])(r.random() < .45) for _ in range(r.randint(1, 12))]]


P("implement-trie-prefix-tree", 3, "trees strings design", cls="Trie(); insert(word: str); search(word: str) -> bool; startsWith(prefix: str) -> bool", title="Prefix Tree",
  gist="you need to store words so that you can quickly check whether a word exists, or whether any word starts with a given text",
  text="Build a class Trie. insert stores a word. search returns true if exactly this word was stored. startsWith returns true if at least one stored word begins with the given text. The tests run a list of operations and collect the results of search and startsWith in order.",
  limits=["Up to 20,000 operations", "Each word has 1 to 200 lowercase English letters"],
  ret="search and startsWith return true or false. insert returns nothing.",
  facts=[("Does a word count as its own prefix?", "Yes."), ("Can the same word be inserted twice?", "Yes, that changes nothing.")],
  hints=["Which part do the words car and cart share?", "How do you tell a full word from the beginning of a longer word?"],
  trap=("Marks where a word ends, so a prefix is not taken for a word.", "What is the difference between a stored word and a prefix of it?"),
  follow=[("How would you suggest the three most popular words for a prefix?", "Store the best words, or a counter, at each node, and read them after walking down the prefix."),
          ("How do you delete a word?", "Remove the end mark and then delete nodes that have no children and no mark, from the bottom up."),
          ("Why not just use a set of words?", "A set is fine for full words, but it does not answer prefix questions quickly.")],
  vis=[[[["insert", "car"], ["search", "car"], ["search", "ca"], ["startsWith", "ca"], ["search", "cow"]]], [[["startsWith", "a"]]], [[["insert", "a"], ["insert", "ab"], ["search", "ab"], ["search", "a"], ["startsWith", "abc"]]]],
  edge=[[[["insert", "abc"], ["search", "abcd"], ["search", "ab"]]], [[["search", "x"], ["insert", "x"], ["search", "x"]]], [[["insert", "aa"], ["insert", "aa"], ["startsWith", "aa"], ["startsWith", "aaa"]]], [[["insert", "dog"], ["startsWith", "og"], ["startsWith", "dog"]]]],
  rnd=trie_ops, big="[[['insert', 'z' * 40 + format(i, 'b').replace('0', 'a').replace('1', 'b')] for i in range(5000)] + [['startsWith', 'z' * 41] for _ in range(5000)]]",
  brute="""
class Trie:
    def __init__(self):
        self.words = []

    def insert(self, word):
        self.words.append(word)

    def search(self, word):
        return word in self.words

    def startsWith(self, prefix):
        return any(w[:len(prefix)] == prefix for w in self.words)
""",
  wrong=[("Has no end mark, so every prefix counts as a word.", "return node is not None and node.end", "return node is not None"),
         ("Marks every letter as the end of a word.", "            node = node.children.setdefault(ch, TrieNode())\n        node.end = True", "            node = node.children.setdefault(ch, TrieNode())\n            node.end = True"),
         ("Finds a prefix only if it is also a word.", "return self._walk(prefix) is not None", "return self.search(prefix)")])

P("design-add-and-search-words-data-structure", 3, "trees strings design backtracking", cls="WordDictionary(); addWord(word: str); search(word: str) -> bool", title="Word Search With Wildcards",
  gist="you need to store words and search for them, where a dot in the search can be any letter",
  text="Build a class WordDictionary. addWord stores a word. search returns true if a stored word fits the search text exactly. In the search text a dot fits any single letter. The tests run a list of operations and collect the results of search in order.",
  limits=["Up to 10,000 operations", "Each word has 1 to 25 lowercase English letters", "A search text has letters and dots"],
  ret="search returns true or false. addWord returns nothing.",
  facts=[("Does a dot fit an empty place?", "No, it fits exactly one letter."), ("Can stored words contain dots?", "No, only the search text can.")],
  hints=["How would you store the words if there were no dots?", "What are your choices when you reach a dot?"],
  trap=("Accepts a match only if a stored word ends there.", "What should happen when the search text ends in the middle of a longer word?"),
  follow=[("What is the worst case?", "A search text with only dots visits every stored word of that length or longer."),
          ("How would you make searches with many dots faster?", "Group the words by length first, or keep an index for letter and position."),
          ("How would you support a star for any number of letters?", "Try zero letters or one more letter at a star, and remember the states you have visited.")],
  vis=[[[["addWord", "bad"], ["addWord", "dad"], ["search", "pad"], ["search", ".ad"], ["search", "b.."], ["search", "b."]]], [[["search", "a"]]], [[["addWord", "a"], ["search", "."], ["search", ".."]]]],
  edge=[[[["addWord", "abc"], ["search", "ab"], ["search", "abcd"], ["search", "..."]]], [[["addWord", "at"], ["addWord", "and"], ["search", "a.d"], ["search", ".at"], ["search", "an."]]], [[["addWord", "aa"], ["search", ".a"], ["search", "a."], ["search", ".b"]]], [[["search", "."], ["addWord", "z"], ["search", "."]]]],
  rnd=dict_ops, big="[[['addWord', ''.join(r.choice('abcdefgh') for _ in range(8))] for _ in range(4000)] + [['search', ''.join(r.choice('abcdefgh') for _ in range(7)) + '.'] for _ in range(4000)]]",
  brute="""
class WordDictionary:
    def __init__(self):
        self.words = []

    def addWord(self, word):
        self.words.append(word)

    def search(self, word):
        for w in self.words:
            if len(w) == len(word) and all(b == "." or a == b for a, b in zip(w, word)):
                return True
        return False
""",
  wrong=[("Says yes when the search text ends inside a longer word.", "                return node.end", "                return True"),
         ("Tries only the first child at a dot.", "return any(dfs(i + 1, child) for child in node.children.values())", "return any(dfs(i + 1, child) for child in list(node.children.values())[:1])"),
         ("Treats a dot as a normal letter.", '            if word[i] == ".":\n                return any(dfs(i + 1, child) for child in node.children.values())\n', "")])

P("word-search-ii", 5, "trees backtracking matrix strings", "find_words(board: list[list[str]], words: list[str]) -> list[str]", mode="unordered", title="Find Many Words in a Grid",
  gist="you get a grid of letters and a list of words, and need all words that you can trace from cell to cell",
  text="You are given a grid of letters and a list of different words. A word is in the grid if you can start at some cell and move up, down, left or right to spell it, without using a cell twice. Return all words that are in the grid, in any order, each one once.",
  limits=["1 to 12 rows and 1 to 12 columns", "1 to 3,000 different words with 1 to 10 letters", "Only lowercase English letters"],
  ret="A list with the words that were found, in any order.",
  facts=[("Can two words use the same cell?", "Yes, only within one word each cell is used once."), ("May I move diagonally?", "No."), ("Can a word be found in more than one place?", "Yes, but report it only once.")],
  hints=["What work do you repeat when you search for each word alone?", "Many words start the same way. How can you store them so that one walk checks them all?"],
  trap=("Reports each word once, also when it is in the grid several times.", "What happens if the same word is in the grid in two places?"),
  follow=[("How do you make the search faster while it runs?", "Remove a word after it was found, and cut branches of the prefix tree that are empty."),
          ("When is a search per word good enough?", "With only a few words, because building the tree has no benefit then."),
          ("The word list has millions of entries and stays the same. What would you do?", "Build the prefix tree once, store it in a compact form, and skip words with letters that are not in the grid.")],
  vis=[[[list("oaan"), list("etae"), list("ihkr"), list("iflv")], ["oath", "pea", "eat", "rain"]], [[["a"]], ["a", "b"]], [[["a", "a"]], ["aaa"]]],
  edge=[[[["a", "b"], ["c", "d"]], ["abdc", "abcd", "ca", "db"]], [[["a", "a"], ["a", "a"]], ["a", "aa", "aaaa", "aaaaa"]], [[["x"]], ["y"]], [[list("ab"), list("ba")], ["aba", "bab", "abab"]], [[["a", "b", "c"]], ["ab", "abc", "bc", "cb", "ac"]]],
  rnd=lambda r: [grid(r, r.randint(1, 3), r.randint(1, 3), "abc"), sorted({word(r, 1, 4, "abc") for _ in range(r.randint(1, 6))})],
  big="[[[r.choice('abc') for _ in range(12)] for _ in range(12)], sorted({''.join(r.choice('abc') for _ in range(9)) + 'd' for _ in range(2500)} | {'ab', 'cab'})]",
  brute="""
def find_words(board, words):
    rows, cols = len(board), len(board[0])

    def walk(word, i, r, c, used):
        if board[r][c] != word[i] or (r, c) in used:
            return False
        if i == len(word) - 1:
            return True
        return any(walk(word, i + 1, y, x, used | {(r, c)}) for y, x in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1))
                   if 0 <= y < rows and 0 <= x < cols)

    return [w for w in words if any(walk(w, 0, r, c, frozenset()) for r in range(rows) for c in range(cols))]
""",
  wrong=[("Reports a word every time it is found.", 'found.append(child.pop("$"))', 'found.append(child["$"])'),
         ("Uses a cell more than once in a word.", '        board[r][c] = "#"\n', ""),
         ("Stops at a word and misses longer words that start with it.", '            found.append(child.pop("$"))\n', '            found.append(child.pop("$"))\n            return\n')])
