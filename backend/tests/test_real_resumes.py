"""Resumes the way they really arrive: as one block, with odd bullets, without headings or without spaces. The texts are made up."""
from __future__ import annotations

import pytest

from buddy.services.buddy.blueprint import builder, checks, inputs, prepare

BLOCK = ("Jo Tan Business Analyst PROFILE Motivated analyst seeking a challenging role in a growing company. WORK EXPERIENCE Business Analyst, Harbour Bank, 2021 - 2024 "
         "\u2022 Mapped the loan process and removed two forms \u2022 Translate rules of the regulator into requirements for the developers "
         "\u2022 Tested the new portal with twelve branches before the launch SKILLS SQL, Excel, Jira EDUCATION BSc Economics, 2020 LANGUAGES English C1 German B2")


def test_a_resume_in_one_block_still_has_its_lines():
    lines = inputs.usable_lines(BLOCK)
    assert lines[:3] == ["Mapped the loan process and removed two forms", "Translate rules of the regulator into requirements for the developers",
                         "Tested the new portal with twelve branches before the launch"]
    assert not any("seeking" in line or "C1" in line or "Economics" in line for line in lines)


def test_jobs_without_a_heading_after_the_skills_are_found():
    text = """Skills
\u2022 Databases: PostgreSQL, MySQL
Fernway Pay / Quick Send
\u25cf Business Analyst (Nov 2022 - Present)
\u25cb Lead the analysis for the compliance part of a payment platform
\u25cb Produce process maps and requirement documents for three teams
Education
Diploma in Business, City College, 2015 - 2017
\u25cb Studied economics and statistics with a focus on public services"""
    lines = inputs.usable_lines(text)
    assert lines == ["Lead the analysis for the compliance part of a payment platform", "Produce process maps and requirement documents for three teams"]


def test_a_text_without_spaces_is_left_to_the_model_and_still_checked():
    text = "PROFESSIONALEXPERIENCE\n\u2022Reducedfraudby12%byworkingonriskscoresformerchants\n\u2022ShippedTableaudashboardstomonitorbillinginthreecountries"
    assert inputs.usable_lines(text) == []
    draft = prepare.MatchDraft(claims=["Reduced fraud by 12% by working on risk scores for merchants", "Reduced fraud by 40% by working on risk scores for merchants"])
    assert prepare.checked_match(draft, text, "")["claims"] == ["Reduced fraud by 12% by working on risk scores for merchants"]


def test_self_praise_is_no_work_but_work_that_sounds_proud_is():
    text = """Experience
- Passionate and motivated graduate looking for a role in data
- Dedicated two weeks to moving the reports of 40 shops into one table"""
    assert inputs.usable_lines(text) == ["Dedicated two weeks to moving the reports of 40 shops into one table"]


def test_titles_courses_and_tool_lists_are_no_work_and_a_broken_line_is_whole():
    text = """Experience
\u2022 Tracking Officer, Harbour Cement Plc, Lagos Branch
\u2022 Technologies used: Azure, Office and three other tools
\u2022 Applied Mathematics and Statistics for Data Science
\u2022 Automated the nightly job that moves data between
SQL Server and the reporting tool"""
    assert inputs.usable_lines(text) == ["Automated the nightly job that moves data between SQL Server and the reporting tool"]


def test_a_time_is_no_work_and_no_result():
    for line in ("Work experience - 5 years 9 months", "June 2022 - December 2024 (2 years 7 months)", "03 years of experience", "Diploma in Cybersecurity"):
        assert not inputs.is_work(line) and not inputs.has_result(line), line
    assert inputs.is_work("Moved 40 shops to one report") and inputs.has_result("Reduced fraud by 12% in 2 years") and not inputs.has_result("Led the team for 3 years")


def test_the_model_can_not_bring_back_lines_without_work():
    match = {"claims": ["Work experience - 5 years 9 months", "Made the monthly report easier to read for managers", "Cut the waiting time by 30%"], "projects": [], "skills": []}
    setup = {"mode": "practice", "inputCase": "resume", "role": "other", "level": "mid", "roleTitle": "Analyst", "topic": "", "company": None, "companyName": "",
             "companyGroup": "", "durationMinutes": 30, "questionSource": "random", "codingTopics": [], "difficulty": "medium", "resumeText": "Jo Tan", "jdText": "",
             "sections": [{"section": "projects", "difficulty": "medium", "choice": None}], "focus": []}
    found = builder._material(setup, match)
    assert [x["source"]["ref"] for x in found["claim"]] == ["Cut the waiting time by 30%"]
    assert [x["source"]["ref"] for x in found["project"]] == ["Made the monthly report easier to read for managers"]


def test_a_quote_does_not_stop_inside_a_bracket():
    assert builder._spoken("Built response models for shops (algorithms used: in this project we have used logistic") == "Built response models for shops"


def test_the_second_reading_sees_a_line_from_the_end_of_a_long_resume():
    resume = "Experience\n" + "- Kept the shop open every day of the week\n" * 200 + "- Moved the stock list to a new system"
    assert "Moved the stock list" in prepare._part_with(resume, ["Moved the stock list to a new system"])


def test_a_short_name_for_something_in_the_resume_is_not_invented():
    texts = "Analyst at Procter & Gamble, Natural Language Processing, dashboards in PowerBI and EngineeringFlask"
    assert all(checks._fair_name(name, texts) for name in ("P&G", "NLP", "MVP", "Flask"))
    assert not any(checks._fair_name(name, texts) for name in ("Netflix", "IBM", "Kafka"))


def test_soft_skills_are_not_asked_like_tools():
    assert inputs.is_soft("Problem Solving") and inputs.is_soft("Strong communication skills") and inputs.is_soft("leadership")
    assert not inputs.is_soft("Project management") and not inputs.is_soft("User research") and not inputs.is_soft("Python")
    assert not inputs.is_tool("Project Management")


def test_without_a_resume_nothing_was_listed():
    stage = {"section": "skills", "payload": {}, "skill": "Text splitting", "source": {"type": "topic", "ref": "Text splitting"}}
    for bad in ("You listed text splitting as a skill. How big were the pieces?", "You mentioned working with prompts. What is hard about them?"):
        assert checks.invented({**stage, "question": bad}, "", "")
    assert not checks.invented({**stage, "question": "How would you choose the size of the pieces in text splitting?"}, "", "")


def test_a_list_of_skills_is_no_work():
    resume = "Ravi Kumar, looking for a first job in data. Skills\nPython, SQL, Excel, Pandas, Tableau"
    stage = {"section": "skills", "payload": {}, "skill": "Tableau", "source": {"type": "resume", "ref": "Python, SQL, Excel, Pandas, Tableau"}}
    assert checks.invented({**stage, "question": "With the Tableau dashboards you've built, how did you check the numbers?"}, resume, resume)
    assert not checks.invented({**stage, "question": "Where have you used Tableau so far?"}, resume, resume)


@pytest.mark.parametrize("skill,job", [("Project Manager", True), ("Scrum Master", True), ("Product Owner", True), ("Senior Data Analyst", True),
                                       ("Google Tag Manager", False), ("Project Management", False), ("SQL", False), ("Data Analysis", False)])
def test_a_job_title_is_no_skill(skill, job):
    assert inputs.is_soft(skill) is job
