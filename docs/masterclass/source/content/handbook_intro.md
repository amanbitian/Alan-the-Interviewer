These 56 questions are **FAANG-style**: written in the style of senior, staff and principal engineering interviews. No company is claimed to have asked them. Each answer is specific to its question and tied to the Alan repository. The answers use the same labels as the textbook (MEASURED, ESTIMATE, PROPOSED and so on).

**Format.** Every answer has the same 19 parts: question, level, concepts, what the interviewer expects, assumptions, model answer, step-by-step reasoning, diagram, code, complexity, worked example or capacity calculation, alternatives, trade-offs, edge cases, testing, connection to the repository, two or more follow-ups with answers, common wrong answers, and the key takeaway.

**Verification.** Every code example that prints a result (21 of them) is executed by `check_question_code.py` during the build, and its output is compared with the `# expected` line in the answer. Worked examples on Alan's scoring functions (Q33, the bank verdict in the textbook) were checked by running the repository's own functions.

**How to practise.** Read the question and the assumptions. Answer aloud for 5–10 minutes. Then compare your answer with parts 6, 7 and 13. Senior and staff interviewers probe the follow-ups (part 17), so rehearse those too.

| Level | Count | Expect to |
|---|---|---|
| Foundational | 4 | explain and compute correctly |
| Intermediate | 12 | implement and analyse |
| Senior | 26 | design components, debug, defend trade-offs |
| Staff | 12 | design systems with numbers and evaluation discipline |
| Principal | 2 | set direction across systems, risks and organisations |
