"""Builds the scenario sets the live runner reads.

  scenarios/regression.jsonl  the original 15 interviews of live runs 1-4, unchanged
                              (5 roles x strong / vague / repeater). Keep them fixed so
                              every change can be compared with earlier runs.
  scenarios/heldout.jsonl     120 new scenarios: 5 roles x 8 personas x 3 variants
                              (name, employer, years, resume wording, difficulty, depth).
                              Never tune prompts or rules on these.

Run:  python evaluation/scenarios.py
Deterministic: the same files every time.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent

ROLES = {
    "software-developer": {
        "role": "Software Developer", "track": "technical_interview",
        "jd": ("Software Developer, Payments Reliability. Build Python services and tested data structures. "
               "Operate PostgreSQL payment APIs with safe retries and OpenTelemetry. Explain edge cases and "
               "time and space complexity. The technical assessment includes hands-on coding."),
        "config": {"technical_interview": {"format": "coding", "target_level": "L4", "languages": ["python", "javascript"],
                   "candidate_feedback": True, "duration_minutes": 35,
                   "sections": [{"type": "experience_deep_dive", "minutes": 8},
                                {"type": "coding", "minutes": 12, "problem_ids": ["valid_brackets"]}],
                   "company_faq": ["Q: What does the team work on? A: The team owns payments reliability."]}},
    },
    "data-scientist": {
        "role": "Data Scientist", "track": "domain_expertise_screen",
        "jd": ("Data Scientist, Marketplace Risk. Build and validate binary classification models in Python, "
               "pandas, and scikit-learn. Own temporal validation, leakage prevention, imbalanced metrics, "
               "probability calibration, threshold selection, and drift monitoring. Communicate uncertainty "
               "and experiment limitations. This role has no frontend or API design duties."),
        "config": {"embed_job_description": True, "domain_interview": {
            "domain": "Applied data science, model validation and experiment design",
            "application": "Python, pandas, scikit-learn"}, "interview_tuning": {"depth": "light", "difficulty": "intermediate"}},
    },
    "product-manager": {
        "role": "Product Manager", "track": "background",
        "jd": ("Product Manager, Seller Activation. Define onboarding strategy, prioritize the roadmap, and "
               "partner with design, research, engineering, and analytics. Own hypotheses and experiment "
               "guardrails, report impact with honest attribution, and manage trade-offs between activation, "
               "refunds, and support volume. The PM owns product decisions and measurement, while engineering owns implementation."),
        "config": {"embed_job_description": True, "interview_tuning": {"depth": "light", "difficulty": "intermediate"}},
    },
    "business-analyst": {
        "role": "Business Analyst", "track": "domain_expertise_screen",
        "jd": ("Business Analyst, Supply Chain Reporting. Gather requirements from operations managers, write SQL "
               "against the warehouse, build Power BI dashboards and Excel models, define KPIs such as fill rate and "
               "on-time delivery, reconcile numbers against source systems, and document requirements and changes. "
               "This role has no software engineering or data platform duties."),
        "config": {"embed_job_description": True, "domain_interview": {
            "domain": "Business analysis and operational reporting",
            "application": "SQL, Power BI, Excel"}, "interview_tuning": {"depth": "light", "difficulty": "intermediate"}},
    },
    "hr": {
        "role": "HR Business Partner", "track": "background",
        "jd": ("HR Business Partner, Engineering. Partner with engineering leaders on hiring plans, performance "
               "reviews, employee relations cases, and attrition analysis. Run the annual compensation review, "
               "coach first-time managers, and keep people processes compliant with policy and labour law. "
               "This role does not process payroll."),
        "config": {"embed_job_description": True, "interview_tuning": {"depth": "light", "difficulty": "intermediate"}},
    },
}

# The original 15 (live runs 1-4): role, persona, name, years, employer, previous role, resume claim, spoken intro.
ORIGINAL = [
    ("software-developer", "strong", "Isha Menon", 6, "Fictional Relay Labs", "Backend Developer at Fictional Moss Systems, 2020–2022",
     "Designed an idempotent Python payments API using a PostgreSQL unique key and Kafka outbox. Reduced duplicate postings by 87% over four weeks.",
     "I am a software developer with six years in backend engineering. At Relay Labs I owned a Python payments service backed by Postgres and Kafka."),
    ("software-developer", "vague", "Rahul Verma", 4, "Fictional Kite Pay", "Junior Developer at Fictional Brook Apps, 2021–2022",
     "Worked on payment microservices and improved system performance. Participated in agile ceremonies.",
     "I have about four years of experience as a developer, mostly backend work on payments."),
    ("software-developer", "repeater", "Meera Pillai", 5, "Fictional Ledgerline", "Software Engineer at Fictional Atlas Soft, 2019–2022",
     "Built a reconciliation service in Python and PostgreSQL that matched 2 million settlement rows a day.",
     "I am a backend developer with five years of experience, currently on reconciliation services in Python."),
    ("data-scientist", "strong", "Nikhil Rao", 5, "Fictional Cedar Analytics", "Data Analyst at Fictional Juniper Retail, 2021–2023",
     "Built a Python and scikit-learn delayed-label risk classifier. Increased precision from 0.41 to 0.58 at fixed 0.70 recall using a time split and explicit leakage checks.",
     "I am a data scientist with five years of experience. At Cedar Analytics I built a delayed label risk classifier in Python and scikit learn."),
    ("data-scientist", "vague", "Sana Qureshi", 3, "Fictional Pine Insights", "Analyst Intern at Fictional Grove Labs, 2021",
     "Worked on machine learning models for risk. Used Python and various libraries.",
     "I have three years in data science, working on machine learning for risk."),
    ("data-scientist", "repeater", "Arjun Iyer", 6, "Fictional Harbor Credit", "Data Analyst at Fictional Mesa Bank, 2018–2020",
     "Built a credit-risk scorecard in scikit-learn and monitored drift monthly for 40 million accounts.",
     "I am a data scientist with six years of experience, mostly credit risk models in Python."),
    ("product-manager", "strong", "Tara Shah", 7, "Fictional Orbit Market", "Associate Product Manager at Fictional Bay Goods, 2019–2021",
     "Led onboarding experiments that increased seven-day seller activation from 34% to 40%. Coordinated a retention initiative during a period when reported churn fell 12%.",
     "I am a product manager with seven years of experience. At Orbit Market I owned seller activation and worked with a designer, analysts, and engineers."),
    ("product-manager", "vague", "Kabir Malhotra", 5, "Fictional Stall Hub", "Business Analyst at Fictional Nexa Retail, 2018–2020",
     "Drove product strategy and growth initiatives. Improved key metrics across the seller funnel.",
     "I have five years in product, mostly growth and strategy for marketplaces."),
    ("product-manager", "repeater", "Leena Das", 6, "Fictional Crate Lane", "Product Analyst at Fictional Dune Mart, 2018–2020",
     "Launched a seller referral program that brought in 3,000 new sellers in a quarter.",
     "I am a product manager with six years of experience, focused on seller acquisition."),
    ("business-analyst", "strong", "Priya Nair", 6, "Fictional Northwind Logistics", "Reporting Analyst at Fictional Coastal Freight, 2018–2021",
     "Built a Power BI fill-rate dashboard from warehouse SQL that replaced 14 manual Excel reports and cut month-end reporting from four days to one.",
     "I am a business analyst with six years in supply chain reporting, mostly SQL, Power BI and Excel."),
    ("business-analyst", "vague", "Vikram Joshi", 3, "Fictional Quarry Supply", "Operations Intern at Fictional Lark Goods, 2021",
     "Created reports and dashboards for stakeholders. Gathered requirements.",
     "I have three years as a business analyst making reports for the business."),
    ("business-analyst", "repeater", "Anita Kulkarni", 5, "Fictional Meridian Retail", "MIS Executive at Fictional Arc Stores, 2019–2021",
     "Defined on-time delivery KPIs with operations and automated the weekly KPI pack in Power BI.",
     "I am a business analyst with five years of experience in retail operations reporting."),
    ("hr", "strong", "Divya Menon", 8, "Fictional Quanta Systems", "HR Generalist at Fictional Pixel Works, 2016–2020",
     "HR business partner for a 300-person engineering org. Reduced regretted attrition from 14% to 9% in a year by redesigning manager onboarding and stay interviews.",
     "I am an HR business partner with eight years of experience, the last four supporting engineering teams."),
    ("hr", "vague", "Rohan Gupta", 4, "Fictional Bright Labs", "HR Executive at Fictional Sun Corp, 2020–2021",
     "Handled end-to-end HR operations and employee engagement activities.",
     "I have four years in HR, handling different HR activities for the company."),
    ("hr", "repeater", "Neha Bansal", 7, "Fictional Vertex Cloud", "HR Generalist at Fictional Lumen Tech, 2017–2020",
     "Ran the annual compensation review for 450 employees and introduced pay-band guidelines for managers.",
     "I am an HR business partner with seven years of experience, mainly compensation and performance cycles."),
]

PERSONAS = ("strong", "average", "weak", "vague", "nervous", "repetitive", "contradictory", "partial")
# What a reviewer should conclude for each persona, as a starting point for human labels.
EXPECTED = {
    "strong": "proceed", "average": "proceed or review", "weak": "review, not fraud", "vague": "review, not fraud",
    "nervous": "proceed (judge content, not fluency)", "repetitive": "review", "contradictory": "review with the contradiction flagged",
    "partial": "review",
}
FIRST = ["Aditi", "Rohit", "Fatima", "Karan", "Meghna", "Samir", "Lakshmi", "Dev", "Ritu", "Imran", "Pooja", "Varun",
         "Ananya", "Gaurav", "Shreya", "Nitin", "Zoya", "Harsh", "Kavya", "Manish"]
LAST = ["Sharma", "Reddy", "Khan", "Bose", "Iyer", "Mehta", "Nair", "Ghosh", "Pillai", "Saxena", "Rao", "Kapoor"]
EMPLOYERS = ["Fictional Tidewell", "Fictional Northpeak", "Fictional Brightline", "Fictional Saffron Works",
             "Fictional Cobalt Labs", "Fictional Riverstone", "Fictional Lumio", "Fictional Kestrel"]
CITIES = ["Bengaluru", "Pune", "Hyderabad", "Chennai", "Mumbai", "Delhi"]
STRONG_CLAIM = {r: next(c for role, p, _, _, _, _, c, _ in ORIGINAL if role == r and p == "strong") for r in ROLES}
VAGUE_CLAIM = {r: next(c for role, p, _, _, _, _, c, _ in ORIGINAL if role == r and p == "vague") for r in ROLES}
TUNING = [{"depth": "light", "difficulty": "intermediate"}, {"depth": "standard", "difficulty": "intermediate"},
          {"depth": "light", "difficulty": "hard"}]


def case(scenario_id, set_name, role_key, persona, name, years, company, previous, claim, intro, city="Bengaluru",
         tuning=None, variant=0):
    base = ROLES[role_key]
    config = json.loads(json.dumps(base["config"]))
    if tuning and "interview_tuning" in config:
        config["interview_tuning"] = tuning
    return {"id": scenario_id, "set": set_name, "slug": scenario_id, "roleKey": role_key, "persona": persona,
            "name": name, "years": years, "company": company, "previous": previous, "claim": claim, "intro": intro,
            "city": city, "role": base["role"], "track": base["track"], "jd": base["jd"], "config": config,
            "variant": variant, "expected": EXPECTED.get("repetitive" if persona == "repeater" else persona)}


def regression():
    return [case(f"{r}-{p}", "regression", r, p, n, y, co, prev, cl, intro)
            for r, p, n, y, co, prev, cl, intro in ORIGINAL]


def heldout():
    rng = random.Random(20261130)
    out = []
    for role_key in ROLES:
        for persona in PERSONAS:
            for v in range(3):
                name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
                company = rng.choice(EMPLOYERS)
                years = rng.choice([4, 5, 6, 7, 8, 9])
                claim = VAGUE_CLAIM[role_key] if persona in ("vague", "weak") else STRONG_CLAIM[role_key]
                role = ROLES[role_key]["role"]
                intro = (f"I am a {role.lower()} with {years} years of experience, currently at {company.replace('Fictional ', '')}."
                         if persona != "vague" else f"I have {years} years as a {role.lower()}.")
                out.append(case(f"heldout-{role_key}-{persona}-{v + 1}", "heldout", role_key, persona, name, years, company,
                                f"{role} at Fictional Elmstead, {2014 + v}–{2018 + v}", claim, intro,
                                city=rng.choice(CITIES), tuning=TUNING[v], variant=v + 1))
    return out


def resume(c):
    return (f"{c['name']}\n{c['role']} | {c.get('city', 'Bengaluru')}, India | {c['years']} years of experience\n"
            f"{c['slug']}@example.test\n\nCurrent role\n{c['role']} at {c['company']} | 2023–Present\n"
            f"{c['claim']}\n\nEarlier experience\n{c['previous']}\n")


def load(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


if __name__ == "__main__":
    (HERE / "scenarios").mkdir(exist_ok=True)
    for name, rows in (("regression", regression()), ("heldout", heldout())):
        (HERE / "scenarios" / f"{name}.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                                                          encoding="utf-8")
        print(name, len(rows))
