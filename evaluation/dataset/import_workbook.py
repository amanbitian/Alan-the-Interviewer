"""Turn the Buddy Tech Interview Eval workbook into files the evaluation tools read.

  python evaluation/dataset/import_workbook.py ["outputs/Buddy Tech Interview Eval/Buddy_Tech_Interview_Eval.xlsx"]

Writes evaluation/dataset/data/:
  candidates.jsonl    one row per candidate: job description, résumé, role, level, and the
                      Buddy track and domain settings it maps to (ROLE_MAP below)
  answers.jsonl       what Buddy may see: question id, candidate, order, type, competency,
                      question and the candidate's answer
  hidden_labels.jsonl what Buddy must never see: the reference answer, the grader's reason
                      and the expected 1-5 score (and the candidate's expected score)
  scenarios.jsonl     the 77 candidates in run_live.py's scenario format (persona
                      "dataset": the candidate answers from its own dataset answers)
  role_folds.json     role-level folds for held-out splits (questions repeat within a role)

The split is deliberate: grading and live tools read answers.jsonl only; only
the scorers read hidden_labels.jsonl.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import openpyxl

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = HERE / "data"
DEFAULT_BOOK = ROOT / "outputs" / "Buddy Tech Interview Eval" / "Buddy_Tech_Interview_Eval.xlsx"

# Which Buddy track each role goes to, the domain wording, and default tools
# when the job description names none. The technical track runs the coding round.
ROLE_MAP = {
    "Software Developer": ("technical", "Software engineering", ["Python"]),
    "Quant Developer": ("technical", "Quantitative trading systems", ["Python", "C++"]),
    "Data Science": ("domain", "Applied data science and experimentation", ["Python", "SQL"]),
    "Data Scientist": ("domain", "Applied data science and experimentation", ["Python", "SQL"]),
    "Data Analyst": ("domain", "Data analysis and reporting", ["SQL", "Excel"]),
    "Business Analyst": ("domain", "Business analysis and requirements", ["SQL", "Jira"]),
    "ML Engineer": ("domain", "Machine learning engineering and MLOps", ["Python"]),
    "AI Engineer": ("domain", "LLM application engineering", ["Python"]),
    "Frontier Engineer": ("domain", "Model evaluation and research engineering", ["Python"]),
    "Quant Researcher": ("domain", "Quantitative research", ["Python"]),
    "Applied Physics": ("domain", "Optical instrumentation and measurement", ["Python"]),
    "Analytical Chemistry": ("domain", "Analytical chemistry and method validation", ["Excel"]),
    "Applied Mathematics": ("domain", "Operations research and optimisation", ["Python"]),
    "Materials Science": ("domain", "Materials characterisation", ["Python"]),
    "Computational Physics": ("domain", "Computational physics and simulation", ["Python"]),
    "HR": ("general", "Human resources and people operations", ["Excel"]),
    "Product Manager": ("general", "Product management", ["SQL", "Jira"]),
    "AI Product Manager": ("general", "AI product management", ["SQL", "Jira"]),
    "Business Consultant": ("general", "Business consulting and strategy", ["Excel"]),
    "LLM Trainer": ("general", "LLM training data and evaluation", ["Python"]),
}
# Every non-technical interview runs on the domain track with the candidate's own
# workbook questions as a recruiter question bank (asked verbatim; Buddy adds its
# own follow-ups and scores). Buddy's résumé-claim ("general") interview and its
# generated tool-centred domain script ask different questions from the
# workbook's, so the workbook answers could not be matched to them fairly.
QUESTION_BANK = True
TOOL_NAMES = ["Python", "SQL", "pandas", "scikit-learn", "PyTorch", "TensorFlow", "Spark", "Airflow", "dbt", "Tableau",
              "Power BI", "Excel", "Looker", "Java", "Go", "C++", "Kubernetes", "Docker", "Kafka", "PostgreSQL",
              "Snowflake", "BigQuery", "MLflow", "JAX", "Jira", "TypeScript", "React", "Redis", "NumPy", "MATLAB"]
FIRST = ["Aarav", "Diya", "Kabir", "Meera", "Rohan", "Sara", "Vikram", "Ananya", "Ishaan", "Nisha", "Arjun", "Tara",
         "Dev", "Leela", "Omar", "Priya", "Rahul", "Zara", "Neel", "Kavya"]
LAST = ["Sharma", "Iyer", "Khan", "Das", "Menon", "Rao", "Gupta", "Bose", "Nair", "Joshi", "Patel", "Reddy", "Kapoor"]
# Run order (the user asked for big-tech, quant and data science roles first).
def group_of(cohort: str, role: str) -> int:
    if cohort == "FAANG-level":
        return 1
    if cohort == "Quant Finance":
        return 2
    if role in ("Data Science", "Data Scientist"):
        return 3
    return 4


LEVEL = {"Junior": ("easy", "L3"), "Beginner": ("easy", "L3"), "Mid": ("intermediate", "L4"),
         "Intermediate": ("intermediate", "L4"), "Senior": ("hard", "L5"), "Advanced": ("hard", "L5")}


def tools_in(text: str, limit: int = 3) -> list[str]:
    found = []
    for t in TOOL_NAMES:
        if re.search(r"(?<![\w-])" + re.escape(t) + r"(?![\w-])", text or "") and t not in found:
            found.append(t)
    return found[:limit]


_ROLE_LINE = re.compile(r"^\s*((?:19|20)\d\d\s*[–-]\s*(?:(?:19|20)\d\d|present|now)|Project or internship[^·|]*)\s*[·|]\s*(.+)$",
                        re.I | re.M)


def experiences(resume: str) -> list[dict]:
    """The résumé's roles ("2023–2026 · ML engineer maintaining …" plus its
    bullets) as the structured entries Buddy's résumé parser expects. The
    workbook names no employers, so each gets a neutral placeholder that the
    spoken-line check removes ("Fictional …")."""
    out = []
    matches = list(_ROLE_LINE.finditer(resume or ""))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(resume)
        body = resume[m.end():end]
        body = re.split(r"\n[A-Z][A-Z &]{5,}\n", body)[0]  # stop at the next section heading
        bullets = [b.strip(" •\t") for b in body.split("\n") if b.strip().startswith("•")]
        years = re.findall(r"(?:19|20)\d\d", m.group(1))
        out.append({"company": "Fictional Current Employer" if i == 0 else f"Fictional Earlier Employer {i}",
                    "title": m.group(2).strip()[:120], "description": " ".join(bullets)[:1200],
                    "starts_at": f"{years[0]}-01" if years else None,
                    "ends_at": None if i == 0 or len(years) < 2 else f"{years[1]}-12"})
    return out


def main(book: Path) -> None:
    wb = openpyxl.load_workbook(book, data_only=True)
    OUT.mkdir(parents=True, exist_ok=True)
    cands, scenarios = [], []
    for r in wb["Candidates"].iter_rows(min_row=2, values_only=True):
        if not r[0]:
            continue
        cid, phase, cohort, role, title, level, years, nq, score, _words, jd, resume_text, jd_ref = r[:13]
        n = int(cid.split("-")[1])
        person = f"{FIRST[n % len(FIRST)]} {LAST[(n * 7) % len(LAST)]}"
        track, domain, default_tools = ROLE_MAP[role]
        apps = (tools_in(f"{jd}\n{resume_text}") or default_tools) if track == "domain" or QUESTION_BANK else []
        difficulty, target = LEVEL.get(level, ("intermediate", "L4"))
        cands.append({"id": cid, "phase": phase, "cohort": cohort, "role": role, "title": title, "level": level,
                      "years": int(float(years)), "questions": int(nq), "track": track, "domain": domain,
                      "applications": apps, "jobDescription": jd, "resume": resume_text, "jdRef": jd_ref})
        if track == "technical":
            config = {"technical_interview": {"format": "coding", "target_level": target, "languages": ["python"],
                      "candidate_feedback": True, "duration_minutes": 35,
                      "sections": [{"type": "experience_deep_dive", "minutes": 10},
                                   {"type": "coding", "minutes": 15, "problem_ids": ["valid_brackets"]}]}}
            buddy_track = "technical_interview"
        elif track == "domain" or QUESTION_BANK:
            config = {"embed_job_description": True, "domain_interview": {"domain": domain, "application": ", ".join(apps)},
                      "interview_tuning": {"difficulty": difficulty, "depth": "standard"}}
            buddy_track = "domain_expertise_screen"
        else:
            config = {"embed_job_description": True, "interview_tuning": {"difficulty": difficulty, "depth": "standard"}}
            buddy_track = "background"
        scenarios.append({"id": cid, "set": "dataset", "slug": cid, "roleKey": role, "persona": "dataset", "name": person,
                          "group": group_of(cohort, role), "jdRef": jd_ref, "cohort": cohort, "level": level,
                          "expectedScore": round(float(score), 3),
                          "years": int(float(years)), "company": "Fictional Current Employer",
                          "previous": "", "claim": "", "resumeText": resume_text, "experiences": experiences(resume_text),
                          "intro": None,
                          "city": "Bengaluru", "role": title, "track": buddy_track, "jd": jd, "config": config,
                          "expected": f"expected interview score {round(float(score), 2)} / 5"})
    answers, hidden = [], []
    for r in wb["Interview Q&A"].iter_rows(min_row=2, values_only=True):
        if r[0]:
            answers.append({"qid": r[0], "cid": r[1], "seq": int(r[10]), "type": r[4], "competency": r[5],
                            "question": r[6], "answer": r[8]})
            hidden.append({"qid": r[0], "cid": r[1], "reference": r[7], "rationale": r[9], "score": int(r[3])})
    for r in wb["Added Interview Q&A"].iter_rows(min_row=2, values_only=True):
        if r[0]:
            answers.append({"qid": r[0], "cid": r[1], "seq": int(r[5]), "type": r[6], "competency": r[7],
                            "question": r[8], "answer": r[10]})
            hidden.append({"qid": r[0], "cid": r[1], "reference": r[9], "rationale": r[12], "score": int(r[11])})
    by_cid: dict[str, list] = {}
    for a in sorted(answers, key=lambda x: (x["cid"], x["seq"])):
        by_cid.setdefault(a["cid"], []).append({k: a[k] for k in ("qid", "type", "competency", "question", "answer")})
    for sc in scenarios:  # what the dataset candidate may say: its own answers, never the labels
        sc["datasetAnswers"] = by_cid.get(sc["id"], [])
        if QUESTION_BANK and "technical_interview" in sc["config"]:
            # Technical: the workbook questions as a verbal question bank between the
            # deep dive and the coding round (tech/plan.py), so every candidate is
            # asked their own workbook questions.
            ti = sc["config"]["technical_interview"]
            qs = [{"id": a["qid"], "question": a["question"], "competency": a["competency"]} for a in sc["datasetAnswers"]]
            ti["sections"] = [{"type": "experience_deep_dive", "minutes": 8},
                              {"type": "tech_discussion", "minutes": round(1.2 * len(qs)), "questions": qs},
                              {"type": "coding", "minutes": 15, "problem_ids": ["valid_brackets"]}]
            ti["duration_minutes"] = 8 + round(1.2 * len(qs)) + 15 + 7
        if QUESTION_BANK and "domain_interview" in sc["config"]:
            sc["config"]["question_bank"] = [{"id": a["qid"], "question": a["question"], "competency": a["competency"]}
                                             for a in sc["datasetAnswers"]]
    expected = {r[0]: float(r[8]) for r in wb["Candidates"].iter_rows(min_row=2, values_only=True) if r[0]}
    hidden += [{"cid": cid, "candidateScore": s} for cid, s in expected.items()]
    roles = sorted({c["role"] for c in cands})
    folds = {f"fold{i + 1}": roles[i::4] for i in range(4)}
    for name, rows in (("candidates", cands), ("answers", answers), ("hidden_labels", hidden), ("scenarios", scenarios)):
        (OUT / f"{name}.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in rows) + "\n", encoding="utf-8")
    (OUT / "role_folds.json").write_text(json.dumps(folds, indent=1), encoding="utf-8")
    tracks = {}
    for c in cands:
        tracks[c["track"]] = tracks.get(c["track"], 0) + 1
    print(f"{len(cands)} candidates ({tracks}), {len(answers)} answers, {len(scenarios)} scenarios -> {OUT}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_BOOK)
