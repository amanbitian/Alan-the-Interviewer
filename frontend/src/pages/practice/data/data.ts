import { rowsToQuestions, type PracticeTopic, type Row } from '../types';

const rows: Row[] = [
  ['Contains Duplicate', 'E', 'Hash set', 'Amazon,Microsoft,Apple', 'Return true if any value appears at least twice in the array.'],
  ['First Unique Character in a String', 'E', 'Counting', 'Amazon,Bloomberg,Microsoft', 'Return the index of the first character that appears exactly once, or -1.'],
  ['Top K Frequent Elements', 'M', 'Counting,Bucket sort', 'Amazon,Facebook,Google', 'Return the k most frequent values in an array.', 'Bucket by frequency to get O(n).'],
  ['Group Records by Key', 'E', 'Grouping,Dict', 'Amazon,Microsoft,Uber', 'Given a list of dicts (for example employees with a department), return a map from department to list of names.'],
  ['Word Frequency Counter', 'E', 'Counting,Parsing', 'Amazon,Google,Adobe', 'Given a block of text, return the n most common words, ignoring case and punctuation, ties broken alphabetically.'],
  ['Merge Two Sorted Records Lists by Key', 'M', 'Merge,Dict', 'Microsoft,Amazon', 'Merge two lists of records that share an id: later list wins for repeated fields, ids unique in the output, sorted by id.'],
  ['Intersection of Two Arrays', 'E', 'Hash set', 'Amazon,Facebook,Google', 'Return the unique values that appear in both arrays.'],
  ['Intersection of Two Arrays II', 'E', 'Counting', 'Amazon,Facebook,Google', 'Return the intersection keeping duplicates as many times as they appear in both.'],
  ['Isomorphic Strings', 'E', 'Mapping', 'LinkedIn,Amazon,Google', 'Decide whether characters of s can be consistently replaced to get t (one-to-one mapping).', 'Check both directions.'],
  ['Word Pattern', 'E', 'Mapping', 'Dropbox,Amazon,Google', 'Given a pattern like "abba" and a sentence, decide whether words follow the same bijection.'],
  ['Longest Consecutive Sequence', 'M', 'Hash set', 'Google,Amazon,Facebook', 'Return the length of the longest run of consecutive integers in an unsorted array, in O(n).'],
  ['Subarray Sum Equals K', 'M', 'Prefix sum,Hash map', 'Facebook,Amazon,Google', 'Count the contiguous subarrays whose sum is k.'],
  ['Find the Duplicate and Missing Number', 'M', 'Math,Hash set', 'Amazon,Microsoft', 'An array should hold 1..n but one number is duplicated and another is missing. Return both.'],
  ['Valid Sudoku', 'M', 'Hash set,Matrix', 'Amazon,Apple,Microsoft', 'Decide whether a partially filled 9 x 9 Sudoku board violates any row, column or 3 x 3 box rule.', 'Key sets by (row, num), (col, num), (box, num).'],
  ['Two Sum (Sorted Input Dict)', 'E', 'Hash map', 'Google,Amazon', 'Given prices of items, return the first pair of distinct items whose prices add to a budget exactly.'],
  ['Sort Characters by Frequency', 'M', 'Counting,Sorting', 'Amazon,Google,Facebook', 'Sort a string in descending order of character frequency.'],
  ['Employees Earning More Than Their Managers', 'M', 'Join,Dict', 'Amazon,Microsoft', 'Given employee records with id, salary and managerId, return the names of employees who earn more than their manager.', 'Build an id-to-record map first.'],
  ['Flatten Nested Dictionary', 'M', 'Recursion,Dict', 'Uber,Amazon,Stripe', 'Flatten {"a": {"b": 1, "c": {"d": 2}}} into {"a.b": 1, "a.c.d": 2}.'],
  ['Normalise Log Lines', 'M', 'Parsing,Regex', 'Amazon,Datadog,Splunk', 'Given raw log lines "2024-01-05 ERROR [db] timeout", return the count of each level per service.'],
  ['LRU Cache', 'M', 'Hash map,Linked list', 'Amazon,Facebook,Microsoft,Google', 'Design a fixed-capacity cache with get and put in O(1) that evicts the least recently used key.', 'OrderedDict, or a hash map plus doubly linked list.'],
  ['Time-Based Key-Value Store', 'M', 'Hash map,Binary search', 'Google,Amazon,Lyft', 'Implement set(key, value, timestamp) and get(key, timestamp) returning the value with the largest timestamp not after the query.'],
  ['Find All Anagrams Grouped by Signature', 'M', 'Hash map', 'Amazon,Facebook', 'Return groups of words that are anagrams, each group sorted alphabetically, groups ordered by size.'],
  ['Merge Overlapping Date Ranges', 'M', 'Sorting,Intervals', 'Google,Facebook,Amazon', 'Given booked date ranges per room, merge overlapping bookings for each room.'],
  ['Pivot Rows to Columns', 'M', 'Dict,Aggregation', 'Amazon,Microsoft,Uber', 'Given (date, product, sales) rows, produce one row per date with a column per product, filling missing values with 0.'],
  ['Running Median of Sensor Data Windows', 'H', 'Sliding window,Heap', 'Google,Amazon,Microsoft', 'For a stream of readings, report the median of the last k readings after each new one.', 'Two heaps with lazy deletion, or a sorted list with bisect.'],
  ['Deduplicate Records', 'M', 'Hash set,Keys', 'Amazon,Microsoft,Salesforce', 'Given customer records that may differ in case and whitespace, keep the first record for each normalised (email) key.'],
];

const topic: PracticeTopic = {
  id: 'data',
  label: 'Data Manipulation',
  blurb: 'Hash maps, grouping, counting, merging and cleaning records.',
  color: '#d6336c',
  cheatsheet: {
    summary:
      'Real-world interview tasks: count, group, join, merge and reshape data. A hash map (dict) turns almost every "have I seen this?", "how many of these?" and "find the matching record" into O(1).',
    recognise: [
      '"Count how many", "most frequent", "group by", "first non-repeating".',
      '"Find a pair / complement" or "does X exist".',
      'Records with an id that need joining with another list.',
      'Input is messy: case, whitespace, missing values.',
    ],
    patterns: [
      {
        name: 'Counting with Counter / defaultdict',
        idea: 'One pass to count, a second to read the answer.',
        code: 'from collections import Counter, defaultdict\ncnt = Counter(words)\ngroups = defaultdict(list)\nfor r in rows:\n    groups[r["dept"]].append(r["name"])',
      },
      {
        name: 'Index then look up (hash join)',
        idea: 'Build id -> record once, then walk the other list and look up in O(1) instead of nested loops.',
        code: 'by_id = {e["id"]: e for e in employees}\nfor e in employees:\n    m = by_id.get(e["managerId"])',
      },
      {
        name: 'Complement lookup',
        idea: 'For each x store what you have seen and ask whether target - x is in it.',
      },
      {
        name: 'Canonical key',
        idea: 'Normalise before using as a key: lowercase, strip, sort the characters, tuple of counts.',
      },
      {
        name: 'Bucket by frequency',
        idea: 'For top-k, use an array of lists indexed by count to avoid sorting.',
      },
      {
        name: 'Recursion for nested data',
        idea: 'Pass a prefix down; write the result when you reach a non-dict value.',
      },
    ],
    methods: [
      ['d.get(k, default)', 'Safe read'],
      ['d.setdefault(k, []).append(x)', 'Create-and-append'],
      ['collections.Counter(x).most_common(k)', 'Top k with counts'],
      ['collections.defaultdict(list / int)', 'Auto-created values'],
      ['sorted(d.items(), key=lambda kv: (-kv[1], kv[0]))', 'Sort by count desc, name asc'],
      ['set(a) & set(b), a | b, a - b', 'Intersection, union, difference'],
      ['collections.OrderedDict.move_to_end(k)', 'LRU recency'],
      ['re.findall / re.split', 'Parsing messy text'],
      ['JS: new Map(), new Set(), Object.entries()', 'Equivalents in JavaScript'],
    ],
    complexity: [
      ['dict / set get, set, delete', 'O(1) average'],
      ['Build a Counter', 'O(n)'],
      ['most_common(k)', 'O(n log k)'],
      ['Sort items', 'O(n log n)'],
      ['Nested-loop join vs hash join', 'O(n m) vs O(n + m)'],
    ],
    pitfalls: [
      'Using a list as a dict key (unhashable). Convert to a tuple.',
      'Mutating a dict while iterating it.',
      'Not normalising keys (case, whitespace) and so counting one item as two.',
      'Assuming a stable tie-break order. State it or sort explicitly.',
      'Using a list for membership checks (O(n)) when a set is O(1).',
      'Missing key errors: use get() or defaultdict.',
    ],
    roadmap: [
      'Warm up: Contains Duplicate, First Unique Character, Intersection of Two Arrays.',
      'Counting and grouping: Top K Frequent, Word Frequency, Group Records by Key.',
      'Mappings and pairs: Isomorphic Strings, Word Pattern, Two Sum style.',
      'Joins and merges: Employees vs Managers, Merge Records, Deduplicate Records.',
      'Messy data: Normalise Log Lines, Flatten Nested Dictionary, Pivot Rows.',
      'Design with maps: LRU Cache, Time-Based Key-Value Store.',
    ],
  },
  questions: rowsToQuestions('data', rows),
};

export default topic;
