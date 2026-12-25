"""Dry simulator of the blueprint interview: builds thousands of plans and looks for broken rules. No model, no database.

    python tools/blueprint_simulator.py                 # every pair of settings, then 20,000 random interviews
    python tools/blueprint_simulator.py --runs 2000     # quicker
    python tools/blueprint_simulator.py --fake          # made-up question banks, to test the builder alone

It covers every pair of input case, role, level, company, length, difficulty and question source, then random mixes
with a fixed seed. It ends with code 1 when a single rule is broken.
"""
from __future__ import annotations

import argparse
import importlib
import importlib.util
import itertools
import multiprocessing
import os
import random
import sys
import time
import types
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from buddy.services.buddy.blueprint import builder, checks, inputs, rules  # noqa: E402

PACKAGE = "buddy.services.buddy.blueprint"
SEED = 20261224

# ── made-up people and jobs ──────────────────────────────────────────────────

RESUMES = {
    "engineer": """Asha Rao
asha@example.com
Senior Backend Engineer
Experience
Backend Engineer, Northwind, Jan 2021 - Present
- Built a Kafka pipeline that moves 2 million events per day and cut delays by 40%
- Designed REST APIs in Python for the payments team
- Led the move from MySQL to PostgreSQL with no downtime
- Reduced cloud cost by 30% with smaller Kubernetes nodes
Engineer, Blue Finch, 2018 - 2021
- Wrote Docker images and CI/CD jobs for 12 services
- Fixed a memory leak that restarted the search service every night
Skills
Python, Go, Kafka, Docker, PostgreSQL, Redis, Terraform""",
    "product": """Leo Martin
Product Manager
Work history
Product Manager, Harbour Apps, 2020 - 2024
- Launched a checkout change that raised paid orders by 12%
- Ran 30 user interviews to find why new customers left in week one
- Prioritised the roadmap with sales, design and engineering
Associate, Quill, 2018 - 2020
- Wrote requirements for a reporting tool used by 300 customers
- Presented monthly product metrics to the leadership team""",
    "data": """Mina Okafor
Projects
- Trained a churn model in scikit-learn that found 70% of leaving customers
- Built Tableau dashboards for 5 regional teams
- Cleaned 3 years of sales records with Pandas and SQL
- Designed an A/B test for the pricing page and explained the result
Skills: Python, SQL, Statistics, Tableau, Pandas, Forecasting""",
    "short": "Sam Lee\nExperience\n- Managed the front desk of a hotel with 80 rooms\n- Trained 4 new team members on the booking system\nSkills\nExcel, Customer support",
    "skills_only": "Ravi Kumar, looking for a first job in software and data. Skills\nPython, SQL, Docker, Linux, Excel, Pandas, NumPy, Tableau",
}
JDS = {
    "engineer": """Senior Backend Engineer
About us
We are a fast growing company with free lunch.
What you will do
- Design and run payment services
- Own the on-call process with the platform team
- Review code and coach two junior engineers
Requirements
- 5+ years of experience with Python or Go
- Strong knowledge of Kafka and Kubernetes
- Experience with PostgreSQL
Nice to have
- Terraform
Benefits
- Health insurance""",
    "product": """Job title: Product Manager
Responsibilities:
- Define the roadmap with engineering and design
- Talk to customers every week
- Write clear requirements
Must have:
- 3 years of experience in product management
- Experience with A/B testing and product metrics
- Strong stakeholder management""",
    "analyst": """We need a data analyst who can turn messy numbers into advice.
You will build dashboards in Power BI. You will clean data with SQL and Python.
You must have experience with statistics. Knowledge of Snowflake is a plus.""",
    "hr": """HR Manager
Requirements
- Experience with recruitment and onboarding
- Good knowledge of labour law
- Ability to handle conflicts between employees
Duties
- Plan training for 200 employees
- Prepare payroll with the finance team""",
    "one_line": "Need a good Python developer",
    "many": "Requirements\n" + "\n".join(f"- Experience with {x}" for x in (
        "Python", "Kafka", "Docker", "Kubernetes", "Terraform", "AWS", "Redis", "PostgreSQL", "GraphQL", "Airflow", "Spark", "dbt")),
}
TOPICS = ("", "", "Kafka", "SQL, testing and API design", "Pricing", "Negotiation with suppliers")
COMPANIES = [{"company": c} for c in rules.COMPANIES] + [{"company": None, "companyGroup": g} for g in ("", *rules.GROUPS)] + [
    {"company": None, "companyName": "Small Bakery Software", "companyGroup": "tier2"}]
CHOICES = {
    "inputCase": list(rules.INPUT_CASES), "role": list(rules.ROLES), "level": list(rules.LEVELS), "company": COMPANIES,
    "durationMinutes": list(rules.DURATIONS), "difficulty": list(rules.DIFFICULTIES), "questionSource": list(rules.SOURCES),
    "sections": ["usual", "chosen"],
}


def make_setup(rng: random.Random, fixed: dict) -> dict:
    picked = {k: fixed.get(k, rng.choice(options)) for k, options in CHOICES.items()}
    setup = {
        "mode": "practice", "resumeText": "", "jdText": "", "roleTitle": "", "topic": "", "company": None, "companyName": "",
        "companyGroup": "", "codingTopics": [], **{k: v for k, v in picked.items() if k not in ("company", "sections")}, **picked["company"],
    }
    if "resume" in setup["inputCase"]:
        setup["resumeText"] = RESUMES[rng.choice(list(RESUMES))]
    if "jd" in setup["inputCase"]:
        setup["jdText"] = JDS[rng.choice(list(JDS))]
    if setup["inputCase"] == "role":
        setup["topic"] = rng.choice(TOPICS)
    if setup["role"] == "other" and rng.random() < 0.5:
        setup["roleTitle"] = "HR manager"
    if setup["questionSource"] in ("topics", "company", "blind75", "blind150") and (setup["questionSource"] == "topics" or rng.random() < 0.2):
        setup["codingTopics"] = rng.sample(list(rules.CODING_TOPICS), rng.randint(1, 3))
    setup["sections"] = []
    if picked["sections"] == "chosen":
        names = rng.sample(list(rules.SECTIONS), rng.randint(1, 4))
        setup["sections"] = [{"section": n, "difficulty": rng.choice(rules.DIFFICULTIES) if rng.random() < 0.3 else setup["difficulty"],
                              "choice": rng.choice(list(rules.CASE_TYPES)) if n == "case_study" and rng.random() < 0.3 else None} for n in names]
    return setup


def make_match(rng: random.Random, setup: dict) -> dict | None:
    """What the model may say about the texts, already checked: every line is a real one."""
    if "jd" not in setup["inputCase"] or rng.random() < 0.5:
        return None
    lines = inputs.usable_lines(setup["resumeText"])
    needs = []
    for r in inputs.requirements(setup["jdText"]):
        relation = rng.choice(("direct", "partial", "related", "conflicting", "none")) if lines else "none"
        needs.append({"requirement": r["requirement"], "mustHave": r["kind"] == "must", "relation": relation,
                      "quote": "" if relation == "none" else rng.choice(lines)})
    return {"requirements": needs, "projects": [{"name": "Work", "line": x} for x in lines[:3]],
            "skills": inputs.resume_skills(setup["resumeText"])[:4], "claims": inputs.claims(setup["resumeText"])[:3]}


# ── made-up question banks ───────────────────────────────────────────────────


def _bank_stage(section: str, difficulty: str, ref: str, question: str, skill: str, part: str = "", minutes: int = 20) -> dict:
    return {
        "part": part, "section": section, "difficulty": difficulty, "minutes": minutes, "skill": skill, "question": question,
        "points": [{"point": f"Point {i}", "probe": f"What about step {i}?"} for i in range(rules.POINTS[difficulty])],
        "examples": rules.examples(section), "facts": [], "notes": "", "maxFollowups": rules.MAX_FOLLOWUPS[difficulty],
        "source": {"type": "bank", "ref": ref}, "payload": {},
    }


def fake_banks() -> dict[str, types.ModuleType]:
    """Small stand-ins with the functions of the contract. Easy linked lists and hard SQL on the Blind lists are missing on purpose."""
    per_box = 4

    def unique(ref: str) -> str:
        """Three made-up words that no other question has."""
        rng = random.Random(ref)
        return " ".join("".join(rng.choices("abcdefghijklmnopqrstuvwxyz", k=7)) for _ in range(3))

    coding = types.ModuleType(f"{PACKAGE}.coding_bank")

    def ids(source: str, company: str | None) -> list[tuple[str, str, str]]:
        rows = [(t, d, f"fake:{t}-{d}-{i}") for t in rules.CODING_TOPICS for d in rules.DIFFICULTIES for i in range(per_box)
                if (t, d) != ("linked_lists", "easy")]
        if source in ("blind75", "blind150"):
            rows = [r for r in rows if r[0] != "sql"]
        if source == "company":
            rows = [r for r in rows if r[0] in ("arrays", "strings", "graphs")] if company in ("amazon", "google", "meta") else []
        return rows

    def counts(source: str = "random", company: str | None = None) -> dict:
        table = {t: dict.fromkeys(rules.DIFFICULTIES, 0) for t in rules.CODING_TOPICS}
        for topic, difficulty, _ in ids(source, company):
            table[topic][difficulty] += 1
        return table

    def pick(rng, difficulty, *, topics=(), source="random", company=None, role=None, exclude=frozenset(), minutes=30):
        rows = [r for r in ids(source, company) if r[1] == difficulty and (not topics or r[0] in topics) and r[2] not in exclude]
        if not rows:
            return None
        topic, _, ref = rng.choice(rows)
        return {**_bank_stage("coding", difficulty, ref, f"Please solve {unique(ref)}.", rules.CODING_TOPICS[topic], minutes=minutes),
                "payload": {"problemId": ref}}

    coding.counts, coding.pick, coding.get = counts, pick, lambda problem_id: None

    talk = types.ModuleType(f"{PACKAGE}.talk_bank")

    def pick_case(rng, case_type, difficulty, exclude=frozenset()):
        refs = [r for i in range(3) if (r := f"case:{case_type}-{difficulty}-{i}") not in exclude]
        if not refs:
            return []
        ref = rng.choice(refs)
        return [_bank_stage("case_study", difficulty, ref, f"{part} of {unique(ref)}?", "Case", part, m)
                for part, m in (("situation", 2), ("questions", 3), ("approach", 5), ("details", 5), ("twist", 3), ("decision", 2))]

    def pick_behaviour(rng, difficulty, value=None, exclude=frozenset()):
        refs = [r for i in range(12) if (r := f"beh:{difficulty}-{i}") not in exclude]
        if not refs or value == "Mission":
            return None
        ref = rng.choice(refs)
        return _bank_stage("behaviour", difficulty, ref, f"Tell me about {unique(ref)}.", value or "Teamwork")

    def pick_skill(rng, role, difficulty, skill=None, exclude=frozenset()):
        ref = f"skill:{role}-{difficulty}-{skill or 'any'}"
        if ref in exclude or skill not in (None, "Testing", "Python"):
            return None
        return _bank_stage("skills", difficulty, ref, f"What makes {skill or role} good, in your view of {ref.split('-')[-2]} work?", skill or role)

    def pick_concept(rng, role, concept, families, difficulty, exclude=frozenset()):
        ref = f"skill:{concept}-{difficulty}"
        if ref in exclude or concept not in ("tests-debugging", "monitoring"):
            return None
        return _bank_stage("skills", difficulty, ref, f"The {unique(ref)} system is broken. How would you find out why?", concept)

    talk.pick_case, talk.pick_behaviour, talk.pick_skill = pick_case, pick_behaviour, pick_skill
    talk.pick_concept, talk.topics = pick_concept, lambda role, level, difficulty: ["Testing"]
    talk.case_counts = lambda: {t: dict.fromkeys(rules.DIFFICULTIES, 3) for t in rules.CASE_TYPES}
    talk.behaviour_counts = lambda: dict.fromkeys(rules.DIFFICULTIES, 12)
    talk.skill_counts = lambda role: {"Testing": dict.fromkeys(rules.DIFFICULTIES, 1)}

    design = types.ModuleType(f"{PACKAGE}.design_bank")

    def pick_design(rng, difficulty, topic=None, company=None, exclude=frozenset(), role=None):
        refs = [r for t in ([topic] if topic else ["design-cases", "design-ml"]) for i in range(3)
                if (r := f"design:{t}-{difficulty}-{i}") not in exclude]
        if not refs:
            return []
        ref = rng.choice(refs)
        return [_bank_stage("design", difficulty, ref, f"{part} of {unique(ref)}?", "System design", part, 10) for part in ("ask", "design", "deep")]

    design.pick_design = pick_design
    design.topics = lambda: [{"id": t, "label": t, "counts": dict.fromkeys(rules.DIFFICULTIES, 3)} for t in ("design-cases", "design-ml")]
    return {"coding_bank": coding, "talk_bank": talk, "design_bank": design}


EVERY = "BUDDY_SIMULATE_EVERY_QUESTION"


def use_banks(fake: bool) -> list[str]:
    """Put the banks in place. A bank that is not written yet gets a made-up one. Returns the names of the made-up ones."""
    package = importlib.import_module(PACKAGE)
    made_up = []
    if os.environ.get(EVERY):   # the worker processes inherit it
        use_every_question()
    for name, module in fake_banks().items():
        if not fake and importlib.util.find_spec(f"{PACKAGE}.{name}"):
            importlib.import_module(f"{PACKAGE}.{name}")
            continue
        sys.modules[f"{PACKAGE}.{name}"] = module
        setattr(package, name, module)
        made_up.append(name)
    return made_up


# ── one interview ────────────────────────────────────────────────────────────


def fill(blueprint: dict, rng: random.Random, exclude=frozenset(), known: str = "") -> list[str]:
    """Word every open question without a model. Returns what is wrong with the result."""
    problems = []
    for group in ("stages", "reserve"):
        for i, stage in enumerate(blueprint[group]):
            if stage["question"] is None:
                done = builder.fill_from_bank(stage, blueprint, rng, exclude)
                asked = [x["question"] for x in blueprint["stages"] + blueprint["reserve"] if x["question"]]
                wrong = [*checks.check_question(done, blueprint, asked), *([p] if (p := checks.invented(done, known)) else [])]
                problems += [f"{done['section']} question {p}: {done['question']}" for p in wrong]
                blueprint[group][i] = done
    return problems


def extra_rules(setup: dict, blueprint: dict) -> list[str]:
    """Rules of the plan about a whole interview, checked from the outside."""
    problems, stages = [], blueprint["stages"]
    planned = {x["section"]: x for x in blueprint["frozen"]["sections"]}
    for x in setup["sections"]:
        if x["section"] not in planned and x["section"] not in {d["section"] for d in blueprint["dropped"]}:
            problems.append(f"{x['section']} was chosen and is missing without a word")
    if not setup["sections"] and setup["role"] in rules.NO_CODE_ROLES and "design" in planned:
        problems.append("a job without coding got a design round")
    if "projects" in planned and not setup["resumeText"]:
        problems.append("projects without a resume")
    talk = sum(x["minutes"] for name, x in planned.items() if name in rules.TALK_SECTIONS)
    if talk == sum(x["minutes"] for x in planned.values()):
        least, most = {15: (3, 4), 30: (5, 7), 45: (7, 10), 60: (9, 12), 90: (12, 16)}[setup["durationMinutes"]]
        finishes_early = any("different questions" in n or "finish early" in n for n in blueprint["notes"])
        if not least <= len(stages) <= most and not finishes_early:
            problems.append(f"{len(stages)} questions in {setup['durationMinutes']} minutes of talking")
    # Must-have skills first: no optional JD skill is asked while a must-have waits.
    kinds = [x for x in stages if x["section"] == "skills" and x["payload"].get("kind") != "duty"]
    if blueprint["frozen"]["mustHavesLeftOut"] and any(not x["mustHave"] for x in kinds):
        problems.append("an optional skill is asked while a must-have is left out")
    if setup["resumeText"] and "projects" in planned:
        lines = inputs.clean_text(setup["resumeText"]).replace("\n", " ")
        problems += [f"not a resume line: {x['source']['ref']}" for x in stages if x["section"] == "projects" and x["source"]["ref"] not in lines]
    return problems


def simulate(job: tuple[int, dict, bool]) -> dict:
    number, fixed, fake = job
    if f"{PACKAGE}.coding_bank" not in sys.modules:  # a new worker process
        use_banks(fake)
    rng = random.Random(f"{SEED}:{number}")
    setup, match = make_setup(rng, fixed), None
    result = {"blocked": "", "broken": [], "dropped": [], "unused": 0, "duration": setup["durationMinutes"], "notes": [], "minutes": 0}
    where = {k: v for k, v in setup.items() if k not in ("resumeText", "jdText") and v not in ("", None, [])}
    try:
        checked = inputs.check(setup)
        match = make_match(rng, setup)
        blueprint = builder.build(setup, match=match, seed=number)
        if checked["errors"]:
            # The start is blocked. Building must still not crash, but its rules do not matter.
            result["blocked"] = checked["errors"][0]["message"]
            return result
        if number % 25 == 0 and builder.build(setup, match=match, seed=number) != blueprint:
            result["broken"].append("the same seed gave another plan")
        problems = checks.check_blueprint(blueprint) + fill(blueprint, rng, known=f"{setup['resumeText']} {setup['jdText']}") + checks.check_blueprint(blueprint) + extra_rules(setup, blueprint)
    except Exception as err:  # noqa: BLE001 - a crash is a broken rule too, and the settings are worth seeing
        problems, blueprint = [f"crash {type(err).__name__}: {err}"], None
    result["broken"] += [f"{p} | {where}" for p in dict.fromkeys(problems)]
    if blueprint:
        skills = [x for x in blueprint["stages"] if x["section"] == "skills"]
        result["written"] = (setup["inputCase"], sum(bool(x["payload"].get("bankId")) for x in skills), len(skills))
        used = sum(x["minutes"] for x in blueprint["stages"]) + blueprint["frozen"]["reservedMinutes"]
        result.update(dropped=[(d["section"], d["reason"]) for d in blueprint["dropped"]], unused=setup["durationMinutes"] - used,
                      notes=[n.split(":")[0] if ":" in n else n for n in blueprint["notes"]])
    return result


def same_person(job: tuple[int, bool]) -> dict:
    """Five interviews in a row for one person, with everything asked before left out."""
    number, fake = job
    if f"{PACKAGE}.coding_bank" not in sys.modules:  # a new worker process
        use_banks(fake)
    rng = random.Random(f"{SEED}:person:{number}")
    setup = make_setup(rng, {"durationMinutes": rng.choice((30, 45, 60))})
    while inputs.check(setup)["errors"]:
        setup = make_setup(rng, {"durationMinutes": rng.choice((30, 45, 60))})
    seen_refs, seen_questions = set(), set()
    counts: Counter = Counter()
    for turn in range(5):
        blueprint = builder.build(setup, seed=number * 10 + turn, exclude=frozenset(seen_refs))
        fill(blueprint, rng, frozenset(seen_refs | seen_questions))
        told = any("repeated" in n for n in blueprint["notes"])
        refs, questions = set(), set()
        for x in blueprint["stages"]:
            bank = x["source"]["ref"] if x["source"]["type"] == "bank" else x["payload"].get("bankId")
            counts[f"{x['section']} questions"] += 1
            # Some parts of a design question have the same words every time, so bank questions are compared by id.
            if bank in seen_refs if bank else x["question"] in seen_questions:
                counts[f"{x['section']} repeated"] += 1
                if bank and x["section"] != "skills" and not told:
                    counts["silent"] += 1
            questions.add(x["question"])
            refs |= {r for r in (bank,) if r}
        seen_refs |= refs
        seen_questions |= questions
    return dict(counts)


def pair_cases() -> list[dict]:
    """Every value of every setting together with every value of every other setting."""
    return [{a: x, b: y} for a, b in itertools.combinations(CHOICES, 2) for x in CHOICES[a] for y in CHOICES[b]]


def use_every_question() -> None:
    """Also questions that were not checked with the model yet."""
    from buddy.services.buddy.blueprint import talk_bank

    talk_bank._bank = talk_bank.every_record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--runs", type=int, default=20_000, help="random interviews after the pairs")
    parser.add_argument("--people", type=int, default=400, help="people who take five interviews in a row")
    parser.add_argument("--workers", type=int, default=min(8, multiprocessing.cpu_count()))
    parser.add_argument("--fake", action="store_true", help="use made-up question banks")
    parser.add_argument("--every", action="store_true", help="also use questions that were not checked with the model yet")
    args = parser.parse_args()
    if args.every:
        os.environ[EVERY] = "1"
    started = time.perf_counter()
    made_up = use_banks(args.fake)
    pairs = pair_cases()
    jobs = [(i, fixed, args.fake) for i, fixed in enumerate(pairs + [{}] * args.runs)]
    with multiprocessing.Pool(max(1, min(8, args.workers))) as pool:
        results = pool.map(simulate, jobs, chunksize=100)
        people = pool.map(same_person, [(i, args.fake) for i in range(args.people)], chunksize=10)

    built = [r for r in results if not r["blocked"]]
    broken = [b for r in results for b in r["broken"]]
    print(f"Made-up banks: {', '.join(made_up) or 'none'}. {len(results):,} setups ({len(pairs):,} pairs, {args.runs:,} random), "
          f"{len(built):,} built, {len(results) - len(built):,} blocked before the start. {time.perf_counter() - started:.0f} s.")
    print("\nWhy a start was blocked")
    for text, n in Counter(r["blocked"] for r in results if r["blocked"]).most_common(8):
        print(f"  {n:6,}  {text}")
    print("\nSections left out (of the interviews that were built)")
    for (section, reason), n in Counter(d for r in built for d in r["dropped"]).most_common(14):
        print(f"  {n:6,}  {rules.SECTIONS[section]}: {reason}")
    print("\nTime not used, by length")
    for length in rules.DURATIONS:
        unused = [r["unused"] for r in built if r["duration"] == length]
        if unused:
            print(f"  {length} min: {sum(u > 0 for u in unused):,} of {len(unused):,} interviews, at most {max(unused)} min")
    print("\nSkill questions from the bank, by input")
    for case in rules.INPUT_CASES:
        pairs_ = [r["written"][1:] for r in built if r.get("written", ("",))[0] == case]
        if asked := sum(n for _, n in pairs_):
            print(f"  {case}: {sum(n for n, _ in pairs_):,} of {asked:,} ({100 * sum(n for n, _ in pairs_) / asked:.0f}%)")
    print("\nNotes shown")
    for text, n in Counter(x for r in built for x in r["notes"]).most_common(12):
        print(f"  {n:6,}  {text}")
    total: Counter = Counter()
    for person in people:
        total.update(person)
    print(f"\nFive interviews in a row, {args.people} people: questions heard before")
    for section in rules.SECTIONS:
        if asked := total[f"{section} questions"]:
            print(f"  {rules.SECTIONS[section]}: {total[f'{section} repeated']:,} of {asked:,} ({100 * total[f'{section} repeated'] / asked:.1f}%)")
    if total["silent"]:
        broken.append(f"{total['silent']} bank questions were repeated without telling the person")
    print(f"\nBroken rules: {len(broken)}")
    kinds: dict[str, list[str]] = {}
    for text in broken:
        kinds.setdefault(" ".join(w for w in text.split(" | ")[0].split()[:9] if not (w[:1] in "sr" and w[1:].isdigit())), []).append(text)
    for kind, texts in sorted(kinds.items(), key=lambda kv: -len(kv[1]))[:20]:
        print(f"  {len(texts):6,}  {kind}\n          e.g. {texts[0][:420]}")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
