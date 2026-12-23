import { rowsToQuestions, type PracticeTopic, type Row } from '../types';

const rows: Row[] = [
  ['Valid Palindrome', 'E', 'Two pointers', 'Facebook,Microsoft,Amazon', 'Ignoring case and non-alphanumeric characters, decide whether a string reads the same forwards and backwards.'],
  ['Valid Anagram', 'E', 'Hash map,Counting', 'Amazon,Microsoft,Bloomberg', 'Decide whether two strings contain exactly the same characters with the same counts.', 'Count into 26 buckets.'],
  ['Longest Common Prefix', 'E', 'Scanning', 'Google,Amazon,Facebook', 'Find the longest prefix shared by all strings in a list.', 'Compare column by column and stop at the first mismatch.'],
  ['Reverse Words in a String', 'M', 'Parsing,Two pointers', 'Microsoft,Amazon,Bloomberg', 'Reverse the order of words in a sentence and collapse extra spaces.'],
  ['Longest Substring Without Repeating Characters', 'M', 'Sliding window,Hash map', 'Amazon,Google,Facebook,Microsoft', 'Return the length of the longest substring in which no character repeats.', 'Store each character\'s last index; jump the left edge past it.'],
  ['Longest Palindromic Substring', 'M', 'Expand around centre,DP', 'Amazon,Microsoft,Facebook', 'Return the longest palindromic substring of a string.', 'Try every centre (odd and even) and expand.'],
  ['Group Anagrams', 'M', 'Hash map,Sorting', 'Amazon,Facebook,Google', 'Group a list of words so that words that are anagrams of each other end up together.', 'Use a sorted word or a 26-count tuple as the key.'],
  ['String to Integer (atoi)', 'M', 'Parsing,Edge cases', 'Amazon,Microsoft,Facebook', 'Convert a string to a 32-bit integer: skip leading spaces, read an optional sign, read digits, clamp on overflow.'],
  ['Implement strStr()', 'E', 'Pattern matching', 'Amazon,Google,Microsoft', 'Return the first index of a needle within a haystack, or -1.', 'Naive is fine first; then mention KMP.'],
  ['Count and Say', 'M', 'Simulation', 'Facebook,Amazon,Microsoft', 'Generate the nth term of the sequence where each term describes the previous term\'s runs ("1", "11", "21", "1211", ...).'],
  ['Minimum Window Substring', 'H', 'Sliding window,Hash map', 'Facebook,Amazon,Google,LinkedIn', 'Find the smallest substring of s that contains every character of t (with multiplicity).', 'Expand right until valid, then shrink left.'],
  ['Longest Repeating Character Replacement', 'M', 'Sliding window', 'Amazon,Google,Facebook', 'You may change at most k characters. Return the length of the longest substring of identical letters you can get.', 'Window is valid while length - maxFreq <= k.'],
  ['Permutation in String', 'M', 'Sliding window,Counting', 'Microsoft,Amazon,Google', 'Decide whether any permutation of s1 appears as a substring of s2.'],
  ['Find All Anagrams in a String', 'M', 'Sliding window', 'Amazon,Facebook,Google', 'Return the start indices of all anagrams of p inside s.'],
  ['Palindromic Substrings', 'M', 'Expand around centre', 'Facebook,Amazon,Google', 'Count how many substrings of a string are palindromes.'],
  ['Valid Parentheses', 'E', 'Stack', 'Amazon,Facebook,Microsoft,Google', 'Given a string of brackets ()[]{}, decide whether they are properly nested and closed.'],
  ['Compress String (Run-Length Encoding)', 'E', 'Two pointers', 'Microsoft,Amazon', 'Compress runs of repeated characters: "aaabcc" becomes "a3b1c2". Return the original if the result is not shorter.'],
  ['Decode String', 'M', 'Stack,Recursion', 'Google,Amazon,Facebook', 'Decode strings like "3[a2[c]]" into "accaccacc", where k[x] repeats x, k times.', 'Push (count, current string) when you see [.'],
  ['Zigzag Conversion', 'M', 'Simulation', 'Amazon,Microsoft,Apple', 'Write a string in a zigzag pattern over numRows rows and read it row by row.'],
  ['Integer to Roman', 'M', 'Greedy,Mapping', 'Amazon,Microsoft', 'Convert an integer from 1 to 3999 to a Roman numeral.'],
  ['Roman to Integer', 'E', 'Mapping', 'Amazon,Microsoft,Facebook', 'Convert a Roman numeral to an integer.', 'If a symbol is smaller than the next one, subtract it.'],
  ['Add Binary', 'E', 'Math,Carry', 'Facebook,Amazon,Microsoft', 'Add two binary strings and return the sum as a binary string.'],
  ['Multiply Strings', 'M', 'Math,Simulation', 'Facebook,Amazon,Microsoft', 'Multiply two non-negative integers given as strings without converting them to integers.', 'Digit i times digit j lands in position i + j + 1.'],
  ['Longest Common Subsequence of Two Strings', 'M', 'DP', 'Google,Amazon,Microsoft', 'Return the length of the longest subsequence (not necessarily contiguous) common to two strings.'],
  ['Edit Distance', 'H', 'DP', 'Google,Amazon,Microsoft,Facebook', 'Return the minimum number of insert, delete and replace operations to turn one word into another.', 'dp[i][j] from the three neighbours.'],
  ['Encode and Decode Strings', 'M', 'Design,Length prefix', 'Google,Facebook,Amazon,Microsoft', 'Write encode(strs), which packs a list of strings into one string, and decode(s), which restores the exact list. The strings can contain any character, including your separator.', 'Write the length of each word before it, such as 4#code.'],
];

const topic: PracticeTopic = {
  id: 'strings',
  label: 'Strings',
  blurb: 'Parsing, palindromes, anagrams and pattern matching.',
  color: '#0ca678',
  cheatsheet: {
    summary:
      'Strings are arrays of characters, usually immutable. Most problems are counting characters, scanning with two pointers or a window, or expanding from a centre. Build results in a list and join once.',
    recognise: [
      '"Substring" (contiguous) vs "subsequence" (not contiguous). They need different tools.',
      '"Longest / shortest substring with ..." is a sliding window.',
      'Palindromes: two pointers from the ends, or expand from a centre.',
      'Anagrams / "same characters": frequency counts.',
      'Nested brackets or repeats: a stack.',
    ],
    patterns: [
      {
        name: 'Frequency counting',
        idea: 'Count characters into a dict or a fixed 26-array. Two strings are anagrams if the counts match.',
        code: 'from collections import Counter\nCounter(a) == Counter(b)',
      },
      {
        name: 'Sliding window with last-seen index',
        idea: 'Keep a window [l, r] that is always valid. Move r each step; when invalid, advance l.',
        code: 'last = {}; l = best = 0\nfor r, ch in enumerate(s):\n    if ch in last and last[ch] >= l:\n        l = last[ch] + 1\n    last[ch] = r\n    best = max(best, r - l + 1)',
      },
      {
        name: 'Expand around centre',
        idea: 'For each of the 2n-1 centres, grow outward while the ends match. O(n^2) time, O(1) space.',
      },
      {
        name: 'Two pointers from both ends',
        idea: 'Skip irrelevant characters, compare, move inwards.',
      },
      {
        name: 'Stack for nesting',
        idea: 'Push on open, pop on close; for k[...] push the pending state and restore it.',
      },
      {
        name: 'DP on two strings',
        idea: 'dp[i][j] describes the prefixes s[:i] and t[:j]. LCS and edit distance share this table.',
      },
    ],
    methods: [
      ['s.split(), " ".join(parts)', 'Split on whitespace, join with a separator'],
      ['s.strip(), s.lower(), s.upper()', 'Trim and change case'],
      ['s.isalnum(), s.isdigit(), s.isalpha()', 'Character class checks'],
      ['s.find(sub), s.startswith(p)', 'Search; find returns -1 when absent'],
      ['ord(c) - ord("a")', 'Letter to 0..25 index'],
      ['chr(i + ord("a"))', 'Index back to a letter'],
      ['s[::-1]', 'Reversed copy'],
      ['"".join(list)', 'Build once; avoid s += c in a loop'],
      ['JS: s.split(""), arr.join(""), s.charCodeAt(i)', 'Same ideas in JavaScript'],
    ],
    complexity: [
      ['Index / length', 'O(1)'],
      ['Concatenate two strings', 'O(n + m); in a loop it becomes O(n^2)'],
      ['Substring slice', 'O(k) (copies)'],
      ['Search naive / KMP', 'O(n m) / O(n + m)'],
      ['Sort the characters', 'O(n log n)'],
    ],
    pitfalls: [
      'Repeated string concatenation in a loop is quadratic. Collect in a list.',
      'Confusing substring with subsequence.',
      'Forgetting empty strings, one character, and all-same characters.',
      'Case sensitivity and non-letter characters when the statement says to ignore them.',
      'Integer overflow and sign handling when parsing numbers.',
      'Using a window shrink condition that is off by one (check with "abba").',
    ],
    roadmap: [
      'Basics: Valid Palindrome, Valid Anagram, Longest Common Prefix, Roman to Integer.',
      'Parsing: atoi, Reverse Words, Count and Say, Add Binary.',
      'Sliding window: No Repeating Characters, Character Replacement, Permutation in String, Minimum Window Substring.',
      'Palindromes: Longest Palindromic Substring, Palindromic Substrings.',
      'Stack: Valid Parentheses, Decode String.',
      'DP: LCS, then Edit Distance.',
    ],
  },
  questions: rowsToQuestions('strings', rows),
};

export default topic;
